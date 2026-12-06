"""ORDER-029 item 5: reviewer-graded types ship flagged, not silently held.

Run 47668675343 (SF-SALESFORCE-ADM-211-AHRH-GG) held 78 items with
the vendor classifier reason "reviewer-graded type simulation_ui
is never auto-built from a PDF; held for human review; ...", but
the ready-flags sidecar named none of them and public-summary.json
reported flagged_count 0 with every held reason reduced to "held".
The flag was missing because classify() did not recognize the
sentence-shaped reason head. The head now normalizes to
reviewer_graded_type, so the items reach the reviewer queue with
flag reviewer_graded, their type in the flag detail, a reason and
a confidence level.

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

EXAM = "TEST-SIMUI"

SIM_REASON = ("reviewer-graded type simulation_ui is never "
              "auto-built from a PDF; held for human review; "
              "no type rule matched; answer key is not certain")
LAB_REASON = ("reviewer-graded type lab_task is never "
              "auto-built from a PDF; held for human review")


def _cannot(key, reason):
    return {"question_key": key, "reason": reason}


class ReviewerGradedFlagTests(unittest.TestCase):
    """The sentence-shaped head classifies to reviewer_graded."""

    def test_head_normalizes_to_reviewer_graded_type(self):
        self.assertEqual(wrf.reason_head(SIM_REASON),
                         "reviewer_graded_type")
        self.assertEqual(wrf.reason_head(LAB_REASON),
                         "reviewer_graded_type")

    def test_simulation_ui_ships_flagged_without_evidence(self):
        got = wrf.classify(SIM_REASON)
        self.assertEqual(got["decision"], "ready")
        self.assertEqual(got["flag"], "reviewer_graded")
        self.assertTrue(got["flag_reason"])

    def test_sidecar_names_the_type_with_reason_and_confidence(self):
        sidecar = wrf.build_sidecar(
            EXAM,
            cannot_convert=[_cannot(EXAM + "-q148", SIM_REASON),
                            _cannot(EXAM + "-q149", LAB_REASON)])
        items = {e["question_key"]: e for e in sidecar["items"]}
        self.assertEqual(len(items), 2)
        sim = items[EXAM + "-q148"]
        self.assertEqual(sim["flags"], ["reviewer_graded"])
        self.assertIn("simulation_ui", sim["flag_reason"])
        self.assertEqual(sim["confidence_pct"], 30)
        self.assertEqual(sim["confidence_source"], "fallback")
        self.assertTrue(sim["reviewer_needed"])
        lab = items[EXAM + "-q149"]
        self.assertEqual(lab["flags"], ["reviewer_graded"])
        self.assertIn("lab_task", lab["flag_reason"])

    def test_other_reviewer_graded_types_flag_the_same_way(self):
        for typ in ("terminal_task", "code_answer", "audio_response",
                    "long_answer"):
            reason = ("reviewer-graded type " + typ + " is never "
                      "auto-built from a PDF; held for human review")
            with self.subTest(typ=typ):
                got = wrf.classify(reason)
                self.assertEqual(got["decision"], "ready")
                self.assertEqual(got["flag"], "reviewer_graded")


if __name__ == "__main__":
    unittest.main()
