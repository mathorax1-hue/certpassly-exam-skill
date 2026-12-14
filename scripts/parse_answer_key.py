"""Parse a CISA answer key from the stored PDF text layer.

Problem (t84u MM-15, CISA): 572 review items carry the fidelity reason
"key must be a single index; no text key and no pixel marks". The pilot
(t60u step 5, run 48307616456) found that 566 of those 572 items do
carry a text key: exactly one "Answer: [letter]" line in the PDF text,
naming an existing option. Five items have no Answer line and one
names a letter that is not a printed option.

t114 fix (ChatGPT section 14, Codex section 13, Dot section 14):
the original classification capped the valid letters at E, so
CISA-q1357 (stored options A-G, Answer F) was wrongly held as
"letter not an option". The valid letters are now derived from the
FULL source option set in the text itself, never truncated at E.
A caller-supplied option set is cross-checked against the text:
when it contradicts the source (for example a truncated A-E set
against A-G printed options) the item is held with
held_option_set_mismatch instead of being misclassified. The
source text is the authority; a caller set never narrows it.

This module only parses the line. It never applies a key. A parsed
candidate is returned as "recovered_pending_verification" and must
pass the independent verification plan before it is used:

1. Exactly one "Answer: [letter]" line exists in the PDF text.
2. The letter names an existing printed option.
3. A second independent read agrees: a re-extraction from the source
   page, or an OCR read of the rendered answer line. See
   confirm_recovered_key: a recovered key becomes "accepted" only
   when a second read names the same letter on the same source-span
   bytes with a recorded origin. One read alone never accepts a key.

A case failing any of the three stays held with its specific reason.
No key is accepted on the stored PDF text alone. Applying a parsed
key to the full set needs owner decision OD-14.

The parser reads stored text only. It never fetches a PDF, never
calls a model, and never changes a key.
"""
from __future__ import annotations

import hashlib
import re

ANSWER_LINE_RE = re.compile(r"^\s*Answer\s*:\s*(.*)$", re.IGNORECASE)
ANSWER_LETTER_RE = re.compile(r"^([A-Za-z])[.,;]?\s*$")
# Option labels at the start of a line: "(A)", "A.", "A)", "A:".
# The full alphabet is accepted here on purpose: an earlier
# classification capped the set at E and misclassified a valid F.
OPTION_LABEL_RE = re.compile(r"^\s*(?:\(([A-Z])\)|([A-Z])[.)]|([A-Z]):)")


def _label_of(match: re.Match) -> str:
    return match.group(1) or match.group(2) or match.group(3)


def derive_option_letters(pdf_text: str) -> set[str]:
    """Derive the printed option letters from the source text.

    Every line-start option label in the text is collected, so the
    set is the full source option set (A-G for CISA-q1357, not A-E).
    """
    letters: set[str] = set()
    for line in (pdf_text or "").splitlines():
        match = OPTION_LABEL_RE.match(line)
        if match:
            letters.add(_label_of(match).upper())
    return letters


def _span_sha256(pdf_text: str) -> str:
    return hashlib.sha256((pdf_text or "").encode("utf-8")).hexdigest()


