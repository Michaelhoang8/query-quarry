import json
import unittest
from pathlib import Path

from pages.build import page

ROOT = Path(__file__).resolve().parents[1]


class PagesTests(unittest.TestCase):
    def test_page_is_current(self):
        self.assertEqual((ROOT / "pages/index.html").read_text(encoding="utf-8"), page())

    def test_recording_is_for_these_permits(self):
        data = json.loads((ROOT / "pages/recorded.json").read_text(encoding="utf-8"))
        source = json.loads((ROOT / "data/source.json").read_text(encoding="utf-8"))
        self.assertEqual(data["rows"], source["rows"])


if __name__ == "__main__":
    unittest.main()
