"""Measured execution on owned copies; query text is never used for DDL or paths."""

import hashlib
import json
import math
import shutil
import sqlite3
import statistics
import threading
import time
from collections import Counter
from decimal import Decimal
from pathlib import Path

import duckdb

from .dataset import INDEXES
from .sql_profile import validate_request

ROW_LIMIT = 20000
BYTE_LIMIT = 4 * 1024 * 1024
PREVIEW = 100
QUERY_SECONDS = 2.0
FUNCTIONS = {
    "abs",
    "avg",
    "count",
    "sum",
    "min",
    "max",
    "round",
    "coalesce",
    "ifnull",
    "nullif",
    "lower",
    "upper",
    "length",
    "substr",
    "substring",
    "trim",
    "like",
    "row_number",
    "rank",
    "dense_rank",
    "lag",
    "lead",
}
DUCK_CONFIG = {
    "enable_external_access": "false",
    "autoload_known_extensions": "false",
    "autoinstall_known_extensions": "false",
    "allow_community_extensions": "false",
    "allow_unsigned_extensions": "false",
    "allow_extension_repositories": "forbidden",
    "threads": "1",
    "memory_limit": "128MB",
    "max_temp_directory_size": "0B",
}
VARIANTS = ("sqlite_scan", "sqlite_indexed", "duckdb")


def tagged(value):
    if value is None:
        return ["null"]
    if type(value) is bool:
        return ["boolean", value]
    if type(value) is int:
        return ["integer", str(value)]
    if type(value) is float and math.isfinite(value):
        return ["float", repr(value)]
    if isinstance(value, Decimal) and value.is_finite():
        return ["decimal", str(value)]
    if isinstance(value, str):
        return ["text", value]
    raise ValueError("Query produced an unsupported or nonfinite value")


def row_key(row):
    return json.dumps(
        [tagged(value) for value in row], ensure_ascii=False, separators=(",", ":")
    )


def readable(row):
    return [
        {"type": value[0], "value": None if len(value) == 1 else value[1]}
        for value in json.loads(row)
    ]


def authorizer(action, first, second, _database, _source):
    if action in (sqlite3.SQLITE_SELECT, sqlite3.SQLITE_RECURSIVE):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_READ and first in ("permits", "communities"):
        return sqlite3.SQLITE_OK
    if action == sqlite3.SQLITE_FUNCTION and second in FUNCTIONS:
        return sqlite3.SQLITE_OK
    return sqlite3.SQLITE_DENY


def connect_variant(dataset, directory, variant, indexes):
    directory = Path(directory)
    directory.mkdir(parents=True, exist_ok=True)
    source_name = "columnstore.duckdb" if variant == "duckdb" else "rowstore.sqlite"
    target = directory / source_name
    started = time.perf_counter()
    shutil.copyfile(Path(dataset) / source_name, target)
    copy_ms = (time.perf_counter() - started) * 1000
    if variant == "duckdb":
        connection = duckdb.connect(str(target), config=DUCK_CONFIG)
        connection.execute("SET lock_configuration=true")
        return connection, {
            "copy_ms": copy_ms,
            "index_build_ms": 0,
            "allocated_index_bytes": 0,
            "version": duckdb.__version__,
            "config": DUCK_CONFIG,
        }
    connection = sqlite3.connect(target, cached_statements=0)
    connection.execute("PRAGMA automatic_index=OFF")
    connection.execute("PRAGMA cache_size=-8192")
    connection.execute("PRAGMA synchronous=FULL")
    page_size = connection.execute("PRAGMA page_size").fetchone()[0]
    before = connection.execute("PRAGMA page_count").fetchone()[0]
    start = time.perf_counter()
    if variant == "sqlite_indexed":
        for key in indexes:
            connection.execute(INDEXES[key])
    connection.commit()
    index_ms = (time.perf_counter() - start) * 1000
    after = connection.execute("PRAGMA page_count").fetchone()[0]
    connection.execute("ANALYZE")
    connection.commit()
    return connection, {
        "copy_ms": copy_ms,
        "index_build_ms": index_ms,
        "allocated_index_bytes": (after - before) * page_size,
        "version": sqlite3.sqlite_version,
        "config": {
            "automatic_index": False,
            "cache_kib": 8192,
            "synchronous": "FULL",
            "journal_mode": connection.execute("PRAGMA journal_mode").fetchone()[0],
            "statement_cache": 0,
        },
    }


