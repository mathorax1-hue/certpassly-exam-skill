#!/usr/bin/env python3
"""Tests for scripts/question_rights_check.py (P30).

Synthetic fixtures only, fictional vendor Acme Cloud, exam ACM-100.
The dump texts below are invented dump-like texts, never real dump
text and never real exam content. A fixture that copies dump text
is flagged, a fixture that is clearly original is not flagged, and
a flagged item stays in the build with its flag.
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import question_rights_check as rights

REPO = os.path.join(os.path.dirname(__file__), "..")
CONFIG = os.path.join(REPO, "config", "rights_check.yaml")

# Invented dump-like text, written for this test only.
DUMP_TEXTS = [
    "Which Acme Cloud service stores object data in buckets and serves "
    "it over the web. Options: Acme Object Store, Acme Block Store, "
    "Acme File Share, Acme Archive Vault",
    "An Acme Cloud administrator configures a virtual network with two "
    "subnets and a firewall rule that allows web traffic on port 443. "
    "Options: Acme Virtual Network, Acme Load Balancer, Acme DNS Zone, "
    "Acme Private Link",
]

COPY_QUESTION = {
    "id": "ACM-100-q001",
    "stem": "Which Acme Cloud service stores object data in buckets and "
            "serves it over the web?",
    "options": ["Acme Object Store", "Acme Block Store",
                "Acme File Share", "Acme Archive Vault"],
}

ORIGINAL_QUESTION = {
    "id": "ACM-100-q002",
    "stem": "A team lead wants nightly snapshots of test machines kept "
            "for seven days, then removed on their own, with a short "
            "note sent to the team each morning.",
    "options": ["Set a weekly backup window with a manual delete step",
                "Ask each engineer to copy disks by hand every night",
                "Keep every snapshot forever and never clean them up",
                "Turn off snapshots and rely on paper notes"],
}


class TestQuestionRightsCheck(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.threshold = rights.load_threshold(CONFIG)

    def test_threshold_is_configured(self):
        self.assertEqual(self.threshold, 0.80)

    def test_copy_of_dump_text_is_flagged(self):
        report = rights.check_questions([COPY_QUESTION], DUMP_TEXTS,
                                        self.threshold)
        self.assertEqual(report["flagged_count"], 1)
        self.assertEqual(report["flagged"][0]["id"], "ACM-100-q001")
        self.assertGreaterEqual(report["flagged"][0]["score"], 0.80)

    def test_clearly_original_question_is_not_flagged(self):
        report = rights.check_questions([ORIGINAL_QUESTION], DUMP_TEXTS,
                                        self.threshold)
        self.assertEqual(report["flagged_count"], 0)
        self.assertLess(report["scored"][0]["score"], 0.80)

    def test_flagged_item_stays_in_the_build_with_its_flag(self):
        report = rights.check_questions([COPY_QUESTION, ORIGINAL_QUESTION],
                                        DUMP_TEXTS, self.threshold)
        self.assertEqual(report["checked"], 2)
        self.assertEqual(report["flagged_count"], 1)
        self.assertTrue(report["flagged"][0]["in_build"])
        self.assertTrue(all(row["in_build"] for row in report["scored"]))
        self.assertEqual(report["deleted"], 0)
        self.assertEqual(report["dropped"], 0)
        self.assertEqual(report["keys_changed"], 0)
        self.assertEqual(report["action"], "flag_only")

    def test_cli_writes_report_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            questions_path = os.path.join(tmp, "questions.json")
            dump_path = os.path.join(tmp, "dumps.json")
            out_path = os.path.join(tmp, "report.json")
            with open(questions_path, "w", encoding="utf-8") as handle:
                json.dump([COPY_QUESTION, ORIGINAL_QUESTION], handle)
            with open(dump_path, "w", encoding="utf-8") as handle:
                json.dump(DUMP_TEXTS, handle)
            code = rights.main(["--questions", questions_path,
                                "--dump-list", dump_path,
                                "--out", out_path,
                                "--config", CONFIG])
            self.assertEqual(code, 0)
            with open(out_path, encoding="utf-8") as handle:
                report = json.load(handle)
            self.assertEqual(report["checked"], 2)
            self.assertEqual(report["flagged_count"], 1)
            self.assertEqual(report["flagged"][0]["id"], "ACM-100-q001")
            self.assertEqual(report["deleted"], 0)


if __name__ == "__main__":
    unittest.main()
