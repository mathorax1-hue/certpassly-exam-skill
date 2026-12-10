#!/usr/bin/env python3
"""Verify saved official-page receipts against exact local bytes, without network.

This script verifies *archive integrity and quote occurrence*, not whether
the vendor actually authored the bytes, whether the quote supports an
option, or whether human review happened. Run on private snapshots only.

Stable reusable helper: verify_receipts(folder, allowed_hosts). Another
script (for example researched_keys.py) may import verify_receipts and use
its returned report; the function name and the report shape are stable.
Do not rename it. The helper checks the saved bytes, the sha256, the
official host, and that the quote occurs in the saved text. It does NOT
decide whether the quote supports an answer. A non-official host fails.
Community blogs, dump sites and third-party practice sites are not
sources. A saved receipt is not an answer approval.

CLI: exit 0 when every receipt verifies, exit 1 with a per-receipt failure
list (the "errors" list in the report) otherwise.

Owner rule t436u (skill 0.2.78): this script is unchanged as a
verifier; it only reports errors and never decides what happens
to a dependent item. The outcome for a dependent item changed
from held to ready with flag, and that change lives in the
runner (run_three_phase.py _read_receipt_holds) and the
ready-flags sidecar (write_ready_flags.py): only items and facts
that depend on a failed receipt are flagged, with the reason
strings unchanged ("receipt_unverified: <receipt_id>" and
"fact_receipt_unverified: <receipt_id>"). The run still fails
only for a builder fault: the verifier crashing, or the receipts
dir missing entirely. A failed receipt never fails the run.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from capture_official_source import validate_url, normalized_text, MAX_BYTES
from capture_official_source import normalize_quote, quote_in_text, VALIDITY_DAYS
from datetime import timedelta

SHA = re.compile(r"^[a-f0-9]{64}$")
CONTENT_TYPES = ("text/html", "text/plain", "application/pdf")


def expiry_note(record: dict, now: datetime | None = None) -> str:
    """Freshness note for one receipt record, never a block.

    A receipt is fresh for its validity_days (90 by default) from
    captured_at. After that it is stale and needs re-verification
    before it supports a new shipping decision. The note is
    reported; it does not fail verification, because expiry is a
    freshness fact, not an integrity failure.
    """
    moment = now or datetime.now()
    captured = record.get("captured_at") or record.get("captured_at_utc")
    try:
        parsed = datetime.fromisoformat(str(captured)) if captured else None
    except ValueError:
        parsed = None
    expires = record.get("expires_at")
    try:
        expiry = datetime.fromisoformat(str(expires)) if expires else None
    except ValueError:
        expiry = None
    if expiry is None and parsed is not None:
        days = record.get("validity_days")
        try:
            days = int(days)
        except (TypeError, ValueError):
            days = VALIDITY_DAYS
        expiry = parsed + timedelta(days=days)
    if expiry is None:
        return "no expiry recorded"
    if moment.tzinfo is None and expiry.tzinfo is not None:
        moment = moment.replace(tzinfo=expiry.tzinfo)
    if moment > expiry:
        return "expired on %s; re-verify before use" % expiry.date().isoformat()
    return "valid until %s" % expiry.date().isoformat()


def verify_receipts(folder: Path, allowed_hosts: list[str]) -> dict:
    errors = []
    entries = []
    expiry_notes = []
    receipts = sorted(folder.glob("*.source.json"))
    if not receipts:
        errors.append({"file": str(folder), "reason": "no source receipts found"})
    for receipt_path in receipts:
        try:
            if receipt_path.is_symlink():
                raise ValueError("symlink receipt forbidden")
            record = json.loads(receipt_path.read_text(encoding="utf-8"))
            if not isinstance(record, dict):
                raise ValueError("receipt must be an object")
            url = validate_url(record["source_url"], allowed_hosts)
            name = record.get("saved_content_path")
            if (not isinstance(name, str) or not name or name in (".", "..") or
                    "/" in name or "\\" in name or name.startswith(".")):
                raise ValueError("invalid saved content filename")
            saved = folder / name
            if not saved.is_file() or saved.is_symlink():
                raise ValueError("missing or unsafe saved source")
            blob = saved.read_bytes()
            if not blob or len(blob) > MAX_BYTES:
                raise ValueError("saved source missing or oversized")
            digest = record.get("sha256")
            if not isinstance(digest, str) or not SHA.fullmatch(digest):
                raise ValueError("invalid receipt SHA-256")
            if hashlib.sha256(blob).hexdigest() != digest:
                raise ValueError("saved source SHA-256 mismatch")
            if len(blob) != record.get("bytes"):
                raise ValueError("saved source length mismatch")
            content_type = record.get("content_type")
            if content_type not in CONTENT_TYPES:
                raise ValueError("unsupported source content type")
            quote = record.get("quote")
            text = normalized_text(blob, content_type)
            # ORDER-012 item 3 (p039): the quote check is the shared
            # quote_in_text rule (whitespace-collapsed, lowercased),
            # the same comparison answer_research._receipt_supports
            # makes, so a quote differing only in case or spacing
            # gets the same verdict in both paths. The quote must
            # still occur in the saved text; only the case/spacing
            # tolerance is shared. normalize_quote is re-exported
            # here for researched_keys.py, which keys verified
            # receipts by the same normal form.
            if (not isinstance(quote, str) or not quote.strip() or len(quote) > 250 or
                    not quote_in_text(quote, text)):
                raise ValueError("proof quote absent from saved source")
            # t84u MM-16: when the receipt records an exact source
            # span, the quote must sit at that span in the saved
            # text, not merely occur somewhere in it. A quote that
            # was moved or cut fails even when its words still occur
            # elsewhere. Receipts without a span keep the older
            # occurrence check above.
            span = record.get("quote_span")
            if span is not None:
                if (not isinstance(span, dict)
                        or not isinstance(span.get("start"), int)
                        or not isinstance(span.get("end"), int)):
                    raise ValueError("invalid recorded quote span")
                lowered = normalize_quote(text)
                want = normalize_quote(quote)
                if (span["start"] < 0 or span["end"] > len(lowered)
                        or lowered[span["start"]:span["end"]] != want):
                    raise ValueError("recorded quote span does not match saved source")
            when = record.get("captured_at") or record.get("captured_at_utc")
            if not isinstance(when, str):
                raise ValueError("source capture timestamp missing")
            parsed = datetime.fromisoformat(when)
            if parsed.utcoffset() is None:
                raise ValueError("source capture timezone missing")
            if record.get("capture_mode") != "downloaded":
                raise ValueError("offline/unverified source origin cannot satisfy full download provenance")
            entries.append({"receipt": receipt_path.name, "source_file": saved.name,
                            "source_url": url, "sha256": digest, "status": "bytes_and_quote_match"})
            expiry_notes.append("%s: %s" % (receipt_path.name, expiry_note(record)))
        except (KeyError, ValueError, OSError, TypeError, json.JSONDecodeError) as exc:
            errors.append({"file": receipt_path.name, "reason": str(exc)})
    return {
        "status": "blocked" if errors else "stored_source_integrity_consistent_pending_semantic_review",
        "receipt_count": len(receipts),
        "integrity_checked": len(entries),
        "entries": entries,
        "errors": errors,
        "error_count": len(errors),
        "expiry_notes": expiry_notes,
        "answer_correctness_verified": False,
        "human_review_approved": False,
        "release_approved": False,
        "note": "Offline integrity of receipts only; it does not authenticate remote vendor authorship or option truth.",
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--private-dir", required=True, type=Path)
    p.add_argument("--allow-host", action="append", required=True)
    p.add_argument("--private-report", type=Path)
    a = p.parse_args(argv)
    report = verify_receipts(a.private_dir, a.allow_host)
    if a.private_report:
        a.private_report.parent.mkdir(parents=True, exist_ok=True)
        a.private_report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 1 if report["status"] == "blocked" else 0


if __name__ == "__main__":
    sys.exit(main())