def query_guard(connection, variant):
    if variant == "duckdb":
        return
    connection.execute("PRAGMA query_only=ON")
    for category, limit in [
        (sqlite3.SQLITE_LIMIT_LENGTH, 65536),
        (sqlite3.SQLITE_LIMIT_SQL_LENGTH, 16384),
        (sqlite3.SQLITE_LIMIT_COLUMN, 64),
        (sqlite3.SQLITE_LIMIT_EXPR_DEPTH, 50),
        (sqlite3.SQLITE_LIMIT_COMPOUND_SELECT, 10),
        (sqlite3.SQLITE_LIMIT_VARIABLE_NUMBER, 32),
        (sqlite3.SQLITE_LIMIT_ATTACHED, 0),
    ]:
        connection.setlimit(category, limit)
    connection.set_authorizer(authorizer)


def bounded(connection, variant, operation):
    """Join cancelled timers before reuse, so a late interrupt cannot hit the next run."""
    start = time.perf_counter()
    instructions = 0
    timer = None
    if variant == "duckdb":
        timer = threading.Timer(QUERY_SECONDS, connection.interrupt)
        timer.daemon = True
        timer.start()
    else:

        def progress():
            nonlocal instructions
            instructions += 1000
            return int(
                instructions >= 50_000_000
                or time.perf_counter() - start > QUERY_SECONDS
            )

        connection.set_progress_handler(progress, 1000)
    try:
        result = operation()
        return result, instructions if variant != "duckdb" else None
    finally:
        if timer:
            timer.cancel()
            timer.join(timeout=3)
            if timer.is_alive():
                raise RuntimeError("Interrupt helper did not finish within its bound")
        else:
            connection.set_progress_handler(None, 0)


def explain(connection, variant, sql, parameters):
    if variant == "duckdb":
        statements = connection.extract_statements(sql)
        if len(statements) != 1 or statements[0].type != duckdb.StatementType.SELECT:
            raise ValueError("DuckDB parsed a non-SELECT statement")
        rows = connection.execute("EXPLAIN (FORMAT JSON) " + sql, parameters).fetchall()
        return {"format": "duckdb_physical_json", "nodes": json.loads(rows[0][1])}
    rows = connection.execute("EXPLAIN QUERY PLAN " + sql, parameters).fetchall()
    return {
        "format": "sqlite_eqp",
        "nodes": [{"id": row[0], "parent": row[1], "detail": row[3]} for row in rows],
    }


def collect(connection, sql, parameters):
    start = time.perf_counter()
    cursor = connection.execute(sql, parameters)
    columns = [column[0] for column in cursor.description]
    if len(columns) > 64:
        raise ValueError("Result exceeds 64 columns")
    rows, total_bytes = [], 0
    complete = True
    while batch := cursor.fetchmany(256):
        for row in batch:
            key = row_key(row)
            size = len(key.encode("utf-8"))
            if len(rows) >= ROW_LIMIT or total_bytes + size > BYTE_LIMIT:
                complete = False
                break
            rows.append(key)
            total_bytes += size
        if not complete:
            break
    elapsed = (time.perf_counter() - start) * 1000
    if isinstance(cursor, sqlite3.Cursor):
        cursor.close()
    # Digest work is intentionally outside the measured execute/fetch/encoding region.
    ordered = hashlib.sha256(("\n".join(rows) + "\n").encode()).hexdigest()
    multiset = hashlib.sha256(("\n".join(sorted(rows)) + "\n").encode()).hexdigest()
    return {
        "columns": columns,
        "row_count": len(rows),
        "complete": complete,
        "encoded_bytes": total_bytes,
        "ordered_sha256": ordered,
        "multiset_sha256": multiset,
        "preview": [readable(row) for row in rows[:PREVIEW]],
        "milliseconds": elapsed,
    }, rows


