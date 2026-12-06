#!/usr/bin/env python3
"""Queue watch tests (ORDER-026 P23).

Synthetic fixtures only. The fictional vendor is Acme Cloud, exam
ACM-100. The watch never starts a run and never creates an issue.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import queue_watch as QW

NOW = datetime(2026, 12, 6, 12, 0, 0, tzinfo=timezone.utc)
SCRIPT_PATH = Path(__file__).resolve().parents[1] / "scripts" / "queue_watch.py"


def task(task_id: str, priority: int, owner: bool = False,
         status: str = "not_started", task_type: str = "answer_key_to_verify") -> dict:
    return {"id": task_id, "type": task_type, "question_id": "q001",
            "reason": "test task", "priority": priority, "dependencies": [],
            "status": status, "input_files": [],
            "output_file": "exams/ACM-100/review/researched-keys.json",
            "output_schema": "{}", "guideline_section": "Z7",
            "self_check": "python3 scripts/calc_review_confidence.py --exam ACM-100",
            "done_criteria": "self-check passes", "owner": owner}


def make_exams_dir(base: Path, exams: dict) -> Path:
    """exams maps exam code -> list of task dicts."""
    exams_dir = base / "exams"
    for code, tasks in exams.items():
        exam_dir = exams_dir / code
        exam_dir.mkdir(parents=True)
        data = {"exam_code": code, "generated_at": "2026-12-06T12:00:00Z",
                "run_id": "run-1", "steps": [], "tasks": tasks,
                "worker_tasks": [t["id"] for t in tasks if not t["owner"]],
                "owner_tasks": [t["id"] for t in tasks if t["owner"]]}
        (exam_dir / "NEXT.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return exams_dir


def snapshot_tree(root: Path) -> set:
    return {str(p.relative_to(root)) for p in root.rglob("*")}


class QueueWatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="queue-watch-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_empty_queue_does_nothing_and_writes_nothing(self):
        exams_dir = make_exams_dir(self.tmp, {"ACM-100": []})
        before = snapshot_tree(self.tmp)
        report = QW.watch(exams_dir, "musi", report_path=self.tmp / "report.md", now=NOW)
        self.assertTrue(report["did_nothing"])
        self.assertEqual(report["claimed"], [])
        self.assertEqual(snapshot_tree(self.tmp), before)
        self.assertFalse((self.tmp / "report.md").exists())

    def test_owner_only_queue_does_nothing_and_writes_nothing(self):
        exams_dir = make_exams_dir(self.tmp, {
            "ACM-100": [task("ACM-100-task-001", 1, owner=True, task_type="owner_decision_needed")]})
        before = snapshot_tree(self.tmp)
        report = QW.watch(exams_dir, "musi", report_path=self.tmp / "report.md", now=NOW)
        self.assertTrue(report["did_nothing"])
        self.assertEqual(report["claimed"], [])
        self.assertEqual(snapshot_tree(self.tmp), before)
        self.assertFalse((self.tmp / "report.md").exists())

    def test_open_tasks_claim_highest_priority_and_skip_owner(self):
        exams_dir = make_exams_dir(self.tmp, {
            "ACM-100": [
                task("ACM-100-task-001", 3),
                task("ACM-100-task-002", 1),
                task("ACM-100-task-003", 2),
                task("ACM-100-task-004", 1, owner=True, task_type="owner_decision_needed"),
                task("ACM-100-task-005", 4, status="done"),
            ]})
        report_path = self.tmp / "report.md"
        report = QW.watch(exams_dir, "musi", report_path=report_path, now=NOW)
        self.assertFalse(report["did_nothing"])
        claimed_ids = [c["task_id"] for c in report["claimed"]]
        # Highest priority first: priority 1, then 2, then 3. Owner and
        # done tasks are never claimed.
        self.assertEqual(claimed_ids, ["ACM-100-task-002", "ACM-100-task-003",
                                       "ACM-100-task-001"])
        self.assertNotIn("ACM-100-task-004", claimed_ids)
        self.assertNotIn("ACM-100-task-005", claimed_ids)
        claims = json.loads((exams_dir / "ACM-100" / "review" / "claims.json").read_text(encoding="utf-8"))
        self.assertEqual({c["task_id"] for c in claims["claims"]}, set(claimed_ids))
        self.assertTrue(all(c["claimed_by"] == "musi" for c in claims["claims"]))
        data = json.loads((exams_dir / "ACM-100" / "NEXT.json").read_text(encoding="utf-8"))
        statuses = {t["id"]: t["status"] for t in data["tasks"]}
        self.assertEqual(statuses["ACM-100-task-002"], "claimed")
        self.assertEqual(statuses["ACM-100-task-004"], "not_started")
        self.assertTrue(report_path.exists())
        self.assertIn("ACM-100-task-002", report_path.read_text(encoding="utf-8"))

    def test_dry_run_claims_nothing(self):
        exams_dir = make_exams_dir(self.tmp, {"ACM-100": [task("ACM-100-task-001", 1)]})
        report = QW.watch(exams_dir, "musi", dry_run=True, now=NOW)
        self.assertEqual(len(report["claimed"]), 1)
        self.assertFalse((exams_dir / "ACM-100" / "review" / "claims.json").exists())
        data = json.loads((exams_dir / "ACM-100" / "NEXT.json").read_text(encoding="utf-8"))
        self.assertEqual(data["tasks"][0]["status"], "not_started")

    def test_already_claimed_task_is_not_claimed_again(self):
        exams_dir = make_exams_dir(self.tmp, {"ACM-100": [task("ACM-100-task-001", 1)]})
        QW.claim_task(exams_dir / "ACM-100", "ACM-100", "ACM-100-task-001", "worker-two", NOW)
        report = QW.watch(exams_dir, "musi", now=NOW)
        self.assertTrue(report["did_nothing"])
        self.assertEqual(report["claimed"], [])

    def test_worker_path_never_creates_a_github_issue(self):
        exams_dir = make_exams_dir(self.tmp, {"ACM-100": [task("ACM-100-task-001", 1)]})
        report = QW.watch(exams_dir, "musi", now=NOW)
        self.assertEqual(len(report["claimed"]), 1)
        created = [p for p in self.tmp.rglob("*") if "issue" in p.name.lower()]
        self.assertEqual(created, [])
        # The helper has no code path that can create an issue or start
        # a run: no subprocess, no issue API, no run start call.
        source = SCRIPT_PATH.read_text(encoding="utf-8")
        for forbidden in ("subprocess", "create_issue", "issues.create",
                          "workflow_dispatch", "dispatch_run", "gh issue",
                          "new_issue", "open_issue"):
            self.assertNotIn(forbidden, source)


if __name__ == "__main__":
    unittest.main()
