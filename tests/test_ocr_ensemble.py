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
        # reaches a majority of 5. The item stays held.
        ensemble, adapters = self.make_ensemble({
            "paddleocr": TEXT_A, "doctr": TEXT_B,
            "rapidocr": TEXT_A, "tesseract": TEXT_B,
            "smoldocling": TEXT_C,
        })
        vote = ensemble.read_image(self.image)
        self.assertTrue(vote.held)
        self.assertEqual(vote.hold_reason, "ocr_no_majority")

    def test_two_model_cluster_without_majority_is_held(self):
        # PaddleOCR and docTR disagree (Tier 1 fails). RapidOCR
        # agrees with docTR, Tesseract reads a third text, and
        # SmolDocling reads a fourth. No strict majority of 5, so
        # the item stays held. (A plurality rule was tried here in
        # 0.2.39 and reverted: the eye-check found wrong words in
        # 5 of 11 plurality wins on run 46200368944, so two models
        # agreeing is not enough without a strict majority.)
        ensemble, adapters = self.make_ensemble({
            "paddleocr": TEXT_A, "doctr": TEXT_B,
            "rapidocr": TEXT_B, "tesseract": TEXT_C,
            "smoldocling": "What is the capital of Portugal? Lisbon is the capital city.",
        })
        vote = ensemble.read_image(self.image)
        self.assertTrue(vote.held)
        self.assertEqual(vote.hold_reason, "ocr_no_majority")

    def test_single_model_never_wins(self):
        # Every model reads a different text, but one of them is
        # the longest. A single model alone never wins, even when
        # it is the largest cluster of one.
        ensemble, adapters = self.make_ensemble({
            "paddleocr": TEXT_A, "doctr": TEXT_B,
            "rapidocr": TEXT_C, "tesseract": "What is the capital of Spain? Madrid is the capital city.",
            "smoldocling": "What is the capital of Portugal? Lisbon is the capital city.",
        })
        vote = ensemble.read_image(self.image)
        self.assertTrue(vote.held)
        self.assertEqual(vote.hold_reason, "ocr_no_majority")

    def test_empty_smoldocling_read_is_a_named_finding(self):
        # ORDER-014B 5c: SmolDocling returned empty text with no
        # error on all 6 Tier 2 images in Phase 1, and the empty
        # read vanished silently from the vote. An empty read with
        # no error is now a named finding in the per-image result.
        # Fixture: every engine reads a different text, SmolDocling
        # reads nothing, so the item stays held and the finding
        # names the engine, the image and "empty_output".
        ensemble, adapters = self.make_ensemble({
            "paddleocr": TEXT_A, "doctr": TEXT_B,
            "rapidocr": TEXT_C, "tesseract": "What is the capital of Spain? Madrid is the capital city.",
            "smoldocling": "",
        })
        vote = ensemble.read_image(self.image)
        self.assertEqual(adapters["smoldocling"].calls, 1)
        self.assertTrue(vote.held)
        self.assertEqual(vote.hold_reason, "ocr_no_majority")
        self.assertEqual(vote.findings, [{
            "engine": "smoldocling", "image": self.image.name,
            "image_sha256": vote.image_sha256, "finding": "empty_output",
        }])
        # The run summary carries the same finding.
        report = ensemble.run([self.image])
        self.assertEqual(report["findings"], vote.findings)

    def test_nonempty_read_has_no_findings(self):
        ensemble, _ = self.make_ensemble({"paddleocr": TEXT_A, "doctr": TEXT_A})
        vote = ensemble.read_image(self.image)
        self.assertFalse(vote.held)
        self.assertEqual(vote.findings, [])
        self.assertEqual(ensemble.run([self.image])["findings"], [])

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


class SmolDoclingParseTests(unittest.TestCase):
    def test_parses_text_elements_and_strips_coordinates(self):
        raw = ("User: Convert this page to markdown. Assistant: "
               "<text>18>127>361>190>You can configure the Azure Active Directory.</text> "
               "<text>18>208>381>270>From Azure Monitor, you can monitor resources.</text>")
        self.assertEqual(
            OE.parse_smoldocling_text(raw),
            "You can configure the Azure Active Directory. "
            "From Azure Monitor, you can monitor resources.")

    def test_parses_bare_coordinate_elements(self):
        raw = ("User: Convert this page to markdown. Assistant: "
               "1>30>1>124>35>Answer Area "
               "<text>18>127>361>190>First sentence here.</text>")
        self.assertEqual(
            OE.parse_smoldocling_text(raw),
            "Answer Area First sentence here.")

    def test_dedupes_repeated_elements(self):
        # The model rambles and repeats elements on small images;
        # the first occurrence is the read.
        raw = ("User: Convert this page to markdown. Assistant: "
               "<text>30>100>39>112>Authorization</text> "
               "<text>30>115>39>127>Authorization</text> "
               "<text>30>130>39>142>Federation</text> "
               "<text>30>145>39>157>Federation</text>")
        self.assertEqual(
            OE.parse_smoldocling_text(raw),
            "Authorization Federation")

    def test_empty_or_garbage_returns_empty(self):
        self.assertEqual(OE.parse_smoldocling_text(""), "")
        self.assertEqual(OE.parse_smoldocling_text("User: Convert this page to markdown. Assistant: "), "")


if __name__ == "__main__":
    unittest.main()
