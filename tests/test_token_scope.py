#!/usr/bin/env python3
"""Tests for scripts/check_token_scope.py (P28).

Synthetic fixtures only. Secret names only, never values.
A worker token cannot write a supervisor-only path, a supervisor
token cannot write exam content, and an expired token cannot push.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import check_token_scope as scope

REPO = os.path.join(os.path.dirname(__file__), "..")
CONFIG = os.path.join(REPO, "config", "token_scopes.yaml")
WORKER_TOKEN = "CERTPASSLY_WORKER_TOKEN"
SUPERVISOR_TOKEN = "CERTPASSLY_SUPERVISOR_TOKEN"


class TestTokenScope(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.config = scope.load_config(CONFIG)

    def test_worker_cannot_write_supervisor_only_path(self):
        result = scope.check("worker",
                             "docs/approvals/2026-12-06-push-approval.json",
                             WORKER_TOKEN, False, self.config)
        self.assertFalse(result["allowed"])
        self.assertEqual(result["reason"], "never_write_path")

    def test_supervisor_cannot_write_exam_content(self):
        result = scope.check("supervisor",
                             "exams/ACM-100/review/keys.json",
                             SUPERVISOR_TOKEN, False, self.config)
        self.assertFalse(result["allowed"])
        self.assertEqual(result["reason"], "never_write_path")

    def test_expired_token_cannot_push(self):
        result = scope.check("worker", "docs/WORKER-PLAYBOOK.md",
                             WORKER_TOKEN, True, self.config)
        self.assertFalse(result["allowed"])
        self.assertEqual(result["reason"], "token_expired")
        expired_supervisor = scope.check(
            "supervisor", "docs/approvals/2026-12-06-push-approval.json",
            SUPERVISOR_TOKEN, True, self.config)
        self.assertFalse(expired_supervisor["allowed"])
        self.assertEqual(expired_supervisor["reason"], "token_expired")

    def test_worker_can_write_worker_path(self):
        result = scope.check("worker", "docs/BACKUP-WORKER.md",
                             WORKER_TOKEN, False, self.config)
        self.assertTrue(result["allowed"])
        state = scope.check("worker", "workers/musi/STATE.json",
                            WORKER_TOKEN, False, self.config)
        self.assertTrue(state["allowed"])

    def test_supervisor_can_write_approval_record(self):
        result = scope.check("supervisor",
                             "docs/approvals/2026-12-06-push-approval.json",
                             SUPERVISOR_TOKEN, False, self.config)
        self.assertTrue(result["allowed"])

    def test_token_name_mismatch_is_refused(self):
        result = scope.check("worker", "docs/BACKUP-WORKER.md",
                             SUPERVISOR_TOKEN, False, self.config)
        self.assertFalse(result["allowed"])
        self.assertEqual(result["reason"], "token_name_mismatch")

    def test_path_outside_role_paths_is_refused(self):
        result = scope.check("supervisor", "scripts/check_release.py",
                             SUPERVISOR_TOKEN, False, self.config)
        self.assertFalse(result["allowed"])
        self.assertEqual(result["reason"], "path_not_allowed_for_role")

    def test_config_names_secrets_only(self):
        for role in ("worker", "supervisor"):
            name = self.config["tokens"][role]["secret_name"]
            self.assertTrue(name.startswith("CERTPASSLY_"))
            self.assertNotIn(" ", name)

    def test_cli_refuses_worker_on_supervisor_path(self):
        code = scope.main(["--role", "worker",
                           "--path", "docs/approvals/x.json",
                           "--token", WORKER_TOKEN,
                           "--config", CONFIG])
        self.assertEqual(code, 1)

    def test_cli_allows_worker_on_worker_path(self):
        code = scope.main(["--role", "worker",
                           "--path", "docs/BACKUP-WORKER.md",
                           "--token", WORKER_TOKEN,
                           "--config", CONFIG])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
