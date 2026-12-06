"""Synthetic tests for the page copy gates G33 and G34.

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


def _page_copy(**overrides):
    record = {
        "exam": {
            "questions_intro": "Synthetic questions introduction.",
            "editorial_status": "draft",
        },
    }
    record.update(overrides)
    return record


class PageCopyGatesTest(unittest.TestCase):
    def test_g33_pass_fields(self):
        row = h.gate({"page_copy": _page_copy()}, "G33")
        self.assertEqual(row["status"], "pass")

    def test_g33_hold_unknown_field(self):
        row = h.gate({"page_copy": _page_copy(
            exam={"made_up_field": "x"})}, "G33")
        self.assertEqual(row["status"], "hold")
        self.assertIn("page_copy_unknown_field", row["reason"])

    def test_g33_hold_field_too_long(self):
        row = h.gate({"page_copy": _page_copy(
            exam={"questions_intro": "x" * 5000})}, "G33")
        self.assertEqual(row["status"], "hold")

    def test_g33_uncertain_no_page_copy(self):
        row = h.gate({}, "G33")
        self.assertEqual(row["status"], "uncertain")

    def test_g34_pass_draft_status(self):
        row = h.gate({"page_copy": _page_copy()}, "G34")
        self.assertEqual(row["status"], "pass")

    def test_g34_hold_bad_editorial_status(self):
        row = h.gate({"page_copy": _page_copy(
            exam={"editorial_status": "live"})}, "G34")
        self.assertEqual(row["status"], "hold")
        self.assertIn("page_copy_status_unknown", row["reason"])


if __name__ == "__main__":
    unittest.main()
