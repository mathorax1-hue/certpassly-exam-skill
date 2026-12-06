"""Synthetic tests for the exam gates G13 to G26.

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


def _info_inputs(**exam_overrides):
    return {
        "vendor": h.vendor(),
        "certification": h.certification(),
        "exam": h.exam(**exam_overrides),
        "version": h.version(),
        "domains": h.domains(),
    }


class ExamGatesTest(unittest.TestCase):
    def test_g13_pass_code_name_slug(self):
        row = h.gate({"exam": h.exam()}, "G13")
        self.assertEqual(row["status"], "pass")

    def test_g13_hold_missing_slug(self):
        row = h.gate({"exam": h.exam(slug="")}, "G13")
        self.assertEqual(row["status"], "hold")

    def test_g14_hold_published_status(self):
        row = h.gate({"exam": h.exam(status="published")}, "G14")
        self.assertEqual(row["status"], "hold")

    def test_g14_pass_draft_status(self):
        row = h.gate({"exam": h.exam()}, "G14")
        self.assertEqual(row["status"], "pass")

    def test_g15_uncertain_no_facts(self):
        row = h.gate({"exam": h.exam()}, "G15")
        self.assertEqual(row["status"], "uncertain")

    def test_g16_pass_informational_gate(self):
        row = h.gate(_info_inputs(), "G16")
        self.assertEqual(row["status"], "pass")

    def test_g16_hold_short_format_description(self):
        row = h.gate(_info_inputs(format_description="Too short"),
                     "G16")
        self.assertEqual(row["status"], "hold")
        self.assertIn("format_description", row["reason"])

    def test_g16_hold_inactive_vendor(self):
        inputs = _info_inputs()
        inputs["vendor"] = h.vendor(status="draft")
        row = h.gate(inputs, "G16")
        self.assertEqual(row["status"], "hold")
        self.assertIn("active vendor", row["reason"])

    def test_g17_hold_short_seo_title(self):
        row = h.gate({"exam": h.exam(seo_title="Short")}, "G17")
        self.assertEqual(row["status"], "hold")

    def test_g17_pass_seo_lengths(self):
        row = h.gate({"exam": h.exam()}, "G17")
        self.assertEqual(row["status"], "pass")

    def test_g18_hold_no_review_date(self):
        row = h.gate({"exam": h.exam(reviewed_at="")}, "G18")
        self.assertEqual(row["status"], "hold")

    def test_g19_handoff_reviewer(self):
        row = h.gate({"exam": h.exam()}, "G19")
        self.assertEqual(row["status"], "handoff")
        self.assertEqual(row["owner"], "Head team")

    def test_g20_hold_small_practice_bank(self):
        row = h.gate({"counts": {"published_questions": 3,
                                 "free_preview_count": 0,
                                 "verified_reference_count": 0}}, "G20")
        self.assertEqual(row["status"], "hold")

    def test_g20_pass_practice_bank(self):
        row = h.gate({"counts": {"published_questions": 10,
                                 "free_preview_count": 1,
                                 "verified_reference_count": 1}}, "G20")
        self.assertEqual(row["status"], "pass")

    def test_g21_handoff_price(self):
        row = h.gate({"exam": h.exam()}, "G21")
        self.assertEqual(row["status"], "handoff")

    def test_g22_hold_unknown_exam_status(self):
        row = h.gate({"exam": h.exam(status="bogus")}, "G22")
        self.assertEqual(row["status"], "hold")
        self.assertIn("exam_status_unknown", row["reason"])

    def test_g22_pass_known_exam_status(self):
        row = h.gate({"exam": h.exam(status="published")}, "G22")
        self.assertEqual(row["status"], "pass")

    def test_g23_uncertain_no_counts(self):
        row = h.gate({"exam": h.exam()}, "G23")
        self.assertEqual(row["status"], "uncertain")

    def test_g24_pass_retired_served(self):
        row = h.gate({"exam": h.exam()}, "G24")
        self.assertEqual(row["status"], "pass")

    def test_g25_pass_exam_not_held(self):
        row = h.gate({"exam_code": "SYN-100",
                      "publication_hold": ["OTHER-1"]}, "G25")
        self.assertEqual(row["status"], "pass")

    def test_g25_hold_exam_in_publication_hold(self):
        row = h.gate({"exam_code": "SYN-100",
                      "publication_hold": ["SYN-100"]}, "G25")
        self.assertEqual(row["status"], "hold")

    def test_g26_pass_informational_gate_always_runs(self):
        row = h.gate({"exam": h.exam()}, "G26")
        self.assertEqual(row["status"], "pass")


if __name__ == "__main__":
    unittest.main()
