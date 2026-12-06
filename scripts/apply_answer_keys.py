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
- an item whose researched answer names no matching option ships
  flagged, not held (ORDER-027 item 7, owner rule t436u; Exam
  ruling in ORDER-028 addendum A1 names the flag
  invalid_researched_key): the answer letter cannot be mapped to
  a choice id, so no key is invented
  (answer_key null, status answer_not_found, scoring_excluded true,
  reviewer_needed true). The flag invalid_researched_key, the reason
  naming the letter and why it could not be mapped, and the
  confidence level go in the ready-flags sidecar
  (exams/<CODE>/review/ready-flags-<CODE>.json, scripts/ready_flags.py)
  and in the applied report. The owner key (the PDF answer letter)
  is recorded there, never guessed into a choice id.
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
        [--ready-flags <ready-flags-<CODE>.json>]
--output defaults to --site-file (apply in place). Exit 0 when the
record was applied, even when some items were held (a hold is not
a failure). Exit 0 with an empty report when the record file does
not exist (the step is a no-op then). Exit 1 on a real error
(missing site file, bad record JSON).
"""
from __future__ import annotations

import argparse
import json
import re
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


def parse_answer_letters(raw):
    """Bare option letters from a raw answer value, or None.

    Accepts a bare letter ("B", "b"), a label ("B.", "(B)", "B)"),
    a label word ("Option B", "Answer: B"), and a list ("B, D",
    "B and D", "B D"). A list value (["B", "D"]) is joined first.
    Anything else (prose such as "A. Attack", a letter past H, a
    missing letter) gives None, so the caller never guesses a key.
    The letters come back sorted, upper case, duplicates removed."""
    if isinstance(raw, (list, tuple)):
        raw = " ".join(str(v or "") for v in raw)
    if not isinstance(raw, str):
        return None
    s = raw.strip()
    if not s:
        return None
    # Label words only, whole words: "Option B", "Answer: B".
    s = re.sub(r"\b(and|options?|answers?)\b", "", s, flags=re.I)
    # Separators: spaces, commas, semicolons, slashes, dots, parens.
    s = re.sub(r"[\s,;+&/\\.\-():]", "", s)
    if not s:
        return None
    letters = s.upper()
    if any(c.lower() not in LETTERS for c in letters):
        return None
    return sorted(set(letters))


def letters_to_indexes(letters, choice_count: int):
    """0-based option indexes for a letter answer ("BE" -> [1, 4]),
    or None when a letter is not a valid option (not a to h, or past
    the last choice). Accepts a bare letter, a label ("B.", "(B)",
    "Option B", "Answer: B") and a list ("B, D", "B and D"). A None
    means the researched key cannot be applied as written, so the
    item ships flagged with the owner key (ORDER-027 item 7), never
    guessed."""
    parsed = parse_answer_letters(letters)
    if parsed is None:
        return None
    out = []
    for ch in parsed:
        idx = LETTERS.index(ch.lower())
        if idx >= choice_count:
            return None
        out.append(idx)
    if not out:
        return None
    return sorted(set(out))


def unmapped_reason(raw, choice_count: int) -> str:
    """Why a raw answer cannot be mapped to choice ids, in words.

    Names the answer letter and the cause: not a clean letter list,
    or a letter past the last option."""
    parsed = parse_answer_letters(raw)
    if parsed is None:
        last = LETTERS[min(choice_count, len(LETTERS)) - 1].upper()
        return ("answer %r is not a clean letter list, so no letter "
                "can be mapped to a choice id (the question has %d "
                "options, A to %s)" % (raw, choice_count, last))
    last = LETTERS[min(choice_count, len(LETTERS)) - 1].upper()
    bad = [c for c in parsed if LETTERS.index(c.lower()) >= choice_count]
    return ("answer letter %s has no matching option: the question "
            "has %d options (A to %s)"
            % (", ".join(bad), choice_count, last))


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


def _flag_entry(question_key, researched, choice_count, pct,
                citation=""):
    """The ready-flags sidecar entry for an invalid researched key.

    Confidence is the C4 pdf_only floor of 30: the researched key
    is invalid, so its record pct does not apply to the shipped
    item (only the PDF supports the letter). Never 100. The
    citation is the record's official source URL, or "" when the
    record has none; no URL is ever invented."""
    clean = str(citation or "").strip()
    if not clean.startswith("https://"):
        clean = ""
    pct_value = 30
    source = "c4_pdf_only"
    try:
        import ready_flags as _rf
        pct_value = _rf.C4_PDF_ONLY
        source = _rf.C4_SOURCE_PDF_ONLY
        return _rf.build_entry(
            question_key, ["invalid_researched_key"],
            "The researched answer key is invalid: it names no "
            "matching option. "
            + unmapped_reason(researched, choice_count)
            + ". The owner key is recorded; no key was invented.",
            pct_value, source, "answer_not_found",
            citation=clean)
    except ImportError:
        pass
    entry = {
        "question_key": str(question_key or "").strip(),
        "flags": ["invalid_researched_key"],
        "flag_reason": ("The researched answer key is invalid: it "
                        "names no matching option. "
                        + unmapped_reason(researched, choice_count)
                        + ". The owner key is recorded; no key was "
                        "invented."),
        "confidence_pct": int(pct_value),
        "confidence_source": source,
        "reviewer_needed": True,
        "answer_status": "answer_not_found",
    }
    if str(citation or "").strip().startswith("https://"):
        entry["citation"] = str(citation).strip()
    return entry


def apply(site_file: Path, record: dict, explanations_dirs=None,
          output: Path | None = None, ready_flags_path=None) -> dict:
    """Apply one answer-keys record to a built site file.

    Returns a report with the applied (shipped) items, each with
    the four fields, the held items with their reasons, and the
    ready_flags entries for items shipped flagged. The site file is
    written to output (default: in place). When ready_flags_path is
    given, the flag entries are merged into that sidecar file."""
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
    ready_flags: list[dict] = []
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
        if isinstance(researched, (list, tuple)):
            # A list-form key (["B", "D"]) joins to one string first,
            # so the parser reads the letters, not the brackets.
            researched = " ".join(str(v or "") for v in researched)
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
                # ORDER-027 item 7 (t436u): the researched answer names
                # no matching option, so no key can be applied. The item
                # still ships to ready, flagged, with the owner key
                # recorded and no key invented: answer_not_found, null
                # key, scoring excluded, reviewer needed. It is not held.
                answer["answer_key"] = None
                answer["status"] = "answer_not_found"
                answer["scoring_excluded"] = True
                answer["reviewer_needed"] = True
                if citation.startswith("https://"):
                    answer["references"] = [citation]
                question["answer"] = answer
                entry = _flag_entry(key, researched, len(choices), pct,
                                    citation=citation)
                ready_flags.append(entry)
                applied.append({
                    "question_key": key,
                    "pdf_answer": pdf_answer,
                    "researched_answer": researched,
                    "shipped_key": None,
                    "confidence_level": level,
                    "confidence_pct": pct,
                    "citation_url": citation,
                    "answer_status": "answer_not_found",
                    "explanation_merged": explanation_merged,
                    "flag": "invalid_researched_key",
                    "flag_reason": entry["flag_reason"],
                    "flag_confidence_pct": entry["confidence_pct"],
                    "flag_confidence_source": entry["confidence_source"],
                })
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
            # t436u: every flagged item has reviewer_needed true,
            # including a low confidence researched key. A
            # researched_unverified key is flagged; a
            # researched_official key is verified and is not.
            answer["reviewer_needed"] = (status == "researched_unverified")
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
                # t436u: the flag, reason and reviewer flag for the
                # ready-flags sidecar. A researched_official key
                # carries no flag.
                "flag": ("researched_unverified"
                         if status == "researched_unverified" else None),
                "flag_reason": (
                    "The researched key is not verified against "
                    "official vendor sources. The item ships with "
                    "the researched key, the citation, and "
                    "reviewer_needed true."
                    if status == "researched_unverified" else ""),
                "reviewer_needed": answer["reviewer_needed"],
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
                # t436u: the flag, reason and reviewer flag for the
                # ready-flags sidecar.
                "flag": "answer_not_found",
                "flag_reason": ("No answer key was found. No key was "
                                "invented. The item ships with a null "
                                "key, scoring excluded, and "
                                "reviewer_needed true, so a reviewer "
                                "must supply the key before publish."),
                "reviewer_needed": True,
            })
    out = Path(output) if output is not None else Path(site_file)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(site, indent=2, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    if ready_flags_path is not None and ready_flags:
        try:
            import ready_flags as _rf
            _rf.write_sidecar(ready_flags_path,
                              str((record or {}).get("exam") or ""),
                              ready_flags)
        except ImportError:
            pass
    return {
        "rule": "t416u",
        "exam": str((record or {}).get("exam") or ""),
        "applied": applied,
        "held": held,
        "ready_flags": ready_flags,
        "applied_count": len(applied),
        "held_count": len(held),
        "flagged_count": len(ready_flags),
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
    ap.add_argument("--ready-flags", type=Path, default=None,
                    help="ready-flags sidecar to merge flagged items into "
                    "(exams/<CODE>/review/ready-flags-<CODE>.json)")
    args = ap.parse_args(argv)
    if not args.site_file.is_file():
        print("apply_answer_keys: site file not found: %s" % args.site_file,
              file=sys.stderr)
        return 1
    if not args.record.is_file():
        # No record: the step is a no-op, not a failure. A run
        # without an answer-keys record keeps today's behavior.
        report = {"rule": "t416u", "exam": "", "applied": [], "held": [],
                  "ready_flags": [], "applied_count": 0, "held_count": 0,
                  "flagged_count": 0, "shipped_count": 0}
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
                       args.output, args.ready_flags)
    except (OSError, ValueError) as exc:
        print("apply_answer_keys: %s" % exc, file=sys.stderr)
        return 1
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n",
                               encoding="utf-8")
    print("apply_answer_keys: %d applied, %d held, %d flagged"
          % (report["applied_count"], report["held_count"],
             report["flagged_count"]))
    for entry in report["held"]:
        print("apply_answer_keys: held %s: %s"
              % (entry.get("question_key"), entry.get("reason")))
    for entry in report["ready_flags"]:
        print("apply_answer_keys: flagged %s: %s"
              % (entry.get("question_key"),
                 ", ".join(entry.get("flags") or [])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
