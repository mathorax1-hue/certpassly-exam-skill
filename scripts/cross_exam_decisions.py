#!/usr/bin/env python3
"""Cross-exam pick-one decisions (P10, ORDER-028 item A).

The flag-only part of P10 lives in scripts/cross_exam_dupes.py:
collisions are reported, never held, and both questions stay in
their exams. The owner decides on a pick-one card in the review
pack (keep in both exams, keep in one exam, mark as a variant).
This module is the round-trip for that decision:

1. The owner answers the pick-one card in the review pack.
   scripts/apply_review_answers.py validates the answer and
   records it as a row in the owner-corrections file, using
   decision_row() below.
2. The next build reads the decision back. load_decisions()
   reads the decision rows from the corrections files of the
   exams in the pair (a decision may have been recorded while
   answering either exam's pack, so both files are read).
3. apply_decisions() applies it: the kept question stays, the
   dropped question is held with a reason naming the decision,
   and a keep-both or mark-as-variant decision holds nothing.
   scripts/apply_cross_exam_decisions.py is the build step that
   writes the holds file for one exam.

Rules:
- Without a decision, a collision is still reported and not
  held. The P10 flag-only rule never changes.
- A hold applies only to that single question (t438u). It never
  holds or fails the whole exam, the vendor, the certification,
  or any other phase. This module only names held questions.
- A decision row that names an exam or a question outside its
  pair, or a decision value outside the known three, is
  ignored, never guessed. The pair stays undecided.
- Decisions are matched by fingerprint, the sha256 of the
  normalized stem and option set from cross_exam_dupes.py. A
  question key alone is not enough: the same key in a later
  run may hold a different question.
- No question text, no answer key and no stem is stored here.
  A decision row names exams, question keys and the decision
  only, so it is safe to keep in the corrections file.
"""
from __future__ import annotations

import json
from datetime import date
from pathlib import Path

DECISION_KEEP_BOTH = "keep_in_both"
DECISION_KEEP_ONE = "keep_in_one_exam"
DECISION_MARK_VARIANT = "mark_as_variant"
DECISIONS = (DECISION_KEEP_BOTH, DECISION_KEEP_ONE, DECISION_MARK_VARIANT)

# Owner decision labels written to the corrections file. A row
# about a dropped question says dropped; a row about a kept
# question says kept. The vendor owner-corrections loader skips
# rows with no stem, so these rows never act as text corrections.
OWNER_DECISION_DROPPED = "dropped_by_cross_exam_decision"
OWNER_DECISION_KEPT = "kept_by_cross_exam_decision"


def pick_one_choices(pair: dict) -> list[str]:
    """Answer values for one pair's pick-one card.

    keep_in_both keeps the question in both exams,
    keep_in_<exam> keeps it in that exam only, and
    mark_as_variant keeps both and marks them variants.
    """
    exam_a = str((pair or {}).get("exam_a") or "").strip()
    exam_b = str((pair or {}).get("exam_b") or "").strip()
    choices = [DECISION_KEEP_BOTH]
    for exam in (exam_a, exam_b):
        if exam:
            choices.append("keep_in_" + exam)
    choices.append(DECISION_MARK_VARIANT)
    return choices


def choice_keep_exam(choice: str, pair: dict) -> str | None:
    """The exam a keep_in_<exam> answer names, or None.

    keep_in_both and mark_as_variant name no exam. An answer
    naming an exam outside the pair is not a keep exam here:
    the caller treats it as invalid, never guessed.
    """
    value = str(choice or "").strip()
    if not value.startswith("keep_in_"):
        return None
    exam = value[len("keep_in_"):]
    if exam in (str((pair or {}).get("exam_a") or "").strip(),
                str((pair or {}).get("exam_b") or "").strip()) \
            and exam not in ("both", "one_exam"):
        return exam
    return None


def _prefixed(exam: str, question: str) -> str:
    exam = str(exam or "").strip()
    question = str(question or "").strip()
    if exam and question and not question.startswith(exam + "-"):
        return exam + "-" + question
    return question


