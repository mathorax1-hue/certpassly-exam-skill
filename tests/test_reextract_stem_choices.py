"""Stem and choice re-extraction tests (t84u MM-15).

All fixtures are synthetic: a fictional vendor (Acme Cloud) and a
fictional exam (ACM-100). No real exam text or key is used here.
The six real CISM shapes are proved separately, in a local run
against the stored run text, and the result is recorded in the
MM-15 review file as counts and IDs only.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from reextract_stem_choices import reextract


STEM_LINE_FRAGMENT = """When setting up Acme governance, which of the following is the MAIN
impact of missing senior sign-off? Accountability for risk treatment is not clearly defined.
A. Responsibilities are not communicated effectively.
B. Resource requirements are not adequately considered.
C. Plans do not support business requirements.
"""

STEM_OWN_LINE_FRAGMENT = """When Acme and its hosting provider agree a contract, it is MOST
important that the contract includes:
details of expected service metrics.
A. Each party's responsibilities.
B. Penalties for noncompliance.
C. Recovery time objectives.
"""

JOINED_OPTIONS = """Which of the following is the MOST effective way to ensure Acme units
follow the governance framework?
A. Integrating security requirements with processes
Performing security assessments and gap analysis
B. Conducting a business impact analysis
C. Conducting awareness training
"""

SHUFFLED_LABELS = """Which Acme service stores objects?
B. Acme Object Store
A. Acme Compute Service
Performing nightly backups
C. Acme Network Service
"""

DROPPED_OPTION = """Which Acme service stores objects?
A. Acme Object Store
B. Acme Compute Service
C. Acme Network Service
"""

REPEATED_OPTION = """Which Acme service stores objects?
A. Acme Object Store
Acme Object Store
B. Acme Compute Service
C. Acme Network Service
"""

AMBIGUOUS_FRAGMENTS = """Which Acme service stores objects?
A. Acme Object Store
Performing nightly backups
Checking daily usage
B. Acme Compute Service
C. Acme Network Service
"""

FOUR_OPTIONS = """Which Acme service stores objects?
A. Acme Object Store
B. Acme Compute Service
C. Acme Network Service
D. Acme Database Service
"""

INSTRUCTION_TAIL = """Which Acme service stores objects? Choose one.
A. Acme Object Store
B. Acme Compute Service
C. Acme Network Service
"""


class ReextractStemChoicesTests(unittest.TestCase):
    def test_stem_line_fragment_repairs_to_four_choices(self):
        result = reextract(STEM_LINE_FRAGMENT, "C")
        self.assertEqual(result["status"], "repaired")
        self.assertEqual(result["stem"], "When setting up Acme governance, "
                         "which of the following is the MAIN impact of "
                         "missing senior sign-off?")
        self.assertEqual(result["options"], [
            "Accountability for risk treatment is not clearly defined.",
            "Responsibilities are not communicated effectively.",
            "Resource requirements are not adequately considered.",
            "Plans do not support business requirements."])
        self.assertEqual(result["key"], "C")
        self.assertEqual(result["options"][2],
                         "Resource requirements are not adequately considered.")
        self.assertTrue(result["needs_verification"])

    def test_stem_own_line_fragment_repairs_to_four_choices(self):
        result = reextract(STEM_OWN_LINE_FRAGMENT, "B")
        self.assertEqual(result["status"], "repaired")
        self.assertEqual(result["stem"], "When Acme and its hosting provider "
                         "agree a contract, it is MOST important that the "
                         "contract includes:")
        self.assertEqual(result["options"], [
            "details of expected service metrics.",
            "Each party's responsibilities.",
            "Penalties for noncompliance.",
            "Recovery time objectives."])
        self.assertEqual(result["key"], "B")
        self.assertTrue(result["needs_verification"])

    def test_joined_options_fragment_repairs_to_four_choices(self):
        result = reextract(JOINED_OPTIONS, "B")
        self.assertEqual(result["status"], "repaired")
        self.assertEqual(result["options"], [
            "Integrating security requirements with processes",
            "Performing security assessments and gap analysis",
            "Conducting a business impact analysis",
            "Conducting awareness training"])
        self.assertEqual(result["key"], "B")
        self.assertEqual(result["options"][1],
                         "Performing security assessments and gap analysis")
        self.assertTrue(result["needs_verification"])

    def test_shuffled_labels_order_by_reading_position(self):
        result = reextract(SHUFFLED_LABELS, "C")
        self.assertEqual(result["status"], "repaired")
        self.assertEqual(result["options"], [
            "Acme Object Store",
            "Acme Compute Service",
            "Performing nightly backups",
            "Acme Network Service"])
        self.assertEqual(result["key"], "C")

    def test_dropped_option_stays_held(self):
        result = reextract(DROPPED_OPTION, "B")
        self.assertEqual(result["status"], "held")
        self.assertEqual(result["hold_reason"],
                         "held_missing_option_no_fragment")
        self.assertEqual(result["options"], [])

    def test_repeated_option_text_stays_held(self):
        result = reextract(REPEATED_OPTION, "B")
        self.assertEqual(result["status"], "held")
        self.assertEqual(result["hold_reason"],
                         "held_fragment_duplicates_option")

    def test_ambiguous_fragment_count_stays_held(self):
        result = reextract(AMBIGUOUS_FRAGMENTS, "B")
        self.assertEqual(result["status"], "held")
        self.assertEqual(result["hold_reason"],
                         "held_ambiguous_fragment_count")

    def test_four_labeled_options_unchanged(self):
        result = reextract(FOUR_OPTIONS, "D")
        self.assertEqual(result["status"], "unchanged")
        self.assertEqual(len(result["options"]), 4)
        self.assertEqual(result["key"], "D")
        self.assertFalse(result["needs_verification"])

    def test_instruction_tail_is_not_a_fragment(self):
        result = reextract(INSTRUCTION_TAIL, "B")
        self.assertEqual(result["status"], "held")
        self.assertEqual(result["hold_reason"],
                         "held_missing_option_no_fragment")

    def test_no_labeled_options_stays_held(self):
        result = reextract("Which Acme service stores objects?\n", "A")
        self.assertEqual(result["status"], "held")
        self.assertEqual(result["hold_reason"], "held_no_labeled_options")

    def test_key_out_of_range_stays_held(self):
        result = reextract(JOINED_OPTIONS, "E")
        self.assertEqual(result["status"], "held")
        self.assertEqual(result["hold_reason"], "held_key_out_of_range")


if __name__ == "__main__":
    unittest.main()
