import copy
import json
import unittest
from html.parser import HTMLParser
from pathlib import Path

from quarry.dataset import verify_prepared
from scripts.verify_reference import reference, validate

ROOT = Path(__file__).resolve().parents[1]


class EvidenceTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.oracle = reference()
        cls.payload = json.loads(
            (ROOT / "docs/validation/experiments.json").read_text(encoding="utf-8")
        )

    def test_retained_public_source_results_match_independent_reference(self):
        result = validate(self.payload, self.oracle)
        self.assertEqual(result["engine_results_or_write_trials_checked"], 30)
        self.assertEqual(result["rows_independently_normalized"], 475418)

    def test_missing_case_hash_source_or_result_is_rejected(self):
        def case(value, name):
            return next(
                item for item in value["experiments"] if item["example"] == name
            )

        mutations = [
            lambda value: value["experiments"].pop(),
            lambda value: value.update(implementation_sha256={}),
            lambda value: value["dataset"].update(canonical_sha256="0" * 64),
            lambda value: case(value, "community")["request"]["parameters"].update(
                community="wrong"
            ),
            lambda value: case(value, "annual")["result"]["variants"]["duckdb"][
                "result"
            ].update(ordered_sha256="0" * 64),
            lambda value: case(value, "annual")["result"]["variants"]["sqlite_scan"][
                "result"
            ]["preview"][0][1].update(value="0"),
            lambda value: case(value, "write")["result"]["variants"]["duckdb"][
                "trials"
            ][0].update(cost_delta_cents=0),
            lambda value: case(value, "division")["result"]["comparisons"][
                "duckdb"
            ].update(verdict="equal"),
            lambda value: case(value, "nulls")["result"]["variants"]["duckdb"][
                "samples"
            ].pop(),
        ]
        for mutate in mutations:
            changed = copy.deepcopy(self.payload)
            mutate(changed)
            with self.assertRaises((ValueError, KeyError)):
                validate(changed, self.oracle)

    def test_prepared_manifest_cannot_omit_file_hashes(self):
        import tempfile

        with tempfile.TemporaryDirectory() as temporary:
            path = Path(temporary) / "manifest.json"
            valid = copy.deepcopy(self.payload["dataset"])
            for hashes in (
                {},
                {"rowstore.sqlite": "x"},
                {"../elsewhere": "x", "rowstore.sqlite": "y"},
            ):
                path.write_text(
                    json.dumps({**valid, "files_sha256": hashes}), encoding="utf-8"
                )
                with self.assertRaises(ValueError):
                    verify_prepared(temporary)


class Page(HTMLParser):
    def __init__(self):
        super().__init__()
        self.ids = []
        self.labels = set()
        self.controls = []
        self.label_depth = 0

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if "id" in attrs:
            self.ids.append(attrs["id"])
        if tag == "label":
            self.label_depth += 1
            if "for" in attrs:
                self.labels.add(attrs["for"])
        if tag in {"input", "select", "textarea"}:
            self.controls.append((attrs, self.label_depth > 0))

    def handle_endtag(self, tag):
        if tag == "label":
            self.label_depth -= 1


class DocumentTests(unittest.TestCase):
    def test_editor_controls_have_explicit_or_wrapping_labels_and_unique_ids(self):
        page = Page()
        page.feed((ROOT / "index.html").read_text(encoding="utf-8"))
        self.assertEqual(len(page.ids), len(set(page.ids)))
        for attrs, wrapped in page.controls:
            self.assertTrue(
                attrs.get("aria-label") or attrs.get("id") in page.labels or wrapped,
                attrs,
            )
        self.assertIn("parameters", page.labels)


if __name__ == "__main__":
    unittest.main()
