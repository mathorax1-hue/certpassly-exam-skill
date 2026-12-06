"""Synthetic tests for the schema gates G99 and G100.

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


class SchemaGatesTest(unittest.TestCase):
    def test_g99_pass_no_offer_claimed(self):
        row = h.gate({}, "G99")
        self.assertEqual(row["status"], "pass")

    def test_g99_hold_offer_too_few_questions(self):
        row = h.gate({"offer_claimed": True,
                      "counts": {"published_questions": 2}}, "G99")
        self.assertEqual(row["status"], "hold")
        self.assertIn("offer_not_ready", row["reason"])

    def test_g99_handoff_offer(self):
        row = h.gate({"offer_claimed": True,
                      "counts": {"published_questions": 10}}, "G99")
        self.assertEqual(row["status"], "handoff")
        self.assertEqual(row["owner"], "owner or Head team")

    def test_g100_pass_no_course_no_faqpage(self):
        row = h.gate({"structured_data_types": ["BreadcrumbList",
                                                "EducationalOccupationalCredential"],
                      "has_real_reviews": False}, "G100")
        self.assertEqual(row["status"], "pass")

    def test_g100_hold_course_present(self):
        row = h.gate({"structured_data_types": ["BreadcrumbList",
                                                "Course"]}, "G100")
        self.assertEqual(row["status"], "hold")
        self.assertIn("schema_node_forbidden", row["reason"])

    def test_g100_faqpage_is_g87_not_g100(self):
        row = h.gate({"structured_data_types": ["FAQPage"]}, "G100")
        self.assertEqual(row["status"], "pass")

    def test_g100_hold_rating_without_reviews(self):
        row = h.gate({"structured_data_types": ["AggregateRating"],
                      "has_real_reviews": False}, "G100")
        self.assertEqual(row["status"], "hold")


if __name__ == "__main__":
    unittest.main()
