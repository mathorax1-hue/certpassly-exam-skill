"""P26 worker state tests (ORDER-026, FULL-PLAN 21.16).

A state file lets a tool resume mid-task. A claim with no heartbeat
for 2 hours expires and the task returns to the queue. An empty or
owner-only queue produces no write and no REPORTS append.

Synthetic fixtures only. The fictional worker is named musi and
the fictional task ids are ACM-100 task ids. No network.
"""

from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"

sys.path.insert(0, str(SCRIPTS))
import worker_state as ws  # noqa: E402

NOW = datetime(2026, 12, 6, 12, 0, 0, tzinfo=timezone.utc)


def fresh_state() -> dict:
    state = ws.new_state("musi")
    state["heartbeat_at"] = ws.format_time(NOW)
    return state


class TestWorkerState(unittest.TestCase):
    def test_state_file_lets_tool_resume_mid_task(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "workers" / "musi" / "STATE.json"
            state = fresh_state()
            state["current_task"] = "ACM-100-t01"
            state["step"] = "researching"
            state["last_sha_seen"] = "a" * 40
            state["last_run_checked"] = "run-1"
            state["next_action"] = "verify the key against the source"
            ws.save_state(path, state)
            loaded = ws.load_state(path)
            self.assertEqual(loaded["current_task"], "ACM-100-t01")
            self.assertEqual(loaded["step"], "researching")
            summary = ws.resume_summary(loaded)
            self.assertIn("ACM-100-t01", summary)
            self.assertIn("researching", summary)
            self.assertIn("verify the key", summary)

    def test_claim_with_no_heartbeat_for_two_hours_expires(self):
        state = fresh_state()
        ws.claim_task(state, "ACM-100-t02", NOW)
        self.assertEqual(state["claims"], ["ACM-100-t02"])
        later = NOW + timedelta(hours=2, minutes=1)
        self.assertTrue(ws.claim_expired(state, later))
        released = ws.expire_claims(state, later)
        self.assertEqual(released, ["ACM-100-t02"])
        self.assertEqual(state["claims"], [])
        self.assertIsNone(state["current_task"])

    def test_claim_with_recent_heartbeat_does_not_expire(self):
        state = fresh_state()
        ws.claim_task(state, "ACM-100-t03", NOW)
        later = NOW + timedelta(hours=1, minutes=59)
        self.assertFalse(ws.claim_expired(state, later))
        self.assertEqual(ws.expire_claims(state, later), [])
        self.assertEqual(state["claims"], ["ACM-100-t03"])

    def test_heartbeat_refreshes_the_claim(self):
        state = fresh_state()
        ws.claim_task(state, "ACM-100-t04", NOW)
        old = state["heartbeat_at"]
        ws.heartbeat(state, NOW + timedelta(hours=1, minutes=30))
        self.assertNotEqual(state["heartbeat_at"], old)
        self.assertFalse(ws.claim_expired(
            state, NOW + timedelta(hours=3)))

    def test_empty_queue_produces_no_write(self):
        with tempfile.TemporaryDirectory() as tmp:
            before = set(Path(tmp).rglob("*"))
            action = ws.queue_action([])
            self.assertEqual(action, {"action": "nothing", "task": None})
            after = set(Path(tmp).rglob("*"))
            self.assertEqual(before, after)

    def test_owner_only_queue_produces_no_write_and_no_reports_append(self):
        with tempfile.TemporaryDirectory() as tmp:
            reports = Path(tmp) / "REPORTS.md"
            reports.write_text("# Reports\n", encoding="utf-8")
            before = reports.read_bytes()
            tasks = [{"id": "ACM-100-t05", "owner_only": True},
                     {"id": "ACM-100-t06", "owner_only": True}]
            action = ws.queue_action(tasks)
            self.assertEqual(action, {"action": "nothing", "task": None})
            self.assertEqual(reports.read_bytes(), before)
            self.assertEqual([p.name for p in Path(tmp).rglob("*")],
                             ["REPORTS.md"])

    def test_queue_with_a_real_task_offers_work(self):
        action = ws.queue_action([
            {"id": "ACM-100-t07", "owner_only": True},
            {"id": "ACM-100-t08", "owner_only": False},
        ])
        self.assertEqual(action, {"action": "work", "task": "ACM-100-t08"})


if __name__ == "__main__":
    unittest.main()
