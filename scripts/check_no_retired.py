#!/usr/bin/env python3
"""Hard check: no retired question key may appear in the public site file.

Inputs: the site file and either retired.json (phase-reports) or the
change report (which carries ids.retired). Exits 1 with the count and the
offending keys when any retired key is in the site file, else exits 0.
Only IDs and counts are printed, never question text.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from question_fingerprint import normalize_question_id


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def retired_ids(retired_file: Path | None, change_report: Path | None, exam_code: str) -> set[str]:
    ids: set[str] = set()
    if retired_file:
        data = load_json(retired_file)
        if isinstance(data, dict):
            for row in data.get("retired") or []:
                if isinstance(row, dict):
                    qid = str(row.get("question_id") or "").strip()
                    if qid:
                        ids.add(normalize_question_id(qid, exam_code))
    if change_report:
        data = load_json(change_report)
        if isinstance(data, dict):
            id_lists = data.get("ids") or {}
            for qid in id_lists.get("retired") or []:
                qid = str(qid or "").strip()
                if qid:
                    ids.add(normalize_question_id(qid, exam_code))
    return ids


def site_keys(site_file: Path, exam_code: str) -> set[str]:
    data = load_json(site_file)
    keys: set[str] = set()
    if isinstance(data, dict):
        for q in data.get("questions") or []:
            if isinstance(q, dict):
                key = str(q.get("question_key") or q.get("id") or "").strip()
                if key:
                    keys.add(normalize_question_id(key, exam_code))
    return keys


def check(site_file: Path, retired_file: Path | None, change_report: Path | None, exam_code: str) -> dict:
    retired = retired_ids(retired_file, change_report, exam_code)
    site = site_keys(site_file, exam_code)
    found = sorted(retired & site)
    return {
        "exam_code": exam_code,
        "retired_count": len(retired),
        "site_count": len(site),
        "retired_in_site": found,
        "retired_in_site_count": len(found),
        "pass": not found,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--exam", required=True)
    ap.add_argument("--site-file", required=True, type=Path)
    ap.add_argument("--retired-file", type=Path)
    ap.add_argument("--change-report", type=Path)
    args = ap.parse_args(argv)
    if not args.retired_file and not args.change_report:
        ap.error("give --retired-file or --change-report (or both)")
    result = check(args.site_file, args.retired_file, args.change_report, args.exam)
    print(json.dumps(result, indent=2))
    if not result["pass"]:
        print("FAIL: %d retired key(s) in the site file" % result["retired_in_site_count"], file=sys.stderr)
        return 1
    print("PASS: zero retired keys in the site file")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
