"""ORDER-029 items 3 and 4: ship_flagged routes on the real vendor reasons.

The export overwrites the hold reason with the fidelity gate reason,
so a cannot_convert item carries the gate reason ("no type rule
matched; answer key is not certain; ...") instead of the classifier
reason ("cannot_convert: no type rule matched ..."), and an OCR hold
carries prose ("OCR overall confidence 91.9 is below 95", "OCR words
below 90: ...", "OCR passes disagree on: ...") instead of the public
code ocr_low. The routing must match those real shapes, or the
decision would hold every real item even when it is verified.

All fixtures are synthetic (Acme Cloud / ACM-100). No real exam
text, keys or images are used.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import ship_flagged as sf

LAB_STEM = ("Create a pod named myapp with the nginx image in the "
            "development namespace and check that it runs.")
PLAIN_STEM = ("Acme Cloud stores backups in Vault and Archive. "
              "Which two services store backups?")
GATE_CANNOT = "no type rule matched; answer key is not certain"
GATE_CANNOT_OCR = ("no type rule matched; answer key is not certain; "
                   "OCR overall confidence 91.9 is below 95")
OCR_PROSE = "OCR overall confidence 91.9 is below 95"
OCR_WORDS = "OCR words below 90: Vault (50.0)"
OCR_DISAGREE = "OCR passes disagree on: image"


def _item(key, reason, stem, qtype="", ocr_conf=None, ocr_agree=False,
          text_layer=False):
    return {"question_key": key,
            "question_type": qtype,
            "hold_reason": reason,
            "stem": stem,
            "ocr_confidence": ocr_conf,
            "ocr_agree": ocr_agree,
            "text_layer_agree": text_layer}


class GateReasonRoutingTests(unittest.TestCase):
    """A gate-composite cannot_convert reason routes to the lab task."""

    def test_gate_reason_routes_to_lab_task_when_verified(self):
        decision = sf.decide(_item(
            "q001", GATE_CANNOT, LAB_STEM, "cannot_convert",
            ocr_conf=None, ocr_agree=True))
        self.assertEqual(decision["decision"], "ship")
        self.assertEqual(decision["ship_type"], "lab_task")
        self.assertEqual(decision["flags"], ["lab_task_reviewer_graded"])

    def test_gate_reason_with_ocr_text_still_routes_to_lab_task(self):
        decision = sf.decide(_item(
            "q001", GATE_CANNOT_OCR, LAB_STEM, "cannot_convert",
            ocr_conf=91.9, ocr_agree=True))
        self.assertEqual(decision["decision"], "ship")
        self.assertEqual(decision["ship_type"], "lab_task")

    def test_gate_reason_unverified_lab_task_stays_held(self):
        decision = sf.decide(_item(
            "q001", GATE_CANNOT, LAB_STEM, "cannot_convert",
            ocr_conf=88.0, ocr_agree=False))
        self.assertEqual(decision["decision"], "hold")
        self.assertIn("not verified", decision["hold_reason"])

    def test_bank_type_routes_without_a_hold_reason(self):
        decision = sf.decide(_item(
            "q001", "", LAB_STEM, "cannot_convert",
            ocr_conf=None, ocr_agree=True))
        self.assertEqual(decision["decision"], "ship")
        self.assertEqual(decision["ship_type"], "lab_task")

    def test_non_lab_stem_with_gate_reason_stays_held(self):
        decision = sf.decide(_item(
            "q001", GATE_CANNOT, PLAIN_STEM, "cannot_convert",
            ocr_conf=None, ocr_agree=True))
        self.assertEqual(decision["decision"], "hold")


class ReviewerGradedRoutingTests(unittest.TestCase):
    def test_reviewer_hold_beats_composite_lab_and_ocr_diagnostics(self):
        for qtype in ("simulation_ui", "terminal_task", "code_answer"):
            with self.subTest(qtype=qtype):
                reason = (
                    f"reviewer-graded type {qtype} is never auto-built "
                    "from a PDF; held for human review; no type rule "
                    "matched; OCR words below 90"
                )
                decision = sf.decide(_item(
                    "q005", reason, LAB_STEM, qtype, ocr_agree=True))
                self.assertEqual(decision["decision"], "hold")
                self.assertIsNone(decision["ship_type"])

    def test_reviewer_hold_is_authoritative_without_bank_type(self):
        reason = ("reviewer-graded type simulation_ui is never auto-built "
                  "from a PDF; no type rule matched")
        decision = sf.decide(_item(
            "q005", reason, LAB_STEM, "", ocr_agree=True))
        self.assertEqual(decision["decision"], "hold")

    def test_known_reviewer_type_outranks_generic_reason(self):
        decision = sf.decide(_item(
            "q005", GATE_CANNOT, LAB_STEM, "simulation_ui", ocr_agree=True))
        self.assertEqual(decision["decision"], "hold")

    def test_machine_readable_hold_outranks_diagnostic_text(self):
        decision = sf.decide(_item(
            "q005", "reviewer_graded; no type rule matched",
            LAB_STEM, "cannot_convert", ocr_agree=True))
        self.assertEqual(decision["decision"], "hold")


class ProseOcrRoutingTests(unittest.TestCase):
    """A prose OCR reason routes to the low-OCR decision."""

    def test_prose_overall_confidence_ships_when_passes_agree(self):
        decision = sf.decide(_item(
            "q002", OCR_PROSE, PLAIN_STEM, "multiple_select",
            ocr_conf=91.9, ocr_agree=True))
        self.assertEqual(decision["decision"], "ship")
        self.assertIsNone(decision["ship_type"])
        self.assertEqual(decision["flags"], ["ocr_below_threshold"])
        self.assertEqual(decision["confidence_pct"], 91)
        self.assertEqual(decision["confidence_source"],
                         "second_read_agree")

    def test_prose_low_words_ships_when_passes_agree(self):
        decision = sf.decide(_item(
            "q002", OCR_WORDS, PLAIN_STEM, "single_choice",
            ocr_conf=88.0, ocr_agree=True))
        self.assertEqual(decision["decision"], "ship")
        self.assertEqual(decision["flags"], ["ocr_below_threshold"])

    def test_prose_ocr_unverified_stays_held(self):
        decision = sf.decide(_item(
            "q002", OCR_PROSE, PLAIN_STEM, "multiple_select",
            ocr_conf=91.9, ocr_agree=False))
        self.assertEqual(decision["decision"], "hold")
        self.assertIn("not verified", decision["hold_reason"])

    def test_passes_disagree_with_text_layer_ships_both_flags(self):
        decision = sf.decide(_item(
            "q002", OCR_DISAGREE, PLAIN_STEM, "single_choice",
            ocr_conf=88.0, ocr_agree=False, text_layer=True))
        self.assertEqual(decision["decision"], "ship")
        self.assertEqual(decision["flags"],
                         ["ocr_below_threshold", "ocr_passes_disagree"])
        self.assertEqual(decision["confidence_pct"], 50)
        self.assertEqual(decision["confidence_source"], "c4_verified")

    def test_empty_stem_stays_held(self):
        decision = sf.decide(_item(
            "q002", OCR_PROSE, "", "single_choice",
            ocr_conf=91.9, ocr_agree=True))
        self.assertEqual(decision["decision"], "hold")


class DuplicateRoutingTests(unittest.TestCase):
    """A duplicate reason stays held whatever else is true."""

    def test_duplicate_of_with_a_lab_stem_stays_held(self):
        decision = sf.decide(_item(
            "q003", "duplicate_of q001", LAB_STEM, "cannot_convert",
            ocr_conf=None, ocr_agree=True))
        self.assertEqual(decision["decision"], "hold")
        self.assertIn("duplicate", decision["hold_reason"])

    def test_unknown_reason_stays_held(self):
        decision = sf.decide(_item(
            "q004", "type rules not unique: a, b", PLAIN_STEM,
            "", ocr_conf=None, ocr_agree=True))
        self.assertEqual(decision["decision"], "hold")


if __name__ == "__main__":
    unittest.main()
