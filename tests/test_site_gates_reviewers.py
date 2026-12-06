"""Synthetic tests for the reviewer gates G109 and G110.

All fixtures are invented for these tests. No real exam content, no
real question text, no answer keys.
"""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

HELPERS = Path(__file__).resolve().parent / "_gates_helpers.py"
spec = importlib.util.spec_from_file_location("_gates_helpers", HELPERS)
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)


class ReviewerGatesTest(unittest.TestCase):
    def test_g109_handoff_reviewer_public(self):
        row = h.gate({"reviewer": "reviewer@example.invalid"}, "G109")
        self.assertEqual(row["status"], "handoff")
        self.assertEqual(row["owner"], "Head team")

    def test_g110_pass_no_reviewer_written(self):
        row = h.gate({"reviewer_records_written": []}, "G110")
        self.assertEqual(row["status"], "pass")

    def test_g110_pass_no_input(self):
        row = h.gate({}, "G110")
        self.assertEqual(row["status"], "pass")

    def test_g110_fail_reviewer_record_written(self):
        row = h.gate({"reviewer_records_written": [
            {"name": "Synthetic Reviewer"}]}, "G110")
        self.assertEqual(row["status"], "fail")
        self.assertIn("reviewer_written", row["reason"])


if __name__ == "__main__":
    unittest.main()
