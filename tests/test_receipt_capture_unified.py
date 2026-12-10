"""One capture format, producer to verifier (t84u MM-16).

The research producer (research_exam_domains.make_receipt) used to
write a different shape from the capture producer
(capture_official_source.receipt_from_bytes), so its receipts could
never pass verify_saved_receipts. These tests prove the two
producers now emit one format that the verifier accepts, and that
an altered byte, a fabricated quote, or a moved span is rejected.

All fixtures are synthetic: a fictional vendor (Acme Cloud) and a
fictional exam (ACM-100). No live fetch, no real exam text.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import capture_official_source as capture

_spec = importlib.util.spec_from_file_location(
    "verify_saved_receipts", ROOT / "scripts" / "verify_saved_receipts.py")
verifier = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(verifier)

_spec2 = importlib.util.spec_from_file_location(
    "research_exam_domains", ROOT / "scripts" / "research_exam_domains.py")
research = importlib.util.module_from_spec(_spec2)
_spec2.loader.exec_module(research)

URL = "https://docs.acmecloud.example/cert/associate/guide"
HOST = ["docs.acmecloud.example"]
BLOB = b"<html><body>Acme Cloud Certified Associate. Domain 1: Cloud Foundations (40%).</body></html>"
QUOTE = "Domain 1: Cloud Foundations"

GUIDE_TEXT = """Acme Cloud Certified Associate
Exam code: ACM-100

Domain 1: Cloud Foundations (40%)
1.1 Describe cloud concepts
1.2 Identify Acme Cloud services
"""
HOSTS = {"hosts": {"acme": ["docs.acmecloud.example",
                            "learn.acmecloud.example"]}}


def _capture_receipt(folder: Path):
    receipt = capture.receipt_from_bytes(URL, BLOB, QUOTE, HOST)
    return capture.save_private_capture(folder, "sample", BLOB, receipt)


class ReceiptCaptureUnifiedTests(unittest.TestCase):
    def test_capture_producer_passes_verifier(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            _capture_receipt(folder)
            report = verifier.verify_receipts(folder, HOST)
            self.assertEqual(report["status"],
                             "stored_source_integrity_consistent_pending_semantic_review")
            self.assertEqual(report["integrity_checked"], 1)
            self.assertEqual(report["error_count"], 0)
            self.assertEqual(len(report["expiry_notes"]), 1)
            self.assertIn("valid until", report["expiry_notes"][0])

    def test_research_producer_passes_verifier(self):
        # The research producer now emits the same format the
        # verifier reads. The mode is the caller's claim; this test
        # asserts format compatibility, not provenance.
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            receipt = research.make_receipt(
                URL, BLOB, "text/html", "downloaded",
                "ACM-100-guide-1", QUOTE)
            self.assertIsNotNone(receipt["quote_span"])
            self.assertEqual(receipt["saved_content_path"], None)
            (folder / "sample.html").write_bytes(BLOB)
            receipt["saved_content_path"] = "sample.html"
            (folder / "sample.source.json").write_text(
                json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
            report = verifier.verify_receipts(folder, HOST)
            self.assertEqual(report["integrity_checked"], 1)
            self.assertEqual(report["error_count"], 0)

    def test_altered_bytes_fail_verifier(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            _capture_receipt(folder)
            (folder / "sample.html").write_text("TAMPERED", encoding="utf-8")
            report = verifier.verify_receipts(folder, HOST)
            self.assertEqual(report["status"], "blocked")
            self.assertTrue(any("SHA-256 mismatch" in e["reason"]
                                for e in report["errors"]))

    def test_fabricated_quote_rejected_at_production(self):
        with self.assertRaises(ValueError):
            capture.receipt_from_bytes(
                URL, BLOB, "A quote that is nowhere in the page", HOST)
        with self.assertRaises(ValueError):
            research.make_receipt(
                URL, BLOB, "text/html", "downloaded",
                "ACM-100-guide-1", "A quote that is nowhere in the page")

    def test_tampered_quote_fails_verifier(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            manifest = _capture_receipt(folder)
            record = json.loads(manifest.read_text())
            record["quote"] = "Acme Cloud Certified Associate"
            manifest.write_text(json.dumps(record), encoding="utf-8")
            report = verifier.verify_receipts(folder, HOST)
            self.assertEqual(report["status"], "blocked")
            self.assertTrue(any("span does not match" in e["reason"]
                                for e in report["errors"]))

    def test_tampered_span_fails_verifier(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            manifest = _capture_receipt(folder)
            record = json.loads(manifest.read_text())
            record["quote_span"] = {"start": 0, "end": 5}
            manifest.write_text(json.dumps(record), encoding="utf-8")
            report = verifier.verify_receipts(folder, HOST)
            self.assertEqual(report["status"], "blocked")
            self.assertTrue(any("span does not match" in e["reason"]
                                for e in report["errors"]))

    def test_expired_receipt_is_noted_not_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            manifest = _capture_receipt(folder)
            record = json.loads(manifest.read_text())
            old = datetime.now(ZoneInfo("Asia/Karachi")) - timedelta(days=100)
            record["captured_at"] = old.isoformat(timespec="seconds")
            record["expires_at"] = (old + timedelta(days=90)).isoformat(
                timespec="seconds")
            manifest.write_text(json.dumps(record), encoding="utf-8")
            report = verifier.verify_receipts(folder, HOST)
            self.assertEqual(report["error_count"], 0)
            self.assertTrue(any("expired on" in note
                                for note in report["expiry_notes"]))

    def test_research_main_saves_guide_bytes(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            guide = tmp_path / "guide.txt"
            guide.write_text(GUIDE_TEXT, encoding="utf-8")
            hosts = tmp_path / "hosts.json"
            hosts.write_text(json.dumps(HOSTS), encoding="utf-8")
            out_dir = tmp_path / "research"
            rc = research.main([
                "--exam", "ACM-100", "--vendor", "acme",
                "--guide-url", URL, "--guide-file", str(guide),
                "--out-dir", str(out_dir), "--hosts-config", str(hosts),
            ])
            self.assertEqual(rc, 0)
            manifest = out_dir / "receipts" / "ACM-100-guide-1.source.json"
            self.assertTrue(manifest.is_file())
            record = json.loads(manifest.read_text())
            saved = record["saved_content_path"]
            self.assertTrue(saved)
            content = out_dir / "receipts" / saved
            self.assertTrue(content.is_file())
            self.assertEqual(
                hashlib.sha256(content.read_bytes()).hexdigest(),
                record["sha256"])


if __name__ == "__main__":
    unittest.main()
