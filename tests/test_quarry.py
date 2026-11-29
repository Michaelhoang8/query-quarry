import concurrent.futures
import sqlite3
import tempfile
import unittest
from decimal import Decimal
from pathlib import Path
from unittest.mock import patch

import duckdb

from quarry.dataset import SCHEMA, source_date, scaled_integer
from quarry.execution import (
    bounded,
    collect,
    compare_rows,
    connect_variant,
    query_guard,
    read_experiment,
    row_key,
    write_experiment,
)
from quarry.locking import WorkspaceLock
from quarry.sql_profile import validate_request, validate_sql
from quarry.store import Store, Conflict, Capacity


def request(key="test"):
    return {
        "kind": "read",
        "name": "Test query",
        "request_key": key,
        "indexes": ["community_date"],
        "runs": 3,
        "sql": "SELECT permit_id,cost_cents FROM permits ORDER BY row_id",
        "parameters": {},
    }


def fixture(directory):
    """Small controlled engine fixture, deliberately separate from publisher records."""
    directory = Path(directory)
    directory.mkdir(exist_ok=True)
    data = [
        (
            i,
            f"FIX-{i:03}",
            "ISSUED",
            "2020-01-01",
            None,
            None,
            "TEST",
            "TEST",
            "TEST",
            "X",
            "Fixture",
            1,
            None if i == 3 else i * 101,
            None,
        )
        for i in range(1, 31)
    ]
    for engine, name in ((sqlite3, "rowstore.sqlite"), (duckdb, "columnstore.duckdb")):
        connection = engine.connect(str(directory / name))
        if engine is sqlite3:
            connection.executescript(SCHEMA)
        else:
            connection.execute(SCHEMA)
        connection.executemany(
            "INSERT INTO permits VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)", data
        )
        connection.execute("INSERT INTO communities VALUES ('X','Fixture',1,30)")
        connection.commit()
        connection.close()
    return directory


class InputTests(unittest.TestCase):
    def test_wire_types_fail_cleanly(self):
        for key, value in [
            ("kind", []),
            ("kind", {}),
            ("indexes", [[]]),
            ("runs", True),
            ("parameters", []),
            ("request_key", "bad\n"),
        ]:
            with self.subTest(key=key, value=value), self.assertRaises(ValueError):
                validate_request({**request(), key: value})

    def test_sql_file_extension_write_recursive_and_schema_escape_rejected(self):
        for sql in [
            "ATTACH 'x' AS other",
            "SELECT * FROM read_csv('x')",
            "SELECT * FROM sqlite_master",
            "SELECT * FROM main.permits",
            "SELECT * FROM permits; DROP TABLE permits",
            "WITH RECURSIVE p AS (SELECT 1 AS row_id UNION ALL SELECT row_id+1 FROM p) SELECT * FROM p",
            "SELECT current_setting('access_mode')",
            "INSTALL json",
            "SELECT repeat('x',999999)",
        ]:
            with self.subTest(sql=sql), self.assertRaises(ValueError):
                validate_sql(sql, {})

    def test_parameter_contract_and_finite_values(self):
        validate_sql("SELECT permit_id FROM permits WHERE row_id=$id", {"id": 1})
        for values in (
            {},
            {"id": True},
            {"id": float("inf")},
            {"id": 2**60},
            {"id": 1, "extra": 2},
        ):
            with self.assertRaises(ValueError):
                validate_sql("SELECT permit_id FROM permits WHERE row_id=$id", values)

    def test_exact_source_scale_and_civil_date_profile(self):
        self.assertEqual(scaled_integer("-12.34", 2), -1234)
        self.assertIsNone(scaled_integer("", 2))
        for value in (
            "NaN",
            "Infinity",
            "1.001",
            "9007199254740992",
            "1.000000000000000000000000000001",
            "90071992547409.910000000000000001",
            "1e999999999",
            "1e-999999999",
        ):
            with self.assertRaises(ValueError):
                scaled_integer(value, 2)
        self.assertEqual(source_date("2020-02-29T00:00:00.000"), "2020-02-29")
        for value in ("2020-02-30T00:00:00.000", "2020-02-29T12:00:00.000"):
            with self.assertRaises(ValueError):
                source_date(value)


class EngineTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.dataset = fixture(self.root / "dataset")

    def tearDown(self):
        self.temp.cleanup()

    def test_complete_typed_results_nulls_and_true_plans(self):
        result = read_experiment(request(), self.dataset, self.root / "read")
        self.assertEqual(
            [item["verdict"] for item in result["comparisons"].values()],
            ["equal", "equal"],
        )
        for report in result["variants"].values():
            self.assertIsNone(report["error"])
            self.assertEqual(report["result"]["row_count"], 30)
            self.assertEqual(report["result"]["preview"][2][1]["type"], "null")
            self.assertEqual(len(report["samples"]), 3)
            self.assertTrue(report["plan"]["nodes"])

    def test_integer_division_semantics_are_not_silently_coerced(self):
        result = read_experiment(
            {
                **request(),
                "sql": "SELECT cost_cents/100 AS quotient FROM permits WHERE row_id=1",
            },
            self.dataset,
            self.root / "division",
        )
        self.assertEqual(result["comparisons"]["sqlite_indexed"]["verdict"], "equal")
        self.assertEqual(result["comparisons"]["duckdb"]["verdict"], "different")
        self.assertEqual(
            result["variants"]["sqlite_scan"]["result"]["preview"][0][0],
            {"type": "integer", "value": "1"},
        )
        self.assertEqual(
            result["variants"]["duckdb"]["result"]["preview"][0][0],
            {"type": "float", "value": "1.01"},
        )

    def test_caps_never_claim_full_equality(self):
        with patch("quarry.execution.ROW_LIMIT", 4):
            result = read_experiment(request(), self.dataset, self.root / "capped")
        self.assertTrue(
            all(c["verdict"] == "inconclusive" for c in result["comparisons"].values())
        )

    def test_duplicate_multiplicity_order_and_types_are_independent(self):
        a, b = row_key([1]), row_key([2])
        report = {
            "error": None,
            "stable": True,
            "result": {"complete": True, "columns": ["value"]},
        }
        equal = compare_rows(report, report, [a, b], [b, a])
        self.assertEqual(equal["verdict"], "equal")
        self.assertFalse(equal["ordered_equal"])
        self.assertEqual(
            compare_rows(report, report, [a, a], [a, b])["verdict"], "different"
        )
        self.assertEqual(
            len(
                {row_key([1]), row_key([1.0]), row_key([Decimal("1")]), row_key(["1"])}
            ),
            4,
        )

    def test_actual_engine_file_access_and_writes_blocked(self):
        for variant in ("sqlite_scan", "duckdb"):
            connection, _ = connect_variant(
                self.dataset, self.root / variant, variant, []
            )
            try:
                query_guard(connection, variant)
                if variant == "sqlite_scan":
                    with self.assertRaises(sqlite3.DatabaseError):
                        connection.execute("UPDATE permits SET cost_cents=0")
                    with self.assertRaises(sqlite3.DatabaseError):
                        connection.execute("SELECT name FROM sqlite_master").fetchall()
                else:
                    for sql in (
                        "SELECT * FROM read_text('requirements.txt')",
                        "SELECT * FROM glob('*')",
                    ):
                        with self.assertRaises(duckdb.Error):
                            connection.execute(sql).fetchall()
            finally:
                connection.close()

    def test_actual_query_interrupt_and_next_query_survive(self):
        for variant in ("sqlite_scan", "duckdb"):
            connection, _ = connect_variant(
                self.dataset, self.root / (variant + "-interrupt"), variant, []
            )
            try:
                query_guard(connection, variant)
                with patch("quarry.execution.QUERY_SECONDS", 0.01):
                    with self.assertRaises(Exception):
                        bounded(
                            connection,
                            variant,
                            lambda: connection.execute(
                                "SELECT SUM(a.cost_cents*b.cost_cents) FROM permits a CROSS JOIN permits b CROSS JOIN permits c CROSS JOIN permits d CROSS JOIN permits e"
                            ).fetchall(),
                        )
                (result, _), _ = bounded(
                    connection,
                    variant,
                    lambda: collect(
                        connection, "SELECT COUNT(*) AS n FROM permits", {}
                    ),
                )
                self.assertEqual(result["preview"][0][0]["value"], "30")
            finally:
                connection.close()

    def test_write_rollback_exact_delta_and_source_unchanged(self):
        import hashlib

        before = {
            path.name: hashlib.sha256(path.read_bytes()).hexdigest()
            for path in self.dataset.iterdir()
        }
        data = {
            key: value
            for key, value in request().items()
            if key not in {"sql", "parameters"}
        }
        data.update(kind="write", batch_size=20, indexes=["cost"])
        result = write_experiment(data, self.dataset, self.root / "writes")
        self.assertEqual(result["comparisons"]["all_variants"]["verdict"], "equal")
        for report in result["variants"].values():
            self.assertEqual(len(report["trials"]), 3)
            self.assertTrue(
                all(
                    trial["rollback_verified"] and trial["commit_verified"]
                    for trial in report["trials"]
                )
            )
        self.assertEqual(
            before,
            {
                path.name: hashlib.sha256(path.read_bytes()).hexdigest()
                for path in self.dataset.iterdir()
            },
        )


class StoreTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.store = Store(self.temp.name, "source-a")

    def tearDown(self):
        self.temp.cleanup()

    def test_concurrent_receipts_create_one_job_and_conflicts_rollback(self):
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            receipts = list(
                pool.map(lambda _: self.store.enqueue(request()), range(12))
            )
        self.assertEqual(len({item[0] for item in receipts}), 1)
        self.assertEqual(sum(not item[1] for item in receipts), 1)
        with self.assertRaises(Conflict):
            self.store.enqueue({**request(), "name": "different"})
        self.assertEqual(len(self.store.list()), 1)

    def test_cancel_fences_late_publication_and_restart_marks_interrupted(self):
        cancelled, _ = self.store.enqueue(request("cancel"))
        self.store.claim()
        self.store.cancel(cancelled)
        self.assertFalse(
            self.store.finish(cancelled, "completed", result={"bad": "late"})
        )
        interrupted, _ = self.store.enqueue(request("restart"))
        self.store.claim()
        self.assertEqual(self.store.recover(), 1)
        self.assertEqual(self.store.detail(interrupted)["status"], "interrupted")
        self.assertEqual(self.store.detail(cancelled)["status"], "cancelled")
        self.assertIsNone(self.store.detail(cancelled)["result"])

    def test_claim_is_atomic_and_queue_bounded(self):
        for index in range(8):
            self.store.enqueue(request(str(index)))
        with self.assertRaises(Capacity):
            self.store.enqueue(request("overflow"))
        with concurrent.futures.ThreadPoolExecutor(max_workers=12) as pool:
            jobs = list(pool.map(lambda _: self.store.claim(), range(12)))
        self.assertEqual(len({job["id"] for job in jobs if job}), 8)
        self.assertEqual(sum(job is None for job in jobs), 4)

    def test_workspace_lock_and_source_binding(self):
        with self.assertRaises(ValueError):
            Store(self.temp.name, "source-b")
        with WorkspaceLock(self.temp.name):
            with self.assertRaises(RuntimeError):
                WorkspaceLock(self.temp.name)
        with WorkspaceLock(self.temp.name):
            pass


if __name__ == "__main__":
    unittest.main()
