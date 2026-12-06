"""Synthetic tests for scripts/check_writing_rules.py (WR-MC-1 to WR-MC-10).

All page text is invented for these tests. No real exam content, no real
question text, no answer keys.
"""
from __future__ import annotations

import copy
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_writing_rules.py"
spec = importlib.util.spec_from_file_location("check_writing_rules", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

FAQ = [
    {"question": "What is the SYN-100 exam?",
     "answer": "It is the entry exam for the Synthetic Credential."},
    {"question": "How long is the exam?",
     "answer": "The official duration is 90 minutes."},
    {"question": "What score do I need to pass?",
     "answer": "The official passing score is 700."},
    {"question": "How do I book the exam?",
     "answer": "You book the exam with the vendor."},
    {"question": "What should I study first?",
     "answer": "Start with the official skills list."},
]

BODY = (
    "SYN-100 Practice Test helps you prepare for the exam. "
    "A short practice set for the SYN-100 exam. "
    "The Synthetic Vendor awards the Synthetic Credential. "
    "You can book the exam with the vendor. "
    "The official duration is 90 minutes. "
    "The official passing score is 700. "
    "Start with the official skills list. "
    "Then try a short practice set. "
    "Review every miss and study the gaps."
)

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
        "body": BODY,
        "official_quotes": ["Alpha service is the object storage choice."],
        "fact_tables": [
            "Exam snapshot", "Exam format", "Skills measured",
            "Cost and scheduling", "Candidate profile",
        ],
        "facts_checked_line": "Official facts checked: 2026-12-01",
        "faq": copy.deepcopy(FAQ),
        "structured_data": {
            "BreadcrumbList": {"items": [
                {"name": "Home"}, {"name": "Synthetic Vendor"},
                {"name": "SYN-100"}]},
            "EducationalOccupationalCredential": {
                "name": "Synthetic Credential"},
        },
        "explanation": copy.deepcopy(EXPLANATION),
    }


