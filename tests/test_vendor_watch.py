#!/usr/bin/env python3
"""Vendor watch tests (FULL-PLAN section 18.6). All fixtures are synthetic.

Covers: a changed sha256 is flagged and opens a report entry; an
unchanged page opens no entry; a first-seen page is recorded as the
baseline with no report entry; a fetch failure is an error, not a change.
Runs entirely in --offline mode with fixture content, no network.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import vendor_watch as VW

EXAM_A_URL = "https://example.invalid/vendor/exam-a"
EXAM_B_URL = "https://example.invalid/vendor/exam-b"


def write_config(path: Path, exams: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"exams": exams}, indent=2) + "\n", encoding="utf-8")


def write_fixtures(path: Path, mapping: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(mapping, indent=2) + "\n", encoding="utf-8")


class VendorWatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = self.root / "vendor-watch.json"
        self.state = self.root / "state.json"
        self.report = self.root / "report.md"
        self.fixtures = self.root / "fixtures.json"

    def tearDown(self):
        self.tmp.cleanup()

    def run_watch(self):
        return VW.run(self.config, self.state, self.report, offline=True, fixture_file=self.fixtures)

    def test_first_seen_is_baseline_no_report_entry(self):
        write_config(self.config, [{"exam": "EXAM-A", "url": EXAM_A_URL, "objectives_url": ""}])
        write_fixtures(self.fixtures, {EXAM_A_URL: "official page version one"})
        result = self.run_watch()
        self.assertEqual(result["checked"], 1)
        self.assertEqual(result["changed"], 0)
        self.assertFalse(self.report.is_file())
        state = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertIn("EXAM-A", state["exams"])
        self.assertTrue(state["exams"]["EXAM-A"]["url_sha256"])

    def test_changed_sha256_is_flagged_and_reported(self):
        write_config(self.config, [{"exam": "EXAM-A", "url": EXAM_A_URL, "objectives_url": ""}])
        write_fixtures(self.fixtures, {EXAM_A_URL: "official page version one"})
        self.run_watch()
        # The vendor changes the page.
        write_fixtures(self.fixtures, {EXAM_A_URL: "official page version two"})
        result = self.run_watch()
        self.assertEqual(result["changed"], 1)
        self.assertEqual(result["changed_exams"], ["EXAM-A"])
        self.assertTrue(self.report.is_file())
        text = self.report.read_text(encoding="utf-8")
        self.assertIn("EXAM-A", text)
        self.assertIn("url", text)
        state = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertTrue(state["exams"]["EXAM-A"]["last_changed_at"])

    def test_unchanged_page_opens_no_entry(self):
        write_config(self.config, [{"exam": "EXAM-A", "url": EXAM_A_URL, "objectives_url": ""}])
        write_fixtures(self.fixtures, {EXAM_A_URL: "official page version one"})
        self.run_watch()
        result = self.run_watch()
        self.assertEqual(result["changed"], 0)
        self.assertFalse(self.report.is_file())

    def test_missing_fixture_is_error_not_change(self):
        write_config(self.config, [{"exam": "EXAM-A", "url": EXAM_A_URL, "objectives_url": ""}])
        write_fixtures(self.fixtures, {})
        result = self.run_watch()
        self.assertEqual(result["changed"], 0)
        self.assertEqual(result["error_count"], 1)
        self.assertFalse(self.report.is_file())

    def test_two_exams_only_the_changed_one_reports(self):
        write_config(self.config, [
            {"exam": "EXAM-A", "url": EXAM_A_URL, "objectives_url": ""},
            {"exam": "EXAM-B", "url": EXAM_B_URL, "objectives_url": ""},
        ])
        write_fixtures(self.fixtures, {EXAM_A_URL: "page a one", EXAM_B_URL: "page b one"})
        self.run_watch()
        write_fixtures(self.fixtures, {EXAM_A_URL: "page a one", EXAM_B_URL: "page b two"})
        result = self.run_watch()
        self.assertEqual(result["changed"], 1)
        self.assertEqual(result["changed_exams"], ["EXAM-B"])


if __name__ == "__main__":
    unittest.main()
