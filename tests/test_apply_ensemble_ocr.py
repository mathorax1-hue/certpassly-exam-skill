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


def _tesseract_image(fname, words):
    """One ocr.json image entry, as Tesseract wrote it: low word
    confidences and two disagreeing passes."""
    return {
        "file": fname,
        "role": "question",
        "mean_confidence": 60.0,
        "min_confidence": 0.0,
        "word_count": len(words),
        "words": [{"text": w, "conf": c} for w, c in words],
        "passes": {
            "psm6": {"text": " ".join(w for w, _ in words),
                     "mean_confidence": 60.0, "min_confidence": 0.0,
                     "word_count": len(words),
                     "words": [{"text": w, "conf": c} for w, c in words]},
            "psm11": {"text": "different read of the same image",
                      "mean_confidence": 55.0, "min_confidence": 0.0,
                      "word_count": 6,
                      "words": [{"text": "different", "conf": 10.0}]},
        },
        "agree": False,
        "notes": ["OCR passes disagree"],
    }


class PerImageOverlayTests(unittest.TestCase):
    """fid-8 (0.2.36 item 1): the overlay must update the per-image
    OCR data, not just the top-level confidence. The fidelity gate
    reads the per-image words and passes, so Tesseract's low word
    confidences and disagreeing passes stayed even after the
    overlay set the top-level confidence to the ensemble value.
    Fixtures mirror the 7 real AZ-900 run 46200368944 items
    (q001, q004, q002, q003, q005, q006, q007) in shape: image
    names, tier, agreement, confidence and held status are the
    real values; the text is synthetic, no real exam content."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _run_overlay(self, split, ocr_items, results):
        out_dir = self.root / "out" / "TEST-EXAM"
        (out_dir / "extracted").mkdir(parents=True)
        (out_dir / "extracted" / "split.json").write_text(
            json.dumps(split, indent=1) + "\n", encoding="utf-8")
        (out_dir / "extracted" / "ocr.json").write_text(
            json.dumps({"tesseract": "5.3.4", "items": ocr_items},
                       indent=1) + "\n", encoding="utf-8")
        report_path = self.root / "ensemble.json"
        report_path.write_text(
            json.dumps({"results": results}, indent=2) + "\n",
            encoding="utf-8")
        AEO.apply_ensemble(report_path, out_dir, UPSTREAM)
        return json.loads(
            (out_dir / "extracted" / "ocr.json").read_text(
                encoding="utf-8"))

    def test_good_read_replaces_per_image_tesseract_data(self):
        split = {
            "q001": {
                "question_key": "q001", "pages": [591],
                "stem": "Tesseract stem", "options": {},
                "question_images": ["p-591_1.png"],
                "answer_images": ["p-592_1.png"],
            },
        }
        ocr_items = {
            "q001": {
                "question_key": "q001", "confidence": 80.0,
                "stem_filled_from_ocr": True,
                "options_filled_from_ocr": True,
                "images": [
                    _tesseract_image("p-591_1.png",
                                     [("Z", 7.0), ("Azure", 68.5)]),
                    _tesseract_image("p-592_1.png",
                                     [("Government", 59.6)]),
                ],
            },
        }
        results = [
            {"image": "p-591_1.png", "image_sha256": "s591",
             "text": "Answer Options Term one Definition one",
             "tier": 1, "tier1_agreement": 0.9986, "tier2_margin": 1.0,
             "model_confidence": 96.4, "held": False, "hold_reason": "",
             "votes": [], "timings": {}},
            {"image": "p-592_1.png", "image_sha256": "s592",
             "text": "Answer Options Term two Definition two",
             "tier": 1, "tier1_agreement": 0.9972, "tier2_margin": 1.0,
             "model_confidence": 96.7, "held": False, "hold_reason": "",
             "votes": [], "timings": {}},
        ]
        ocr = self._run_overlay(split, ocr_items, results)
        item = ocr["items"]["q001"]
        self.assertEqual(item["confidence"], 96.6)
        for im in item["images"]:
            # No Tesseract word survives: every word is an ensemble
            # word at the model confidence.
            confs = [w["conf"] for w in im["words"]]
            self.assertTrue(all(c >= 96.0 for c in confs), confs)
            self.assertNotIn("Z", [w["text"] for w in im["words"]])
            self.assertEqual(im["mean_confidence"], im["min_confidence"])
            self.assertTrue(im["agree"])
            # One ensemble pass, no disagreeing Tesseract passes.
            self.assertEqual(list(im["passes"].keys()), ["ensemble"])
            self.assertEqual(im["ensemble_source"], "ensemble")
        self.assertTrue(item["agree"])

    def test_held_image_keeps_tesseract_data(self):
        split = {
            "q007": {
                "question_key": "q007", "pages": [605],
                "stem": "Tesseract stem", "options": {},
                "question_images": ["p-605_1.jpg"],
                "answer_images": ["p-606_1.jpg"],
            },
        }
        ocr_items = {
            "q007": {
                "question_key": "q007", "confidence": 70.0,
                "stem_filled_from_ocr": True,
                "options_filled_from_ocr": True,
                "images": [
                    _tesseract_image("p-605_1.jpg", [("Z", 0.0)]),
                    _tesseract_image("p-606_1.jpg", [("Y", 5.0)]),
                ],
            },
        }
        results = [
            {"image": "p-605_1.jpg", "image_sha256": "s605",
             "text": "", "tier": 2, "tier1_agreement": 0.9362,
             "tier2_margin": 0.0, "model_confidence": 96.3,
             "held": True, "hold_reason": "ocr_no_majority",
             "votes": [], "timings": {}},
            {"image": "p-606_1.jpg", "image_sha256": "s606",
             "text": "", "tier": 2, "tier1_agreement": 0.9362,
             "tier2_margin": 0.0, "model_confidence": 96.7,
             "held": True, "hold_reason": "ocr_no_majority",
             "votes": [], "timings": {}},
        ]
        ocr = self._run_overlay(split, ocr_items, results)
        item = ocr["items"]["q007"]
        # Held: the Tesseract words and the disagreeing passes stay,
        # so the fidelity gate still sees the original OCR.
        for im in item["images"]:
            self.assertIn("psm6", im["passes"])
            self.assertFalse(im["agree"])
            self.assertNotIn("ensemble_source", im)

    def test_fidelity_scores_ensemble_after_overlay(self):
        # The proof for item 1: run the upstream fidelity OCR check
        # on the overlaid ocr item. Before the fix it read Tesseract
        # (min 0.0, disagree). After it reads the ensemble.
        sys.path.insert(0, str(UPSTREAM / "scripts"))
        import fidelity
        split = {
            "q004": {
                "question_key": "q004", "pages": [598],
                "stem": "Tesseract stem", "options": {},
                "question_images": ["p-598_1.jpg"],
                "answer_images": ["p-599_1.jpg"],
            },
        }
        ocr_items = {
            "q004": {
                "question_key": "q004", "confidence": 75.0,
                "stem_filled_from_ocr": True,
                "options_filled_from_ocr": True,
                "images": [
                    _tesseract_image("p-598_1.jpg", [("Z", 28.0)]),
                    _tesseract_image("p-599_1.jpg", [("Y", 10.0)]),
                ],
            },
        }
        results = [
            {"image": "p-598_1.jpg", "image_sha256": "s598",
             "text": "Answer Options Term one Definition one",
             "tier": 1, "tier1_agreement": 1.0, "tier2_margin": 1.0,
             "model_confidence": 96.8, "held": False, "hold_reason": "",
             "votes": [], "timings": {}},
            {"image": "p-599_1.jpg", "image_sha256": "s599",
             "text": "Answer Options Term two Definition two",
             "tier": 1, "tier1_agreement": 1.0, "tier2_margin": 1.0,
             "model_confidence": 96.5, "held": False, "hold_reason": "",
             "votes": [], "timings": {}},
        ]
        ocr = self._run_overlay(split, ocr_items, results)
        item = ocr["items"]["q004"]
        cfg = fidelity.load_fidelity_config(UPSTREAM)
        img = fidelity.check_image_ocr(item, cfg)
        self.assertTrue(img["ok"], img.get("reason"))
        self.assertGreaterEqual(img["min_word_confidence"], 96.0)
        self.assertGreaterEqual(img["overall_confidence"], 96.0)
        self.assertTrue(img["agree"])
        # The coverage source bag now uses ensemble words, not
        # Tesseract words.
        words = fidelity.ocr_words_text(item, min_word=90)
        self.assertIn("Term", words)
        self.assertNotIn("Z", words.split())


if __name__ == "__main__":
    unittest.main()
