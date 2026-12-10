"""WR-MC-10 checked against the packaged answer (t84u MM-16).

WR-MC-10 used to read only the explanation's own prose, so a
self-consistent but wrong sidecar passed: correct_option says B,
the text teaches B, but the packaged key is C. These tests prove
that sidecar is now rejected when the packaged answer is supplied,
and that a matching sidecar still passes.

All page text is invented for these tests. No real exam content,
no real question text, no answer keys.
"""
from __future__ import annotations

import copy
import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_writing_rules.py"
spec = importlib.util.spec_from_file_location("check_writing_rules", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

EXPLANATION = {
    "text": (
        "Option A is right because Alpha service stores object data. "
        "Option B is wrong because Beta service stores file shares. "
        "Option C is wrong because Gamma service stores relational data. "
        'Official quote: "Alpha service is the object storage choice." '
        "Source: https://learn.vendor-official.example/syn-100/alpha"
    ),
    "correct_option": {"label": "A", "text": "Alpha service"},
    "wrong_options": [
        {"label": "B", "text": "Beta service"},
        {"label": "C", "text": "Gamma service"},
    ],
    "source_url": "https://learn.vendor-official.example/syn-100/alpha",
}


def valid_page() -> dict:
    return {
        "page_type": "exam",
        "title": "SYN-100 Practice Test | CertPassly",
        "meta_description": (
            "Prepare for the SYN-100 exam with a short practice set. "
            "Learn the official skills, the 90 minute duration and the 700 score."
        ),
        "breadcrumb": ["Home", "Synthetic Vendor", "SYN-100"],
        "body": "SYN-100 Practice Test helps you prepare for the exam. "
                "A short practice set for the SYN-100 exam.",
        "official_quotes": ["Alpha service is the object storage choice."],
        "faq": [],
        "explanation": copy.deepcopy(EXPLANATION),
    }


class PackagedAnswerTests(unittest.TestCase):
    def _rule(self, page, packaged_answer):
        return tool.check(page, packaged_answer=packaged_answer)["rules"]["WR-MC-10"]

    def test_matching_packaged_answer_passes(self):
        rule = self._rule(valid_page(), {"label": "A", "text": "Alpha service"})
        self.assertTrue(rule["passed"], rule["details"])

    def test_self_consistent_but_wrong_sidecar_rejected(self):
        # The explanation teaches A and names A as correct, but the
        # package grades B. The old self-only check passed this.
        rule = self._rule(valid_page(), {"label": "B", "text": "Beta service"})
        self.assertFalse(rule["passed"])
        self.assertTrue(any("packaged answer" in d for d in rule["details"]),
                        rule["details"])

    def test_packaged_answer_text_mismatch_rejected(self):
        rule = self._rule(valid_page(),
                          {"label": "A", "text": "Alpha service v2"})
        self.assertFalse(rule["passed"])
        self.assertTrue(any("packaged answer" in d for d in rule["details"]),
                        rule["details"])

    def test_no_packaged_answer_keeps_old_behavior(self):
        report = tool.check(valid_page())
        self.assertTrue(report["rules"]["WR-MC-10"]["passed"])


if __name__ == "__main__":
    unittest.main()
