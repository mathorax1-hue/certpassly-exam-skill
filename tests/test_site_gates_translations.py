"""Synthetic tests for the translation gate G106.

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


class TranslationGateTest(unittest.TestCase):
    def test_g106_pass_english_only(self):
        row = h.gate({"locale": "en", "locales": ["en"]}, "G106")
        self.assertEqual(row["status"], "pass")

    def test_g106_hold_non_english(self):
        row = h.gate({"locale": "en", "locales": ["en", "de"]}, "G106")
        self.assertEqual(row["status"], "hold")

    def test_g106_uncertain_no_locale(self):
        row = h.gate({}, "G106")
        self.assertEqual(row["status"], "uncertain")

    def test_g106_hold_wrong_default_locale(self):
        row = h.gate({"locale": "de", "locales": ["de"]}, "G106")
        self.assertEqual(row["status"], "hold")


if __name__ == "__main__":
    unittest.main()
