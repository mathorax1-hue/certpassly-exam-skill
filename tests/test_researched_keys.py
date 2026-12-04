"""Tests for scripts/researched_keys.py.

A researched key is an answer settled by research against official
vendor documentation (source URL + quoted line + confidence), accepted
by the reviewer, and marked "researched, not owner-confirmed". The
loader returns only complete, accepted records; anything else is
skipped, never guessed. All fixtures here are synthetic; no real exam
text or key is used.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

# Load the skill copy by path under a distinct module name. A plain
# `import researched_keys` is hostage to sys.modules: several upstream
# test files load the vendor copy of researched_keys.py under that
# same name, and whichever copy is imported first wins. The vendor
# copy has no researched_status_with_receipt, so the receipt-gate
# tests failed with AttributeError whenever an upstream test file ran
# first. The skill module never imports itself, so a distinct name is
# safe; its lazy `import verify_saved_receipts` still resolves to the
# skill copy through sys.path (no vendor copy exists).
import importlib.util

_spec = importlib.util.spec_from_file_location(
    "researched_keys_skill", ROOT / "scripts" / "researched_keys.py")
RK = importlib.util.module_from_spec(_spec)
sys.modules["researched_keys_skill"] = RK
_spec.loader.exec_module(RK)

import capture_official_source as capture


def _record(key, status="researched, not owner-confirmed",
            typ="yes_no_matrix", sources=None):
    if sources is None:
        sources = [{"statement": 1,
                    "url": "https://learn.example.com/docs/page",
                    "quote": "The official page states the answer."}]
    return {"question_key": "TEST-q001", "key": key, "type": typ,
            "status": status, "sources": sources,
            "confidence": "High"}


class ResearchedKeysTests(unittest.TestCase):
    def _load(self, rows):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "researched-keys.json"
            path.write_text(json.dumps({"exam": "TEST", "keys": rows}),
                            encoding="utf-8")
            return RK.load_researched_keys(None, "TEST", explicit=str(path))

    def test_complete_record_loads(self):
        out = self._load([_record(["yes", "no", "yes"])])
        self.assertEqual(sorted(out), ["q001"])
        self.assertEqual(out["q001"]["key"], ["yes", "no", "yes"])
        self.assertEqual(out["q001"]["status"],
                         "researched, not owner-confirmed")

    def test_needs_owner_status_is_skipped(self):
        out = self._load([_record(["yes", "no", "yes"],
                                  status="needs owner")])
        self.assertEqual(out, {})

    def test_missing_sources_are_skipped(self):
        out = self._load([_record(["yes", "no", "yes"], sources=[])])
        self.assertEqual(out, {})

    def test_source_without_quote_is_skipped(self):
        bad = [{"statement": 1,
                "url": "https://learn.example.com/docs/page",
                "quote": ""}]
        out = self._load([_record(["yes", "no", "yes"], sources=bad)])
        self.assertEqual(out, {})

    def test_source_without_url_is_skipped(self):
        bad = [{"statement": 1, "url": "",
                "quote": "The official page states the answer."}]
        out = self._load([_record(["yes", "no", "yes"], sources=bad)])
        self.assertEqual(out, {})

    def test_non_yes_no_type_is_skipped(self):
        out = self._load([_record(["yes", "no", "yes"],
                                  typ="single_choice")])
        self.assertEqual(out, {})

    def test_non_yes_no_key_value_is_skipped(self):
        out = self._load([_record(["yes", "maybe", "yes"])])
        self.assertEqual(out, {})

    def test_empty_key_is_skipped(self):
        out = self._load([_record([])])
        self.assertEqual(out, {})

    def test_incomplete_records_are_skipped_but_complete_kept(self):
        rows = [_record(["yes", "no", "yes"]),
                _record(["no", "no", "yes"], status="needs owner"),
                _record(["yes", "yes", "yes"], sources=[])]
        rows[0]["question_key"] = "TEST-q001"
        rows[1]["question_key"] = "TEST-q002"
        rows[2]["question_key"] = "TEST-q003"
        out = self._load(rows)
        self.assertEqual(sorted(out), ["q001"])

    def test_missing_file_loads_empty(self):
        self.assertEqual(RK.load_researched_keys(None, "TEST",
                                                  explicit="/no/such/file.json"),
                         {})

    def test_long_form_key_is_normalized_to_split_key(self):
        # The overlay may write "TEST-q001"; the loader keys it by
        # the split key "q001", matching the owner-corrections
        # convention, so the export finds it.
        row = _record(["yes", "no", "yes"])
        row["question_key"] = "TEST-q001"
        out = self._load([row])
        self.assertEqual(sorted(out), ["q001"])

    def test_docs_candidate_path_is_found(self):
        # The overlay lives under docs/ in raw-exam (pushes there may
        # only add files under docs/); the loader finds
        # docs/musi/researched-keys/<exam>.json without an explicit path.
        row = _record(["yes", "no", "yes"])
        row["question_key"] = "TEST-q001"
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "docs" / "musi" / "researched-keys" / "TEST.json"
            path.parent.mkdir(parents=True)
            path.write_text(json.dumps({"exam": "TEST", "keys": [row]}),
                            encoding="utf-8")
            self.assertEqual(RK.find_researched_keys_path(tmp, "TEST"),
                             str(path))
            out = RK.load_researched_keys(tmp, "TEST")
            self.assertEqual(sorted(out), ["q001"])


class HttpsSchemeTests(unittest.TestCase):
    """ORDER-009 Phase A item 7: plain http on an official host must
    not be researched_official. HTTPS only. All fixtures synthetic."""

    def test_https_official_hosts_are_official(self):
        for host in ("learn.microsoft.com", "azure.microsoft.com"):
            srcs = [{"url": "https://%s/en-us/x" % host, "quote": "q"}]
            self.assertEqual(RK.researched_status(srcs, "Microsoft"),
                             "researched_official", host)

    def test_http_on_official_host_is_unverified(self):
        for host in ("learn.microsoft.com", "azure.microsoft.com"):
            srcs = [{"url": "http://%s/en-us/x" % host, "quote": "q"}]
            self.assertEqual(RK.researched_status(srcs, "Microsoft"),
                             "researched_unverified", host)

    def test_http_on_one_source_poisoning_a_https_row_is_unverified(self):
        srcs = [{"url": "https://learn.microsoft.com/en-us/x", "quote": "q"},
                {"url": "http://azure.microsoft.com/en-us/x", "quote": "q"}]
        self.assertEqual(RK.researched_status(srcs, "Microsoft"),
                         "researched_unverified")

    def test_url_without_scheme_is_unverified(self):
        srcs = [{"url": "learn.microsoft.com/en-us/x", "quote": "q"}]
        self.assertEqual(RK.researched_status(srcs, "Microsoft"),
                         "researched_unverified")

    def test_spoof_hosts_are_unverified(self):
        for host in ("notmicrosoft.com", "evilazure.com",
                     "techcommunity.microsoft.com", "portal.azure.com"):
            srcs = [{"url": "https://%s/en-us/x" % host, "quote": "q"}]
            self.assertEqual(RK.researched_status(srcs, "Microsoft"),
                             "researched_unverified", host)

    def test_http_spoof_hosts_are_unverified(self):
        for host in ("notmicrosoft.com", "evilazure.com"):
            srcs = [{"url": "http://%s/en-us/x" % host, "quote": "q"}]
            self.assertEqual(RK.researched_status(srcs, "Microsoft"),
                             "researched_unverified", host)

    def test_uppercase_scheme_and_host_are_official(self):
        srcs = [{"url": "HTTPS://LEARN.MICROSOFT.COM/en-us/x", "quote": "q"}]
        self.assertEqual(RK.researched_status(srcs, "Microsoft"),
                         "researched_official")


RECEIPT_URL = "https://learn.microsoft.com/synthetic"
RECEIPT_QUOTE = "Synthetic proof quote"
RECEIPT_BLOB = b"<html><body>Synthetic proof quote</body></html>"
RECEIPT_HOSTS = ["learn.microsoft.com"]


def _make_receipt(folder, url=RECEIPT_URL, quote=RECEIPT_QUOTE,
                  blob=RECEIPT_BLOB, hosts=RECEIPT_HOSTS, ident="sample"):
    """Write one synthetic saved receipt plus its saved page bytes."""
    receipt = capture.receipt_from_bytes(url, blob, quote, hosts,
                                         mode="downloaded")
    return capture.save_private_capture(Path(folder), ident, blob, receipt)


class ReceiptGateTests(unittest.TestCase):
    """ORDER-009 Research item 5: a key is researched_official only
    when a saved official receipt supports it. All fixtures synthetic;
    no real exam text or key is used."""

    def _sources(self, url=RECEIPT_URL, quote=RECEIPT_QUOTE):
        return [{"url": url, "quote": quote}]

    def _load(self, rows, receipts_dir, vendor="Microsoft"):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "researched-keys.json"
            path.write_text(json.dumps({"exam": "TEST", "keys": rows}),
                            encoding="utf-8")
            return RK.load_researched_keys(None, "TEST", explicit=str(path),
                                           receipts_dir=receipts_dir,
                                           vendor=vendor)

    def test_key_with_supporting_receipt_is_official(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "receipts"
            folder.mkdir()
            _make_receipt(folder)
            srcs = self._sources()
            self.assertEqual(
                RK.researched_status_with_receipt(srcs, "Microsoft", folder),
                "researched_official")
            out = self._load([_record(["yes", "no", "yes"], sources=srcs)],
                             folder)
            self.assertEqual(out["q001"]["site_status"], "researched_official")
            self.assertTrue(out["q001"]["_receipt_supported"])

    def test_key_with_no_receipt_is_unverified(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "receipts"
            folder.mkdir()
            srcs = self._sources()
            self.assertEqual(
                RK.researched_status_with_receipt(srcs, "Microsoft", folder),
                "researched_unverified")
            out = self._load([_record(["yes", "no", "yes"], sources=srcs)],
                             folder)
            self.assertEqual(out["q001"]["site_status"], "researched_unverified")
            self.assertFalse(out["q001"]["_receipt_supported"])

    def test_key_with_no_receipts_dir_is_unverified(self):
        srcs = self._sources()
        self.assertEqual(
            RK.researched_status_with_receipt(srcs, "Microsoft", None),
            "researched_unverified")

    def test_key_with_tampered_receipt_quote_is_unverified(self):
        # The receipt quote was changed after saving, so it does not
        # occur in the saved bytes. verify_saved_receipts rejects it.
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "receipts"
            folder.mkdir()
            receipt_path = _make_receipt(folder)
            data = json.loads(receipt_path.read_text(encoding="utf-8"))
            data["quote"] = "Quote not in bytes"
            receipt_path.write_text(json.dumps(data), encoding="utf-8")
            self.assertEqual(
                RK.researched_status_with_receipt(self._sources(), "Microsoft",
                                                  folder),
                "researched_unverified")

    def test_key_with_row_quote_not_matching_receipt_is_unverified(self):
        # The receipt supports its own quote, not a different line the
        # row names. The row quote has no supporting receipt.
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "receipts"
            folder.mkdir()
            _make_receipt(folder)
            srcs = self._sources(quote="A different line")
            self.assertEqual(
                RK.researched_status_with_receipt(srcs, "Microsoft", folder),
                "researched_unverified")

    def test_key_with_non_official_host_receipt_is_unverified(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "receipts"
            folder.mkdir()
            forum_url = "https://example-forum.com/synthetic"
            _make_receipt(folder, url=forum_url,
                          hosts=["example-forum.com"])
            srcs = self._sources(url=forum_url)
            self.assertEqual(
                RK.researched_status_with_receipt(srcs, "Microsoft", folder),
                "researched_unverified")

    def test_key_with_tampered_saved_bytes_is_unverified(self):
        # The saved page bytes were changed after saving, so the sha256
        # no longer matches. verify_saved_receipts rejects it.
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "receipts"
            folder.mkdir()
            _make_receipt(folder)
            (folder / "sample.html").write_text("TAMPERED", encoding="utf-8")
            self.assertEqual(
                RK.researched_status_with_receipt(self._sources(), "Microsoft",
                                                  folder),
                "researched_unverified")

    def test_key_with_http_receipt_url_is_unverified(self):
        # A receipt for a plain http URL never supports official
        # status, even on an official host.
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "receipts"
            folder.mkdir()
            srcs = self._sources(url="http://learn.microsoft.com/synthetic")
            self.assertEqual(
                RK.researched_status_with_receipt(srcs, "Microsoft", folder),
                "researched_unverified")

    def test_load_without_receipts_dir_sets_no_site_status(self):
        # Backward compatible: callers that do not grade receipts get
        # the same records as before, with no site_status added.
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "researched-keys.json"
            path.write_text(json.dumps(
                {"exam": "TEST",
                 "keys": [_record(["yes", "no", "yes"])]}), encoding="utf-8")
            loaded = RK.load_researched_keys(None, "TEST", explicit=str(path))
        self.assertEqual(sorted(loaded), ["q001"])
        self.assertNotIn("site_status", loaded["q001"])


if __name__ == "__main__":
    unittest.main()
