"""Parse a CISA answer key from the stored PDF text layer.

Problem (t84u MM-15, CISA): 572 review items carry the fidelity reason
"key must be a single index; no text key and no pixel marks". The pilot
(t60u step 5, run 48307616456) found that 566 of those 572 items do
carry a text key: exactly one "Answer: [letter]" line in the PDF text,
naming an existing option. Five items have no Answer line and one
names a letter that is not a printed option.

This module only parses the line. It never applies a key. A parsed
candidate is returned as "recovered_pending_verification" and must
pass the independent verification plan before it is used:

1. Exactly one "Answer: [letter]" line exists in the PDF text.
2. The letter names an existing printed option.
3. A second independent read agrees: a re-extraction from the source
   page, or an OCR read of the rendered answer line.

A case failing any of the three stays held with its specific reason.
No key is accepted on the stored PDF text alone. Applying a parsed
key to the full set needs owner decision OD-14.

The parser reads stored text only. It never fetches a PDF, never
calls a model, and never changes a key.
"""
from __future__ import annotations

import re

ANSWER_LINE_RE = re.compile(r"^\s*Answer\s*:\s*(.*)$", re.IGNORECASE)
ANSWER_LETTER_RE = re.compile(r"^([A-Za-z])[.,;]?\s*$")


def parse_answer_key(pdf_text: str, option_letters) -> dict:
    """Find the Answer line in stored PDF text and check it.

    pdf_text is the stored PDF text layer for one question.
    option_letters is the set of printed option letters, for
    example {"A", "B", "C", "D"}.

    Returns a dict with status, letter (when one was found),
    verification_required, and hold_reason when held:

    - recovered_pending_verification: exactly one Answer line and
      its letter names an existing option. The key is a candidate
      only; a second independent read must agree before it is used.
    - held_no_answer_line: no "Answer:" line exists in the text.
    - held_multiple_answer_lines: two or more "Answer:" lines exist.
    - held_answer_line_unparseable: an "Answer:" line exists but
      its content is not a single letter.
    - held_answer_letter_not_an_option: the single letter names no
      printed option.
    """
    options = {(str(letter) or "").strip().upper()
               for letter in (option_letters or [])}
    options.discard("")
    answer_lines: list[str] = []
    for line in (pdf_text or "").splitlines():
        match = ANSWER_LINE_RE.match(line)
        if match:
            answer_lines.append(match.group(1).strip())
    if not answer_lines:
        return {"status": "held_no_answer_line", "letter": None,
                "verification_required": False,
                "hold_reason": "held_no_answer_line"}
    if len(answer_lines) > 1:
        return {"status": "held_multiple_answer_lines", "letter": None,
                "verification_required": False,
                "hold_reason": "held_multiple_answer_lines"}
    letter_match = ANSWER_LETTER_RE.match(answer_lines[0])
    if not letter_match:
        return {"status": "held_answer_line_unparseable", "letter": None,
                "verification_required": False,
                "hold_reason": "held_answer_line_unparseable"}
    letter = letter_match.group(1).upper()
    if letter not in options:
        return {"status": "held_answer_letter_not_an_option",
                "letter": letter, "verification_required": False,
                "hold_reason": "held_answer_letter_not_an_option"}
    return {"status": "recovered_pending_verification", "letter": letter,
            "verification_required": True, "hold_reason": None}
