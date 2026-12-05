#!/usr/bin/env python3
"""Hard check: no retired question key may appear in the public site file.

Inputs: the site file and either retired.json (phase-reports) or the
change report (which carries ids.retired). Exits 1 with the count and the
offending keys when any retired key is in the site file, else exits 0.
Only IDs and counts are printed, never question text.

G25/G119 (FULL-PLAN section 23): the site's PUBLICATION-HOLD.json
lists exam codes whose questions cannot be published. Load it with
load_publication_hold (a plain list of exam codes, or an object with
held_codes or exam_codes); an unknown shape returns None and the
caller records publication_hold_unavailable instead of guessing.

G118: the site still serves retired exams, so no retired exam,
certification, vendor, question, media or page is ever sent to the
site in any file. check_push_set scans the whole push set (site file,
Template v1, workbook, page copy) for retired keys, retired exam
codes and retired status values, and returns the retired items found.
The release check (scripts/check_release.py) runs it on every release.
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


def load_publication_hold(path: Path | None) -> list[str] | None:
    """Load PUBLICATION-HOLD.json as a list of held exam codes.

    Accepts a plain list of codes, or an object with held_codes or
    exam_codes. Returns None when the file is missing or has an
    unknown shape; the caller records publication_hold_unavailable
    instead of guessing.
    """
    if path is None:
        return None
    data = load_json(path)
    if isinstance(data, list):
        return [str(code) for code in data if code]
    if isinstance(data, dict):
        for key in ("held_codes", "exam_codes", "held"):
            value = data.get(key)
            if isinstance(value, list):
                return [str(code) for code in value if code]
    return None


def _walk_strings(value, found: list[str]) -> None:
    if isinstance(value, dict):
        for item in value.values():
            _walk_strings(item, found)
    elif isinstance(value, list):
        for item in value:
            _walk_strings(item, found)
    elif isinstance(value, str):
        found.append(value)


def check_push_set(push_files: list[str], retired_ids: set[str],
                   exam_code: str,
                   retired_exam_codes: set[str] | None = None) -> list[str]:
    """Scan the whole push set for retired items (G118).

    Returns the sorted retired items found: retired question keys,
    retired exam codes, and files carrying a retired status value.
    An empty list means the push set carries no retired item.
    """
    retired_exam_codes = retired_exam_codes or set()
    found: set[str] = set()
    for raw in push_files or []:
        path = Path(raw)
        if not path.is_file():
            continue
        data = load_json(path)
        strings: list[str] = []
        if data is not None:
            _walk_strings(data, strings)
        else:
            try:
                strings = path.read_text(encoding="utf-8",
                                         errors="ignore").split()
            except OSError:
                continue
        for value in strings:
            if normalize_question_id(value, exam_code) in retired_ids:
                found.add(normalize_question_id(value, exam_code))
            if value in retired_exam_codes:
                found.add(f"exam:{value}")
            if value == "retired" and isinstance(data, dict):
                found.add(f"retired status in {path.name}")
    return sorted(found)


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
    ap.add_argument("--publication-hold", type=Path, default=None,
                    help="PUBLICATION-HOLD.json from the site repo "
                    "(read only); the exam code must not be listed")
    ap.add_argument("--push-set", action="append", default=[],
                    help="a file or directory in the push set to sweep "
                    "for retired items (G118, repeatable)")
    args = ap.parse_args(argv)
    if not args.retired_file and not args.change_report:
        ap.error("give --retired-file or --change-report (or both)")
    result = check(args.site_file, args.retired_file, args.change_report, args.exam)
    print(json.dumps(result, indent=2))
    if not result["pass"]:
        print("FAIL: %d retired key(s) in the site file" % result["retired_in_site_count"], file=sys.stderr)
        return 1
    print("PASS: zero retired keys in the site file")
    if args.publication_hold is not None:
        held = load_publication_hold(args.publication_hold)
        if held is None:
            print("WARN: publication hold file has an unknown shape; "
                  "recorded as publication_hold_unavailable",
                  file=sys.stderr)
        elif args.exam in held:
            print(f"FAIL: exam {args.exam} is in PUBLICATION-HOLD.json",
                  file=sys.stderr)
            return 1
        else:
            print("PASS: exam is not in PUBLICATION-HOLD.json")
    if args.push_set:
        retired = retired_ids(args.retired_file, args.change_report,
                              args.exam)
        push_files: list[str] = []
        for raw in args.push_set:
            path = Path(raw)
            if path.is_file():
                push_files.append(str(path))
            elif path.is_dir():
                push_files.extend(str(child) for child in sorted(
                    path.rglob("*")) if child.is_file())
        found = check_push_set(push_files, retired, args.exam)
        if found:
            print(f"FAIL: retired items in the push set: {found}",
                  file=sys.stderr)
            return 1
        print("PASS: no retired items in the push set")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
