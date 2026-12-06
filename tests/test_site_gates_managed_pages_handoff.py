"""Synthetic tests for the managed pages gate G115 (handoff only).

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


class ManagedPagesHandoffTest(unittest.TestCase):
    def test_g115_handoff(self):
        row = h.gate({}, "G115")
        self.assertEqual(row["status"], "handoff")
        self.assertEqual(row["owner"], "owner or Head team")

    def test_g115_handoff_even_with_pages(self):
        row = h.gate({"managed_pages": ["about", "contact"]}, "G115")
        self.assertEqual(row["status"], "handoff")


if __name__ == "__main__":
    unittest.main()