def parse_answer_key(pdf_text: str, option_letters=None,
                     source_origin: str | None = None) -> dict:
    """Find the Answer line in stored PDF text and check it.

    pdf_text is the stored PDF text layer for one question.
    option_letters is an optional caller-supplied set of printed
    option letters, for example {"A", "B", "C", "D"}. When it is
    None the set is derived from the text. When it is supplied it
    is cross-checked against the text: a contradiction (the caller
    set omits a printed letter, or names one the text does not
    print) holds the item as held_option_set_mismatch, fail closed,
    instead of trusting the narrower set.
    source_origin names where the text came from (run and file);
    it is recorded on the result for the independent-read check.

    Returns a dict with status, letter (when one was found),
    verification_required, source_span_sha256, source_origin, and
    hold_reason when held:

    - recovered_pending_verification: exactly one Answer line and
      its letter names an existing option. The key is a candidate
      only; a second independent read must agree before it is used.
    - held_no_answer_line: no "Answer:" line exists in the text.
    - held_multiple_answer_lines: two or more "Answer:" lines exist.
    - held_answer_line_unparseable: an "Answer:" line exists but
      its content is not a single letter.
    - held_answer_letter_not_an_option: the single letter names no
      printed option.
    - held_option_set_mismatch: the caller-supplied option set
      contradicts the option letters printed in the source text.
    """
    derived = derive_option_letters(pdf_text)
    if option_letters is None:
        options = derived
    else:
        supplied = {(str(letter) or "").strip().upper()
                    for letter in (option_letters or [])}
        supplied.discard("")
        if supplied != derived:
            return {"status": "held_option_set_mismatch", "letter": None,
                    "verification_required": False,
                    "source_span_sha256": _span_sha256(pdf_text),
                    "source_origin": source_origin,
                    "hold_reason": "held_option_set_mismatch"}
        options = supplied
    answer_lines: list[str] = []
    for line in (pdf_text or "").splitlines():
        match = ANSWER_LINE_RE.match(line)
        if match:
            answer_lines.append(match.group(1).strip())
    base = {"source_span_sha256": _span_sha256(pdf_text),
            "source_origin": source_origin}
    if not answer_lines:
        return {"status": "held_no_answer_line", "letter": None,
                "verification_required": False,
                "hold_reason": "held_no_answer_line", **base}
    if len(answer_lines) > 1:
        return {"status": "held_multiple_answer_lines", "letter": None,
                "verification_required": False,
                "hold_reason": "held_multiple_answer_lines", **base}
    letter_match = ANSWER_LETTER_RE.match(answer_lines[0])
    if not letter_match:
        return {"status": "held_answer_line_unparseable", "letter": None,
                "verification_required": False,
                "hold_reason": "held_answer_line_unparseable", **base}
    letter = letter_match.group(1).upper()
    if letter not in options:
        return {"status": "held_answer_letter_not_an_option",
                "letter": letter, "verification_required": False,
                "hold_reason": "held_answer_letter_not_an_option", **base}
    return {"status": "recovered_pending_verification", "letter": letter,
            "verification_required": True, "hold_reason": None, **base}


def confirm_recovered_key(first: dict, second: dict | None) -> dict:
    """Accept a recovered key only when a second read agrees.

    first is a parse_answer_key result. second is the independent
    read: {"letter", "source_span_sha256", "source_origin",
    "reader"}. The key becomes "accepted" only when both reads
    name the same letter on the same source-span bytes and the
    second read records its origin. Any disagreement, any missing
    second read, any span mismatch, or any missing origin holds
    the key; one read alone never accepts it.
    """
    if not isinstance(first, dict) or (
            first.get("status") != "recovered_pending_verification"):
        return {"status": "held",
                "hold_reason": "held_first_read_not_recovered",
                "letter": first.get("letter") if isinstance(first, dict) else None}
    if not isinstance(second, dict):
        return {"status": "held",
                "hold_reason": "held_second_read_missing",
                "letter": first.get("letter")}
    letter = str(second.get("letter") or "").strip().upper()
    if not letter or letter != first.get("letter"):
        return {"status": "held", "hold_reason": "held_reads_disagree",
                "letter": first.get("letter")}
    if second.get("source_span_sha256") != first.get("source_span_sha256"):
        return {"status": "held",
                "hold_reason": "held_source_span_mismatch",
                "letter": first.get("letter")}
    if not str(second.get("source_origin") or "").strip():
        return {"status": "held",
                "hold_reason": "held_no_independent_origin",
                "letter": first.get("letter")}
    return {"status": "accepted", "letter": first.get("letter"),
            "hold_reason": None,
            "source_span_sha256": first.get("source_span_sha256"),
            "source_origin": second.get("source_origin"),
            "reader": second.get("reader")}


def check_no_key_change(before: dict, after: dict) -> dict:
    """Zero unintended-key-change check over a repair run.

    before and after map question id to key letter. Any letter
    change, any dropped id, or any added id is reported; the check
    passes only when both maps are identical.
    """
    changed: list[dict] = []
    for qid in sorted(set(before) | set(after)):
        if before.get(qid) != after.get(qid):
            changed.append({"question_id": qid,
                            "before": before.get(qid),
                            "after": after.get(qid)})
    return {"changed": changed, "changed_count": len(changed),
            "passed": not changed}
