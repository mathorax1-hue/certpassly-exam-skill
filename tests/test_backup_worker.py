#!/usr/bin/env python3
"""Tests for docs/BACKUP-WORKER.md (P27).

Synthetic fixtures only, fictional vendor Acme Cloud, exam ACM-100.
No real exam content, no answer keys, no secrets.

The claim and resume rules below are the reference implementation
of the rules in docs/BACKUP-WORKER.md: a handover note lets a tool
resume a mid-task state file, and a task that is already claimed
by a live worker cannot be claimed by anyone else.
"""
import copy
import sys
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

CLAIM_TTL = timedelta(hours=2)


def can_claim(claims, task_id, worker, now):
    """True when worker may claim task_id at now.

    claims maps task_id to {"claimed_by", "claimed_at",
    "heartbeat_at"}. A claim with a heartbeat inside the last
    2 hours is live and blocks everyone else. An expired claim
    or no claim can be taken.
    """
    claim = claims.get(task_id)
    if claim is None:
        return True
    heartbeat = claim.get("heartbeat_at")
    if heartbeat is None:
        return False
    if now - heartbeat > CLAIM_TTL:
        return True
    return claim.get("claimed_by") == worker


def claim_task(claims, task_id, worker, now):
    """Claim a task, or raise ValueError when it is already claimed."""
    if not can_claim(claims, task_id, worker, now):
        raise ValueError("task %s is already claimed" % task_id)
    claims[task_id] = {"claimed_by": worker, "claimed_at": now,
                       "heartbeat_at": now}
    return claims[task_id]


def resume_from_handover(state, note):
    """Resume a mid-task state file from a handover note.

    Returns the resumed state, with the worker changed to the
    handover target and the next action from the note. Raises
    ValueError with reason handover_mismatch when the note and
    the state file disagree.
    """
    if note.get("task_id") != state.get("current_task"):
        raise ValueError("handover_mismatch: task_id does not match state")
    if note.get("last_sha_seen") != state.get("last_sha_seen"):
        raise ValueError("handover_mismatch: last_sha_seen does not match state")
    if note.get("step_reached") != state.get("step"):
        raise ValueError("handover_mismatch: step does not match state")
    resumed = copy.deepcopy(state)
    resumed["worker"] = note.get("handover_to")
    resumed["next_action"] = note.get("next_action")
    resumed["heartbeat_at"] = note.get("heartbeat_at")
    resumed["claims"] = list(note.get("claims_held") or [])
    return resumed


NOW = datetime(2026, 12, 6, 12, 0, 0, tzinfo=timezone.utc)


def _state():
    return {
        "worker": "musi",
        "current_task": "acm-100-build",
        "step": "build_template_v1",
        "last_sha_seen": "abc123",
        "last_run_checked": "run-100",
        "next_action": "run the template check",
        "heartbeat_at": "2026-12-06T12:00:00Z",
        "claims": ["acm-100-build"],
    }


def _note():
    return {
        "handover_from": "musi",
        "handover_to": "backup-one",
        "task_id": "acm-100-build",
        "exam_code": "ACM-100",
        "state_file": "workers/musi/STATE.json",
        "step_reached": "build_template_v1",
        "last_sha_seen": "abc123",
        "last_run_checked": "run-100",
        "next_action": "run the template check",
        "heartbeat_at": "2026-12-06T12:00:00Z",
        "claims_held": ["acm-100-build"],
        "notes": "template built, check not run yet",
    }


class TestHandoverResume(unittest.TestCase):
    def test_handover_note_resumes_mid_task_state(self):
        resumed = resume_from_handover(_state(), _note())
        self.assertEqual(resumed["worker"], "backup-one")
        self.assertEqual(resumed["current_task"], "acm-100-build")
        self.assertEqual(resumed["step"], "build_template_v1")
        self.assertEqual(resumed["next_action"], "run the template check")
        self.assertEqual(resumed["last_sha_seen"], "abc123")
        self.assertEqual(resumed["claims"], ["acm-100-build"])

    def test_handover_mismatch_on_sha_holds_the_task(self):
        note = _note()
        note["last_sha_seen"] = "different-sha"
        with self.assertRaises(ValueError) as caught:
            resume_from_handover(_state(), note)
        self.assertIn("handover_mismatch", str(caught.exception))

    def test_handover_mismatch_on_step_holds_the_task(self):
        note = _note()
        note["step_reached"] = "other_step"
        with self.assertRaises(ValueError) as caught:
            resume_from_handover(_state(), note)
        self.assertIn("handover_mismatch", str(caught.exception))


class TestClaims(unittest.TestCase):
    def test_cannot_claim_task_already_claimed(self):
        claims = {"acm-100-build": {"claimed_by": "musi",
                                    "claimed_at": NOW,
                                    "heartbeat_at": NOW}}
        self.assertFalse(can_claim(claims, "acm-100-build", "backup-one", NOW))
        with self.assertRaises(ValueError):
            claim_task(claims, "acm-100-build", "backup-one", NOW)
        self.assertEqual(claims["acm-100-build"]["claimed_by"], "musi")

    def test_can_claim_unclaimed_task(self):
        claims = {}
        self.assertTrue(can_claim(claims, "acm-100-build", "backup-one", NOW))
        claim_task(claims, "acm-100-build", "backup-one", NOW)
        self.assertEqual(claims["acm-100-build"]["claimed_by"], "backup-one")

    def test_can_claim_expired_claim(self):
        old = NOW - timedelta(hours=3)
        claims = {"acm-100-build": {"claimed_by": "musi",
                                    "claimed_at": old,
                                    "heartbeat_at": old}}
        self.assertTrue(can_claim(claims, "acm-100-build", "backup-one", NOW))
        claim_task(claims, "acm-100-build", "backup-one", NOW)
        self.assertEqual(claims["acm-100-build"]["claimed_by"], "backup-one")

    def test_claim_within_two_hours_is_still_live(self):
        recent = NOW - timedelta(minutes=30)
        claims = {"acm-100-build": {"claimed_by": "musi",
                                    "claimed_at": recent,
                                    "heartbeat_at": recent}}
        self.assertFalse(can_claim(claims, "acm-100-build", "backup-one", NOW))


class TestBackupWorkerDoc(unittest.TestCase):
    """The P27 doc the reference implementation follows must exist
    and must state both rules: never claim a task Musi claimed,
    and resume from a handover note. This is the test that fails
    on a tree without the doc, so the file fails C3 there."""

    def test_doc_states_the_claim_and_handover_rules(self):
        root = Path(__file__).resolve().parent.parent
        doc = root / "docs" / "BACKUP-WORKER.md"
        self.assertTrue(doc.is_file(), "docs/BACKUP-WORKER.md is missing")
        text = doc.read_text(encoding="utf-8")
        self.assertIn("never claims a task Musi already claimed", text)
        self.assertIn("handover", text.lower())
        self.assertIn("2 hours", text)


if __name__ == "__main__":
    unittest.main()
