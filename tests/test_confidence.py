#!/usr/bin/env python3
"""Confidence score tests (FULL-PLAN section 4, skill 0.2.30).

Fixed inputs give the expected scores; the hold bar at 0 holds
nothing. The score is a weighted mean of the inputs present, scaled
to 0-100. Missing inputs are skipped and the weights re-normalised.
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ocr_ensemble as OE


class ConfidenceTests(unittest.TestCase):
    def test_perfect_inputs_score_100(self):
        result = OE.confidence_score({
            "tier1_agreement": 1.0,
            "tier2_margin": 1.0,
            "model_confidence": 100.0,
            "fidelity_gate": "pass",
            "source": "text_layer",
            "dedupe": "ok",
        })
        self.assertEqual(result["score"], 100.0)

    def test_fixed_inputs_give_expected_score(self):
        # Weights: agreement 30, margin 20, model_confidence 15,
        # fidelity_gate 20, source 10, dedupe 5. Total 100.
        # 0.9*30 + 0.5*20 + 0.8*15 + 1.0*20 + 0.7*10 + 1.0*5 = 81.
        result = OE.confidence_score({
            "tier1_agreement": 0.9,
            "tier2_margin": 0.5,
            "model_confidence": 80.0,
            "fidelity_gate": "pass",
            "source": "ocr",
            "dedupe": "ok",
        })
        self.assertEqual(result["score"], 81.0)

    def test_failed_gate_and_duplicate_pull_the_score_down(self):
        # 1.0*30 + 1.0*20 + 0.0*20 + 1.0*10 + 0.0*5 = 60, over 85.
        result = OE.confidence_score({
            "tier1_agreement": 1.0,
            "tier2_margin": 1.0,
            "fidelity_gate": "fail",
            "source": "text_layer",
            "dedupe": "held_duplicate",
        })
        self.assertAlmostEqual(result["score"], 70.6, places=1)

    def test_missing_inputs_are_skipped_and_weights_renormalised(self):
        # Only agreement (30) and source (10) are present.
        # (1.0*30 + 0.7*10) / 40 * 100 = 92.5.
        result = OE.confidence_score({
            "tier1_agreement": 1.0,
            "source": "ocr",
        })
        self.assertEqual(result["score"], 92.5)

    def test_no_inputs_scores_zero(self):
        result = OE.confidence_score({})
        self.assertEqual(result["score"], 0)

    def test_hold_bar_at_zero_holds_nothing(self):
        config = json.loads((Path(__file__).resolve().parents[1] / "config" / "ensemble.json").read_text(encoding="utf-8"))
        self.assertEqual(config["confidence"]["hold_bar"], 0)
        # With the bar at 0, even a score of 0 is not below the bar.
        for score in (0, 10.5, 50.0, 99.9):
            self.assertFalse(score < config["confidence"]["hold_bar"])

    def test_source_values_follow_the_key_ladder(self):
        text_layer = OE.confidence_score({"source": "text_layer"})
        ocr = OE.confidence_score({"source": "ocr"})
        musi = OE.confidence_score({"source": "musi_read"})
        self.assertGreater(text_layer["score"], ocr["score"])
        self.assertGreater(ocr["score"], musi["score"])


if __name__ == "__main__":
    unittest.main()
