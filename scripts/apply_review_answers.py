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
  confirm_researched_key (ORDER-013 option D): the answer is
      "yes" or "no". "yes" keeps the researched key. "no" alone
      rejects it. "no" with a corrected_key replaces it; the
      corrected key must have the right form for the question
      type (a yes/no list, one value per row, the same length as
      the researched key shown). A "yes" with a corrected key is
      rejected, and so is a corrected key on any other kind.
      A confirm answer clears no hold: the item was exported,
      not held.

Research queue items need more: a research answer must carry
a source_url, an exact quote and a confidence score (the
03:00 owner rule). A research answer without a citation is
rejected. Research answers are recorded with key_source
"researched" and the citation, never as an owner approval.

A correction clears only the holds it answers. The upstream
owner-corrections code decides which holds clear on the next
run; this script records what each row addresses in the
"clears" field for the run report.

Cross-exam pick-one (ORDER-028 item A, P10): the answer to a
pick-one card is one of the item's pick_one_choices
(keep_in_both, keep_in_<exam>, mark_as_variant). It is recorded
as a decision row in the corrections file, keyed by the dropped
question for a keep-in-one-exam answer, or by this exam's own
question otherwise. The row clears no hold: a decision holds a
question, it never clears one. The next build reads it back
through scripts/cross_exam_decisions.py and holds the dropped
question with a reason naming the decision.

