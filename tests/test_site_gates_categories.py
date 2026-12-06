"""Synthetic tests for the category gates G104 and G105.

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


class CategoryGatesTest(unittest.TestCase):
    def test_g104_pass_category(self):
        row = h.gate({"categories": {"exam_categories":
                                     ["Synthetic Category"]}}, "G104")
        self.assertEqual(row["status"], "pass")

    def test_g104_hold_not_a_list(self):
        row = h.gate({"categories": {"exam_categories": "not-a-list"}},
                     "G104")
        self.assertEqual(row["status"], "hold")

    def test_g104_hold_unknown_vendor_category(self):
        row = h.gate({"categories": {
            "exam_categories": [],
            "vendor_category_ids": ["cat-9"],
            "known_vendor_categories": ["cat-1"]}}, "G104")
        self.assertEqual(row["status"], "hold")

    def test_g104_uncertain_no_categories(self):
        row = h.gate({}, "G104")
        self.assertEqual(row["status"], "uncertain")

    def test_g105_pass_v1_difficulty(self):
        row = h.gate({"template_v1": h.template_v1()}, "G105")
        self.assertEqual(row["status"], "pass")

    def test_g105_hold_expert_in_template(self):
        template = h.template_v1()
        template["questions"][0]["difficulty"] = "expert"
        row = h.gate({"template_v1": template}, "G105")
        self.assertEqual(row["status"], "hold")
        self.assertIn("difficulty_bad", row["reason"])

    def test_g105_pass_v2_expert(self):
        row = h.gate({"v2": {"questions": [
            {"question_key": "q001", "difficulty": "expert"}]}}, "G105")
        self.assertEqual(row["status"], "pass")


if __name__ == "__main__":
    unittest.main()
