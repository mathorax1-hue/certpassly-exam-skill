"""Synthetic tests for the Template v1 gates G35 to G44.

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


class TemplateV1GatesTest(unittest.TestCase):
    def test_g35_pass_template_version(self):
        row = h.gate({"template_v1": h.template_v1()}, "G35")
        self.assertEqual(row["status"], "pass")

    def test_g35_hold_wrong_version(self):
        row = h.gate({"template_v1": h.template_v1(
            template_version="certpassly.exam.v2")}, "G35")
        self.assertEqual(row["status"], "hold")

    def test_g35_uncertain_no_template(self):
        row = h.gate({}, "G35")
        self.assertEqual(row["status"], "uncertain")

    def test_g36_hold_unknown_type(self):
        template = h.template_v1()
        template["questions"][0]["type"] = "drag_drop"
        row = h.gate({"template_v1": template}, "G36")
        self.assertEqual(row["status"], "hold")

    def test_g36_pass_lane_a_type(self):
        row = h.gate({"template_v1": h.template_v1()}, "G36")
        self.assertEqual(row["status"], "pass")

    def test_g37_hold_two_correct_single_choice(self):
        template = h.template_v1()
        template["questions"][0]["options"][1]["is_correct"] = True
        row = h.gate({"template_v1": template}, "G37")
        self.assertEqual(row["status"], "hold")

    def test_g37_pass_answer_shape(self):
        row = h.gate({"template_v1": h.template_v1()}, "G37")
        self.assertEqual(row["status"], "pass")

    def test_g38_hold_short_explanation(self):
        template = h.template_v1()
        template["questions"][0]["explanation"] = "Too short."
        row = h.gate({"template_v1": template}, "G38")
        self.assertEqual(row["status"], "hold")

    def test_g38_pass_explanation_lengths(self):
        row = h.gate({"template_v1": h.template_v1()}, "G38")
        self.assertEqual(row["status"], "pass")

    def test_g39_hold_missing_reference(self):
        template = h.template_v1()
        template["questions"][0]["references"] = []
        row = h.gate({"template_v1": template}, "G39")
        self.assertEqual(row["status"], "hold")

    def test_g40_hold_duplicate_key(self):
        template = h.template_v1()
        template["questions"].append(h.template_question(key="q001"))
        row = h.gate({"template_v1": template}, "G40")
        self.assertEqual(row["status"], "hold")

    def test_g40_pass_unique_keys(self):
        row = h.gate({"template_v1": h.template_v1()}, "G40")
        self.assertEqual(row["status"], "pass")

    def test_g41_hold_too_many_options(self):
        template = h.template_v1()
        template["questions"][0] = h.template_question(options=9)
        row = h.gate({"template_v1": template}, "G41")
        self.assertEqual(row["status"], "hold")

    def test_g41_hold_short_prompt(self):
        template = h.template_v1()
        template["questions"][0] = h.template_question(prompt="Short.")
        row = h.gate({"template_v1": template}, "G41")
        self.assertEqual(row["status"], "hold")

    def test_g41_pass_schema_only_limits(self):
        row = h.gate({"template_v1": h.template_v1()}, "G41")
        self.assertEqual(row["status"], "pass")

    def test_g42_uncertain_no_site_state(self):
        row = h.gate({"template_v1": h.template_v1()}, "G42")
        self.assertEqual(row["status"], "uncertain")

    def test_g43_uncertain_validate_not_run(self):
        row = h.gate({"template_v1": h.template_v1()}, "G43")
        self.assertEqual(row["status"], "uncertain")

    def test_g43_pass_validate_ran(self):
        row = h.gate({"template_v1": h.template_v1(),
                      "site_steps": {"exam:template validate":
                                     {"status": "pass"}}}, "G43")
        self.assertEqual(row["status"], "pass")

    def test_g43_hold_validate_not_run(self):
        row = h.gate({"template_v1": h.template_v1(),
                      "site_steps": {"exam:template validate":
                                     {"status": "not_run"}}}, "G43")
        self.assertEqual(row["status"], "hold")

    def test_g44_handoff_template_reviewer(self):
        row = h.gate({"template_v1": h.template_v1()}, "G44")
        self.assertEqual(row["status"], "handoff")


if __name__ == "__main__":
    unittest.main()
