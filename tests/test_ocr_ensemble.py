#!/usr/bin/env python3
"""OCR ensemble tests (FULL-PLAN section 4, skill 0.2.30). Fake models only.

Covers: Tier 1 agree takes PaddleOCR text; Tier 1 disagree with a
Tier 2 majority; Tier 1 disagree with no majority (held,
ocr_no_majority); cache hit (no second call); a tie that calls
SmolDocling; the RapidOCR word-split step. No real model is needed.
"""
from __future__ import annotations

import hashlib
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ocr_ensemble as OE

TEXT_A = "What is the capital of France? Paris is the capital city."
TEXT_B = "What is the capital of Germany? Berlin is the capital city."
TEXT_C = "What is the capital of Italy? Rome is the capital city."


class FakeAdapter(OE.ModelAdapter):
    def __init__(self, name, version="1", text="", confidence=90.0):
        self.name = name
        self.version = version
        self._text = text
        self._confidence = confidence
        self.calls = 0

    def read(self, image_path: Path) -> OE.ModelResult:
        self.calls += 1
        return OE.ModelResult(text=self._text, confidence=self._confidence)


class EnsembleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.image = self.root / "page-1.png"
        self.image.write_bytes(b"\x89PNG fake image bytes")
        self.cache = self.root / "cache"

    def tearDown(self):
        self.tmp.cleanup()

    def make_ensemble(self, texts: dict) -> tuple[OE.Ensemble, dict[str, FakeAdapter]]:
        adapters = {}
        for name in ("paddleocr", "doctr", "rapidocr", "tesseract", "smoldocling"):
            adapters[name] = FakeAdapter(name, text=texts.get(name, TEXT_A))
        config = OE.EnsembleConfig(agreement_threshold=0.95, cache_dir=self.cache)
        return OE.Ensemble(adapters=adapters, config=config), adapters

    def test_tier1_agree_takes_paddleocr(self):
        ensemble, adapters = self.make_ensemble({"paddleocr": TEXT_A, "doctr": TEXT_A})
        vote = ensemble.read_image(self.image)
        self.assertEqual(vote.tier, 1)
        self.assertEqual(vote.text, TEXT_A)
        self.assertFalse(vote.held)
        self.assertGreaterEqual(vote.tier1_agreement, 0.95)
        # Tier 2 never ran.
        self.assertEqual(adapters["rapidocr"].calls, 0)
        self.assertEqual(adapters["tesseract"].calls, 0)
        self.assertEqual(adapters["smoldocling"].calls, 0)

    def test_tier1_disagree_with_majority(self):
        # PaddleOCR and docTR disagree. RapidOCR and Tesseract agree
        # with PaddleOCR, so the PaddleOCR cluster has 3 of 4 votes.
        ensemble, adapters = self.make_ensemble({
            "paddleocr": TEXT_A, "doctr": TEXT_B,
            "rapidocr": TEXT_A, "tesseract": TEXT_A,
        })
        vote = ensemble.read_image(self.image)
        self.assertEqual(vote.tier, 2)
        self.assertEqual(vote.text, TEXT_A)
        self.assertFalse(vote.held)
        self.assertEqual(adapters["smoldocling"].calls, 0)
        self.assertGreater(vote.tier2_margin, 0)

    def test_tier1_disagree_no_majority_is_held(self):
        # Every model reads a different text. No cluster reaches a
        # majority, even after SmolDocling, so the item is held.
        ensemble, adapters = self.make_ensemble({
            "paddleocr": TEXT_A, "doctr": TEXT_B,
            "rapidocr": TEXT_C, "tesseract": "What is the capital of Spain? Madrid is the capital city.",
            "smoldocling": "What is the capital of Portugal? Lisbon is the capital city.",
        })
        vote = ensemble.read_image(self.image)
        self.assertTrue(vote.held)
        self.assertEqual(vote.hold_reason, "ocr_no_majority")
        self.assertEqual(vote.text, "")
        self.assertEqual(adapters["smoldocling"].calls, 1)

    def test_cache_hit_makes_no_second_call(self):
        ensemble, adapters = self.make_ensemble({"paddleocr": TEXT_A, "doctr": TEXT_A})
        first = ensemble.read_image(self.image)
        self.assertEqual(adapters["paddleocr"].calls, 1)
        second = ensemble.read_image(self.image)
        self.assertEqual(adapters["paddleocr"].calls, 1)
        self.assertEqual(adapters["doctr"].calls, 1)
        self.assertEqual(first.text, second.text)
        self.assertEqual(first.image_sha256, second.image_sha256)

    def test_tie_calls_smoldocling_and_breaks_it(self):
        # PaddleOCR and RapidOCR read A; docTR and Tesseract read B.
        # A 2-2 tie. SmolDocling reads A, so A wins 3-2.
        ensemble, adapters = self.make_ensemble({
            "paddleocr": TEXT_A, "doctr": TEXT_B,
            "rapidocr": TEXT_A, "tesseract": TEXT_B,
            "smoldocling": TEXT_A,
        })
        vote = ensemble.read_image(self.image)
        self.assertEqual(adapters["smoldocling"].calls, 1)
        self.assertFalse(vote.held)
        self.assertEqual(vote.text, TEXT_A)

    def test_tie_with_smoldocling_matching_neither_is_held(self):
        # 2-2 tie, and SmolDocling reads a third text, so no cluster
        # reaches a majority of 5.
        ensemble, adapters = self.make_ensemble({
            "paddleocr": TEXT_A, "doctr": TEXT_B,
            "rapidocr": TEXT_A, "tesseract": TEXT_B,
            "smoldocling": TEXT_C,
        })
        vote = ensemble.read_image(self.image)
        self.assertTrue(vote.held)
        self.assertEqual(vote.hold_reason, "ocr_no_majority")

    def test_word_split_repairs_merged_words(self):
        wordlist = {"operating", "system", "windows", "macos", "mojave"}
        self.assertEqual(
            OE.split_merged_words("Operatingsystem Windows10 MacOSMojave", wordlist),
            "Operating system Windows10 MacOS Mojave",
        )
        # A token that is not two known words is left alone.
        self.assertEqual(OE.split_merged_words("unbreakable", wordlist), "unbreakable")

    def test_run_records_timing_and_counts(self):
        ensemble, _ = self.make_ensemble({"paddleocr": TEXT_A, "doctr": TEXT_A})
        image2 = self.root / "page-2.png"
        image2.write_bytes(b"\x89PNG another fake image")
        report = ensemble.run([self.image, image2])
        self.assertEqual(report["images"], 2)
        self.assertEqual(report["held"], 0)
        self.assertEqual(report["tier1_agree"], 2)
        self.assertIn("tier1", report["model_seconds"])
        self.assertGreaterEqual(report["total_seconds"], 0)


if __name__ == "__main__":
    unittest.main()