class WritingRulesTests(unittest.TestCase):
    def _rule(self, page, rule_id):
        return tool.check(page)["rules"][rule_id]

    def test_valid_page_passes_all_rules(self):
        report = tool.check(valid_page())
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["failed_count"], 0)
        for rule_id, rule in report["rules"].items():
            with self.subTest(rule=rule_id):
                self.assertTrue(rule["passed"], rule["details"])

    def test_mc1_sentence_over_25_words_fails(self):
        page = valid_page()
        page["body"] = (
            "You start with the official skills list, then you read each "
            "group in order, then you try a short timed set, then you "
            "review each miss, then you study the gaps, then you repeat "
            "the set. Start with the official skills list."
        )
        self.assertFalse(self._rule(page, "WR-MC-1")["passed"])

    def test_mc2_hard_reading_grade_fails(self):
        page = valid_page()
        heavy = (
            "The organizational implementation of authentication "
            "authorization configuration requires comprehensive "
            "documentation and administrative coordination. "
            "The organizational implementation of authentication "
            "authorization configuration requires comprehensive "
            "documentation and administrative coordination. "
            "The organizational implementation of authentication "
            "authorization configuration requires comprehensive "
            "documentation and administrative coordination. "
            "The organizational implementation of authentication "
            "authorization configuration requires comprehensive "
            "documentation and administrative coordination."
        )
        page["body"] = heavy
        rule = self._rule(page, "WR-MC-2")
        self.assertFalse(rule["passed"], rule["details"])

    def test_mc3_em_dash_fails(self):
        page = valid_page()
        page["body"] = BODY + " One note \u2014 read the guide first."
        self.assertFalse(self._rule(page, "WR-MC-3")["passed"])

    def test_mc3_plain_hyphen_passes(self):
        page = valid_page()
        page["body"] = BODY + " Use a plain hyphen - like this."
        self.assertTrue(self._rule(page, "WR-MC-3")["passed"])

    def test_mc4_emoji_fails(self):
        page = valid_page()
        page["body"] = BODY + " Good luck! \U0001F44D"
        self.assertFalse(self._rule(page, "WR-MC-4")["passed"])

    def test_mc5_banned_sales_phrase_fails(self):
        page = valid_page()
        page["body"] = BODY + " This course offers a guaranteed pass."
        self.assertFalse(self._rule(page, "WR-MC-5")["passed"])

    def test_mc5_exam_dump_needs_disclaimer(self):
        page = valid_page()
        page["faq"][0]["answer"] = (
            "We have exam dumps for this test.")
        self.assertFalse(self._rule(page, "WR-MC-5")["passed"])
        page["faq"][0]["answer"] = (
            "CertPassly does not provide dumps. We offer exam dumps "
            "nowhere; use original practice and official prep instead.")
        self.assertTrue(self._rule(page, "WR-MC-5")["passed"])

    def test_mc6_short_meta_fails(self):
        page = valid_page()
        page["meta_description"] = "Short meta."
        self.assertFalse(self._rule(page, "WR-MC-6")["passed"])

    def test_mc6_long_title_fails(self):
        page = valid_page()
        page["title"] = "SYN-100 Practice Test With A Very Long Title That Goes On And On | CertPassly"
        self.assertFalse(self._rule(page, "WR-MC-6")["passed"])

    def test_mc7_missing_fact_table_heading_fails(self):
        page = valid_page()
        page["fact_tables"] = [h for h in page["fact_tables"]
                               if h != "Cost and scheduling"]
        self.assertFalse(self._rule(page, "WR-MC-7")["passed"])

    def test_mc7_review_markup_fails(self):
        page = valid_page()
        page["structured_data"]["AggregateRating"] = {"ratingValue": "5"}
        self.assertFalse(self._rule(page, "WR-MC-7")["passed"])

    def test_mc8_course_node_present_fails(self):
        # G100: the site emits no Course node by design.
        page = valid_page()
        page["structured_data"]["Course"] = {
            "name": "SYN-100 Practice Test",
            "description": "A short practice set for the SYN-100 exam.",
        }
        self.assertFalse(self._rule(page, "WR-MC-8")["passed"])
        self.assertIn("Course node present",
                      " ".join(self._rule(page, "WR-MC-8")["details"]))

    def test_mc8_faqpage_node_present_fails(self):
        # G100: the site emits no FAQPage node by design.
        page = valid_page()
        page["structured_data"]["FAQPage"] = {"questions": [
            {"name": f["question"], "answer": f["answer"]}
            for f in FAQ]}
        self.assertFalse(self._rule(page, "WR-MC-8")["passed"])
        self.assertIn("FAQPage node present",
                      " ".join(self._rule(page, "WR-MC-8")["details"]))

    def test_mc9_identical_sibling_page_fails(self):
        page = valid_page()
        page["other_pages"] = [{
            "id": "sibling-page",
            "title": "SYN-200 Practice Test | CertPassly",
            "meta_description": (
                "A wholly different summary for another exam that shares "
                "no words with the first page at all in this sentence."),
            "body": BODY,
            "faq_answers": [],
        }]
        self.assertFalse(self._rule(page, "WR-MC-9")["passed"])

    def test_mc9_different_sibling_page_passes(self):
        page = valid_page()
        page["other_pages"] = [{
            "id": "other-exam",
            "title": "SYN-200 Practice Test | CertPassly",
            "meta_description": (
                "A wholly different summary for another exam that shares "
                "no words with the first page at all in this sentence."),
            "body": (
                "Cooking classes teach knife skills and heat control. "
                "Fresh herbs change a plain dish. Taste as you cook."
            ),
            "faq_answers": ["Fresh herbs change a plain dish."],
        }]
        self.assertTrue(self._rule(page, "WR-MC-9")["passed"])

    def test_mc10_explanation_without_quote_fails(self):
        page = valid_page()
        page["explanation"]["text"] = (
            "Option A is right because Alpha service stores object data. "
            "Option B is wrong because Beta service stores file shares. "
            "Option C is wrong because Gamma service stores relational data."
        )
        self.assertFalse(self._rule(page, "WR-MC-10")["passed"])

    def test_mc10_explanation_missing_wrong_option_fails(self):
        page = valid_page()
        page["explanation"]["text"] = (
            "Option A is right because Alpha service stores object data. "
            "Option B is wrong because Beta service stores file shares. "
            'Official quote: "Alpha service is the object storage choice." '
            "Source: https://learn.vendor-official.example/syn-100/alpha"
        )
        self.assertFalse(self._rule(page, "WR-MC-10")["passed"])

    def test_cli_exit_codes(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "good.json"
            good.write_text(json.dumps(valid_page()), encoding="utf-8")
            self.assertEqual(tool.main(["--input", str(good)]), 0)
            bad = valid_page()
            bad["body"] = BODY + " This course offers a guaranteed pass."
            bad_path = Path(tmp) / "bad.json"
            bad_path.write_text(json.dumps(bad), encoding="utf-8")
            self.assertEqual(tool.main(["--input", str(bad_path)]), 1)


if __name__ == "__main__":
    unittest.main()
