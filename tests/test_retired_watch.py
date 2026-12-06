#!/usr/bin/env python3
"""Retired watch tests (P16). All fixtures are synthetic.

The fictional vendor is Acme Cloud and the fictional exam is
ACM-100. No real exam text, no real answer keys, no real vendor
content is used anywhere in this file.
"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import retired_watch as R

PAGE_TEXT = (
    "Acme Cloud Certified Associate ACM-100. "
    "Learn cloud basics with Acme Cloud. "
    "Two domains: core concepts and billing."
)
OTHER_TEXT = (
    "Acme Cloud Certified Associate ACM-100. "
    "Learn cloud basics with Acme Cloud. "
    "Three domains: core concepts, billing, and security."
)


def _sha(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()


def _facts(rows):
    return {"exams": rows}


def _row(code="ACM-100", text=PAGE_TEXT, status="active", held=False,
         facts=None):
    return {
        "exam": code,
        "vendor": "Acme Cloud",
        "url": "https://example.invalid/acm-100",
        "sha256": _sha(text),
        "status": status,
        "held": held,
        "facts": facts if facts is not None else {
            "name": "Acme Cloud Certified Associate",
            "level": "associate",
        },
    }


def _snap(code="ACM-100", text=PAGE_TEXT, facts=None, retired=False):
    return {
        "exam": code,
        "content": text,
        "facts": facts if facts is not None else {
            "name": "Acme Cloud Certified Associate",
            "level": "associate",
        },
        "retired": retired,
    }


class RetiredWatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.pages = self.dir / "pages"
        self.pages.mkdir()
        self.facts_file = self.dir / "facts.json"
        self.out = self.dir / "diff.json"

    def tearDown(self):
        self.tmp.cleanup()

    def _write_facts(self, rows):
        self.facts_file.write_text(
            json.dumps(_facts(rows)), encoding="utf-8")

    def _write_snap(self, code, data):
        (self.pages / ("%s.json" % code)).write_text(
            json.dumps(data), encoding="utf-8")

    def _run(self):
        code = R.main(["--facts", str(self.facts_file),
                       "--pages", str(self.pages),
                       "--out", str(self.out)])
        self.assertEqual(code, 0)
        return json.loads(self.out.read_text(encoding="utf-8"))

    def test_unchanged_page_produces_no_diff(self):
        self._write_facts([_row()])
        self._write_snap("ACM-100", _snap())
        report = self._run()
        self.assertEqual(report["changed"], [])
        self.assertEqual(report["retired"], [])
        self.assertEqual(report["unchanged"], ["ACM-100"])
        self.assertEqual(report["missing_snapshot"], [])

    def test_changed_sha_opens_diff_report(self):
        self._write_facts([_row()])
        self._write_snap("ACM-100", _snap(text=OTHER_TEXT))
        report = self._run()
        self.assertEqual(len(report["changed"]), 1)
        entry = report["changed"][0]
        self.assertEqual(entry["exam"], "ACM-100")
        self.assertTrue(entry["sha_changed"])
        self.assertNotEqual(entry["new_sha256"], entry["old_sha256"])
        self.assertEqual(entry["new_sha256"], _sha(OTHER_TEXT))
        self.assertEqual(report["unchanged"], [])

    def test_changed_fact_opens_diff_report(self):
        self._write_facts([_row()])
        new_facts = {"name": "Acme Cloud Certified Associate",
                     "level": "professional"}
        self._write_snap("ACM-100", _snap(facts=new_facts))
        report = self._run()
        self.assertEqual(len(report["changed"]), 1)
        self.assertEqual(report["changed"][0]["changed_facts"], ["level"])
        self.assertFalse(report["changed"][0]["sha_changed"])

    def test_retired_exam_marked_retired_and_held(self):
        self._write_facts([_row()])
        self._write_snap("ACM-100", _snap(retired=True))
        report = self._run()
        self.assertEqual(len(report["retired"]), 1)
        row = report["retired"][0]
        self.assertEqual(row["exam"], "ACM-100")
        self.assertEqual(row["action"], "marked retired and held")
        self.assertEqual(row["updated_status"], "retired")
        self.assertTrue(row["held"])
        # It remains in the repo: still listed as retained and checked.
        self.assertIn("ACM-100", report["retained"])
        self.assertEqual(report["checked"], 1)
        # And it is absent from any public export.
        self.assertNotIn("ACM-100", report["public_exams"])
        self.assertNotIn("ACM-100",
                         R.public_exams(json.loads(
                             self.facts_file.read_text(encoding="utf-8")) |
                             {"exams": [_row(status="retired",
                                            held=True)]}))
        # The stored facts file itself is untouched by the check.
        stored = json.loads(self.facts_file.read_text(encoding="utf-8"))
        self.assertEqual(stored["exams"][0]["status"], "active")

    def test_already_retired_exam_stays_out_of_public_export(self):
        self._write_facts([_row(status="retired", held=True)])
        self._write_snap("ACM-100", _snap(retired=True))
        report = self._run()
        self.assertEqual(report["retired"], [])
        self.assertNotIn("ACM-100", report["public_exams"])
        self.assertIn("ACM-100", report["retained"])

    def test_new_exam_listed_never_auto_added(self):
        self._write_facts([_row()])
        self._write_snap("ACM-100", _snap())
        self._write_snap("ACM-200", _snap(code="ACM-200"))
        report = self._run()
        self.assertEqual(report["new_exams"], ["ACM-200"])
        self.assertNotIn("ACM-200", report["public_exams"])
        self.assertNotIn("ACM-200", report["retained"])

    def test_missing_snapshot_listed_not_retired(self):
        self._write_facts([_row(), _row(code="ACM-200")])
        self._write_snap("ACM-100", _snap())
        report = self._run()
        self.assertEqual(report["missing_snapshot"], ["ACM-200"])
        self.assertEqual(report["retired"], [])
        self.assertNotIn("ACM-200", report["public_exams"])


if __name__ == "__main__":
    unittest.main()
