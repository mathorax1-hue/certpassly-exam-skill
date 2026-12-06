"""Tests for P6 batch dispatch (scripts/batch_dispatch.py).

Synthetic fixtures only, no real exam content. No test dispatches
a real workflow run: dry-run mode writes the plan only, and the one
non-dry-run test uses a stub `gh` on PATH that records its call and
exits 0.
"""
from __future__ import annotations

import json
import os
import stat
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import batch_dispatch  # noqa: E402

SHA = "a" * 40
SHA2 = "0123456789abcdef" * 2 + "01234567"


class BatchDispatchTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.out = self.root / "status.json"

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, *args):
        return batch_dispatch.main(list(args))

    def read_status(self):
        return json.loads(self.out.read_text(encoding="utf-8"))

    def test_dry_run_writes_plan_with_promote_false(self):
        code = self.run_cli("--exams", "ACM-100", "ACM-200", "--skill-sha", SHA,
                            "--max-in-flight", "5", "--out", str(self.out),
                            "--dry-run")
        self.assertEqual(code, 0)
        status = self.read_status()
        self.assertTrue(status["dry_run"])
        self.assertEqual(status["skill_sha"], SHA)
        self.assertEqual(status["max_in_flight"], 5)
        self.assertIs(status["promote"], False)
        self.assertEqual([d["exam_code"] for d in status["dispatches"]],
                         ["ACM-100", "ACM-200"])
        for entry in status["dispatches"]:
            self.assertIs(entry["promote"], False)
            self.assertIs(entry["inputs"]["promote"], False)
            self.assertEqual(entry["status"], "planned")
            self.assertIsNone(entry["run_id"])

    def test_az_900_goes_last(self):
        code = self.run_cli("--exams", "AZ-900", "ACM-100", "ACM-200",
                            "--skill-sha", SHA, "--max-in-flight", "5",
                            "--out", str(self.out), "--dry-run")
        self.assertEqual(code, 0)
        status = self.read_status()
        self.assertEqual([d["exam_code"] for d in status["dispatches"]],
                         ["ACM-100", "ACM-200", "AZ-900"])
        self.assertEqual(status["dispatches"][-1]["position"], 3)

    def test_az_900_only_stays(self):
        code = self.run_cli("--exams", "AZ-900", "--skill-sha", SHA,
                            "--max-in-flight", "5", "--out", str(self.out),
                            "--dry-run")
        self.assertEqual(code, 0)
        self.assertEqual([d["exam_code"] for d in self.read_status()["dispatches"]],
                         ["AZ-900"])

    def test_max_in_flight_groups_waves(self):
        code = self.run_cli("--exams", "ACM-100", "ACM-200", "ACM-300",
                            "ACM-400", "ACM-500", "ACM-600",
                            "--skill-sha", SHA, "--max-in-flight", "5",
                            "--out", str(self.out), "--dry-run")
        self.assertEqual(code, 0)
        status = self.read_status()
        waves = [d["wave"] for d in status["dispatches"]]
        self.assertEqual(waves, [0, 0, 0, 0, 0, 1])
        for wave in (0, 1):
            self.assertLessEqual(waves.count(wave), 5)

    def test_max_in_flight_above_20_rejected(self):
        code = self.run_cli("--exams", "ACM-100", "--skill-sha", SHA,
                            "--max-in-flight", "21", "--out", str(self.out),
                            "--dry-run")
        self.assertEqual(code, 2)
        self.assertFalse(self.out.exists())

    def test_short_sha_rejected(self):
        code = self.run_cli("--exams", "ACM-100", "--skill-sha", "abc123",
                            "--max-in-flight", "5", "--out", str(self.out),
                            "--dry-run")
        self.assertEqual(code, 2)
        self.assertFalse(self.out.exists())

    def test_non_hex_sha_rejected(self):
        code = self.run_cli("--exams", "ACM-100", "--skill-sha", "z" * 40,
                            "--max-in-flight", "5", "--out", str(self.out),
                            "--dry-run")
        self.assertEqual(code, 2)

    def test_invalid_exam_code_rejected(self):
        code = self.run_cli("--exams", "bad code!", "--skill-sha", SHA,
                            "--max-in-flight", "5", "--out", str(self.out),
                            "--dry-run")
        self.assertEqual(code, 2)

    def test_real_mode_needs_workflow_and_repo(self):
        code = self.run_cli("--exams", "ACM-100", "--skill-sha", SHA,
                            "--max-in-flight", "5", "--out", str(self.out))
        self.assertEqual(code, 2)
        self.assertFalse(self.out.exists())

    def test_duplicate_exam_dispatched_once(self):
        code = self.run_cli("--exams", "ACM-100", "ACM-100", "ACM-200",
                            "--skill-sha", SHA, "--max-in-flight", "5",
                            "--out", str(self.out), "--dry-run")
        self.assertEqual(code, 0)
        self.assertEqual([d["exam_code"] for d in self.read_status()["dispatches"]],
                         ["ACM-100", "ACM-200"])

    def test_real_mode_with_stub_gh_records_dispatched(self):
        bindir = self.root / "bin"
        bindir.mkdir()
        stub = bindir / "gh"
        calls = self.root / "gh-calls.txt"
        stub.write_text("#!/bin/sh\necho \"$@\" >> %s\n" % calls, encoding="utf-8")
        stub.chmod(stub.stat().st_mode | stat.S_IXUSR | stat.S_IXGRP | stat.S_IXOTH)
        env = dict(os.environ)
        env["PATH"] = str(bindir) + os.pathsep + env["PATH"]
        old_path = os.environ.get("PATH")
        os.environ["PATH"] = env["PATH"]
        try:
            code = self.run_cli("--exams", "ACM-100", "--skill-sha", SHA2,
                                "--max-in-flight", "5", "--out", str(self.out),
                                "--workflow", "build-exam.yml",
                                "--repo", "example/test-repo")
        finally:
            if old_path is None:
                os.environ.pop("PATH", None)
            else:
                os.environ["PATH"] = old_path
        self.assertEqual(code, 0)
        status = self.read_status()
        self.assertFalse(status["dry_run"])
        self.assertEqual(status["dispatches"][0]["status"], "dispatched")
        self.assertIs(status["dispatches"][0]["promote"], False)
        call_text = calls.read_text(encoding="utf-8")
        self.assertIn("promote=false", call_text)
        self.assertIn(SHA2, call_text)


if __name__ == "__main__":
    unittest.main()
