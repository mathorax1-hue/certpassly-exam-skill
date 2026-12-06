"""Synthetic tests for the update log gates G88 and OWN-4.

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


def _log(**overrides):
    record = {
        "scope": "exam",
        "type": "content_update",
        "exam_code": "SYN-100",
        "change_summary": "A synthetic change summary.",
        "source_url": "https://www.vendor-official.example/syn-100",
        "version_code": "2026-01-01",
        "effective_date": "2026-01-01",
    }
    record.update(overrides)
    return record


class UpdateLogGatesTest(unittest.TestCase):
    def test_g88_pass_update_log(self):
        row = h.gate({"update_logs": [_log()]}, "G88")
        self.assertEqual(row["status"], "pass")

    def test_g88_hold_bad_type(self):
        row = h.gate({"update_logs": [_log(type="other")]}, "G88")
        self.assertEqual(row["status"], "hold")
        self.assertIn("update_log_bad", row["reason"])

    def test_g88_hold_long_summary(self):
        row = h.gate({"update_logs": [_log(change_summary="S" * 6000)]},
                     "G88")
        self.assertEqual(row["status"], "hold")

    def test_g88_hold_missing_effective_date(self):
        row = h.gate({"update_logs": [_log(effective_date="")]}, "G88")
        self.assertEqual(row["status"], "hold")

    def test_g88_uncertain_no_logs(self):
        row = h.gate({}, "G88")
        self.assertEqual(row["status"], "uncertain")

    def test_own4_pass_log_for_vendor_change(self):
        row = h.gate({"update_logs": [_log(change_id="chg-1")],
                      "vendor_changes": [{"change_id": "chg-1"}]},
                     "OWN-4")
        self.assertEqual(row["status"], "pass")

    def test_own4_hold_missing_log(self):
        row = h.gate({"update_logs": [],
                      "vendor_changes": [{"change_id": "chg-1"}]},
                     "OWN-4")
        self.assertEqual(row["status"], "hold")
        self.assertIn("update_log_missing", row["reason"])

    def test_own4_pass_no_changes(self):
        row = h.gate({"update_logs": [], "vendor_changes": []}, "OWN-4")
        self.assertEqual(row["status"], "pass")


if __name__ == "__main__":
    unittest.main()
