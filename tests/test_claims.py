#!/usr/bin/env python3
"""Claim tests (ORDER-026 P22).

Synthetic fixtures only. The fictional vendor is Acme Cloud, exam
ACM-100. Claims live in exams/<code>/review/claims.json.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import queue_watch as QW

NOW = datetime(2026, 12, 6, 12, 0, 0, tzinfo=timezone.utc)


def make_exam_dir(base: Path) -> Path:
    exam_dir = base / "exams" / "ACM-100"
    (exam_dir / "review").mkdir(parents=True)
    queue = {
        "exam_code": "ACM-100",
        "generated_at": "2026-12-06T12:00:00Z",
        "run_id": "run-1",
        "steps": [],
        "tasks": [
            {"id": "ACM-100-task-001", "type": "answer_key_to_verify",
             "question_id": "q001", "reason": "no key", "priority": 1,
             "dependencies": [], "status": "not_started", "input_files": [],
             "output_file": "exams/ACM-100/review/researched-keys.json",
             "output_schema": "{}", "guideline_section": "Z7",
             "self_check": "python3 scripts/calc_review_confidence.py --exam ACM-100",
             "done_criteria": "self-check passes", "owner": False},
        ],
        "worker_tasks": ["ACM-100-task-001"],
        "owner_tasks": [],
    }
    (exam_dir / "NEXT.json").write_text(json.dumps(queue, indent=2) + "\n", encoding="utf-8")
    return exam_dir


class ClaimsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="claims-"))
        self.exam_dir = make_exam_dir(self.tmp)

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def read_claims(self) -> dict:
        return json.loads((self.exam_dir / "review" / "claims.json").read_text(encoding="utf-8"))

    def read_task_status(self) -> str:
        data = json.loads((self.exam_dir / "NEXT.json").read_text(encoding="utf-8"))
        return data["tasks"][0]["status"]

    def test_unclaimed_task_can_be_claimed(self):
        result = QW.claim_task(self.exam_dir, "ACM-100", "ACM-100-task-001", "musi", NOW)
        self.assertTrue(result["ok"])
        claims = self.read_claims()
        self.assertEqual(claims["exam_code"], "ACM-100")
        self.assertEqual(len(claims["claims"]), 1)
        self.assertEqual(claims["claims"][0]["task_id"], "ACM-100-task-001")
        self.assertEqual(claims["claims"][0]["claimed_by"], "musi")
        self.assertEqual(claims["claims"][0]["claimed_at"], "2026-12-06T12:00:00Z")

    def test_second_claim_on_same_task_is_rejected_as_conflict(self):
        first = QW.claim_task(self.exam_dir, "ACM-100", "ACM-100-task-001", "musi", NOW)
        self.assertTrue(first["ok"])
        second = QW.claim_task(self.exam_dir, "ACM-100", "ACM-100-task-001", "worker-two", NOW)
        self.assertFalse(second["ok"])
        self.assertIn("conflict", second["error"])
        self.assertIn("musi", second["error"])
        claims = self.read_claims()
        self.assertEqual(len(claims["claims"]), 1)
        self.assertEqual(claims["claims"][0]["claimed_by"], "musi")

    def test_expired_claim_can_be_claimed_again(self):
        old = NOW - timedelta(hours=3)
        QW.claim_task(self.exam_dir, "ACM-100", "ACM-100-task-001", "musi", old)
        result = QW.claim_task(self.exam_dir, "ACM-100", "ACM-100-task-001", "worker-two", NOW)
        self.assertTrue(result["ok"])
        claims = self.read_claims()
        self.assertEqual(len(claims["claims"]), 1)
        self.assertEqual(claims["claims"][0]["claimed_by"], "worker-two")

    def test_passed_self_check_marks_task_done(self):
        QW.claim_task(self.exam_dir, "ACM-100", "ACM-100-task-001", "musi", NOW)
        result = QW.complete_task(self.exam_dir, "ACM-100", "ACM-100-task-001", True)
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], "done")
        self.assertEqual(self.read_task_status(), "done")
        self.assertEqual(self.read_claims()["claims"], [])

    def test_failed_self_check_returns_task_to_queue_with_reason(self):
        QW.claim_task(self.exam_dir, "ACM-100", "ACM-100-task-001", "musi", NOW)
        result = QW.complete_task(self.exam_dir, "ACM-100", "ACM-100-task-001",
                                  False, reason="style check failed: long sentence")
        self.assertTrue(result["ok"])
        self.assertEqual(result["status"], "failed")
        self.assertEqual(self.read_task_status(), "failed")
        data = json.loads((self.exam_dir / "NEXT.json").read_text(encoding="utf-8"))
        self.assertEqual(data["tasks"][0]["failure_reason"],
                         "style check failed: long sentence")
        self.assertEqual(self.read_claims()["claims"], [])
        # The failed task is open again, so it can be claimed anew.
        again = QW.claim_task(self.exam_dir, "ACM-100", "ACM-100-task-001", "musi", NOW)
        self.assertTrue(again["ok"])


if __name__ == "__main__":
    unittest.main()
