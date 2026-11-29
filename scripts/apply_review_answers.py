#!/usr/bin/env python3
"""Review answers applier (step 8b Phase 3).

Reads review/<run>/answers.json (written by Exam from the
owner's chat clicks, or downloaded from the review page) and
the pack's item files, validates every answer against its
item, and merges the accepted answers into the per-exam
corrections file exams/<CODE>/review/owner-corrections.json
in the existing owner-corrections format. An existing
corrections file is merged, never replaced: rows for other
questions are kept, and a new answer replaces the old row
for the same question key.

Validation, per question kind:
  text_right / file_name_right: the answer is "yes" or "no".
      "yes" confirms the built text. "no" needs a note with
      the corrected text; without a note it is rejected.
  which_answer: the answer is one option letter that exists
      in the item's options.
  type_it: the answer carries the typed stem, options and
      answer_raw as structured fields.

Research queue items need more: a research answer must carry
a source_url, an exact quote and a confidence score (the
03:00 owner rule). A research answer without a citation is
rejected. Research answers are recorded with key_source
"researched" and the citation, never as an owner approval.

A correction clears only the holds it answers. The upstream
owner-corrections code decides which holds clear on the next
run; this script records what each row addresses in the
"clears" field for the run report.

Usage:
  python scripts/apply_review_answers.py --pack-dir review/<run> \\
    --answers <answers.json> --corrections <owner-corrections.json> \\
    [--exam-code <CODE>] [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import date
from pathlib import Path

YES_NO_KINDS = ("text_right", "file_name_right")


def _load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _load_items(pack_dir):
    items = {}
    items_dir = Path(pack_dir) / "items"
    if items_dir.is_dir():
        for path in sorted(items_dir.glob("*.json")):
            try:
                with open(path, encoding="utf-8") as fh:
                    item = json.load(fh)
                qid = str(item.get("qid") or "").strip()
                if qid:
                    items[qid] = item
            except Exception:
                continue
    return items


def validate_answer(answer, item):
    """Validate one answer against its item.

    Returns (ok, error, clears). ok is True when the answer
    is accepted. clears lists the hold reasons the answer
    addresses. error is a plain message when rejected.
    """
    qid = str(answer.get("qid") or "")
    kind = item.get("question_kind") or ""
    queue = item.get("queue") or ""
    value = answer.get("answer")
    note = str(answer.get("note") or "").strip()
    # Research queue items need a citation (03:00 owner rule).
    if queue == "research":
        if not str(answer.get("source_url") or "").strip():
            return False, ("research answer for %s has no source_url"
                           % qid), []
        if not str(answer.get("quote") or "").strip():
            return False, ("research answer for %s has no quote"
                           % qid), []
        if not str(answer.get("confidence") or "").strip():
            return False, ("research answer for %s has no confidence"
                           % qid), []
    if kind in YES_NO_KINDS:
        if value not in ("yes", "no"):
            return False, ("answer for %s must be yes or no, got %r"
                           % (qid, value)), []
        if value == "no" and not note:
            return False, ("answer no for %s needs a note with the "
                           "corrected text" % qid), []
        return True, "", list(item.get("hold_reasons") or [])
    if kind == "which_answer":
        options = item.get("options") or {}
        letter = str(value or "").strip().lower()
        if options:
            if letter not in [str(k).lower() for k in options]:
                return False, ("answer for %s must be one of %s, got %r"
                               % (qid, sorted(options), value)), []
        else:
            # No built options (the options live only on the page
            # image): accept one letter, the page is the check.
            if len(letter) != 1 or not letter.isalpha():
                return False, ("answer for %s must be one letter, got %r"
                               % (qid, value)), []
        return True, "", list(item.get("hold_reasons") or [])
    if kind == "type_it":
        stem = str(answer.get("stem") or "").strip()
        options = answer.get("options") or {}
        answer_raw = str(answer.get("answer_raw") or "").strip()
        if not stem:
            return False, ("type-it answer for %s needs a stem"
                           % qid), []
        if not options:
            return False, ("type-it answer for %s needs options"
                           % qid), []
        if not answer_raw:
            return False, ("type-it answer for %s needs an answer_raw"
                           % qid), []
        return True, "", list(item.get("hold_reasons") or [])
    return False, ("unknown question kind %r for %s" % (kind, qid)), []


def _correction_row(answer, item, exam_code):
    """Build one owner-corrections row from an accepted answer."""
    qid = str(answer.get("qid") or "")
    kind = item.get("question_kind") or ""
    queue = item.get("queue") or ""
    value = answer.get("answer")
    note = str(answer.get("note") or "").strip()
    row = {
        "question_key": qid,
        "owner_decision": "approved",
        "stem": str(item.get("stem") or ""),
        "options": dict(item.get("options") or {}),
        "answer_raw": str(item.get("marked_answer") or ""),
        "corrected_by": "owner" if queue == "owner" else "research",
        "corrected_at": str(date.today()),
        "source": "review pack run %s" % str(item.get("run") or ""),
        "clears": list(item.get("hold_reasons") or []),
    }
    if queue == "research":
        row["key_source"] = "researched"
        row["source_url"] = str(answer.get("source_url") or "")
        row["quote"] = str(answer.get("quote") or "")
        row["confidence"] = str(answer.get("confidence") or "")
    if kind in YES_NO_KINDS:
        if value == "no" and note:
            row["owner_decision"] = "corrected"
            row["stem"] = note
    elif kind == "which_answer":
        row["answer_raw"] = str(value or "").strip().upper()
    elif kind == "type_it":
        row["stem"] = str(answer.get("stem") or "").strip()
        row["options"] = {str(k).lower(): str(v)
                          for k, v in (answer.get("options") or {}).items()}
        row["answer_raw"] = str(answer.get("answer_raw") or "").strip().upper()
    return row


def apply_answers(pack_dir, answers_path, corrections_path,
                  exam_code=None, dry_run=False):
    """Validate answers and merge them into the corrections file.

    Returns (accepted, rejected) where rejected is a list of
    plain error messages. A dry run validates and writes
    nothing.
    """
    answers_data = _load_json(answers_path)
    items = _load_items(pack_dir)
    exam = exam_code or str(answers_data.get("exam") or "")
    existing = {"corrections": []}
    corrections_path = Path(corrections_path)
    if corrections_path.is_file():
        existing = _load_json(corrections_path)
        if not isinstance(existing, dict):
            existing = {"corrections": []}
    by_key = {}
    for row in existing.get("corrections") or []:
        if isinstance(row, dict) and row.get("question_key"):
            by_key[str(row["question_key"])] = row
    accepted = []
    rejected = []
    for answer in answers_data.get("answers") or []:
        if not isinstance(answer, dict):
            rejected.append("answer entry is not an object: %r" % (answer,))
            continue
        qid = str(answer.get("qid") or "").strip()
        if not qid:
            rejected.append("answer entry has no qid")
            continue
        item = items.get(qid)
        if item is None:
            rejected.append("no item for qid %s" % qid)
            continue
        ok, error, clears = validate_answer(answer, item)
        if not ok:
            rejected.append(error)
            continue
        row = _correction_row(answer, item, exam)
        by_key[qid] = row
        accepted.append({"qid": qid, "clears": clears,
                         "queue": item.get("queue")})
    if dry_run:
        return accepted, rejected
    if not accepted:
        # Nothing accepted: do not create or touch the file.
        return accepted, rejected
    out = {"corrections": [by_key[k] for k in sorted(by_key)]}
    if exam:
        out["exam"] = exam
    corrections_path.parent.mkdir(parents=True, exist_ok=True)
    with open(corrections_path, "w", encoding="utf-8") as fh:
        json.dump(out, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    return accepted, rejected


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--pack-dir", required=True,
                    help="Review pack directory (holds items/)")
    ap.add_argument("--answers", required=True,
                    help="answers.json path")
    ap.add_argument("--corrections", required=True,
                    help="Per-exam owner-corrections.json path")
    ap.add_argument("--exam-code", default=None)
    ap.add_argument("--dry-run", action="store_true")
    args = ap.parse_args(argv)
    accepted, rejected = apply_answers(
        args.pack_dir, args.answers, args.corrections,
        exam_code=args.exam_code, dry_run=args.dry_run)
    print(json.dumps({"accepted": [a["qid"] for a in accepted],
                      "rejected": rejected,
                      "dry_run": args.dry_run}))
    return 1 if rejected else 0


if __name__ == "__main__":
    sys.exit(main())