Usage:
  python scripts/apply_review_answers.py --pack-dir review/<run> \\
    --answers <answers.json> --corrections <owner-corrections.json> \\
    [--exam-code <CODE>] [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path

YES_NO_KINDS = ("text_right", "file_name_right")
# The confirm queue (ORDER-013 option D): an exported question whose
# key is researched_unverified. The owner confirms the key (yes),
# corrects it (no plus a corrected_key), or rejects it (no alone).
QUESTION_CONFIRM_RESEARCHED_KEY = "confirm_researched_key"
CONFIRM_KIND = QUESTION_CONFIRM_RESEARCHED_KEY
# The cross-exam pick-one card (ORDER-028 item A, P10): the owner
# picks keep_in_both, keep_in_<exam> or mark_as_variant for a pair
# of the same question in two exams.
QUESTION_PICK_ONE_CROSS_EXAM = "pick_one_cross_exam"

try:
    import cross_exam_decisions as _ced
except ImportError:  # pragma: no cover - module ships beside this script
    _ced = None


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


def _valid_corrected_key(corrected, item):
    """Check a corrected key has the right form for the question type.

    Today only yes_no_matrix can carry a researched key, so the
    form is a list of yes/no, one value per row, the same length as
    the researched key shown. Any other type has no known key form
    here, so a corrected key for it is rejected, never guessed.
    Returns (ok, error).
    """
    qid = str(item.get("qid") or "")
    qtype = str(item.get("question_type") or "")
    if not isinstance(corrected, list) or not corrected:
        return False, ("corrected_key for %s must be a list of values, "
                       "got %r" % (qid, corrected))
    vals = [str(v).strip().lower() for v in corrected]
    if qtype != "yes_no_matrix":
        return False, ("corrected_key for %s: question type %r has no "
                       "known key form" % (qid, qtype or ""))
    if not all(v in ("yes", "no") for v in vals):
        return False, ("corrected_key for %s must list yes or no once "
                       "per row, got %r" % (qid, corrected))
    researched = item.get("researched_key")
    if isinstance(researched, list) and researched and \
            len(vals) != len(researched):
        return False, ("corrected_key for %s must have %d values, one "
                       "per row, got %d"
                       % (qid, len(researched), len(vals)))
    return True, ""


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
    # A corrected key belongs to the confirm queue only. An answer
    # that carries one for any other kind is rejected, so a confirm
    # answer for a non-confirm item never lands as another kind.
    corrected = answer.get("corrected_key")
    has_corrected = corrected not in (None, "", [])
    if has_corrected and kind != CONFIRM_KIND:
        return False, ("corrected_key for %s is only for confirm items"
                       % qid), []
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
    if kind == CONFIRM_KIND:
        # Confirm queue (ORDER-013 option D): yes keeps the
        # researched key, no rejects it, no plus a corrected key
        # replaces it. A confirm answer clears no hold: the item
        # was exported, not held.
        if value not in ("yes", "no"):
            return False, ("confirm answer for %s must be yes or no, "
                           "got %r" % (qid, value)), []
        if value == "yes" and has_corrected:
            return False, ("confirm answer yes for %s cannot carry a "
                           "corrected_key" % qid), []
        if value == "yes":
            researched = item.get("researched_key")
            if not isinstance(researched, list) or not researched:
                return False, ("confirm answer yes for %s has no "
                               "researched key to confirm" % qid), []
            return True, "", []
        if not has_corrected:
            return True, "", []
        ok, error = _valid_corrected_key(corrected, item)
        if not ok:
            return False, error, []
        return True, "", []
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
    if kind == QUESTION_PICK_ONE_CROSS_EXAM:
        # Cross-exam pick-one (ORDER-028 item A): the answer must
        # be one of the choices the card offered, and the card
        # must name the pair it decides. It clears no hold: a
        # decision holds a question, it never clears one.
        if _ced is None:
            return False, ("cross-exam decisions module is missing "
                           "for %s" % qid), []
        choices = item.get("pick_one_choices") or []
        if not choices or value not in choices:
            return False, ("pick-one answer for %s must be one of "
                           "%s, got %r"
                           % (qid, sorted(str(c) for c in choices),
                              value)), []
        for field in ("exam_a", "exam_b", "question_a", "question_b",
                      "fingerprint"):
            if not str(item.get(field) or "").strip():
                return False, ("pick-one item for %s is missing %s"
                               % (qid, field)), []
        return True, "", []
    return False, ("unknown question kind %r for %s" % (kind, qid)), []


def _correction_row(answer, item, exam_code, existing=None):
    """Build one owner-corrections row from an accepted answer."""
    qid = str(answer.get("qid") or "")
    kind = item.get("question_kind") or ""
    queue = item.get("queue") or ""
    value = answer.get("answer")
    note = str(answer.get("note") or "").strip()
    if kind == QUESTION_PICK_ONE_CROSS_EXAM:
        # Cross-exam pick-one (ORDER-028 item A). The row records
        # the decision, keyed by the dropped question for a keep
        # in one exam answer, or by this exam's own question for
        # keep in both / mark as variant. It clears no hold.
        pair = {
            "exam_a": item.get("exam_a"),
            "exam_b": item.get("exam_b"),
            "question_a": item.get("question_a"),
            "question_b": item.get("question_b"),
            "fingerprint": item.get("fingerprint"),
            "match_type": item.get("match_type"),
            "cert": item.get("cert"),
        }
        row = _ced.decision_row(
            pair, str(value or ""),
            exam_code=str(item.get("exam") or exam_code or ""),
            run_id=str(item.get("run") or ""))
        if row is None:
            # validate_answer already rejected an invalid answer,
            # so this is a builder fault, not a bad answer.
            raise ValueError("cannot record pick-one answer for %s"
                             % qid)
        return row
    if kind == CONFIRM_KIND:
        # Confirm queue (ORDER-013 option D). The row is recognised
        # by "confirm": true. yes keeps the researched key, no plus
        # a corrected key replaces it, no alone drops it. The
        # corrected key is the owner's, so it needs no source
        # receipt. The site status for a confirmed or corrected key
        # is owner_key; the internal labels confirmed/corrected/
        # rejected never reach the site file. A stem or options
        # correction from an earlier owner answer for the same
        # question is kept, so this row never drops it.
        corrected = answer.get("corrected_key")
        if corrected in (None, "", []):
            corrected = None
        if value == "yes":
            decision = "confirmed"
        elif corrected is not None:
            decision = "corrected"
        else:
            decision = "rejected"
        researched = item.get("researched_key")
        researched_list = [str(v).strip().lower() for v in researched] \
            if isinstance(researched, list) else []
        corrected_list = [str(v).strip().lower() for v in corrected] \
            if isinstance(corrected, list) else []
        stem = str((existing or {}).get("stem") or "").strip() \
            or str(item.get("stem") or "")
        options = dict((existing or {}).get("options") or {}) \
            or dict(item.get("options") or {})
        if decision == "confirmed":
            answer_raw = ", ".join(researched_list)
        elif decision == "corrected":
            answer_raw = ", ".join(corrected_list)
        else:
            answer_raw = ""
        return {
            "question_key": qid,
            "owner_decision": decision,
            "confirm": True,
            "stem": stem,
            "options": options,
            "answer_raw": answer_raw,
            "researched_key": researched_list or None,
            "corrected_key": corrected_list or None,
            "source_url": str(item.get("source_url") or ""),
            "quote": str(item.get("quote") or ""),
            "corrected_by": "owner",
            "corrected_at": str(date.today()),
            "source": "review pack run %s confirm queue"
                      % str(item.get("run") or ""),
            "clears": [],
        }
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


def _merge_key(row):
    """Merge key for a corrections row.

    Cross-exam decision rows merge by fingerprint, so two
    decisions about the same question in different pairs both
    survive. Every other row merges by question key.
    """
    if isinstance(row, dict) and row.get("cross_exam_decision") \
            and row.get("fingerprint"):
        return "cross-exam:" + str(row["fingerprint"])
    return str((row or {}).get("question_key") or "")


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
            by_key[_merge_key(row)] = row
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
        row = _correction_row(answer, item, exam, existing=by_key.get(qid))
        by_key[_merge_key(row)] = row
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


_QUOTED_RX = re.compile(r'"[^"]*"|\'[^\']*\'')
_BRACED_RX = re.compile(r"\{[^}]*\}|\[[^\]]*\]|\([^)]*\)")


def _public_rejected(text):
    """The public form of a rejection message.

    Quoted and braced spans are dropped, so an answer entry repr
    or a quoted corrected key never reaches public output. A
    message that is only generic words and a qid survives, for
    example "no item for qid q001". Anything left empty is "held".
    """
    out = _QUOTED_RX.sub("", str(text or ""))
    out = _BRACED_RX.sub("", out)
    out = re.sub(r"\s+", " ", out).strip(" ;:,.").strip()
    return out or "held"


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
    # ORDER-027 item 2: a rejected message can carry an answer
    # entry repr (%r) with corrected text, so quoted and braced
    # spans are dropped before printing. Accepted entries are
    # qids only already.
    print(json.dumps({"accepted": [a["qid"] for a in accepted],
                      "rejected": [_public_rejected(r) for r in rejected],
                      "dry_run": args.dry_run}))
    return 1 if rejected else 0


if __name__ == "__main__":
    sys.exit(main())
