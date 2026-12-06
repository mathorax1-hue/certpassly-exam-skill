#!/usr/bin/env python3
"""Tests for the P43 lessons log (FULL-PLAN 22.18).

All fixtures are synthetic. No real exam text, no real answer keys,
no real receipts, no secrets.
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

from lessons_log import rule_text, write_rule  # noqa: E402


def failure_record() -> dict:
    return {
        "id": "LESSON-001",
        "title": "Stale REPORTS base erased entries",
        "cause": (
            "A push was built from a REPORTS.md copy fetched minutes "
            "earlier, so entries that landed in between were lost."
        ),
        "new_behavior": (
            "Fetch REPORTS.md fresh right before every push, append "
            "only, and verify zero deleted lines before asking for "
            "approval."
        ),
        "source": "ORDER-025, Run N 47621981229",
        "date": "2026-12-06",
    }


class LessonsLogTests(unittest.TestCase):
    def test_fixture_failure_produces_rule_with_cause_and_behavior(self):
        text = rule_text(failure_record())
        self.assertIn("Id: LESSON-001", text)
        self.assertIn("## Cause", text)
        self.assertIn("fetched minutes earlier", text)
        self.assertIn("## New behavior", text)
        self.assertIn("Fetch REPORTS.md fresh", text)
        self.assertIn("Source: ORDER-025, Run N 47621981229", text)

    def test_rule_file_appears_in_rules_dir_with_required_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            rules_dir = Path(tmp) / "worker_rules"
            target = write_rule(failure_record(), rules_dir, None)
            self.assertEqual(target, rules_dir / "lessons-lesson-001.md")
            self.assertTrue(target.is_file())
            text = target.read_text(encoding="utf-8")
            self.assertIn("Id: LESSON-001", text)
            self.assertIn("## Cause", text)
            self.assertIn("## New behavior", text)
            self.assertIn("Source: ORDER-025, Run N 47621981229", text)

    def test_missing_required_field_is_rejected(self):
        record = failure_record()
        del record["source"]
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(ValueError):
                write_rule(record, Path(tmp), None)

    def test_second_run_rewrites_same_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            rules_dir = Path(tmp) / "worker_rules"
            first = write_rule(failure_record(), rules_dir, None)
            second = write_rule(failure_record(), rules_dir, None)
            self.assertEqual(first, second)
            self.assertEqual(len(list(rules_dir.glob("*.md"))), 1)

    def test_cli_writes_rule_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            record_path = tmp_path / "record.json"
            record_path.write_text(
                json.dumps(failure_record()), encoding="utf-8"
            )
            rules_dir = tmp_path / "worker_rules"
            out_path = tmp_path / "rule.md"
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "lessons_log.py"),
                 "--record", str(record_path),
                 "--rules-dir", str(rules_dir),
                 "--out", str(out_path)],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertTrue(out_path.is_file())
            self.assertIn(
                "Source: ORDER-025, Run N 47621981229",
                out_path.read_text(encoding="utf-8"),
            )


if __name__ == "__main__":
    unittest.main()
