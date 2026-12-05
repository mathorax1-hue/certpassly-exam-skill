#!/usr/bin/env python3
"""Add official exam facts to the v2 site file exam block (ORDER-022 Z3).

The v2 schema allows the optional exam fields version, duration,
passing_score and last_vendor_update. This script adds each one
only when an official receipt supports it, reading the values
from the committed research facts file (exams/<CODE>/research/
facts.json, the same file the content gate reads). A missing
official fact means the field is left out, never invented:

- duration: integer minutes parsed from fact-duration.
- passing_score: the scaled score parsed from fact-passing_score.
  It is a scaled score (100 to 500 scale for this exam), not a
  percent; the report says so.
- version and last_vendor_update: the YYYY-MM-DD form of the
  guide last-updated date parsed from
  fact-skills_measured_or_version_date. The version form is
  provisional (design section 6.3): the only version-like value
  in the guide is that date, and Exam still has to rule on date
  versus "8.x". The report flags it provisional.
- domains: never added. The guide gives no weight per section
  and the schema requires weight per domain, so emitting domains
  would force an invented number.
- question_count: never changed. It is the bank size exported
  by the run, not the official count.

Only the exam block changes. Every question record is left
byte-equal. Nothing here writes practice_ready or publish_ready.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

VERSION_PROVISIONAL_NOTE = (
    "version form is provisional: the only version-like value in "
    "the official guide is the last-updated date, and Exam still "
    "has to rule on date versus '8.x' (design section 6.3)")

DURATION_FACT = "fact-duration"
PASSING_SCORE_FACT = "fact-passing_score"
VERSION_DATE_FACT = "fact-skills_measured_or_version_date"

_DURATION_RE = re.compile(r"(\d+)\s*minutes")
_PASSING_SCORE_RE = re.compile(r"passing score of\s*(\d+)")
_GUIDE_DATE_RE = re.compile(r"(\d{1,2})/(\d{1,2})/(\d{4})")
_ISO_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def load_facts(path: Path) -> dict:
    """Read a research facts file into {fact id: fact record}.

    A missing file or bad JSON is a script fault and raises.
    """
    path = Path(path)
    if not path.is_file():
        raise FileNotFoundError("facts file missing: %s" % path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError("facts file is not valid JSON: %s: %s"
                         % (path, exc)) from exc
    facts = {}
    if isinstance(data, dict):
        for item in data.get("facts") or []:
            if isinstance(item, dict) and item.get("id"):
                facts[str(item["id"])] = item
    return facts


def fact_text(facts: dict, fact_id: str) -> str:
    """Text of one fact, or "" when the fact is absent."""
    item = facts.get(fact_id) if isinstance(facts, dict) else None
    if not isinstance(item, dict):
        return ""
    return str(item.get("text") or "").strip()


def fact_receipt_sha(facts: dict, fact_id: str) -> str:
    """Receipt sha256 of one fact, or "" when it has none."""
    item = facts.get(fact_id) if isinstance(facts, dict) else None
    if not isinstance(item, dict):
        return ""
    receipt = item.get("receipt")
    if not isinstance(receipt, dict):
        return ""
    return str(receipt.get("sha256") or "")


def parse_duration_minutes(text: str) -> int | None:
    """Integer minutes from a fact text like '135 minutes'."""
    match = _DURATION_RE.search(text or "")
    if not match:
        return None
    value = int(match.group(1))
    return value if value >= 1 else None


def parse_passing_score(text: str) -> int | None:
    """Scaled passing score from 'passing score of 300'."""
    match = _PASSING_SCORE_RE.search(text or "")
    if not match:
        return None
    value = int(match.group(1))
    return value if value >= 0 else None


def parse_guide_date(text: str) -> str | None:
    """YYYY-MM-DD form of a guide date like '1/25/2024'."""
    match = _GUIDE_DATE_RE.search(text or "")
    if not match:
        return None
    month, day, year = (int(match.group(1)), int(match.group(2)),
                        int(match.group(3)))
    if not 1 <= month <= 12 or not 1 <= day <= 31:
        return None
    return "%04d-%02d-%02d" % (year, month, day)


def apply_exam_facts(doc: dict, facts: dict) -> tuple[dict, dict]:
    """Add the supported optional exam fields to a site doc.

    Returns (doc, report). The doc is changed in place and also
    returned. The report lists every added field with its fact id
    and receipt sha256, and every left-out field with its reason.
    Question records are never touched.
    """
    if not isinstance(doc, dict):
        raise ValueError("site file is not a JSON object")
    exam = doc.get("exam")
    if not isinstance(exam, dict):
        raise ValueError("site file has no exam block")
    added: dict = {}
    left_out: dict = {}

    duration = parse_duration_minutes(fact_text(facts, DURATION_FACT))
    if duration is None:
        left_out["duration"] = "no official fact: %s missing or unparsable" % DURATION_FACT
    else:
        exam["duration"] = duration
        added["duration"] = {
            "value": duration, "fact": DURATION_FACT,
            "receipt_sha256": fact_receipt_sha(facts, DURATION_FACT)}

    score = parse_passing_score(fact_text(facts, PASSING_SCORE_FACT))
    if score is None:
        left_out["passing_score"] = "no official fact: %s missing or unparsable" % PASSING_SCORE_FACT
    else:
        exam["passing_score"] = score
        added["passing_score"] = {
            "value": score, "fact": PASSING_SCORE_FACT,
            "receipt_sha256": fact_receipt_sha(facts, PASSING_SCORE_FACT),
            "note": "scaled score, not a percent"}

    date = parse_guide_date(fact_text(facts, VERSION_DATE_FACT))
    if date is None or not _ISO_DATE_RE.match(date):
        left_out["version"] = "no official fact: %s missing or unparsable" % VERSION_DATE_FACT
        left_out["last_vendor_update"] = "no official fact: %s missing or unparsable" % VERSION_DATE_FACT
    else:
        exam["version"] = date
        added["version"] = {
            "value": date, "fact": VERSION_DATE_FACT,
            "receipt_sha256": fact_receipt_sha(facts, VERSION_DATE_FACT),
            "note": VERSION_PROVISIONAL_NOTE}
        exam["last_vendor_update"] = date
        added["last_vendor_update"] = {
            "value": date, "fact": VERSION_DATE_FACT,
            "receipt_sha256": fact_receipt_sha(facts, VERSION_DATE_FACT)}

    left_out["domains"] = (
        "left out by rule: the official guide gives no weight per "
        "section and the schema requires weight per domain, so no "
        "weight is invented")
    report = {
        "added": added,
        "left_out": left_out,
        "question_count_unchanged": True,
    }
    return doc, report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--site-file", required=True, type=Path)
    ap.add_argument("--facts", required=True, type=Path,
                    help="Research facts file (exams/<CODE>/research/facts.json).")
    ap.add_argument("--output", type=Path, default=None,
                    help="Output site file. Default: the input file, in place.")
    ap.add_argument("--report", type=Path, default=None,
                    help="Where to write the added/left-out report JSON.")
    args = ap.parse_args(argv)
    try:
        facts = load_facts(args.facts)
        doc = json.loads(args.site_file.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    try:
        doc, report = apply_exam_facts(doc, facts)
    except ValueError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    out = args.output or args.site_file
    out.write_text(json.dumps(doc, indent=2, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n",
                               encoding="utf-8")
    for field, info in report["added"].items():
        print("exam fact added: %s=%s (%s)" % (field, info["value"], info["fact"]))
    for field, reason in report["left_out"].items():
        print("exam fact left out: %s: %s" % (field, reason))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