def decision_row(pair: dict, answer: str, exam_code: str = "",
                 run_id: str = "", corrected_at: str = "") -> dict | None:
    """One owner-corrections row for a pick-one answer.

    answer is one value from pick_one_choices(pair). For a
    keep_in_<exam> answer the row is keyed by the dropped
    question, because the dropped exam's build is the one that
    must hold it. For keep_in_both and mark_as_variant the row
    is keyed by the answering exam's own question, and it holds
    nothing. Returns None when the answer is not a valid choice
    for the pair. The row carries no stem and no question text.
    """
    pair = pair or {}
    exam_a = str(pair.get("exam_a") or "").strip()
    exam_b = str(pair.get("exam_b") or "").strip()
    question_a = str(pair.get("question_a") or "").strip()
    question_b = str(pair.get("question_b") or "").strip()
    fingerprint = str(pair.get("fingerprint") or "").strip()
    if not exam_a or not exam_b or not question_a \
            or not question_b or not fingerprint:
        return None
    answer = str(answer or "").strip()
    if answer not in pick_one_choices(pair):
        return None
    keep_exam = choice_keep_exam(answer, pair)
    if answer == DECISION_KEEP_ONE and keep_exam is None:
        return None
    if keep_exam is not None:
        if keep_exam == exam_a:
            keep_question, drop_exam, drop_question = \
                question_a, exam_b, question_b
        else:
            keep_question, drop_exam, drop_question = \
                question_b, exam_a, question_a
        question_key = _prefixed(drop_exam, drop_question)
        owner_decision = OWNER_DECISION_DROPPED
        decision = DECISION_KEEP_ONE
    else:
        keep_question, drop_exam, drop_question = \
            "", "", ""
        own_question = question_a if str(exam_code or "").strip() == exam_a \
            else question_b
        question_key = _prefixed(exam_code, own_question)
        owner_decision = OWNER_DECISION_KEPT
        decision = answer
    return {
        "question_key": question_key,
        "owner_decision": owner_decision,
        "cross_exam_decision": decision,
        "keep_exam": keep_exam or None,
        "keep_question": _prefixed(keep_exam, keep_question)
                         if keep_exam else None,
        "drop_exam": drop_exam or None,
        "drop_question": _prefixed(drop_exam, drop_question)
                         if drop_exam else None,
        "exam_a": exam_a,
        "exam_b": exam_b,
        "question_a": _prefixed(exam_a, question_a),
        "question_b": _prefixed(exam_b, question_b),
        "fingerprint": fingerprint,
        "match_type": str(pair.get("match_type") or "").strip() or None,
        "cert": str(pair.get("cert") or "").strip() or None,
        "corrected_by": "owner",
        "corrected_at": (corrected_at or str(date.today())),
        "source": "review pack run %s cross-exam pick-one"
                  % str(run_id or ""),
    }


def _is_valid_decision(row: dict) -> bool:
    """True when a corrections row is a usable cross-exam decision.

    The decision value must be one of the known three, the
    fingerprint must be present, and a keep-in-one-exam decision
    must name a keep exam inside the pair and a drop exam that is
    the other exam. Anything else is ignored, never guessed.
    """
    if not isinstance(row, dict):
        return False
    if str(row.get("cross_exam_decision") or "").strip() not in DECISIONS:
        return False
    if not str(row.get("fingerprint") or "").strip():
        return False
    exam_a = str(row.get("exam_a") or "").strip()
    exam_b = str(row.get("exam_b") or "").strip()
    if not exam_a or not exam_b or exam_a == exam_b:
        return False
    if row.get("cross_exam_decision") == DECISION_KEEP_ONE:
        keep_exam = str(row.get("keep_exam") or "").strip()
        drop_exam = str(row.get("drop_exam") or "").strip()
        if keep_exam not in (exam_a, exam_b):
            return False
        if drop_exam not in (exam_a, exam_b) or drop_exam == keep_exam:
            return False
    return True