def compare_rows(left, right, left_rows, right_rows):
    if left.get("error") or right.get("error"):
        return {"verdict": "inconclusive", "reason": "At least one engine failed"}
    a, b = left["result"], right["result"]
    if not a["complete"] or not b["complete"]:
        return {
            "verdict": "inconclusive",
            "reason": "Result row/byte bound reached; previews are not full results",
        }
    if left["stable"] is False or right["stable"] is False:
        return {
            "verdict": "inconclusive",
            "reason": "A repeated execution produced different values",
        }
    missing, added = (
        Counter(left_rows) - Counter(right_rows),
        Counter(right_rows) - Counter(left_rows),
    )
    columns_equal = a["columns"] == b["columns"]
    equal = columns_equal and not missing and not added
    return {
        "verdict": "equal" if equal else "different",
        "typed_multiset_equal": equal,
        "ordered_equal": equal and left_rows == right_rows,
        "columns_equal": columns_equal,
        "left_only_count": sum(missing.values()),
        "right_only_count": sum(added.values()),
        "left_only_examples": [
            {"row": readable(row), "count": count}
            for row, count in list(missing.items())[:10]
        ],
        "right_only_examples": [
            {"row": readable(row), "count": count}
            for row, count in list(added.items())[:10]
        ],
    }


def read_experiment(request, dataset, directory, rotation=0, on_phase=None):
    request = validate_request(request)
    order = list(VARIANTS[rotation % 3 :] + VARIANTS[: rotation % 3])
    reports, full_rows = {}, {}
    for variant in order:
        connection = None
        report = {"error": None, "samples": [], "variant": variant}
        reports[variant] = report
        try:
            connection, setup = connect_variant(
                dataset, Path(directory) / variant, variant, request["indexes"]
            )
            report["setup"] = setup
            query_guard(connection, variant)
            report["plan"], _ = bounded(
                connection,
                variant,
                lambda: explain(
                    connection, variant, request["sql"], request["parameters"]
                ),
            )
            signatures = []
            for repetition in range(request["runs"] + 1):
                if on_phase:
                    on_phase(
                        {"phase": "query", "variant": variant, "repetition": repetition}
                    )
                (result, rows), steps = bounded(
                    connection,
                    variant,
                    lambda: collect(connection, request["sql"], request["parameters"]),
                )
                signature = (
                    result["columns"],
                    result["row_count"],
                    result["complete"],
                    result["multiset_sha256"],
                )
                signatures.append(signature)
                if repetition:
                    report["samples"].append(
                        {
                            "milliseconds": result["milliseconds"],
                            "sqlite_vm_steps_estimate": steps,
                        }
                    )
                report["result"], full_rows[variant] = result, rows
            report["stable"] = all(
                signature == signatures[0] for signature in signatures
            )
            values = [sample["milliseconds"] for sample in report["samples"]]
            report["median_ms"], report["min_ms"], report["max_ms"] = (
                statistics.median(values),
                min(values),
                max(values),
            )
        except Exception as error:
            report["error"] = f"{type(error).__name__}: {str(error)[:700]}"
            full_rows[variant] = []
        finally:
            if connection is not None:
                connection.close()
    comparisons = {
        variant: compare_rows(
            reports["sqlite_scan"],
            reports[variant],
            full_rows["sqlite_scan"],
            full_rows[variant],
        )
        for variant in ("sqlite_indexed", "duckdb")
    }
    return {
        "kind": "read",
        "variants": reports,
        "comparisons": comparisons,
        "measurement": {
            "order": order,
            "warmups": 1,
            "measured_runs": request["runs"],
            "per_query_seconds": QUERY_SECONDS,
            "result_row_cap": ROW_LIMIT,
            "result_byte_cap": BYTE_LIMIT,
            "preview_rows": PREVIEW,
            "timed_region": "execute, fetch and typed row encoding; digest calculation excluded",
            "cache_scope": "One connection per variant; warm repeat executions. OS file cache is not cleared. Copies, indexes and ANALYZE are excluded and reported separately.",
            "comparison": "Exact typed row multiset with case-sensitive output column labels; ordered equality is separate. No numeric rounding or tolerance hides engine differences.",
        },
    }


