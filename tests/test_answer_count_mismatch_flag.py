"""ORDER-029 item 7: answer_count_mismatch ships flagged, not held.

Run 47668602710 (CISM) held q484 with "answer_count_mismatch:
stem asks for 2 choices but the key has 1", but the sidecar
flagged it answer_not_found instead: the row needed a researched
key, and with no evidence the classifier fell back to
answer_not_found, whose reason says no key was found. The flag
must say what the mismatch is. The row no longer needs a
researched key (the shipped key is the PDF key), and the flag
reason carries the mismatch detail from the hold reason, so the
reviewer can settle whether the stem count or the key is right.

All fixtures are synthetic; no real exam text, keys or holds.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import write_ready_flags as wrf

EXAM = "TEST-ACMISM"

REASON = ("answer_count_mismatch: stem asks for 2 choices "
          "but the key has 1")


class AnswerCountMismatchFlagTests(unittest.TestCase):
    """The mismatch ships with its own flag, naming the counts."""

    def test_classify_ships_with_mismatch_flag_without_a_key(self):
        got = wrf.classify(REASON)
        self.assertEqual(got["decision"], "ready")
        self.assertEqual(got["flag"], "answer_count_mismatch")
        self.assertTrue(got["flag_reason"])

    def test_sidecar_flag_names_the_mismatch_with_confidence(self):
        sidecar = wrf.build_sidecar(
            EXAM,
            cannot_convert=[{"question_key": EXAM + "-q484",
                             "reason": REASON}])
        self.assertEqual(len(sidecar["items"]), 1)
        entry = sidecar["items"][0]
        self.assertEqual(entry["question_key"], EXAM + "-q484")
        self.assertEqual(entry["flags"], ["answer_count_mismatch"])
        self.assertIn("2 choices", entry["flag_reason"])
        self.assertIn("key has 1", entry["flag_reason"])
        self.assertEqual(entry["confidence_pct"], 30)
        self.assertEqual(entry["confidence_source"], "fallback")
        self.assertTrue(entry["reviewer_needed"])

    def test_researched_key_keeps_the_mismatch_flag(self):
        got = wrf.classify(REASON, has_researched_key=True)
        self.assertEqual(got["decision"], "ready")
        self.assertEqual(got["flag"], "answer_count_mismatch")


if __name__ == "__main__":
    unittest.main()