def load_decisions(paths) -> dict:
    """{fingerprint: decision row} from corrections files.

    A row counts only when _is_valid_decision accepts it. Paths
    are read in order; a later file wins for the same
    fingerprint, so a newer decision replaces an older one. A
    missing or unreadable file means no decisions from it, never
    a failure: without a decision the pair stays flagged only.
    """
    out: dict[str, dict] = {}
    for path in paths or []:
        try:
            if not path or not Path(path).is_file():
                continue
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        rows = data.get("corrections") or data.get("items") or []
        if not isinstance(rows, list):
            continue
        for row in rows:
            if not _is_valid_decision(row):
                continue
            out[str(row["fingerprint"])] = dict(row)
    return out


def find_decision_files(root, exam_codes, explicit=None) -> list[Path]:
    """Existing corrections files that may hold a decision.

    The decision may have been recorded while answering either
    exam's pack, so both exams' files are listed. The canonical
    spots are exams/<CODE>/review/owner-corrections.json under
    the workspace root, plus review/owner-corrections.json under
    the root. Explicit paths come first. Only files that exist
    are returned.
    """
    candidates: list[Path] = []
    for path in explicit or []:
        if path:
            candidates.append(Path(path))
    codes = []
    for code in exam_codes or []:
        code = str(code or "").strip()
        if code and code not in codes:
            codes.append(code)
    if root:
        root = Path(root)
        for code in codes:
            candidates.append(root / "exams" / code / "review"
                              / "owner-corrections.json")
        candidates.append(root / "review" / "owner-corrections.json")
    seen: set[str] = set()
    out: list[Path] = []
    for path in candidates:
        key = str(path)
        if key in seen:
            continue
        seen.add(key)
        if path.is_file():
            out.append(path)
    return out


def load_report(path) -> dict | None:
    """A cross-exam report dict, or None when it cannot be read."""
    try:
        if not path or not Path(path).is_file():
            return None
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def pairs_from_report(report) -> list[dict]:
    """The pair list of a cross-exam report, or [].

    A pair needs both exams, both questions and a fingerprint.
    Anything else is skipped, never guessed.
    """
    if not isinstance(report, dict):
        return []
    pairs = report.get("pairs") or []
    if not isinstance(pairs, list):
        return []
    out = []
    for pair in pairs:
        if not isinstance(pair, dict):
            continue
        if not str(pair.get("exam_a") or "").strip() \
                or not str(pair.get("exam_b") or "").strip() \
                or not str(pair.get("question_a") or "").strip() \
                or not str(pair.get("question_b") or "").strip() \
                or not str(pair.get("fingerprint") or "").strip():
            continue
        out.append(pair)
    return out


def pair_status(pair: dict, decisions: dict) -> tuple[str, dict | None]:
    """("awaiting_decision", None) or ("decided", decision row)."""
    decision = (decisions or {}).get(str((pair or {}).get("fingerprint") or ""))
    if decision is None:
        return "awaiting_decision", None
    return "decided", decision


def _hold_reason(decision: dict) -> str:
    """The hold reason for a dropped question, naming the decision."""
    keep = str(decision.get("keep_question") or "").strip()
    drop = str(decision.get("drop_question") or "").strip()
    when = str(decision.get("corrected_at") or "").strip()
    reason = ("cross_exam_decision: keep %s over %s "
              "(owner decision keep_in_one_exam" % (keep, drop))
    if when:
        reason += ", %s" % when
    return reason + ")"


