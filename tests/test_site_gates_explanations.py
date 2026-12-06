"""Synthetic tests for the explanation gates G59 to G67.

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


def _v2_question(**overrides):
    record = {
        "question_key": "q001",
        "type": "single_choice",
        "domain": "Synthetic Domain One",
        "learner": {
            "stem": "A synthetic question stem that is long enough "
                    "to pass the gate.",
            "choices": [{"text": "Alpha"}, {"text": "Beta"},
                        {"text": "Gamma"}, {"text": "Delta"}],
        },
        "answer": {"answer_key": [0]},
    }
    record.update(overrides)
    return record


def _inputs(explanation=None, references=None, review_hashes=None,
            template=None, v2_question=None):
    inputs = {
        "domains": h.domains(),
        "v2": {"questions": [v2_question or _v2_question()]},
        "explanations": {"q001": explanation or h.explanation()},
        "references": {"q001": references or
                       [h.explanation()["references"][0]]},
        "review_dates": {"q001": "2026-12-01"},
    }
    if template is not None:
        inputs["template_v1"] = template
    if review_hashes is not None:
        inputs["review_hashes"] = review_hashes
    return inputs


class ExplanationGatesTest(unittest.TestCase):
    def test_g59_pass_topic_in_domain(self):
        row = h.gate(_inputs(template=h.template_v1()), "G59")
        self.assertEqual(row["status"], "pass")

    def test_g59_hold_topic_outside_domain(self):
        template = h.template_v1()
        template["questions"][0]["topic"] = "Other Domain"
        row = h.gate(_inputs(template=template), "G59")
        self.assertEqual(row["status"], "hold")
        self.assertIn("topic_domain_mismatch", row["reason"])

    def test_g60_pass_prompt_length(self):
        row = h.gate(_inputs(), "G60")
        self.assertEqual(row["status"], "pass")

    def test_g60_hold_short_prompt(self):
        question = _v2_question()
        question["learner"]["stem"] = "Short."
        row = h.gate(_inputs(v2_question=question), "G60")
        self.assertEqual(row["status"], "hold")
        self.assertIn("prompt_short", row["reason"])

    def test_g60_uncertain_no_v2(self):
        row = h.gate({"explanations": {"q001": h.explanation()}}, "G60")
        self.assertEqual(row["status"], "uncertain")

    def test_g61_pass_core_explanation(self):
        row = h.gate(_inputs(), "G61")
        self.assertEqual(row["status"], "pass")

    def test_g61_hold_short_core_explanation(self):
        record = h.explanation(explanation="Too short.")
        row = h.gate(_inputs(explanation=record), "G61")
        self.assertEqual(row["status"], "hold")
        self.assertIn("explanation_too_short", row["reason"])

    def test_g62_pass_option_explanations(self):
        row = h.gate(_inputs(), "G62")
        self.assertEqual(row["status"], "pass")

    def test_g62_hold_short_rationale(self):
        record = h.explanation()
        record["rationales"]["A"] = "Short."
        row = h.gate(_inputs(explanation=record), "G62")
        self.assertEqual(row["status"], "hold")
        self.assertIn("option_explanation_short", row["reason"])

    def test_g63_pass_verified_references(self):
        row = h.gate(_inputs(), "G63")
        self.assertEqual(row["status"], "pass")

    def test_g63_hold_unverified_reference(self):
        reference = {"title": "Synthetic Guide",
                     "url": "https://www.vendor-official.example/guide",
                     "verified_at": ""}
        row = h.gate(_inputs(references=[reference]), "G63")
        self.assertEqual(row["status"], "hold")
        self.assertIn("reference_unverified", row["reason"])

    def test_g64_handoff_reviewer_independent(self):
        row = h.gate({"reviewer": "reviewer@example.invalid"}, "G64")
        self.assertEqual(row["status"], "handoff")
        self.assertEqual(row["owner"], "Head team")

    def test_g65_pass_no_change_since_review(self):
        row = h.gate(_inputs(review_hashes={
            "q001": {"content_hash": "a" * 64,
                     "reviewed_hash": "a" * 64}}), "G65")
        self.assertEqual(row["status"], "pass")

    def test_g65_hold_changed_since_review(self):
        row = h.gate(_inputs(review_hashes={
            "q001": {"content_hash": "b" * 64,
                     "reviewed_hash": "a" * 64}}), "G65")
        self.assertEqual(row["status"], "hold")
        self.assertIn("needs_re_review", row["reason"])

    def test_g66_pass_quality_score_estimate(self):
        row = h.gate(_inputs(), "G66")
        self.assertEqual(row["status"], "pass")
        self.assertIn("estimate", row["reason"])

    def test_g66_hold_low_quality_score(self):
        record = h.explanation(explanation="Short.")
        record["rationales"] = {}
        row = h.gate(_inputs(explanation=record,
                             references=[]), "G66")
        self.assertEqual(row["status"], "hold")
        self.assertIn("quality_below_70", row["reason"])

    def test_g67_hold_placeholder_phrase(self):
        record = h.explanation(
            explanation="A synthetic core explanation that is long "
                        "enough to pass the gate. TODO: fill this in.")
        row = h.gate(_inputs(explanation=record), "G67")
        self.assertEqual(row["status"], "hold")
        self.assertIn("explanation_placeholder", row["reason"])

    def test_g67_pass_no_placeholder(self):
        row = h.gate(_inputs(), "G67")
        self.assertEqual(row["status"], "pass")


if __name__ == "__main__":
    unittest.main()
