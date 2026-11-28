#!/usr/bin/env python3
"""Ensemble overlay tests (FULL-PLAN section 12, step 8, skill 0.2.32).

Covers: the overlay fills a stem and options from the ensemble
text when the text layer is empty; it keeps a text-layer stem and
options; it does not fill a held question (no majority, time
budget) and records the reason; it keeps the original ocr.json as
ocr-tesseract.json.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import apply_ensemble_ocr as AEO

UPSTREAM = Path(__file__).resolve().parents[2] / "certpassly-exam-pipeline"


def make_out_dir(root: Path) -> Path:
    out_dir = root / "out" / "TEST-EXAM"
    (out_dir / "extracted").mkdir(parents=True)
    split = {
        "q001": {
            "question_key": "q001", "source_number": 1, "pages": [100],
            "stem": "", "options": {}, "image_only": True,
            "question_images": ["p-100_1.jpg"], "answer_images": [],
        },
        "q002": {
            "question_key": "q002", "source_number": 2, "pages": [101],
            "stem": "What is the capital of France?", "options": {"A": "Paris", "B": "London"},
            "question_images": ["p-101_1.jpg"], "answer_images": [],
        },
        "q003": {
            "question_key": "q003", "source_number": 3, "pages": [102],
            "stem": "", "options": {}, "image_only": True,
            "question_images": ["p-102_1.jpg"], "answer_images": [],
        },
    }
    (out_dir / "extracted" / "split.json").write_text(
        json.dumps(split, indent=1) + "\n", encoding="utf-8")
    ocr = {
        "tesseract": "5.3.4",
        "items": {
            "q001": {"question_key": "q001", "confidence": None, "images": []},
            "q002": {"question_key": "q002", "confidence": 90.0, "images": []},
            "q003": {"question_key": "q003", "confidence": None, "images": []},
        },
    }
    (out_dir / "extracted" / "ocr.json").write_text(
        json.dumps(ocr, indent=1) + "\n", encoding="utf-8")
    return out_dir


def make_ensemble_report(root: Path) -> Path:
    report = {
        "images": 3,
        "held": 1,
        "results": [
            {
                "image": "p-100_1.jpg", "image_sha256": "sha100",
                "text": "What is the capital of France?\nA. Paris\nB. London",
                "tier": 1, "tier1_agreement": 0.99, "tier2_margin": 1.0,
                "model_confidence": 95.0, "held": False, "hold_reason": "",
                "votes": [], "timings": {},
            },
            {
                "image": "p-101_1.jpg", "image_sha256": "sha101",
                "text": "What is the capital of France?",
                "tier": 1, "tier1_agreement": 0.99, "tier2_margin": 1.0,
                "model_confidence": 94.0, "held": False, "hold_reason": "",
                "votes": [], "timings": {},
            },
            {
                "image": "p-102_1.jpg", "image_sha256": "sha102",
                "text": "", "tier": 0, "tier1_agreement": 0.0, "tier2_margin": 0.0,
                "model_confidence": None, "held": True, "hold_reason": "ocr_no_majority",
                "votes": [], "timings": {},
            },
        ],
    }
    path = root / "ensemble.json"
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return path


class OverlayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_overlay_fills_stem_and_options_from_ensemble(self):
        out_dir = make_out_dir(self.root)
        report_path = make_ensemble_report(self.root)
        result = AEO.apply_ensemble(report_path, out_dir, UPSTREAM)
        self.assertEqual(result["filled_from_ensemble"], 1)
        self.assertEqual(result["kept_text_layer"], 1)
        self.assertEqual(result["held"], 1)
        split = json.loads((out_dir / "extracted" / "split.json").read_text(encoding="utf-8"))
        q001 = split["q001"]
        self.assertTrue(q001["stem"])
        self.assertIn("France", q001["stem"])
        self.assertTrue(q001["options"])
        self.assertNotIn("image_only", q001)
        # q002 kept its text-layer stem and options.
        q002 = split["q002"]
        self.assertEqual(q002["stem"], "What is the capital of France?")
        self.assertEqual(q002["options"], {"A": "Paris", "B": "London"})
        # q003 was not filled (held).
        q003 = split["q003"]
        self.assertEqual(q003["stem"], "")
        self.assertEqual(q003["options"], {})
        # The held list carries the reason.
        self.assertEqual(result["held_reasons"], [{"question_id": "q003", "reason": "ocr_no_majority"}])

    def test_overlay_keeps_original_ocr_json(self):
        out_dir = make_out_dir(self.root)
        report_path = make_ensemble_report(self.root)
        AEO.apply_ensemble(report_path, out_dir, UPSTREAM)
        backup = out_dir / "extracted" / "ocr-tesseract.json"
        self.assertTrue(backup.is_file())
        backup_data = json.loads(backup.read_text(encoding="utf-8"))
        self.assertEqual(backup_data["tesseract"], "5.3.4")
        ocr = json.loads((out_dir / "extracted" / "ocr.json").read_text(encoding="utf-8"))
        self.assertEqual(ocr.get("ensemble_source"), "ensemble")
        self.assertEqual(ocr["items"]["q001"].get("source"), "ensemble")
        self.assertEqual(ocr["items"]["q001"].get("confidence"), 95.0)


if __name__ == "__main__":
    unittest.main()
