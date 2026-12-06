"""Synthetic tests for the FAQ gates G86 and G87.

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


def _faq(**overrides):
    record = {
        "scope": "exam",
        "vendor": "synthetic-vendor",
        "certification": "SYN-100",
        "question": "A synthetic FAQ question?",
        "answer": "A synthetic FAQ answer that is long enough to "
                  "pass the gate.",
        "category": "basics",
        "sort_order": 10,
        "status": "draft",
    }
    record.update(overrides)
    return record


class FaqGatesTest(unittest.TestCase):
    def test_g86_pass_faq_limits(self):
        row = h.gate({"faq": [_faq()]}, "G86")
        self.assertEqual(row["status"], "pass")

    def test_g86_hold_bad_category(self):
        row = h.gate({"faq": [_faq(category="other")]}, "G86")
        self.assertEqual(row["status"], "hold")

    def test_g86_hold_sort_out_of_range(self):
        row = h.gate({"faq": [_faq(scope="vendor", sort_order=20000)]},
                     "G86")
        self.assertEqual(row["status"], "hold")
        self.assertIn("faq_field_bad", row["reason"])

    def test_g86_uncertain_no_faq(self):
        row = h.gate({}, "G86")
        self.assertEqual(row["status"], "uncertain")

    def test_g87_pass_no_faqpage(self):
        row = h.gate({"structured_data_types": ["BreadcrumbList"]}, "G87")
        self.assertEqual(row["status"], "pass")

    def test_g87_hold_faqpage_present(self):
        row = h.gate({"structured_data_types": ["BreadcrumbList",
                                                "FAQPage"]}, "G87")
        self.assertEqual(row["status"], "hold")


if __name__ == "__main__":
    unittest.main()
