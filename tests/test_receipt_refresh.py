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

    def _run_main(self, folder, fetch_fn, require_verified=False):
        import receipt_refresh as _refresh
        argv = ["--receipts-dir", str(folder), "--allow-host",
                "docs.acmecloud.example"]
        if require_verified:
            argv.append("--require-verified")
        # main() uses the module-level downloader; patch it through
        # the module attribute refresh_receipts reads.
        real = _refresh.download
        _refresh.download = lambda url, hosts: fetch_fn(url, hosts)
        try:
            return _refresh.main(argv)
        finally:
            _refresh.download = real

    def test_require_verified_exits_zero_when_all_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            _receipt(folder)
            code = self._run_main(
                folder, lambda url, hosts: (BLOB, "text/html", url),
                require_verified=True)
            self.assertEqual(code, 0)

    def test_require_verified_exits_one_when_changed(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            _receipt(folder)
            new_blob = b"<html><body>Changed page.</body></html>"
            code = self._run_main(
                folder, lambda url, hosts: (new_blob, "text/html", url),
                require_verified=True)
            self.assertEqual(code, 1)

    def test_require_verified_exits_one_when_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            _receipt(folder)

            def failing_fetch(url, hosts):
                raise ConnectionError("no network in test")

            # An unavailable receipt counted as unavailable must NOT
            # exit 0 as refreshed proof.
            code = self._run_main(folder, failing_fetch,
                                  require_verified=True)
            self.assertEqual(code, 1)

    def test_require_verified_exits_one_when_no_receipts(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            code = self._run_main(
                folder, lambda url, hosts: (BLOB, "text/html", url),
                require_verified=True)
            self.assertEqual(code, 1)

    def test_default_report_is_timestamped_and_add_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            _receipt(folder)
            before = {p.name: p.read_bytes()
                      for p in folder.iterdir() if p.is_file()}
            code1 = self._run_main(
                folder, lambda url, hosts: (BLOB, "text/html", url))
            code2 = self._run_main(
                folder, lambda url, hosts: (BLOB, "text/html", url))
            self.assertEqual(code1, 0)
            self.assertEqual(code2, 0)
            reports = sorted(p for p in folder.iterdir()
                             if p.name.startswith("refresh-report-"))
            # Two runs file two distinct reports; neither overwrites
            # the other, and no receipt file changed.
            self.assertEqual(len(reports), 2)
            self.assertNotEqual(reports[0].name, reports[1].name)
            first_bytes = reports[0].read_bytes()
            code3 = self._run_main(
                folder, lambda url, hosts: (BLOB, "text/html", url))
            self.assertEqual(code3, 0)
            self.assertEqual(reports[0].read_bytes(), first_bytes)
            for name, blob in before.items():
                self.assertEqual((folder / name).read_bytes(), blob)


if __name__ == "__main__":
    unittest.main()
