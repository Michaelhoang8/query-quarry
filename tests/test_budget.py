import json
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

from quarry import worker, execution
from quarry.limits import DEFAULT_QUERY_SECONDS, query_budget
from test_quarry import fixture, request


class EvidenceBudgetTests(unittest.TestCase):
    def test_finite_bounded_budget_keeps_browser_default(self):
        self.assertEqual(DEFAULT_QUERY_SECONDS, 2)
        self.assertEqual(query_budget("10"), 10)
        for value in (True, None, "nan", "inf", "-inf", 0, 1.99, 10.01, 10**400):
            with self.subTest(value=str(value)[:50]), self.assertRaises(ValueError):
                query_budget(value)

    def test_worker_cli_budget_reaches_real_engine_measurement(self):
        # Small explicitly fictional fixture; the publisher loader is substituted
        # here, while the CLI parser and all three real engines run unchanged.
        with tempfile.TemporaryDirectory() as directory:
            root = Path(directory)
            dataset = fixture(root / "dataset")
            spec = root / "input.json"
            spec.write_text(
                json.dumps(
                    {"dataset": str(dataset), "request": request(), "sequence": 1}
                ),
                encoding="utf-8",
            )
            manifest = {
                "source_sha256": "fixture",
                "canonical_sha256": "fixture",
                "rows": 30,
            }
            with (
                patch(
                    "sys.argv",
                    ["worker", "--input", str(spec), "--query-seconds", "10"],
                ),
                patch.object(worker, "parent_watch", lambda: None),
                patch.object(worker, "verify_prepared", return_value=manifest),
                patch.object(execution, "QUERY_SECONDS", 2),
            ):
                worker.main()
            result = json.loads((root / "result.json").read_text(encoding="utf-8"))
            self.assertEqual(result["measurement"]["per_query_seconds"], 10)
            self.assertTrue(
                all(item["error"] is None for item in result["variants"].values())
            )
            self.assertEqual(execution.QUERY_SECONDS, 2)
