#!/usr/bin/env python3
"""Vendor watch (FULL-PLAN section 18.2): flag official exam page changes.

Reads config/vendor-watch.json, a list of {exam, url, objectives_url}.
Fetches each official page, stores sha256 plus date in the state file,
and appends a report entry only when a sha256 changed. A flag opens a
report entry for Exam; the script never changes the site or the bank.

- Official sources only. No paid API, stdlib only.
- --offline reads page content from a fixture file instead of the
  network (for tests): a JSON object mapping URL to content.
- A fetch failure is recorded as an error, not a change, and the run
  continues with the other exams.

Usage (weekly workflow, written by Exam):
  python scripts/vendor_watch.py --config config/vendor-watch.json \
    --state <raw-exam>/docs/watch/vendor-watch-state.json \
    --report <raw-exam>/docs/watch/vendor-watch-report.md
"""
from __future__ import annotations

import argparse
import hashlib
import json
import sys
import urllib.error
import urllib.request
from datetime import datetime, timezone
from pathlib import Path


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def fetch_url(url: str, timeout: int = 30) -> str:
    req = urllib.request.Request(url, headers={"User-Agent": "CertPassly-vendor-watch/1.0"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        raw = resp.read()
    return raw.decode("utf-8", errors="replace")


def run(config_path: Path, state_path: Path, report_path: Path, offline: bool = False, fixture_file: Path | None = None) -> dict:
    config = load_json(config_path)
    entries = config.get("exams") or config if isinstance(config, dict) else []
    if isinstance(config, list):
        entries = config
    fixtures = {}
    if offline and fixture_file:
        fixtures = load_json(fixture_file) or {}
    state = load_json(state_path) or {}
    if not isinstance(state, dict):
        state = {}
    state.setdefault("exams", {})
    now = utc_now()
    changes: list[dict] = []
    errors: list[dict] = []
    checked = 0
    for entry in entries:
        if not isinstance(entry, dict):
            continue
        exam = str(entry.get("exam") or "").strip()
        url = str(entry.get("url") or "").strip()
        objectives_url = str(entry.get("objectives_url") or "").strip()
        if not exam or not url:
            continue
        checked += 1
        prev = state["exams"].get(exam) or {}
        new_hashes: dict[str, str] = {}
        for label, target in (("url", url), ("objectives_url", objectives_url)):
            if not target:
                continue
            try:
                if offline:
                    content = fixtures.get(target)
                    if content is None:
                        raise ValueError("no fixture for %s" % target)
                else:
                    content = fetch_url(target)
                new_hashes[label] = sha256_text(content)
            except Exception as exc:  # noqa: BLE001 - a fetch failure is data, not a crash
                errors.append({"exam": exam, "url": target, "error": str(exc)[:200]})
                new_hashes[label] = prev.get(label + "_sha256") or ""
        changed_labels = []
        for label in ("url", "objectives_url"):
            key = label + "_sha256"
            old = prev.get(key) or ""
            new = new_hashes.get(label) or ""
            if new and old and old != new:
                changed_labels.append(label)
        record = {
            "exam": exam,
            "url": url,
            "objectives_url": objectives_url,
            "url_sha256": new_hashes.get("url") or prev.get("url_sha256") or "",
            "objectives_url_sha256": new_hashes.get("objectives_url") or prev.get("objectives_url_sha256") or "",
            "checked_at": now,
            "last_changed_at": prev.get("last_changed_at") or "",
        }
        if changed_labels:
            record["last_changed_at"] = now
            changes.append({
                "exam": exam,
                "changed": changed_labels,
                "url": url,
                "objectives_url": objectives_url,
                "checked_at": now,
            })
        state["exams"][exam] = record
    state["updated_at"] = now
    state_path.parent.mkdir(parents=True, exist_ok=True)
    state_path.write_text(json.dumps(state, indent=2) + "\n", encoding="utf-8")
    if changes:
        report_path.parent.mkdir(parents=True, exist_ok=True)
        if not report_path.is_file():
            report_path.write_text("# Vendor watch report\n\nOfficial exam page changes. A flag opens a report entry for Exam. This file never changes the site or the bank.\n", encoding="utf-8")
        with report_path.open("a", encoding="utf-8") as fh:
            for ch in changes:
                fh.write("\n## %s: %s\n\n" % (now, ch["exam"]))
                fh.write("- Changed: %s\n" % ", ".join(ch["changed"]))
                fh.write("- Official page: %s\n" % ch["url"])
                if ch.get("objectives_url"):
                    fh.write("- Objectives: %s\n" % ch["objectives_url"])
                fh.write("- Checked at: %s\n" % ch["checked_at"])
    return {
        "checked": checked,
        "changed": len(changes),
        "changed_exams": [c["exam"] for c in changes],
        "errors": errors,
        "error_count": len(errors),
        "state": str(state_path),
        "report": str(report_path),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--config", type=Path, default=Path(__file__).resolve().parent.parent / "config" / "vendor-watch.json")
    ap.add_argument("--state", required=True, type=Path, help="State file (raw-exam docs/watch/vendor-watch-state.json)")
    ap.add_argument("--report", required=True, type=Path, help="Report file (raw-exam docs/watch/vendor-watch-report.md)")
    ap.add_argument("--offline", action="store_true", help="Read page content from --fixture-file instead of the network")
    ap.add_argument("--fixture-file", type=Path, help="JSON mapping URL to content, for --offline")
    args = ap.parse_args(argv)
    if args.offline and not args.fixture_file:
        ap.error("--offline needs --fixture-file")
    result = run(args.config, args.state, args.report, offline=args.offline, fixture_file=args.fixture_file)
    print(json.dumps({k: v for k, v in result.items() if k not in {"state", "report"}}, indent=2))
    print("state: %s" % result["state"])
    print("report: %s" % result["report"])
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
