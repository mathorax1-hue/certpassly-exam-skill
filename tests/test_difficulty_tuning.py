#!/usr/bin/env python3
"""Tests for the P45 difficulty tuning (FULL-PLAN 22.20).

All fixtures are synthetic. The vendor is fictional Acme Cloud,
exam ACM-100. No real exam text, no real answer keys, no secrets.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

from difficulty_tuning import flag_question, tune  # noqa: E402

EASY = 0.95
HARD = 0.30
CONFUSION = 5


def result(question_id: str, attempts: int, correct: int,
           reports: int = 0) -> dict:
    return {
        "question_id": question_id,
        "exam_code": "ACM-100",
        "attempts": attempts,
        "correct": correct,
        "avg_time_seconds": 45,
        "confusion_reports": reports,
    }


class DifficultyTuningTests(unittest.TestCase):
    def test_normal_question_is_not_flagged(self):
        flags = flag_question(
            result("ACM-100-q001", 100, 70), EASY, HARD, CONFUSION
        )
        self.assertEqual(flags, [])

    def test_98_percent_correct_is_flagged_too_easy(self):
        flags = flag_question(
            result("ACM-100-q002", 100, 98), EASY, HARD, CONFUSION
        )
        self.assertEqual(len(flags), 1)
        self.assertEqual(flags[0]["flag"], "too_easy")
        self.assertEqual(flags[0]["correct_rate"], 0.98)
        self.assertEqual(flags[0]["attempts"], 100)
        self.assertEqual(flags[0]["correct"], 98)

    def test_very_low_correct_rate_is_flagged_too_hard(self):
        flags = flag_question(
            result("ACM-100-q003", 100, 20), EASY, HARD, CONFUSION
        )
        self.assertEqual(len(flags), 1)
        self.assertEqual(flags[0]["flag"], "too_hard")
        self.assertEqual(flags[0]["correct_rate"], 0.2)

    def test_many_confusion_reports_is_flagged_confusing(self):
        flags = flag_question(
            result("ACM-100-q004", 100, 70, reports=8),
            EASY, HARD, CONFUSION,
        )
        self.assertEqual(len(flags), 1)
        self.assertEqual(flags[0]["flag"], "confusing")
        self.assertEqual(flags[0]["confusion_reports"], 8)

    def test_flag_never_changes_key_or_explanation(self):
        report = tune(
            [result("ACM-100-q002", 100, 98)],
            EASY, HARD, CONFUSION,
        )
        self.assertEqual(report["checked"], 1)
        self.assertEqual(report["flagged"], 1)
        self.assertNotIn("key", report["flags"][0])
        self.assertNotIn("explanation", report["flags"][0])

    def test_cli_writes_report_and_queue_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            results_path = tmp_path / "results.json"
            out_path = tmp_path / "report.json"
            queue_dir = tmp_path / "queue"
            results_path.write_text(
                json.dumps([
                    result("ACM-100-q001", 100, 70),
                    result("ACM-100-q002", 100, 98),
                    result("ACM-100-q004", 100, 70, reports=8),
                ]),
                encoding="utf-8",
            )
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "difficulty_tuning.py"),
                 "--results", str(results_path),
                 "--out", str(out_path),
                 "--queue-dir", str(queue_dir)],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(report["checked"], 3)
            self.assertEqual(report["flagged"], 2)
            tasks = sorted(queue_dir.glob("*.json"))
            self.assertEqual(len(tasks), 2)
            task = json.loads(tasks[0].read_text(encoding="utf-8"))
            self.assertEqual(task["type"], "difficulty_review")
            self.assertEqual(task["id"], "ACM-100-task-001")
            self.assertEqual(task["priority"], 3)
            self.assertEqual(task["status"], "not_started")
            self.assertFalse(task["owner"])
            self.assertIn("correct rate", task["reason"].lower())


if __name__ == "__main__":
    unittest.main()
