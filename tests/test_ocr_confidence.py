"""Tests for ORDER-026 P15 (OCR confidence per page).

Free local OCR confidence is recorded per page. A page below
the config threshold goes to the review pack with a crop. A page
at or above the threshold is not queued for this reason.

Synthetic fixtures only, for a fictional vendor (Acme Cloud,
exam ACM-100). No real exam content, no network, no paid OCR.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import ocr_confidence as oc

SCRIPT = ROOT / "scripts" / "ocr_confidence.py"
VENV = (Path("/home/hatch/workspace/projects/certpassly/"
             "certpassly-exam-skill/.venv/bin/python"))


def _report(*pages):
    return {"exam": "ACM-100", "pages": list(pages)}


class OcrConfidenceTests(unittest.TestCase):
    def test_page_below_threshold_is_in_review_pack_with_crop(self):
        record = oc.build_record(_report(
            {"page": 1, "confidence": 0.95, "image": "p-1.png"},
            {"page": 2, "confidence": 0.71, "image": "p-2.png",
             "crop": {"box": [0.1, 0.2, 0.9, 0.8]}},
            {"page": 3, "confidence": 0.90, "image": "p-3.png"}),
            0.90, exam="ACM-100")
        self.assertEqual(record["threshold"], 0.90)
        self.assertEqual(record["exam"], "ACM-100")
        self.assertEqual(
            [p["page"] for p in record["review_pack"]], [2])
        queued = record["review_pack"][0]
        self.assertEqual(queued["confidence"], 0.71)
        self.assertEqual(queued["image"], "p-2.png")
        self.assertEqual(queued["crop"],
                         {"box": [0.1, 0.2, 0.9, 0.8],
                          "image": "p-2.png"})

    def test_page_at_or_above_threshold_is_not_queued(self):
        record = oc.build_record(_report(
            {"page": 1, "confidence": 0.90, "image": "p-1.png"},
            {"page": 2, "confidence": 0.99, "image": "p-2.png"}),
            0.90)
        self.assertEqual(record["review_pack"], [])
        self.assertEqual(
            [p["queued_for_review"] for p in record["pages"]],
            [False, False])

    def test_confidence_is_recorded_per_page(self):
        record = oc.build_record(_report(
            {"page": 3, "confidence": 0.71, "image": "p-3.png"},
            {"page": 1, "confidence": 0.95, "image": "p-1.png"}),
            0.90)
        self.assertEqual(
            [(p["page"], p["confidence"]) for p in record["pages"]],
            [(1, 0.95), (3, 0.71)])
        self.assertEqual(
            [p["below_threshold"] for p in record["pages"]],
            [False, True])

    def test_page_below_threshold_without_a_crop_gets_full_page_crop(self):
        record = oc.build_record(_report(
            {"page": 1, "confidence": 0.5, "image": "p-1.png"}),
            0.90)
        self.assertEqual(record["review_pack"][0]["crop"],
                         {"box": [0.0, 0.0, 1.0, 1.0],
                          "image": "p-1.png"})
        self.assertEqual(record["pages"][0]["crop"],
                         {"box": [0.0, 0.0, 1.0, 1.0],
                          "image": "p-1.png"})

    def test_percentage_confidence_is_scaled_to_zero_to_one(self):
        record = oc.build_record(_report(
            {"page": 1, "confidence": 71.0, "image": "p-1.png"}),
            0.90)
        self.assertEqual(record["pages"][0]["confidence"], 0.71)
        self.assertTrue(record["pages"][0]["below_threshold"])

    def test_bare_list_report_is_accepted(self):
        record = oc.build_record(
            [{"page": 1, "confidence": 0.4}], 0.90)
        self.assertEqual(len(record["review_pack"]), 1)

    def test_missing_confidence_fails_loudly(self):
        with self.assertRaises(oc.ValidationError):
            oc.build_record(_report({"page": 1, "image": "p-1.png"}),
                            0.90)

    def test_confidence_outside_range_fails_loudly(self):
        with self.assertRaises(oc.ValidationError):
            oc.build_record(
                _report({"page": 1, "confidence": 150}), 0.90)

    def test_threshold_loader_reads_config(self):
        self.assertEqual(
            oc.load_threshold(ROOT / "config" / "ocr_confidence.yaml"),
            0.90)
        self.assertEqual(
            oc.load_threshold("/nonexistent.yaml"), 0.90)

    def test_cli_writes_the_record(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report_path = root / "ocr-report.json"
            report_path.write_text(json.dumps(_report(
                {"page": 1, "confidence": 0.95, "image": "p-1.png"},
                {"page": 2, "confidence": 0.71, "image": "p-2.png",
                 "crop": [0.0, 0.0, 1.0, 0.5]})),
                encoding="utf-8")
            out_path = root / "out" / "confidence.json"
            proc = subprocess.run(
                [str(VENV), str(SCRIPT), "--ocr-report",
                 str(report_path), "--out", str(out_path),
                 "--exam", "ACM-100"],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            record = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(record["threshold"], 0.90)
            self.assertEqual(len(record["review_pack"]), 1)
            self.assertEqual(record["review_pack"][0]["page"], 2)
            self.assertEqual(record["review_pack"][0]["crop"],
                             {"box": [0.0, 0.0, 1.0, 0.5],
                              "image": "p-2.png"})
            summary = json.loads(proc.stdout)
            self.assertEqual(summary["queued_for_review"], 1)

    def test_cli_threshold_overrides_config(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            report_path = root / "ocr-report.json"
            report_path.write_text(json.dumps(_report(
                {"page": 1, "confidence": 0.85, "image": "p-1.png"})),
                encoding="utf-8")
            out_path = root / "confidence.json"
            proc = subprocess.run(
                [str(VENV), str(SCRIPT), "--ocr-report",
                 str(report_path), "--out", str(out_path),
                 "--threshold", "0.80"],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            record = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(record["review_pack"], [])


if __name__ == "__main__":
    unittest.main()
