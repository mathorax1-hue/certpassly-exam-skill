"""Receipt refresh tests (t84u MM-16).

Re-fetching a receipt reports unchanged, changed or unavailable,
plus an expiry note. The fetch function is injected, so no test
touches the network. All fixtures are synthetic: a fictional
vendor (Acme Cloud) and a fictional exam (ACM-100).
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from datetime import datetime, timedelta
from pathlib import Path
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import capture_official_source as capture
import receipt_refresh as refresh

URL = "https://docs.acmecloud.example/cert/associate/guide"
HOST = ["docs.acmecloud.example"]
BLOB = b"<html><body>Acme Cloud Certified Associate. Domain 1: Cloud Foundations (40%).</body></html>"
QUOTE = "Domain 1: Cloud Foundations"


def _receipt(folder: Path):
    receipt = capture.receipt_from_bytes(URL, BLOB, QUOTE, HOST)
    return capture.save_private_capture(folder, "sample", BLOB, receipt)


class ReceiptRefreshTests(unittest.TestCase):
    def test_unchanged_when_live_bytes_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            _receipt(folder)
            report = refresh.refresh_receipts(
                folder, HOST,
                fetch_fn=lambda url, hosts: (BLOB, "text/html", url))
            self.assertEqual(report["unchanged"], 1)
            self.assertEqual(report["changed"], 0)
            self.assertEqual(report["unavailable"], 0)
            self.assertEqual(report["results"][0]["status"], "unchanged")

    def test_changed_when_live_bytes_differ(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            _receipt(folder)
            new_blob = b"<html><body>Acme Cloud Certified Associate. Domain 1: Cloud Foundations (45%).</body></html>"
            report = refresh.refresh_receipts(
                folder, HOST,
                fetch_fn=lambda url, hosts: (new_blob, "text/html", url))
            self.assertEqual(report["changed"], 1)
            self.assertEqual(report["results"][0]["status"], "changed")
            self.assertNotEqual(report["results"][0]["new_sha256"],
                                report["results"][0]["old_sha256"])

    def test_unavailable_when_fetch_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            _receipt(folder)

            def failing_fetch(url, hosts):
                raise ConnectionError("no network in test")

            report = refresh.refresh_receipts(folder, HOST,
                                              fetch_fn=failing_fetch)
            self.assertEqual(report["unavailable"], 1)
            self.assertEqual(report["results"][0]["status"], "unavailable")

    def test_expired_receipt_note(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            manifest = _receipt(folder)
            record = json.loads(manifest.read_text())
            old = datetime.now(ZoneInfo("Asia/Karachi")) - timedelta(days=100)
            record["captured_at"] = old.isoformat(timespec="seconds")
            record["expires_at"] = (old + timedelta(days=90)).isoformat(
                timespec="seconds")
            manifest.write_text(json.dumps(record), encoding="utf-8")
            report = refresh.refresh_receipts(
                folder, HOST,
                fetch_fn=lambda url, hosts: (BLOB, "text/html", url))
            self.assertIn("expired on",
                          report["results"][0]["expiry_note"])

    def test_check_for_change(self):
        result = refresh.check_for_change({"sha256": "0" * 64}, None)
        self.assertEqual(result["status"], "unavailable")
        result = refresh.check_for_change({"sha256": "a" * 64}, b"bytes")
        self.assertEqual(result["status"], "changed")
        import hashlib
        blob = b"same bytes"
        result = refresh.check_for_change(
            {"sha256": hashlib.sha256(blob).hexdigest()}, blob)
        self.assertEqual(result["status"], "unchanged")


if __name__ == "__main__":
    unittest.main()
