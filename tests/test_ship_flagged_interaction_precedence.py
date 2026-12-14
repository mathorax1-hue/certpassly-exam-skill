"""An explicit unreadable interaction is never reclassified as a lab."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from ship_flagged import decide


class InteractionPrecedenceTests(unittest.TestCase):
    def item(self, reason, verified=True):
        return {
            "question_key": "TEST-INTERACTION-q001",
            "hold_reason": reason,
            "question_type": "cannot_convert",
            "stem": "Create a deployment and check the number of replicas in the cluster.",
            "ocr_agree": verified,
            "ocr_confidence": 99,
        }

    def test_interaction_antecedent_wins_over_generic_lab_and_ocr_fallbacks(self):
        for reason, expected in (
            ("DRAG DROP marker is present but pairs were not read reliably",
             "drag_drop_pairs_unreadable"),
            ("drop-down marker is present but blanks were not read reliably",
             "dropdown_blanks_unreadable"),
        ):
            for suffix in ("; no type rule matched; OCR words below 90",
                           "; OCR words below 90", ""):
                for verified in (True, False):
                    with self.subTest(reason=reason, suffix=suffix, verified=verified):
                        result = decide(self.item(reason + suffix, verified))
                        self.assertEqual(result["decision"], "hold")
                        self.assertEqual(result["hold_reason"], expected)
                        self.assertIsNone(result["ship_type"])

    def test_machine_readable_interaction_reasons_also_stay_held(self):
        for code in ("drag_drop_pairs_unreadable", "dropdown_blanks_unreadable"):
            with self.subTest(code=code):
                result = decide(self.item(code + ": detail; no type rule matched"))
                self.assertEqual(result["decision"], "hold")
                self.assertEqual(result["hold_reason"], code)
                self.assertEqual(result["flags"], [])

    def test_genuinely_untyped_verified_lab_rule_unchanged(self):
        result = decide(self.item("no type rule matched; answer key is not certain"))
        self.assertEqual(result["decision"], "ship")
        self.assertEqual(result["ship_type"], "lab_task")
        self.assertTrue(result["reviewer_needed"])
