#!/usr/bin/env python3
"""Apply the owner answer-key rule t416u/t418u to a built site file.

Owner rules t416u (pilot) and t418u (builder-wide, ORDER-025 addendum
A1, FULL-PLAN 24.5): for every exam, an uncertain or missing answer
key is never held or disapproved. Research it in official vendor
documentation, record the PDF answer, the researched answer, a
confidence level (high, medium, low) and the citation URL, and put it
in the ready set. The owner reviews everything at publish time.

This script reads an answer-keys record (exams/<CODE>/review/
answer-keys-<CODE>.json) and applies it to the built site file:
- an item with a researched answer ships to ready with the
  researched answer as its key, because the ready explanation
  explains it and the official docs support it. answer.status is
  the record's answer_status (researched_official for high
  confidence, researched_unverified for medium and low). The
  citation URL goes in answer.references. The explanation is
  merged from the explanation record (the authoring dir first,
  then the review dir's .explanation-ready.json) so the content
  gate sees it. The PDF answer is recorded in the applied report
  for the owner to compare. This overrides the Z7 rule (a
  suggestion never changes a stored key) for uncertain keys only,
  by owner rule t416u.
- an item with no researched answer and a readable source ships
  with answer status answer_not_found and no key invented
  (answer_key null, scoring_excluded true, reviewer_needed true).
- an item whose source page is unreadable (source_status
  "unreadable") is HELD: its key is not changed and it is listed
  as held with reason source_unreadable. Only a source failure is
  held.
- the schema-rejecting types from ORDER-014 decision 1 are still
  rejected by the schema itself, not held. This script never
  invents an answer and never changes a key the record does not
  name.

Confidence levels: high is confidence_pct 90 to 97 (the official
current-version page states the deciding fact directly for every
option); medium is 50 to 89 (official docs support it but need
inference, or the evidence is partial, older or ambiguous); low
is below 50 (only the PDF or unofficial sources).

The four fields attached to every shipped item are the PDF answer,
the researched answer, the confidence level and the citation URL.
They are written into the applied report and, for the site file,
the citation URL goes in answer.references (a schema-valid https
string list) and the researched key and status go in the answer.
The PDF answer and confidence level live in the item's review
record and explanation record (the t416u block) and in the
applied report; the site schema forbids extra fields on the
question and answer, so they are not written there.

Usage:
    python scripts/apply_answer_keys.py --site-file <site v2 json>
        --record <answer-keys-<CODE>.json>
        [--explanations-dir <dir>] [--output <merged site json>]
        [--report <answer-keys-applied.json>]
--output defaults to --site-file (apply in place). Exit 0 when the
record was applied, even when some items were held (a hold is not
a failure). Exit 0 with an empty report when the record file does
not exist (the step is a no-op then). Exit 1 on a real error
(missing site file, bad record JSON).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

VALID_STATUS = ("researched_official", "researched_unverified", "answer_not_found")
LETTERS = "abcdefgh"


def _bare_key(key: str) -> str:
    """The bare question key (qNNN) from a full or bare key."""
    return str(key or "").strip().rsplit("-", 1)[-1]


def find_answer_keys_path(review_dirs, exam, explicit=None):
    """The answer-keys record for one exam, or None when absent.

    Candidates, in order: the explicit path; answer-keys-<CODE>.json
    then answer-keys-t416u.json (the pilot's legacy name) inside
    each review dir given."""
    if explicit and Path(explicit).is_file():
        return Path(explicit)
    names = ["answer-keys-%s.json" % exam, "answer-keys-t416u.json"]
    for d in review_dirs or []:
        if d is None:
            continue
        for name in names:
            cand = Path(d) / name
            if cand.is_file():
                return cand
    return None


def letters_to_indexes(letters, choice_count: int):
    """0-based option indexes for a letter answer ("BE" -> [1, 4]),
    or None when a letter is not a valid option (not a to h, or past
    the last choice). A None means the researched key cannot be
    applied as written, so the item is held, never guessed."""
    if not isinstance(letters, str) or not letters.strip():
        return None
    out = []
    for ch in letters.strip().lower():
        if ch not in LETTERS:
            return None
        idx = LETTERS.index(ch)
        if idx >= choice_count:
            return None
        out.append(idx)
    if not out:
        return None
    return sorted(set(out))


def derive_status(item: dict) -> str:
    """The site answer.status for one record item. The record's
    answer_status wins when it is a valid status; otherwise it is
    derived from the confidence level (high is researched_official,
    medium and low are researched_unverified)."""
    status = str(item.get("answer_status") or "").strip()
    if status in VALID_STATUS:
        return status
    level = str(item.get("confidence_level") or "").strip().lower()
    if level == "high":
        return "researched_official"
    return "researched_unverified"


def _has_rich_text(blocks: object) -> bool:
    """True when a rich-text value holds at least one non-blank text."""
    if not isinstance(blocks, list) or not blocks:
        return False
    for block in blocks:
        if not isinstance(block, dict):
            continue
        for item in block.get("content") or []:
            if isinstance(item, dict) and str(item.get("text") or "").strip():
                return True
    return False


def _explanation_records(explanations_dirs) -> dict:
    """Explanation body by question key, from the explanation
    records in the given dirs. Reads the same record shape the
    authored-fields merge reads (a "body" string and a
    "question_key"); a record with no usable body is skipped.
    The merge script is reused when it imports, so this cannot
    drift from it; the local read is the fallback for a test
    import, where the scripts dir is not on the path."""
    records: dict = {}
    try:
        import merge_authored_fields as _merge
        for d in explanations_dirs or []:
            if d is None or not Path(d).is_dir():
                continue
            found, _invalid = _merge._records_by_key(Path(d))
            for key, rec in found.items():
                records.setdefault(str(key), rec["body"])
        return records
    except ImportError:
        pass
    for d in explanations_dirs or []:
        if d is None or not Path(d).is_dir():
            continue
        for path in sorted(Path(d).glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if not isinstance(data, dict):
                continue
            key = str(data.get("question_key") or "").strip()
            body = data.get("body") or ""
            if not key or not isinstance(body, str) or not body.strip():
                continue
            records.setdefault(key, body)
    return records


def _rich_explanation(body: str) -> list[dict]:
    return [{"type": "paragraph", "content": [{"text": body}]}]


def apply(site_file: Path, record: dict, explanations_dirs=None,
          output: Path | None = None) -> dict:
    """Apply one answer-keys record to a built site file.

    Returns a report with the applied (shipped) items, each with
    the four fields, and the held items with their reasons. The
    site file is written to output (default: in place)."""
    site = json.loads(Path(site_file).read_text(encoding="utf-8"))
    if not isinstance(site, dict):
        raise ValueError("site file is not a JSON object: %s" % site_file)
    questions = site.get("questions")
    if not isinstance(questions, list):
        raise ValueError("site file has no questions list: %s" % site_file)
    by_key: dict = {}
    by_bare: dict = {}
    for q in questions:
        if not isinstance(q, dict):
            continue
        key = str(q.get("question_key") or "")
        if key:
            by_key[key] = q
            by_bare.setdefault(_bare_key(key), q)
    bodies = _explanation_records(explanations_dirs)
    bodies_by_bare = {}
    for key, body in bodies.items():
        bodies_by_bare.setdefault(_bare_key(key), body)
    applied: list[dict] = []
    held: list[dict] = []
    items = (record or {}).get("items") or []
    if not isinstance(items, list):
        items = []
    for item in items:
        if not isinstance(item, dict):
            continue
        key = str(item.get("question_key") or item.get("question") or "").strip()
        if not key:
            continue
        question = by_key.get(key) or by_bare.get(_bare_key(key))
        if question is None:
            held.append({"question_key": key,
                         "reason": "question_not_in_site_file"})
            continue
        # Only a source failure is held. An unreadable source page
        # means research could not settle the key and the item
        # cannot be verified, so it stays held.
        source_status = str(item.get("source_status") or "").strip().lower()
        if source_status == "unreadable" or item.get("source_failure") is True:
            held.append({"question_key": key, "reason": "source_unreadable"})
            continue
        researched = item.get("researched_answer")
        researched = str(researched or "").strip() if researched is not None else ""
        pdf_answer = str(item.get("pdf_answer") or "").strip()
        level = str(item.get("confidence_level") or "").strip().lower()
        pct = item.get("confidence_pct")
        citation = str(item.get("citation_url") or "").strip()
        answer = question.get("answer") or {}
        body = bodies.get(key) or bodies_by_bare.get(_bare_key(key))
        explanation_merged = False
        # Move the explanation to ready: write it only when the
        # question has none yet, so an explanation the
        # authored-fields merge already wrote is never overwritten.
        if body and not _has_rich_text(answer.get("explanation")):
            answer["explanation"] = _rich_explanation(body)
            explanation_merged = True
        if researched:
            choices = ((question.get("learner") or {}).get("choices") or [])
            indexes = letters_to_indexes(researched, len(choices))
            if indexes is None:
                held.append({"question_key": key,
                             "reason": "invalid_researched_key"})
                continue
            status = derive_status(item)
            # A settled key ships with its researched status, never
            # answer_not_found (that status is only for a missing
            # key research could not settle).
            if status == "answer_not_found":
                status = "researched_unverified"
            answer["answer_key"] = indexes
            answer["status"] = status
            answer["scoring_excluded"] = False
            answer["reviewer_needed"] = False
            if citation.startswith("https://"):
                answer["references"] = [citation]
            question["answer"] = answer
            applied.append({
                "question_key": key,
                "pdf_answer": pdf_answer,
                "researched_answer": researched,
                "shipped_key": researched,
                "confidence_level": level,
                "confidence_pct": pct,
                "citation_url": citation,
                "answer_status": status,
                "explanation_merged": explanation_merged,
            })
        else:
            # A missing key research could not settle ships with
            # answer_not_found and no key invented.
            answer["answer_key"] = None
            answer["status"] = "answer_not_found"
            answer["scoring_excluded"] = True
            answer["reviewer_needed"] = True
            if citation.startswith("https://"):
                answer["references"] = [citation]
            question["answer"] = answer
            applied.append({
                "question_key": key,
                "pdf_answer": "not_found",
                "researched_answer": "",
                "shipped_key": None,
                "confidence_level": level,
                "confidence_pct": pct,
                "citation_url": citation,
                "answer_status": "answer_not_found",
                "explanation_merged": explanation_merged,
            })
    out = Path(output) if output is not None else Path(site_file)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(site, indent=2, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    return {
        "rule": "t416u",
        "exam": str((record or {}).get("exam") or ""),
        "applied": applied,
        "held": held,
        "applied_count": len(applied),
        "held_count": len(held),
        "shipped_count": len(applied),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--site-file", required=True, type=Path)
    ap.add_argument("--record", required=True, type=Path)
    ap.add_argument("--explanations-dir", action="append", default=[], type=Path,
                    help="dir with explanation records; repeatable")
    ap.add_argument("--output", type=Path,
                    help="output site file; defaults to --site-file")
    ap.add_argument("--report", type=Path,
                    help="applied report JSON (answer-keys-applied.json)")
    args = ap.parse_args(argv)
    if not args.site_file.is_file():
        print("apply_answer_keys: site file not found: %s" % args.site_file,
              file=sys.stderr)
        return 1
    if not args.record.is_file():
        # No record: the step is a no-op, not a failure. A run
        # without an answer-keys record keeps today's behavior.
        report = {"rule": "t416u", "exam": "", "applied": [], "held": [],
                  "applied_count": 0, "held_count": 0, "shipped_count": 0}
        if args.report:
            args.report.parent.mkdir(parents=True, exist_ok=True)
            args.report.write_text(json.dumps(report, indent=2) + "\n",
                                   encoding="utf-8")
        print("apply_answer_keys: no record at %s; nothing applied" % args.record)
        return 0
    try:
        record = json.loads(args.record.read_text(encoding="utf-8"))
    except ValueError as exc:
        print("apply_answer_keys: bad record JSON: %s" % exc, file=sys.stderr)
        return 1
    if not isinstance(record, dict):
        print("apply_answer_keys: record is not a JSON object", file=sys.stderr)
        return 1
    try:
        report = apply(args.site_file, record, args.explanations_dir,
                       args.output)
    except (OSError, ValueError) as exc:
        print("apply_answer_keys: %s" % exc, file=sys.stderr)
        return 1
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n",
                               encoding="utf-8")
    print("apply_answer_keys: %d applied, %d held"
          % (report["applied_count"], report["held_count"]))
    for entry in report["held"]:
        print("apply_answer_keys: held %s: %s"
              % (entry.get("question_key"), entry.get("reason")))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
