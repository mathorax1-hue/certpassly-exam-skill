#!/usr/bin/env python3
"""Exam lineage: a new exam version or code supersedes an old one.

config/exam-lineage.json maps an exam code to its lineage:
  {code: {supersedes: <old code>, superseded_by: <new code>, retire_on: <date>}}

- load_lineage: read and validate the file (codes are exam codes, dates
  are YYYY-MM-DD).
- --check: every code in the lineage must exist as a folder under the
  raw-exam exams/ directory. Exits 1 listing missing codes.
- --reuse-report: given the old and new exam questions-index.json files,
  list the old questions whose fingerprint still matches a question in
  the new exam. Those are candidates for reuse after review, never
  auto-imported. The report holds ids and fingerprints only, no text.

Only ids, hashes and counts are printed. No question text.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from question_fingerprint import normalize_question_id, valid_exam_code

DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def load_lineage(path: Path) -> dict:
    if not path or not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return {}
    return data if isinstance(data, dict) else {}


def validate_lineage(lineage: dict) -> list[str]:
    """Return a list of problems (empty when the file is valid)."""
    problems: list[str] = []
    for code, entry in sorted(lineage.items()):
        if not valid_exam_code(code):
            problems.append("bad code: %s" % code)
            continue
        if not isinstance(entry, dict):
            problems.append("%s: entry is not an object" % code)
            continue
        for key in ("supersedes", "superseded_by"):
            val = entry.get(key)
            if val is not None and not valid_exam_code(str(val)):
                problems.append("%s: %s is not a valid exam code" % (code, key))
        retire_on = entry.get("retire_on")
        if retire_on is not None and not DATE_RE.fullmatch(str(retire_on)):
            problems.append("%s: retire_on is not YYYY-MM-DD" % code)
        if entry.get("supersedes") == code or entry.get("superseded_by") == code:
            problems.append("%s: an exam cannot supersede itself" % code)
    return problems


def check_codes_exist(lineage: dict, exams_dir: Path) -> list[str]:
    """Return the lineage codes with no folder under exams_dir."""
    missing: list[str] = []
    for code, entry in sorted(lineage.items()):
        codes = [code]
        for key in ("supersedes", "superseded_by"):
            val = entry.get(key) if isinstance(entry, dict) else None
            if val:
                codes.append(str(val))
        for c in codes:
            if not (exams_dir / c).is_dir():
                missing.append(c)
    return sorted(set(missing))


def reuse_candidates(old_index: Path, new_index: Path, exam_code: str = "") -> dict:
    """Old questions whose fingerprint matches a question in the new exam.

    A match means the question still exists in the new version and is a
    reuse candidate for review. It is never auto-imported.
    """
    def load(path: Path) -> list[dict]:
        try:
            data = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return []
        return data.get("questions") or [] if isinstance(data, dict) else []

    new_by_fp: dict[str, str] = {}
    for q in load(new_index):
        fp = q.get("fingerprint") or ""
        if fp and fp not in new_by_fp:
            new_by_fp[fp] = q.get("question_id") or ""
    candidates = []
    for q in load(old_index):
        fp = q.get("fingerprint") or ""
        if not fp or (q.get("status") or "") == "retired":
            continue
        if fp in new_by_fp:
            candidates.append({
                "question_id": normalize_question_id(q.get("question_id") or "", exam_code),
                "new_question_id": normalize_question_id(new_by_fp[fp], exam_code),
                "fingerprint": fp,
            })
    return {"candidates": candidates, "count": len(candidates)}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--lineage", type=Path, default=Path(__file__).resolve().parent.parent / "config" / "exam-lineage.json")
    ap.add_argument("--check", action="store_true", help="Validate the file and check every code exists under --exams-dir")
    ap.add_argument("--exams-dir", type=Path, help="raw-exam exams/ directory")
    ap.add_argument("--reuse-report", action="store_true", help="List reuse candidates between two index files")
    ap.add_argument("--old-index", type=Path)
    ap.add_argument("--new-index", type=Path)
    ap.add_argument("--exam", default="")
    ap.add_argument("--output", type=Path)
    args = ap.parse_args(argv)
    lineage = load_lineage(args.lineage)
    problems = validate_lineage(lineage)
    if args.check:
        if args.exams_dir is None:
            ap.error("--check needs --exams-dir")
        missing = check_codes_exist(lineage, args.exams_dir)
        result = {
            "lineage_codes": len(lineage),
            "problems": problems,
            "missing_codes": missing,
            "pass": not problems and not missing,
        }
        print(json.dumps(result, indent=2))
        if not result["pass"]:
            return 1
        print("PASS: lineage file valid and every code exists")
        return 0
    if args.reuse_report:
        if not args.old_index or not args.new_index:
            ap.error("--reuse-report needs --old-index and --new-index")
        result = reuse_candidates(args.old_index, args.new_index, args.exam)
        result["generated_at"] = datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
        result["note"] = "Reuse candidates for review only. Never auto-imported."
        if args.output:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"count": result["count"]}, indent=2))
        return 0
    # Default: print the lineage as loaded, with any problems.
    print(json.dumps({"codes": sorted(lineage), "problems": problems}, indent=2))
    return 1 if problems else 0


if __name__ == "__main__":
    raise SystemExit(main())