def apply_decisions(pairs: list[dict], decisions: dict,
                    cert: str = "") -> dict:
    """Apply decisions to report pairs.

    Returns {"held": [...], "kept": [...], "decided": n,
    "undecided": n, "ignored": [...]}. A held entry names one
    dropped question with its exam, its hold reason naming the
    decision, and the pair it came from. A kept entry names one
    question that stays. Without a decision a pair is undecided
    and both questions are kept: the flag-only rule. A decision
    row that names an exam or a question outside its pair is
    listed under ignored and the pair stays undecided.
    """
    held: list[dict] = []
    kept: list[dict] = []
    ignored: list[dict] = []
    decided = 0
    undecided = 0
    for pair in pairs or []:
        exam_a = str(pair.get("exam_a") or "").strip()
        exam_b = str(pair.get("exam_b") or "").strip()
        question_a = str(pair.get("question_a") or "").strip()
        question_b = str(pair.get("question_b") or "").strip()
        fingerprint = str(pair.get("fingerprint") or "").strip()
        decision = (decisions or {}).get(fingerprint)
        if decision is None:
            undecided += 1
            for exam, question in ((exam_a, question_a),
                                   (exam_b, question_b)):
                kept.append({"exam": exam, "question_key": question,
                             "decision": None, "fingerprint": fingerprint,
                             "match_type": str(pair.get("match_type") or "")})
            continue
        value = str(decision.get("cross_exam_decision") or "").strip()
        # A decision is for one pair only. The same question can
        # collide with a third exam under the same fingerprint, so
        # the decision row's exam pair must match this pair's
        # exams; a row for another pair is ignored and this pair
        # stays undecided, never guessed.
        row_exams = {str(decision.get("exam_a") or "").strip(),
                     str(decision.get("exam_b") or "").strip()}
        if row_exams != {exam_a, exam_b}:
            ignored.append({
                "fingerprint": fingerprint,
                "reason": "decision names a different exam pair",
                "decision": value})
            undecided += 1
            for exam, question in ((exam_a, question_a),
                                   (exam_b, question_b)):
                kept.append({"exam": exam, "question_key": question,
                             "decision": None,
                             "fingerprint": fingerprint,
                             "match_type": str(pair.get("match_type") or "")})
            continue
        keep_exam = str(decision.get("keep_exam") or "").strip() \
            if value == DECISION_KEEP_ONE else ""
        drop_exam = str(decision.get("drop_exam") or "").strip() \
            if value == DECISION_KEEP_ONE else ""
        if value == DECISION_KEEP_ONE:
            keep_question = question_a if keep_exam == exam_a \
                else question_b if keep_exam == exam_b else ""
            drop_question = question_b if drop_exam == exam_b \
                else question_a if drop_exam == exam_a else ""
            if not keep_question or not drop_question:
                ignored.append({
                    "fingerprint": fingerprint,
                    "reason": "decision names an exam outside the pair",
                    "decision": value})
                undecided += 1
                for exam, question in ((exam_a, question_a),
                                       (exam_b, question_b)):
                    kept.append({"exam": exam, "question_key": question,
                                 "decision": None,
                                 "fingerprint": fingerprint,
                                 "match_type": str(pair.get("match_type") or "")})
                continue
            decided += 1
            held.append({
                "exam": drop_exam,
                "question_key": drop_question,
                "reason": _hold_reason(decision),
                "decision": value,
                "keep_exam": keep_exam,
                "keep_question": _prefixed(keep_exam, keep_question),
                "drop_exam": drop_exam,
                "drop_question": _prefixed(drop_exam, drop_question),
                "fingerprint": fingerprint,
                "match_type": str(pair.get("match_type") or ""),
                "cert": cert or str(pair.get("cert") or ""),
                "decided_at": str(decision.get("corrected_at") or ""),
            })
            kept.append({"exam": keep_exam, "question_key": keep_question,
                         "decision": value, "fingerprint": fingerprint,
                         "match_type": str(pair.get("match_type") or "")})
        else:
            decided += 1
            for exam, question in ((exam_a, question_a),
                                   (exam_b, question_b)):
                kept.append({"exam": exam, "question_key": question,
                             "decision": value, "fingerprint": fingerprint,
                             "match_type": str(pair.get("match_type") or "")})
    return {"held": held, "kept": kept, "decided": decided,
            "undecided": undecided, "ignored": ignored}


def holds_for_exam(result: dict, exam_code: str) -> list[dict]:
    """The held entries of one exam, in pair order."""
    exam_code = str(exam_code or "").strip()
    return [h for h in (result or {}).get("held") or []
            if str(h.get("exam") or "").strip() == exam_code]


def kept_for_exam(result: dict, exam_code: str) -> list[dict]:
    """The kept entries of one exam, in pair order."""
    exam_code = str(exam_code or "").strip()
    return [k for k in (result or {}).get("kept") or []
            if str(k.get("exam") or "").strip() == exam_code]
