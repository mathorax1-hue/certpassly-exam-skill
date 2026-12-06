#!/usr/bin/env python3
"""Retired and new exam watch (FULL-PLAN section 21.6, P16).

Compares stored exam facts against fetched official vendor page
snapshots and writes a diff report. This builds on the vendor watch
in scripts/vendor_watch.py and config/vendor-watch.json: the weekly
workflow fetches the official pages and stores one snapshot file per
exam; this script does the comparison only and never fetches the
network in tests.

Snapshot files live in a directory, one JSON file per exam, named
<EXAM>.json, with this shape:

  {"exam": "ACM-100", "content": "page text", "facts": {"name": "..."},
   "retired": false}

The stored facts file is JSON with this shape:

  {"exams": [{"exam": "ACM-100", "vendor": "Acme Cloud",
              "url": "https://example.invalid/acm-100",
              "sha256": "<sha256 of normalized page text>",
              "status": "active", "held": false,
              "facts": {"name": "...", "level": "..."}}]}

Rules, from the plan:

- An unchanged official page produces no diff.
- A changed sha or a changed fact opens a diff report entry.
- A retired exam is marked retired and held. It is never deleted,
  never public, and never sent to the site. It stays in the stored
  facts and in the repo.
- A snapshot for an exam that is not in the stored facts is listed
  as a new exam. It is never auto-added; the owner decides.
- A missing snapshot is listed as missing. It is never treated as
  a retirement, because a fetch failure is not proof of anything.

Usage:
  python scripts/retired_watch.py --facts <facts.json> \\
      --pages <dir of snapshots> --out <diff report.json>

Official sources only. The script itself never fetches a page;
Exam runs the fetch step on a schedule. No schedule is added here
and .github is never edited by this script.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

WS_RE = re.compile(r"\s+")


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def normalize_text(text: str) -> str:
    """Collapse whitespace so layout noise never counts as a change."""
    return WS_RE.sub(" ", str(text or "")).strip()


def sha256_text(text: str) -> str:
    return hashlib.sha256(normalize_text(text).encode("utf-8")).hexdigest()


def public_exams(facts_data: dict) -> list[str]:
    """Exam codes that may appear in a public export.

    Retired exams and held exams are excluded. Everything else is
    active. This is the only list a public export may use.
    """
    codes: list[str] = []
    if not isinstance(facts_data, dict):
        return codes
    for row in facts_data.get("exams") or []:
        if not isinstance(row, dict):
            continue
        code = str(row.get("exam") or "").strip()
        if not code:
            continue
        if str(row.get("status") or "active").strip().lower() == "retired":
            continue
        if row.get("held") is True:
            continue
        codes.append(code)
    return sorted(codes)


def check(facts_data: dict, pages_dir: Path) -> dict:
    """Compare stored facts against the snapshot directory.

    Returns the diff report dict. Nothing is deleted and nothing is
    added to the stored facts here; the report only describes what
    Exam (or the owner) should apply.
    """
    stored: dict[str, dict] = {}
    for row in (facts_data.get("exams") or []):
        if isinstance(row, dict):
            code = str(row.get("exam") or "").strip()
            if code:
                stored[code] = row

    snapshots: dict[str, dict] = {}
    if pages_dir.is_dir():
        for path in sorted(pages_dir.glob("*.json")):
            data = load_json(path)
            if not isinstance(data, dict):
                continue
            code = str(data.get("exam") or path.stem).strip()
            if code:
                snapshots[code] = data

    unchanged: list[str] = []
    changed: list[dict] = []
    retired: list[dict] = []
    new_exams: list[str] = []
    missing_snapshot: list[str] = []

    for code in sorted(stored):
        row = stored[code]
        snap = snapshots.get(code)
        if snap is None:
            missing_snapshot.append(code)
            continue
        new_sha = sha256_text(snap.get("content") or "")
        old_sha = str(row.get("sha256") or "")
        sha_changed = bool(old_sha) and new_sha != old_sha
        if not old_sha:
            # No stored sha yet: baseline it, do not flag a change.
            sha_changed = False
        old_facts = row.get("facts") or {}
        new_facts = snap.get("facts") or {}
        changed_facts: list[str] = []
        if isinstance(old_facts, dict) and isinstance(new_facts, dict):
            for key in sorted(set(old_facts) | set(new_facts)):
                if old_facts.get(key) != new_facts.get(key):
                    changed_facts.append(str(key))
        is_retired = snap.get("retired") is True
        already_retired = (
            str(row.get("status") or "").strip().lower() == "retired"
        )
        if not sha_changed and not changed_facts and not (
            is_retired and not already_retired
        ):
            unchanged.append(code)
            continue
        entry: dict = {
            "exam": code,
            "sha_changed": sha_changed,
            "old_sha256": old_sha,
            "new_sha256": new_sha,
            "changed_facts": changed_facts,
            "retired": is_retired,
        }
        changed.append(entry)
        if is_retired and not already_retired:
            retired.append({
                "exam": code,
                "action": "marked retired and held",
                "updated_status": "retired",
                "held": True,
                "note": "kept in the repo and in the stored facts; "
                        "never public and never sent to the site",
            })

    for code in sorted(snapshots):
        if code not in stored:
            new_exams.append(code)

    report = {
        "checked": len(stored),
        "unchanged": unchanged,
        "changed": changed,
        "retired": retired,
        "new_exams": new_exams,
        "missing_snapshot": missing_snapshot,
        "retained": sorted(stored),
        # A public export may only use exams verified active in this
        # run. An exam retired by this run is out, and an exam with
        # no snapshot is unverified, so it is out too until a fresh
        # snapshot confirms it. Neither is deleted or marked retired
        # by this exclusion; both stay in "retained".
        "public_exams": [
            code for code in public_exams(facts_data)
            if code not in {row["exam"] for row in retired}
            and code not in missing_snapshot
        ],
    }
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--facts", required=True, type=Path,
                    help="stored facts JSON file")
    ap.add_argument("--pages", required=True, type=Path,
                    help="directory of fetched page snapshot JSON files")
    ap.add_argument("--out", required=True, type=Path,
                    help="diff report JSON to write")
    args = ap.parse_args(argv)

    facts_data = load_json(args.facts)
    if not isinstance(facts_data, dict) or not isinstance(
        facts_data.get("exams"), list
    ):
        print("FAIL: facts file is missing or has no exams list: %s"
              % args.facts, file=sys.stderr)
        return 2
    if not args.pages.is_dir():
        print("FAIL: pages directory does not exist: %s" % args.pages,
              file=sys.stderr)
        return 2

    report = check(facts_data, args.pages)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n",
                        encoding="utf-8")
    print("checked=%d unchanged=%d changed=%d retired=%d new=%d missing=%d"
          % (report["checked"], len(report["unchanged"]),
             len(report["changed"]), len(report["retired"]),
             len(report["new_exams"]), len(report["missing_snapshot"])))
    print("report: %s" % args.out)
    if report["retired"]:
        codes = ", ".join(row["exam"] for row in report["retired"])
        print("RETIRED (marked retired and held, kept in repo): %s" % codes)
    if report["new_exams"]:
        print("NEW (listed only, never auto-added): %s"
              % ", ".join(report["new_exams"]))
    if report["missing_snapshot"]:
        print("MISSING SNAPSHOT (not treated as retired): %s"
              % ", ".join(report["missing_snapshot"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