def write_experiment(request, dataset, directory, rotation=0):
    """Controlled updates on disposable copies, never changes to publisher records."""
    request = validate_request(request)
    order = list(VARIANTS[rotation % 3 :] + VARIANTS[: rotation % 3])
    reports = {}
    expected_digest = None
    for variant in order:
        report = {"variant": variant, "error": None, "samples": [], "trials": []}
        reports[variant] = report
        try:
            for repetition in range(request["runs"]):
                folder = Path(directory) / f"{variant}-{repetition}"
                connection = None
                try:
                    connection, setup = connect_variant(
                        dataset, folder, variant, request["indexes"]
                    )
                    original = connection.execute(
                        "SELECT row_id,cost_cents FROM permits WHERE cost_cents IS NOT NULL ORDER BY row_id LIMIT ?",
                        [request["batch_size"]],
                    ).fetchall()
                    if len(original) != request["batch_size"]:
                        raise ValueError(
                            "Dataset contains too few non-null costs for this batch"
                        )
                    baseline = connection.execute(
                        "SELECT COUNT(*),SUM(cost_cents) FROM permits"
                    ).fetchone()
                    updates = [(cost + 1, row_id) for row_id, cost in original]
                    connection.execute("BEGIN TRANSACTION")
                    connection.executemany(
                        "UPDATE permits SET cost_cents=? WHERE row_id=?", updates
                    )
                    connection.execute("ROLLBACK")
                    restored = connection.execute(
                        "SELECT row_id,cost_cents FROM permits WHERE cost_cents IS NOT NULL ORDER BY row_id LIMIT ?",
                        [request["batch_size"]],
                    ).fetchall()
                    if (
                        restored != original
                        or connection.execute(
                            "SELECT COUNT(*),SUM(cost_cents) FROM permits"
                        ).fetchone()
                        != baseline
                    ):
                        raise AssertionError(
                            "Rollback failed to restore the copied dataset"
                        )
                    start = time.perf_counter()
                    connection.execute("BEGIN TRANSACTION")
                    connection.executemany(
                        "UPDATE permits SET cost_cents=? WHERE row_id=?", updates
                    )
                    connection.execute("COMMIT")
                    elapsed = (time.perf_counter() - start) * 1000
                    after = connection.execute(
                        "SELECT COUNT(*),SUM(cost_cents) FROM permits"
                    ).fetchone()
                    changed = connection.execute(
                        "SELECT row_id,cost_cents FROM permits WHERE cost_cents IS NOT NULL ORDER BY row_id LIMIT ?",
                        [request["batch_size"]],
                    ).fetchall()
                    if changed != [
                        (row_id, cost + 1) for row_id, cost in original
                    ] or after != (baseline[0], baseline[1] + len(original)):
                        raise AssertionError(
                            "Committed row values/count/cost total do not match the exact write contract"
                        )
                    digest = hashlib.sha256(
                        "\n".join(row_key(row) for row in changed).encode()
                    ).hexdigest()
                    if expected_digest is not None and digest != expected_digest:
                        raise AssertionError(
                            "Engines updated different typed row values"
                        )
                    expected_digest = digest
                    report["samples"].append({"milliseconds": elapsed})
                    report["trials"].append(
                        {
                            "setup": setup,
                            "rollback_verified": True,
                            "commit_verified": True,
                            "updated_rows": len(original),
                            "cost_delta_cents": len(original),
                            "changed_rows_sha256": digest,
                        }
                    )
                finally:
                    if connection is not None:
                        connection.close()
                    shutil.rmtree(folder)
            values = [sample["milliseconds"] for sample in report["samples"]]
            report["median_ms"], report["min_ms"], report["max_ms"] = (
                statistics.median(values),
                min(values),
                max(values),
            )
        except Exception as error:
            report["error"] = f"{type(error).__name__}: {str(error)[:700]}"
    complete = all(not report["error"] for report in reports.values())
    return {
        "kind": "write",
        "variants": reports,
        "comparisons": {
            "all_variants": {
                "verdict": "equal" if complete else "inconclusive",
                "reason": "Exact updated values, unchanged row count, expected aggregate delta and rollback checked on every disposable copy",
            }
        },
        "measurement": {
            "order": order,
            "warmups": 0,
            "measured_runs": request["runs"],
            "batch_size": request["batch_size"],
            "timed_region": "BEGIN, parameterized UPDATE batch and COMMIT; verification, rollback probe, database copies and index construction excluded",
            "cache_scope": "Fresh database copy for each trial; rollback probe warms the affected pages. OS file cache is not cleared. Engines have different durability implementations; this is not a hardware fsync guarantee.",
            "fixture": "Generated +1-cent updates to the first non-null cost rows. Disposable copies only; these are not City of Calgary corrections.",
        },
    }
