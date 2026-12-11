"""Typed receipt-ledger verification tests (t114 M2-07).

verify_ledger validates the per-question receipt ledgers: passage
provenance, stored excerpt digest, claim/decision split, approved
freshness window, and a separate immutable capture digest versus
the excerpt digest. All fixtures are synthetic: a fictional vendor
(Acme Cloud) and a fictional exam (ACM-100). No real receipt
content, no signed URL, and no real ledger row is used here.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from datetime import datetime, timedelta, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
spec = importlib.util.spec_from_file_location(
    "verify_saved_receipts", SCRIPTS / "verify_saved_receipts.py")
mod = importlib.util.module_from_spec(spec)
spec.loader.exec_module(mod)

HOST = ["docs.acmecloud.example"]
URL = ("https://docs.acmecloud.example/cert/associate/guide")
NORM = ("UTF-8, LF line endings, collapse runs of whitespace to one "
        "space, strip leading and trailing space")
NOW = datetime.now(timezone.utc)
PASSAGE = ("Acme Cloud Certified Associate. Domain 1: Cloud Foundations "
           "(40%).")


def _digest(text: str) -> str:
    return hashlib.sha256(" ".join(text.split()).encode("utf-8")).hexdigest()


def _capture_bytes(passage: str) -> bytes:
    return ("<html><body>Acme Cloud Certified Associate. %s</body></html>"
            % passage).encode("utf-8")


def _row(receipt_id="acm-100-domain-1", question_ids=None, passage=PASSAGE,
         supports_claim=True, verbatim_present=True,
         disposition="verified", retrieval_time=None,
         capture_digest=None, passage_digest=None):
    blob = _capture_bytes(passage)
    return {
        "receipt_id": receipt_id,
        "exam_id": "ACM-100",
        "question_ids": question_ids or ["ACM-100-q001"],
        "official_url": URL,
        "source_section": "Domain 1: Cloud Foundations",
        "claim": ("The explanation for ACM-100-q001 states the domain "
                  "weight is 40% and supports keyed option A."),
        "retrieval_time": (retrieval_time or NOW).isoformat(),
        "version_or_hash": "sha256:%s" % (
            capture_digest or hashlib.sha256(blob).hexdigest()),
        "quoted_passage": passage,
        "extraction_locator": "Domain 1; line reference L1 in the live read",
        "byte_normalization": NORM,
        "check_note": "live re-read 11 December 2026",
        "checker": "synthetic checker",
        "disposition": disposition,
        "supports_claim": supports_claim,
        "verbatim_present": verbatim_present,
        "passage_sha256": passage_digest or _digest(passage),
    }


def _ledger(rows):
    return {"exam_id": "ACM-100", "ledger_date": "2026-12-11",
            "source_commit": "synthetic", "receipts": rows,
            "unused_receipts": []}


def _captures_dir(folder, rows):
    folder.mkdir(parents=True, exist_ok=True)
    for row in rows:
        (folder / row["receipt_id"]).write_bytes(
            _capture_bytes(row["quoted_passage"]))
    return folder


class VerifyLedgerTests(unittest.TestCase):
    def test_current_verified_official_passage_passes(self):
        row = _row()
        with tempfile.TemporaryDirectory() as tmp:
            captures = _captures_dir(Path(tmp) / "captures", [row])
            report = mod.verify_ledger(_ledger([row]), HOST,
                                       captures_dir=captures, now=NOW)
        self.assertEqual(report["status"], "verified", report)
        self.assertEqual(report["verified_count"], 1)
        self.assertEqual(report["blocked_question_ids"], [])

    def test_exact_bytes_with_supports_claim_false_blocks(self):
        # The digest is valid and the passage is exact, but the
        # passage does not support the claim. That blocks the
        # associated explanation.
        row = _row(supports_claim=False, disposition="unresolved")
        report = mod.verify_ledger(_ledger([row]), HOST, now=NOW)
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["blocked_question_ids"], ["ACM-100-q001"])
        self.assertTrue(any("supports_claim" in e["reason"]
                            for e in report["errors"]))

    def test_stale_retrieval_blocks(self):
        old = NOW - timedelta(days=100)
        row = _row(retrieval_time=old)
        report = mod.verify_ledger(_ledger([row]), HOST, now=NOW)
        self.assertEqual(report["status"], "blocked")
        self.assertTrue(any("stale" in e["reason"]
                            for e in report["errors"]))

    def test_unsupported_quote_blocks(self):
        # The stored digest is for a different passage.
        row = _row(passage_digest="0" * 64)
        report = mod.verify_ledger(_ledger([row]), HOST, now=NOW)
        self.assertEqual(report["status"], "blocked")
        self.assertTrue(any("digest substitution" in e["reason"]
                            for e in report["errors"]))

    def test_digest_substitution_rejected(self):
        row = _row()
        row["quoted_passage"] = ("Acme Cloud Certified Associate. "
                                 "Domain 1: Cloud Foundations (45%).")
        report = mod.verify_ledger(_ledger([row]), HOST, now=NOW)
        self.assertEqual(report["status"], "blocked")

    def test_unrelated_passage_rejected(self):
        # The capture bytes do not contain the quoted passage.
        row = _row()
        with tempfile.TemporaryDirectory() as tmp:
            captures = Path(tmp) / "captures"
            captures.mkdir()
            (captures / row["receipt_id"]).write_bytes(
                b"<html><body>Unrelated page about billing.</body></html>")
            # The capture digest must still match the supplied bytes.
            row["version_or_hash"] = "sha256:%s" % hashlib.sha256(
                b"<html><body>Unrelated page about billing.</body></html>"
            ).hexdigest()
            report = mod.verify_ledger(_ledger([row]), HOST,
                                       captures_dir=captures, now=NOW)
        self.assertEqual(report["status"], "blocked")
        self.assertTrue(any("unrelated passage" in e["reason"]
                            for e in report["errors"]))

    def test_altered_capture_bytes_rejected(self):
        row = _row()
        with tempfile.TemporaryDirectory() as tmp:
            captures = Path(tmp) / "captures"
            captures.mkdir()
            (captures / row["receipt_id"]).write_bytes(b"tampered bytes")
            report = mod.verify_ledger(_ledger([row]), HOST,
                                       captures_dir=captures, now=NOW)
        self.assertEqual(report["status"], "blocked")
        self.assertTrue(any("altered bytes" in e["reason"]
                            for e in report["errors"]))

    def test_capture_digest_equal_to_excerpt_is_unverified(self):
        # The recorded "capture" digest is the excerpt digest again.
        # It proves the excerpt, not the captured page.
        row = _row(capture_digest=_digest(PASSAGE))
        report = mod.verify_ledger(_ledger([row]), HOST, now=NOW)
        self.assertEqual(report["status"], "capture_unverified")
        self.assertEqual(report["capture_unverified_count"], 1)
        self.assertEqual(report["blocked_question_ids"], ["ACM-100-q001"])

    def test_no_capture_bytes_supplied_is_unverified(self):
        row = _row()
        report = mod.verify_ledger(_ledger([row]), HOST, now=NOW)
        self.assertEqual(report["status"], "capture_unverified")

    def test_non_official_host_blocks(self):
        row = _row()
        row["official_url"] = "https://blog.example.com/acme-guide"
        report = mod.verify_ledger(_ledger([row]), HOST, now=NOW)
        self.assertEqual(report["status"], "blocked")

    def test_missing_locator_blocks(self):
        row = _row()
        row["extraction_locator"] = ""
        report = mod.verify_ledger(_ledger([row]), HOST, now=NOW)
        self.assertEqual(report["status"], "blocked")

    def test_unresolved_disposition_blocks(self):
        row = _row(disposition="unresolved")
        report = mod.verify_ledger(_ledger([row]), HOST, now=NOW)
        self.assertEqual(report["status"], "blocked")

    def test_duplicate_receipt_id_blocks(self):
        rows = [_row(), _row()]
        report = mod.verify_ledger(_ledger(rows), HOST, now=NOW)
        self.assertEqual(report["status"], "blocked")
        self.assertTrue(any("duplicate" in e["reason"]
                            for e in report["errors"]))

    def test_blocked_question_ids_helper(self):
        good = _row(receipt_id="acm-100-good",
                    question_ids=["ACM-100-q001"])
        bad = _row(receipt_id="acm-100-bad",
                   question_ids=["ACM-100-q002", "ACM-100-q003"],
                   supports_claim=False, disposition="unresolved")
        with tempfile.TemporaryDirectory() as tmp:
            captures = _captures_dir(Path(tmp) / "captures", [good, bad])
            report = mod.verify_ledger(_ledger([good, bad]), HOST,
                                       captures_dir=captures, now=NOW)
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(
            mod.blocked_question_ids(report),
            ["ACM-100-q002", "ACM-100-q003"])

    def test_cli_ledger_exit_zero_verified_and_one_blocked(self):
        good = _row()
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            ledger_path = folder / "ledger.json"
            ledger_path.write_text(json.dumps(_ledger([good])),
                                   encoding="utf-8")
            captures = _captures_dir(folder / "captures", [good])
            code = mod.main(["--ledger", str(ledger_path),
                             "--allow-host", "docs.acmecloud.example",
                             "--captures-dir", str(captures)])
            self.assertEqual(code, 0)
            bad = _row(supports_claim=False, disposition="unresolved")
            ledger_path.write_text(json.dumps(_ledger([bad])),
                                   encoding="utf-8")
            code = mod.main(["--ledger", str(ledger_path),
                             "--allow-host", "docs.acmecloud.example"])
            self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
