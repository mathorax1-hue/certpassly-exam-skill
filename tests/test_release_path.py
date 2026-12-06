#!/usr/bin/env python3
"""Tests for docs/RELEASE-PATH.md (P31).

The draft names each step, its approver, and its stop condition.
A fixture with a failed QA check stops before publish. The draft
alone never runs a publish step: this test models the step order
and the stop rule, and runs no publish.
"""
import os
import unittest

DOC = os.path.join(os.path.dirname(__file__), "..", "docs", "RELEASE-PATH.md")


def may_publish(steps):
    """True only when every step before publish passed and was approved.

    steps is a list of {"name", "approved", "passed"} in release
    order, ending with the publish step. A failed step stops the
    release before publish. Returns (allowed, stopped_before).
    """
    for step in steps:
        if step["name"] == "publish":
            if step.get("approved") and all(
                    s.get("approved") and s.get("passed")
                    for s in steps if s["name"] != "publish"):
                return True, None
            return False, "publish"
        if not step.get("approved") or not step.get("passed"):
            return False, step["name"]
    return False, "publish"


class TestReleasePathDraft(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        with open(DOC, encoding="utf-8") as handle:
            cls.text = handle.read()

    def test_draft_names_each_step(self):
        self.assertIn("Step 1: staging import", self.text)
        self.assertIn("Step 2: QA bot check", self.text)
        self.assertIn("Step 3: publish", self.text)

    def test_draft_names_each_approver(self):
        self.assertIn("CertPassly Head team", self.text)
        self.assertIn("QA lead", self.text)

    def test_draft_names_each_stop_condition(self):
        self.assertIn("What stops the release", self.text)
        self.assertIn("failed QA check stops the release", self.text)
        self.assertIn("stops before publish", self.text)

    def test_draft_says_it_never_runs_a_publish_step(self):
        self.assertIn("never runs a publish step", self.text)
        self.assertIn("Draft only", self.text)

    def test_failed_qa_check_stops_before_publish(self):
        steps = [
            {"name": "staging import", "approved": True, "passed": True},
            {"name": "QA bot check", "approved": True, "passed": False},
            {"name": "publish", "approved": True, "passed": True},
        ]
        allowed, stopped_before = may_publish(steps)
        self.assertFalse(allowed)
        self.assertEqual(stopped_before, "QA bot check")

    def test_failed_staging_import_stops_before_publish(self):
        steps = [
            {"name": "staging import", "approved": True, "passed": False},
            {"name": "QA bot check", "approved": True, "passed": True},
            {"name": "publish", "approved": True, "passed": True},
        ]
        allowed, stopped_before = may_publish(steps)
        self.assertFalse(allowed)
        self.assertEqual(stopped_before, "staging import")

    def test_missing_publish_approval_stops_the_release(self):
        steps = [
            {"name": "staging import", "approved": True, "passed": True},
            {"name": "QA bot check", "approved": True, "passed": True},
            {"name": "publish", "approved": False, "passed": True},
        ]
        allowed, stopped_before = may_publish(steps)
        self.assertFalse(allowed)
        self.assertEqual(stopped_before, "publish")

    def test_all_steps_passing_allows_publish(self):
        steps = [
            {"name": "staging import", "approved": True, "passed": True},
            {"name": "QA bot check", "approved": True, "passed": True},
            {"name": "publish", "approved": True, "passed": True},
        ]
        allowed, stopped_before = may_publish(steps)
        self.assertTrue(allowed)
        self.assertIsNone(stopped_before)


if __name__ == "__main__":
    unittest.main()
