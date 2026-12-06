"""Synthetic tests for the feedback gate G114.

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


class FeedbackGateTest(unittest.TestCase):
    def test_g114_uncertain_no_flow(self):
        row = h.gate({}, "G114")
        self.assertEqual(row["status"], "uncertain")

    def test_g114_pass_correction_flow(self):
        row = h.gate({"p32_flow": {"correction_to_verify": True,
                                   "verified_by": "owner"}}, "G114")
        self.assertEqual(row["status"], "pass")

    def test_g114_pass_flow_present(self):
        row = h.gate({"p32_flow": {"correction_to_verify": True}},
                     "G114")
        self.assertEqual(row["status"], "pass")


if __name__ == "__main__":
    unittest.main()
