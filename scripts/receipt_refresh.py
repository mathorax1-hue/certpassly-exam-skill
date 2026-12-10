#!/usr/bin/env python3
"""Re-fetch saved official receipts and report change and expiry.

A receipt proves what a source said on the day it was captured.
It does not prove the source still says it. This tool re-fetches
each receipt's official URL, compares the new bytes with the
recorded sha256, and reports one of three states per receipt:

- unchanged: the live bytes hash to the recorded sha256.
- changed: the live bytes differ; the receipt no longer proves the
  current page, and anything that depends on it needs review.
- unavailable: the fetch failed (network, redirect to a
  non-official host, oversize, or an HTTP error); the receipt is
  not disproved, but its freshness cannot be confirmed.

It also records an expiry note per receipt: a receipt is fresh for
its validity_days (90 by default) from captured_at, and stale
after that. Expiry is a note, never a verdict on its own; a stale
receipt needs re-verification before it supports a new shipping
decision.

The fetch function is injectable so tests can run without a
network. The default fetcher is capture_official_source.download,
which only follows redirects to official hosts. No receipt is
rewritten and no saved bytes are changed; the report is written
next to the receipts (or to --report). Official hosts only: a
receipt whose URL is not on an allowed host is reported
unavailable, never fetched.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
from datetime import datetime
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from capture_official_source import download, validate_url, VALIDITY_DAYS
from verify_saved_receipts import expiry_note


def check_for_change(receipt: dict, new_blob: bytes | None) -> dict:
    """Compare freshly fetched bytes with a recorded receipt.

    new_blob is None when the fetch failed. Returns status
    "unchanged", "changed" or "unavailable", with the old and new
    sha256 when both are known.
    """
    old = receipt.get("sha256")
    if new_blob is None:
        return {"status": "unavailable", "old_sha256": old,
                "new_sha256": None}
    new = hashlib.sha256(new_blob).hexdigest()
    return {"status": "unchanged" if new == old else "changed",
            "old_sha256": old, "new_sha256": new}


def refresh_receipts(folder: Path, allowed_hosts: list[str],
                     fetch_fn=None) -> dict:
    """Refresh every receipt manifest in a folder.

    fetch_fn(url, allowed_hosts) returns (blob, content_type,
    final_url) and raises on failure. When None, the default
    official-only downloader is used. Returns the refresh report;
    nothing in the folder is changed.
    """
    fetch = fetch_fn or download
    results = []
    for receipt_path in sorted(folder.glob("*.source.json")):
        try:
            record = json.loads(receipt_path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            results.append({"receipt": receipt_path.name,
                            "status": "unavailable",
                            "reason": "receipt unreadable: %s" % exc,
                            "expiry_note": "no expiry recorded"})
            continue
        if not isinstance(record, dict):
            results.append({"receipt": receipt_path.name,
                            "status": "unavailable",
                            "reason": "receipt must be an object",
                            "expiry_note": "no expiry recorded"})
            continue
        note = expiry_note(record)
        try:
            url = validate_url(record.get("source_url", ""), allowed_hosts)
        except ValueError as exc:
            results.append({"receipt": receipt_path.name,
                            "status": "unavailable",
                            "reason": "URL is not an official source: %s" % exc,
                            "expiry_note": note})
            continue
        try:
            blob, _content_type, _final_url = fetch(url, allowed_hosts)
        except Exception as exc:
            results.append({"receipt": receipt_path.name,
                            "source_url": url, "status": "unavailable",
                            "reason": "fetch failed: %s" % exc,
                            "expiry_note": note})
            continue
        change = check_for_change(record, blob)
        results.append({"receipt": receipt_path.name,
                        "source_url": url, "status": change["status"],
                        "old_sha256": change["old_sha256"],
                        "new_sha256": change["new_sha256"],
                        "expiry_note": note})
    counts = {"unchanged": 0, "changed": 0, "unavailable": 0}
    for row in results:
        counts[row["status"]] += 1
    return {
        "schema_version": 1,
        "checked_at": datetime.now().isoformat(timespec="seconds"),
        "receipt_count": len(results),
        "unchanged": counts["unchanged"],
        "changed": counts["changed"],
        "unavailable": counts["unavailable"],
        "results": results,
        "note": "A changed receipt no longer proves the current page. "
                "An unavailable receipt is not disproved. A stale "
                "receipt needs re-verification before it supports a "
                "new shipping decision.",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--receipts-dir", required=True, type=Path,
                    help="folder holding *.source.json receipt manifests")
    ap.add_argument("--allow-host", action="append", required=True,
                    help="exact official hostname, repeatable")
    ap.add_argument("--report", type=Path, default=None,
                    help="where to write the refresh report JSON "
                    "(default: <receipts-dir>/refresh-report.json)")
    args = ap.parse_args(argv)
    if not args.receipts_dir.is_dir():
        print("FAIL: receipts directory does not exist: %s"
              % args.receipts_dir, file=sys.stderr)
        return 2
    report = refresh_receipts(args.receipts_dir, args.allow_host)
    out = args.report or (args.receipts_dir / "refresh-report.json")
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("receipts=%d unchanged=%d changed=%d unavailable=%d"
          % (report["receipt_count"], report["unchanged"],
             report["changed"], report["unavailable"]))
    print("report: %s" % out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
