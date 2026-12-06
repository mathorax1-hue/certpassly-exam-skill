"""Synthetic tests for the guide gates G82 to G85 and OWN-1.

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


def _guide(**overrides):
    record = {
        "title": "Synthetic Study Guide for SYN-100",
        "slug": "syn-100-study-guide",
        "guide_type": "study_guide",
        "status": "draft",
        "summary": "A synthetic study guide summary that is long "
                   "enough to pass the gate.",
        "seo_title": "Synthetic Study Guide SYN-100",
        "meta_description": "A synthetic study guide description that "
                            "is long enough to pass the gate.",
        "linked_exams": ["SYN-100"],
        "reviewer": "reviewer@example.invalid",
        "author": "author@example.invalid",
        "references": [{"url": "https://www.vendor-official.example/guide",
                        "verified_at": "2026-12-01"}],
    }
    record.update(overrides)
    return record


class GuideGatesTest(unittest.TestCase):
    def test_g82_pass_guide_fields(self):
        row = h.gate({"guides": [_guide()]}, "G82")
        self.assertEqual(row["status"], "pass")

    def test_g82_hold_long_title(self):
        row = h.gate({"guides": [_guide(title="T" * 300)]}, "G82")
        self.assertEqual(row["status"], "hold")

    def test_g82_uncertain_no_guides(self):
        row = h.gate({}, "G82")
        self.assertEqual(row["status"], "uncertain")

    def test_g83_pass_guide_seo(self):
        row = h.gate({"guides": [_guide()]}, "G83")
        self.assertEqual(row["status"], "pass")

    def test_g83_hold_unknown_exam_code(self):
        row = h.gate({"guides": [_guide(linked_exams=["UNKNOWN-1"])],
                      "known_exam_codes": ["SYN-100"]}, "G83")
        self.assertEqual(row["status"], "hold")
        self.assertIn("guide_link_missing", row["reason"])

    def test_g84_hold_draft_sent_as_public(self):
        row = h.gate({"guides": [_guide(publish=True, status="draft")]},
                     "G84")
        self.assertEqual(row["status"], "hold")
        self.assertIn("guide_draft_public", row["reason"])

    def test_g84_pass_draft_guide(self):
        row = h.gate({"guides": [_guide()]}, "G84")
        self.assertEqual(row["status"], "pass")

    def test_g85_pass_no_site_gate(self):
        row = h.gate({"guides": [_guide()]}, "G85")
        self.assertEqual(row["status"], "pass")

    def test_own1_pass_study_guide_ready(self):
        row = h.gate({"guides": [_guide()]}, "OWN-1")
        self.assertEqual(row["status"], "pass")

    def test_own1_hold_reviewer_is_author(self):
        row = h.gate({"guides": [_guide(
            reviewer="author@example.invalid")]}, "OWN-1")
        self.assertEqual(row["status"], "hold")

    def test_own1_hold_no_verified_reference(self):
        row = h.gate({"guides": [_guide(references=[])]},
                     "OWN-1")
        self.assertEqual(row["status"], "hold")


if __name__ == "__main__":
    unittest.main()
