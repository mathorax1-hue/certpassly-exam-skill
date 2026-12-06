#!/usr/bin/env python3
"""Owner progress tests (ORDER-026 P44, FULL-PLAN section 22.19).

All fixtures are synthetic. The exams are fictional ACM-100,
ACM-200 and ACM-300. No real exam text is used.

Covers: a fixture with three exams in different stages builds a
file with all three, their held items, and the owner items marked;
a missing status.json is listed, not silently dropped; the script
never edits a status.json.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import owner_progress as OP


def make_status(exams_dir: Path, code: str, state: str,
                held_items=None, needs_owner=None) -> Path:
    exam_dir = exams_dir / code
    exam_dir.mkdir(parents=True, exist_ok=True)
    status_path = exam_dir / "status.json"
    status_path.write_text(json.dumps({
        "exam_code": code,
        "state": state,
        "held_items": held_items or [],
        "needs_owner": needs_owner or [],
        "last_run": "run-001",
        "updated_at": "2026-12-06T00:00:00Z",
    }, indent=2) + "\n", encoding="utf-8")
    return status_path


class OwnerProgressTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.exams = self.root / "exams"
        self.exams.mkdir()
        self.out_dir = self.root / "out"

    def tearDown(self):
        self.tmp.cleanup()

    def test_three_exams_in_different_stages(self):
        make_status(self.exams, "ACM-100", "in_progress",
                    held_items=[{"id": "q001", "reason": "answer_not_found"}],
                    needs_owner=["Confirm the exam guide version."])
        make_status(self.exams, "ACM-200", "held",
                    held_items=[{"id": "q002", "reason": "source page missing"},
                                {"id": "q003", "reason": "low OCR confidence"}],
                    needs_owner=[])
        make_status(self.exams, "ACM-300", "ready",
                    held_items=[],
                    needs_owner=["Approve the promotion."])
        self.assertEqual(OP.main(["--exams-dir", str(self.exams),
                                  "--out-dir", str(self.out_dir)]), 0)
        report = json.loads((self.out_dir / "owner-progress.json").read_text(
            encoding="utf-8"))
        self.assertEqual([exam["exam_code"] for exam in report["exams"]],
                         ["ACM-100", "ACM-200", "ACM-300"])
        by_code = {exam["exam_code"]: exam for exam in report["exams"]}
        self.assertEqual(by_code["ACM-100"]["state"], "in_progress")
        self.assertEqual(by_code["ACM-200"]["state"], "held")
        self.assertEqual(by_code["ACM-300"]["state"], "ready")
        self.assertEqual(len(by_code["ACM-200"]["held_items"]), 2)
        self.assertEqual(by_code["ACM-200"]["held_items"][0]["reason"],
                         "source page missing")
        self.assertEqual(report["owner_items"],
                         ["Confirm the exam guide version.",
                          "Approve the promotion."])
        self.assertEqual(report["counts_by_state"],
                         {"in_progress": 1, "held": 1, "ready": 1,
                          "retired": 0})
        markdown = (self.out_dir / "owner-progress.md").read_text(
            encoding="utf-8")
        for code in ("ACM-100", "ACM-200", "ACM-300"):
            self.assertIn(code, markdown)
        self.assertIn("Confirm the exam guide version.", markdown)
        self.assertIn("Approve the promotion.", markdown)
        self.assertIn("source page missing", markdown)

    def test_missing_status_json_is_listed_not_dropped(self):
        make_status(self.exams, "ACM-100", "ready")
        (self.exams / "ACM-200").mkdir()
        self.assertEqual(OP.main(["--exams-dir", str(self.exams),
                                  "--out-dir", str(self.out_dir)]), 0)
        report = json.loads((self.out_dir / "owner-progress.json").read_text(
            encoding="utf-8"))
        self.assertEqual(report["missing_status"], ["ACM-200"])
        self.assertEqual([exam["exam_code"] for exam in report["exams"]],
                         ["ACM-100"])
        markdown = (self.out_dir / "owner-progress.md").read_text(
            encoding="utf-8")
        self.assertIn("ACM-200", markdown)
        self.assertIn("status.json is missing", markdown)

    def test_status_json_never_edited(self):
        status_path = make_status(self.exams, "ACM-100", "held",
                                  held_items=[{"id": "q001",
                                               "reason": "answer_not_found"}],
                                  needs_owner=["Confirm the guide version."])
        before = status_path.read_bytes()
        self.assertEqual(OP.main(["--exams-dir", str(self.exams),
                                  "--out-dir", str(self.out_dir)]), 0)
        self.assertEqual(status_path.read_bytes(), before)

    def test_rebuilt_on_every_run(self):
        make_status(self.exams, "ACM-100", "in_progress")
        self.assertEqual(OP.main(["--exams-dir", str(self.exams),
                                  "--out-dir", str(self.out_dir)]), 0)
        first = (self.out_dir / "owner-progress.json").read_text(
            encoding="utf-8")
        make_status(self.exams, "ACM-200", "ready")
        self.assertEqual(OP.main(["--exams-dir", str(self.exams),
                                  "--out-dir", str(self.out_dir)]), 0)
        second = json.loads((self.out_dir / "owner-progress.json").read_text(
            encoding="utf-8"))
        self.assertNotEqual(first, json.dumps(second, indent=2) + "\n")
        self.assertEqual(len(second["exams"]), 2)


if __name__ == "__main__":
    unittest.main()
