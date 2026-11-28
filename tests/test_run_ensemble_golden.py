#!/usr/bin/env python3
"""Golden run script tests (FULL-PLAN section 4, skill 0.2.31).

A fake-model test for scripts/run_ensemble_golden.py: the script
runs the ensemble on the manifest images, writes ensemble-golden.json
and candidate.json in golden_compare shape, and writes the verdict.
No real model is needed.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ocr_ensemble as OE
import run_ensemble_golden as REG

TEXT_A = "What is the capital of France? Paris is the capital city."


class FakeAdapter(OE.ModelAdapter):
    def __init__(self, name, text=TEXT_A, confidence=95.0):
        self.name = name
        self.version = "1"
        self._text = text
        self._confidence = confidence

    def read(self, image_path: Path) -> OE.ModelResult:
        return OE.ModelResult(text=self._text, confidence=self._confidence)


class GoldenRunTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.images_dir = self.root / "images"
        self.images_dir.mkdir()
        for name in ("p-292_1.jpg", "p-293_1.jpg"):
            (self.images_dir / name).write_bytes(b"\x89PNG fake image")
        self.golden_dir = self.root / "golden"
        self.golden_dir.mkdir()
        manifest = {
            "name": "Test golden set",
            "images": [
                {"kind": "matrix_q", "question_key": "q041", "image": "p-292_1.jpg",
                 "image_path": "docs/plan/bench/matrix_q_q041_p-292_1.jpg",
                 "truth_file": "docs/golden/matrix_q.txt"},
                {"kind": "matrix_a", "question_key": "q041", "image": "p-293_1.jpg",
                 "image_path": "docs/plan/bench/matrix_a_q041_p-293_1.jpg",
                 "truth_file": "docs/golden/matrix_a.txt"},
            ],
        }
        self.manifest = self.golden_dir / "manifest.json"
        self.manifest.write_text(json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        # Truth files are the fake text, so the fake ensemble scores perfectly.
        # The real format is a header, a blank line, then the text.
        (self.golden_dir / "matrix_q.txt").write_text(
            "source: test\nquestion_key: q041\n\n" + TEXT_A + "\n", encoding="utf-8")
        (self.golden_dir / "matrix_a.txt").write_text(
            "source: test\nquestion_key: q041\n\n" + TEXT_A + "\n", encoding="utf-8")
        baseline = {
            "model": "Tesseract", "model_version": "psm6",
            "images": [
                {"image": "p-292_1.jpg", "text": "What is the capital of France?", "time_s": 0.5},
                {"image": "p-293_1.jpg", "text": "What is the capital of France?", "time_s": 0.5},
            ],
        }
        self.baseline = self.golden_dir / "run8_baseline.json"
        self.baseline.write_text(json.dumps(baseline, indent=2) + "\n", encoding="utf-8")
        self.out = self.root / "out"

    def tearDown(self):
        self.tmp.cleanup()

    def test_fake_model_run_writes_all_three_files(self):
        adapters = {name: FakeAdapter(name) for name in
                    ("paddleocr", "doctr", "rapidocr", "tesseract", "smoldocling")}
        result = REG.run_golden(self.manifest, self.images_dir, self.out,
                                baseline_path=self.baseline, golden_dir=self.golden_dir,
                                adapters=adapters)
        self.assertEqual(result["images"], 2)
        self.assertEqual(result["held"], 0)
        self.assertEqual(result["tier1_agree"], 2)
        self.assertTrue(Path(result["ensemble_report"]).is_file())
        self.assertTrue(Path(result["candidate_file"]).is_file())
        self.assertTrue(Path(result["compare_report"]).is_file())
        candidate = json.loads(Path(result["candidate_file"]).read_text(encoding="utf-8"))
        self.assertEqual(len(candidate["images"]), 2)
        # Candidate uses the bare image names from the manifest.
        self.assertEqual({i["image"] for i in candidate["images"]}, {"p-292_1.jpg", "p-293_1.jpg"})
        # The fake ensemble reads the truth text, so it beats the
        # partial baseline on word accuracy.
        self.assertEqual(result["candidate"]["word_accuracy"], 1.0)
        self.assertGreater(result["candidate"]["word_accuracy"], result["baseline"]["word_accuracy"])

    def test_missing_image_is_an_error(self):
        (self.images_dir / "p-293_1.jpg").unlink()
        adapters = {name: FakeAdapter(name) for name in
                    ("paddleocr", "doctr", "rapidocr", "tesseract", "smoldocling")}
        with self.assertRaises(ValueError):
            REG.run_golden(self.manifest, self.images_dir, self.out,
                           baseline_path=self.baseline, golden_dir=self.golden_dir,
                           adapters=adapters)

    def test_bare_name_strips_the_prefix(self):
        self.assertEqual(REG.bare_name("matrix_q_q041_p-292_1.jpg"), "p-292_1.jpg")
        self.assertEqual(REG.bare_name("p-292_1.jpg"), "p-292_1.jpg")
        self.assertEqual(REG.bare_name("dragdrop_q001_p-591_1.png"), "p-591_1.png")


if __name__ == "__main__":
    unittest.main()
