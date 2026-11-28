#!/usr/bin/env python3
"""Ensemble overlay tests (FULL-PLAN section 12, step 8, skill 0.2.32, 0.2.33).

Covers: the overlay replaces a Tesseract-filled stem and options
with the ensemble text (the 0.2.32 blocking gap); it keeps a
text-layer stem and options; it does not fill a held question and
removes its OCR text (stem empty, held reason kept); it keeps the
original ocr.json as ocr-tesseract.json; it writes stem_source
and options_source into the split record.

The upstream checkout is ROOT/vendor/certpassly-exam-pipeline,
like the other new tests, so the standard recipe works with no
/tmp symlink.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import apply_ensemble_ocr as AEO

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT / "vendor" / "certpassly-exam-pipeline"


def make_out_dir(root: Path) -> Path:
    out_dir = root / "out" / "TEST-EXAM"
    (out_dir / "extracted").mkdir(parents=True)
    split = {
        # q001: Tesseract filled the stem and options (the 0.2.32
        # blocking case). The ensemble read different text.
        "q001": {
            "question_key": "q001", "source_number": 1, "pages": [100],
            "stem": "Tesseract misread stem here",
            "options": {"A": "Tesseract opt A", "B": "Tesseract opt B"},
            "question_images": ["p-100_1.jpg"], "answer_images": [],
        },
        # q002: real PDF text layer. The ensemble text must not
        # replace it.
        "q002": {
            "question_key": "q002", "source_number": 2, "pages": [101],
            "stem": "What is the capital of France?", "options": {"A": "Paris", "B": "London"},
            "question_images": ["p-101_1.jpg"], "answer_images": [],
        },
        # q003: held by the ensemble. Its Tesseract stem and options
        # must be removed (stem empty), reason kept.
        "q003": {
            "question_key": "q003", "source_number": 3, "pages": [102],
            "stem": "Tesseract stem to remove",
            "options": {"A": "Tesseract opt A", "B": "Tesseract opt B"},
            "question_images": ["p-102_1.jpg"], "answer_images": [],
        },
        # q004: held by the ensemble, but its stem is real PDF text.
        # The stem stays; only OCR text is removed.
        "q004": {
            "question_key": "q004", "source_number": 4, "pages": [103],
            "stem": "What is the capital of France?",
            "options": {"A": "Paris", "B": "London"},
            "question_images": ["p-103_1.jpg"], "answer_images": [],
        },
        # q005: mixed sources. Stem is PDF text (kept), options are
        # Tesseract (replaced by the ensemble).
        "q005": {
            "question_key": "q005", "source_number": 5, "pages": [104],
            "stem": "What is the capital of France?",
            "options": {"A": "Tesseract opt A", "B": "Tesseract opt B"},
            "question_images": ["p-104_1.jpg"], "answer_images": [],
        },
    }
    (out_dir / "extracted" / "split.json").write_text(
        json.dumps(split, indent=1) + "\n", encoding="utf-8")
    ocr = {
        "tesseract": "5.3.4",
        "items": {
            "q001": {"question_key": "q001", "confidence": 80.0, "images": [],
                     "stem_filled_from_ocr": True, "options_filled_from_ocr": True},
            "q002": {"question_key": "q002", "confidence": 90.0, "images": [],
                     "stem_filled_from_ocr": False, "options_filled_from_ocr": False},
            "q003": {"question_key": "q003", "confidence": 80.0, "images": [],
                     "stem_filled_from_ocr": True, "options_filled_from_ocr": True},
            "q004": {"question_key": "q004", "confidence": 90.0, "images": [],
                     "stem_filled_from_ocr": False, "options_filled_from_ocr": False},
            "q005": {"question_key": "q005", "confidence": 85.0, "images": [],
                     "stem_filled_from_ocr": False, "options_filled_from_ocr": True},
        },
    }
    (out_dir / "extracted" / "ocr.json").write_text(
        json.dumps(ocr, indent=1) + "\n", encoding="utf-8")
    return out_dir


def make_ensemble_report(root: Path) -> Path:
    report = {
        "images": 5,
        "held": 2,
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
            {
                "image": "p-103_1.jpg", "image_sha256": "sha103",
                "text": "", "tier": 0, "tier1_agreement": 0.0, "tier2_margin": 0.0,
                "model_confidence": None, "held": True, "hold_reason": "ocr_time_budget",
                "votes": [], "timings": {},
            },
            {
                "image": "p-104_1.jpg", "image_sha256": "sha104",
                "text": "What is the capital of France?\nA. Paris\nB. London",
                "tier": 1, "tier1_agreement": 0.99, "tier2_margin": 1.0,
                "model_confidence": 93.0, "held": False, "hold_reason": "",
                "votes": [], "timings": {},
            },
        ],
    }
    path = root / "ensemble.json"
    path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    return path


def load_split(out_dir: Path) -> dict:
    return json.loads((out_dir / "extracted" / "split.json").read_text(encoding="utf-8"))


class OverlayTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_overlay_replaces_tesseract_text_with_ensemble_text(self):
        # The 0.2.32 blocking gap: Tesseract filled the stem and
        # options, and the overlay kept them. Now the ensemble text
        # must win, and the source fields must say so.
        out_dir = make_out_dir(self.root)
        report_path = make_ensemble_report(self.root)
        result = AEO.apply_ensemble(report_path, out_dir, UPSTREAM)
        split = load_split(out_dir)
        q001 = split["q001"]
        self.assertIn("France", q001["stem"])
        self.assertNotIn("Tesseract", q001["stem"])
        self.assertEqual(q001["options"], {"a": "Paris", "b": "London"})
        self.assertEqual(q001["stem_source"], "ocr_tesseract")
        self.assertEqual(q001["options_source"], "ocr_tesseract")
        self.assertEqual(result["filled_from_ensemble"], 2)
        self.assertEqual(result["kept_text_layer"], 1)

    def test_overlay_keeps_pdf_text_layer(self):
        out_dir = make_out_dir(self.root)
        report_path = make_ensemble_report(self.root)
        AEO.apply_ensemble(report_path, out_dir, UPSTREAM)
        split = load_split(out_dir)
        q002 = split["q002"]
        self.assertEqual(q002["stem"], "What is the capital of France?")
        self.assertEqual(q002["options"], {"A": "Paris", "B": "London"})
        self.assertEqual(q002["stem_source"], "pdf_text")
        self.assertEqual(q002["options_source"], "pdf_text")

    def test_overlay_held_item_loses_ocr_text_keeps_reason(self):
        out_dir = make_out_dir(self.root)
        report_path = make_ensemble_report(self.root)
        result = AEO.apply_ensemble(report_path, out_dir, UPSTREAM)
        split = load_split(out_dir)
        # q003: OCR stem and options removed, stem empty.
        q003 = split["q003"]
        self.assertEqual(q003["stem"], "")
        self.assertEqual(q003["options"], {})
        self.assertEqual(q003["stem_source"], "ocr_tesseract")
        # q004: held, but its stem is real PDF text, so it stays.
        q004 = split["q004"]
        self.assertEqual(q004["stem"], "What is the capital of France?")
        self.assertEqual(q004["options"], {"A": "Paris", "B": "London"})
        self.assertEqual(result["held"], 2)
        self.assertEqual(result["held_reasons"], [
            {"question_id": "q003", "reason": "ocr_no_majority"},
            {"question_id": "q004", "reason": "ocr_time_budget"},
        ])

    def test_overlay_mixed_sources_replace_only_ocr_field(self):
        # q005: stem is PDF text (kept), options are Tesseract
        # (replaced by the ensemble).
        out_dir = make_out_dir(self.root)
        report_path = make_ensemble_report(self.root)
        AEO.apply_ensemble(report_path, out_dir, UPSTREAM)
        split = load_split(out_dir)
        q005 = split["q005"]
        self.assertEqual(q005["stem"], "What is the capital of France?")
        self.assertEqual(q005["options"], {"a": "Paris", "b": "London"})
        self.assertEqual(q005["stem_source"], "pdf_text")
        self.assertEqual(q005["options_source"], "ocr_tesseract")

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
