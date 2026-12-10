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

t114 MM-16: the refresh report is filed add-only. The default
report name carries the checked_at timestamp
(refresh-report-<YYYYMMDDTHHMMSS>.json), so each run files a new
report and never overwrites or deletes an earlier one. An explicit
--report path is the caller's choice and is written as given.
--require-verified is the required verification mode for the
acceptance caller: it returns nonzero unless every needed receipt
is unchanged. A receipt counted unavailable (fetch failed,
non-official host, or unreadable manifest) is not refreshed proof
and must not exit 0 as if it were; neither is a changed receipt,
a missing receipt set, or an empty receipts folder.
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


def refresh_report_path(receipts_dir: Path, checked_at: str) -> Path:
    """Add-only report path for one refresh run.

    The checked_at timestamp is part of the name, so each run
    files a new report and never overwrites an earlier one. When
    the timestamped name already exists (two runs in one second),
    a counter suffix is added.
    """
    stamp = "".join(ch for ch in checked_at if ch.isdigit())
    base = receipts_dir / ("refresh-report-%s.json" % stamp)
    if not base.exists():
        return base
    suffix = 1
    while True:
        candidate = receipts_dir / ("refresh-report-%s-%d.json"
                                    % (stamp, suffix))
        if not candidate.exists():
            return candidate
        suffix += 1


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--receipts-dir", required=True, type=Path,
                    help="folder holding *.source.json receipt manifests")
    ap.add_argument("--allow-host", action="append", required=True,
                    help="exact official hostname, repeatable")
    ap.add_argument("--report", type=Path, default=None,
                    help="where to write the refresh report JSON "
                    "(default: a new timestamped refresh-report file "
                    "in <receipts-dir>, add-only)")
    ap.add_argument("--require-verified", action="store_true",
                    help="required verification mode: exit nonzero "
                    "unless every receipt is unchanged (a changed, "
                    "unavailable or missing receipt is not refreshed "
                    "proof)")
    args = ap.parse_args(argv)
    if not args.receipts_dir.is_dir():
        print("FAIL: receipts directory does not exist: %s"
              % args.receipts_dir, file=sys.stderr)
        return 2
    report = refresh_receipts(args.receipts_dir, args.allow_host)
    out = args.report or refresh_report_path(args.receipts_dir,
                                            report["checked_at"])
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("receipts=%d unchanged=%d changed=%d unavailable=%d"
          % (report["receipt_count"], report["unchanged"],
             report["changed"], report["unavailable"]))
    print("report: %s" % out)
    if args.require_verified:
        if report["receipt_count"] == 0:
            print("FAIL: --require-verified: no receipts to verify",
                  file=sys.stderr)
            return 1
        if report["changed"] or report["unavailable"]:
            print("FAIL: --require-verified: %d changed, %d unavailable; "
                  "not refreshed proof"
                  % (report["changed"], report["unavailable"]),
                  file=sys.stderr)
            return 1
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
