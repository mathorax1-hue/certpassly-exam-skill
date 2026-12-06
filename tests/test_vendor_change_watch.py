#!/usr/bin/env python3
"""Vendor change watch tests (ORDER-026 P38, FULL-PLAN section 22.13).

All fixtures are synthetic. The vendor is fictional Acme Cloud and
the exam is fictional ACM-100. No real exam text is used.

Covers: an unchanged page opens no task; a changed version opens a
task with the changed facts; a retirement marks the exam retired
and held.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import vendor_change_watch as VCW

OBJECTIVES = ["Describe Acme Cloud basics", "Use the Acme console"]


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def make_facts(path: Path, version: str = "1.0") -> dict:
    facts = {
        "exam_code": "ACM-100",
        "guide_version": version,
        "guide_url": "https://example.invalid/acme/guide",
        "objectives": list(OBJECTIVES),
        "facts": [
            {"id": "fact-1", "text": "Acme Cloud has three regions.",
             "receipt_id": "receipt-fact-1"},
            {"id": "fact-2", "text": "The console shows usage.",
             "receipt_id": "receipt-fact-2"},
        ],
    }
    write_json(path, facts)
    return facts


def make_guide(path: Path, version: str = "1.0", retired: bool = False,
               objectives=None, notice: str = "") -> dict:
    guide = {
        "guide_version": version,
        "retired": retired,
        "retirement_notice": notice,
        "objectives": list(OBJECTIVES) if objectives is None else objectives,
    }
    write_json(path, guide)
    return guide


def make_exam_dir(root: Path) -> Path:
    exam_dir = root / "exams" / "ACM-100"
    exam_dir.mkdir(parents=True, exist_ok=True)
    write_json(exam_dir / "status.json",
               {"exam_code": "ACM-100", "state": "in_progress",
                "held_items": [], "needs_owner": [],
                "last_run": "run-001", "updated_at": "2026-12-06T00:00:00Z"})
    return exam_dir


class VendorChangeWatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.exam_dir = make_exam_dir(self.root)
        self.facts_path = self.root / "facts.json"
        self.guide_path = self.root / "guide.json"
        self.out_path = self.root / "report.json"

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self) -> dict:
        self.assertEqual(VCW.main(["--facts", str(self.facts_path),
                                   "--guide", str(self.guide_path),
                                   "--exam-dir", str(self.exam_dir),
                                   "--out", str(self.out_path)]), 0)
        return json.loads(self.out_path.read_text(encoding="utf-8"))

    def test_unchanged_page_opens_no_task(self):
        make_facts(self.facts_path)
        make_guide(self.guide_path)
        report = self.run_cli()
        self.assertEqual(report["flags"], [])
        self.assertEqual(report["tasks_opened"], [])
        self.assertFalse(report["retired"])
        self.assertFalse((self.exam_dir / "NEXT.json").exists())

    def test_changed_version_opens_task_with_changed_facts(self):
        make_facts(self.facts_path)
        make_guide(self.guide_path, version="1.1")
        report = self.run_cli()
        self.assertEqual(len(report["flags"]), 1)
        self.assertEqual(report["flags"][0]["kind"], "new_guide_version")
        self.assertIn("1.0", report["flags"][0]["detail"])
        self.assertIn("1.1", report["flags"][0]["detail"])
        self.assertEqual(len(report["tasks_opened"]), 1)
        task = report["tasks_opened"][0]
        self.assertEqual(task["id"], "ACM-100-task-001")
        self.assertEqual(task["type"], "domain_update")
        self.assertIsNone(task["question_id"])
        self.assertEqual(task["priority"], 2)
        self.assertEqual(task["status"], "not_started")
        self.assertFalse(task["owner"])
        self.assertEqual(task["changed_facts"], ["fact-1", "fact-2"])
        next_data = json.loads((self.exam_dir / "NEXT.json").read_text(
            encoding="utf-8"))
        self.assertEqual(next_data["exam_code"], "ACM-100")
        self.assertEqual(len(next_data["tasks"]), 1)
        self.assertEqual(next_data["tasks"][0]["id"], "ACM-100-task-001")
        status = json.loads((self.exam_dir / "status.json").read_text(
            encoding="utf-8"))
        self.assertEqual(status["state"], "in_progress")

    def test_changed_objectives_open_task(self):
        make_facts(self.facts_path)
        make_guide(self.guide_path, objectives=OBJECTIVES + ["Manage billing"])
        report = self.run_cli()
        self.assertEqual(report["flags"][0]["kind"], "changed_objectives")
        self.assertEqual(len(report["tasks_opened"]), 1)
        self.assertEqual(report["tasks_opened"][0]["type"], "domain_update")

    def test_retirement_marks_exam_retired_and_held(self):
        make_facts(self.facts_path)
        make_guide(self.guide_path, retired=True,
                   notice="ACM-100 retires on 2027-01-01.")
        report = self.run_cli()
        self.assertTrue(report["retired"])
        self.assertEqual(report["flags"][0]["kind"], "retirement")
        status = json.loads((self.exam_dir / "status.json").read_text(
            encoding="utf-8"))
        self.assertEqual(status["state"], "retired")
        self.assertEqual(len(status["held_items"]), 1)
        self.assertIn("retired", status["held_items"][0]["reason"])
        next_data = json.loads((self.exam_dir / "NEXT.json").read_text(
            encoding="utf-8"))
        self.assertEqual(len(next_data["tasks"]), 1)
        self.assertEqual(next_data["tasks"][0]["priority"], 1)
        self.assertEqual(next_data["tasks"][0]["type"], "domain_update")

    def test_second_flag_gets_next_task_number(self):
        make_facts(self.facts_path)
        make_guide(self.guide_path, version="1.1")
        self.run_cli()
        make_guide(self.guide_path, version="1.2")
        report = self.run_cli()
        self.assertEqual(report["tasks_opened"][0]["id"], "ACM-100-task-002")
        next_data = json.loads((self.exam_dir / "NEXT.json").read_text(
            encoding="utf-8"))
        self.assertEqual(len(next_data["tasks"]), 2)


if __name__ == "__main__":
    unittest.main()
