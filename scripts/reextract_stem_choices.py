"""Re-extract the stem and choices of one question from stored source text.

Problem (t84u MM-15, CISM): the upstream PDF extractor loses one option
for some questions, so a four-option single_choice question arrives with
only three labeled choices. Two shapes occur, both seen in the stored
CISM run 47668602710:

1. Stem-swallowed option. The unlabeled option text is appended to the
   stem, either on the stem line itself after the closing "?" or ":",
   or on its own line before the first labeled option.
2. Joined options. An unlabeled line between two labeled options was
   folded into the previous option, so two options share one label.

The stored key letter indexes the true reading order, not the stored
labels, so this repair never flips a key. It rebuilds the options in
reading order, relabels them A, B, C, D in that order, and keeps the
stored key letter unchanged. The key is checked to be in range of the
repaired list; if it is not, the item is held.

The repair is a candidate, not a proof. It runs only when the number
of candidate fragments exactly equals the shortfall (expected options
minus labeled options). Any other count is held, never guessed: a
missing fragment, an ambiguous fragment count, or a fragment that
duplicates an existing option all stay held with a specific reason.
A repaired item is marked needs_verification and must be checked
against the explanation and the stored key before it is used.

This module reads stored source text only. It never fetches a PDF,
never calls a model, and never changes a key.
"""
from __future__ import annotations

import re

LABEL_RE = re.compile(r"^\s*(?:\(([A-H])\)|([A-H])[.)]|([A-H]):)\s*(.*)$")
INSTRUCTION_START = re.compile(
    r"^(choose|select|pick|mark|tick|check)\b", re.IGNORECASE)
SENTENCE_END = re.compile(r"[?:]")


def _label_of(match: re.Match) -> str:
    return match.group(1) or match.group(2) or match.group(3)


def _words(text: str) -> int:
    return len(text.split())


def _is_plausible_fragment(text: str) -> bool:
    """A fragment must read like an option, not like an instruction.

    At least two words, not a parenthesised note, and not a short
    instruction such as "Choose one." A real option can start with a
    verb, so verbs are not rejected; only instruction verbs are.
    """
    stripped = text.strip()
    if _words(stripped) < 2:
        return False
    if stripped.startswith("("):
        return False
    if INSTRUCTION_START.match(stripped):
        return False
    return True


def _stem_fragment(stem_text: str) -> tuple[str, str] | None:
    """Split a stem-swallowed option off the stem.

    Returns (clean_stem, fragment) when the stem text ends with a
    sentence boundary ("?" or ":") followed by non-empty text that
    reads like an option. Returns None when the stem has no trailing
    text after its final boundary.
    """
    matches = list(SENTENCE_END.finditer(stem_text))
    if not matches:
        return None
    last = matches[-1]
    head = stem_text[: last.end()].strip()
    tail = stem_text[last.end():].strip()
    if not tail:
        return None
    if not _is_plausible_fragment(tail):
        return None
    return head, tail


def reextract(source_text: str, key_letter: str,
              expected_options: int = 4) -> dict:
    """Rebuild stem and options from stored source text.

    source_text is the raw PDF text layer for one question, one line
    per line. key_letter is the stored key letter, which indexes the
    true reading order. expected_options is the option count the
    question type requires (4 for a four-option single_choice).

    Returns a dict with status "repaired", "unchanged" or "held",
    plus stem, options (list of texts in reading order), key,
    notes, needs_verification, and hold_reason when held.
    """
    lines = [line.strip() for line in (source_text or "").splitlines()]
    lines = [line for line in lines if line]
    labeled: list[tuple[int, str, str]] = []
    unlabeled_option_lines: list[tuple[int, str]] = []
    first_label_index: int | None = None
    for index, line in enumerate(lines):
        match = LABEL_RE.match(line)
        if match:
            if first_label_index is None:
                first_label_index = index
            labeled.append((index, _label_of(match), match.group(4).strip()))
        elif first_label_index is not None:
            unlabeled_option_lines.append((index, line))
    if not labeled:
        return {"status": "held", "stem": "", "options": [],
                "key": key_letter, "notes": [],
                "needs_verification": False,
                "hold_reason": "held_no_labeled_options"}
    stem_lines = lines[:first_label_index]
    stem_text = " ".join(stem_lines).strip()
    shortfall = expected_options - len(labeled)
    if shortfall <= 0:
        options = [text for _, _, text in labeled]
        return {"status": "unchanged", "stem": stem_text,
                "options": options, "key": key_letter,
                "notes": ["option count already meets expected count"],
                "needs_verification": False, "hold_reason": None}
    fragments: list[tuple[int, str]] = []
    stem_result = _stem_fragment(stem_text)
    clean_stem = stem_text
    if stem_result is not None:
        clean_stem, fragment = stem_result
        fragments.append((-1, fragment))
    for index, line in unlabeled_option_lines:
        if not _is_plausible_fragment(line):
            continue
        fragments.append((index, line))
    if len(fragments) < shortfall:
        return {"status": "held", "stem": stem_text, "options": [],
                "key": key_letter,
                "notes": ["found %d fragment(s), need %d"
                          % (len(fragments), shortfall)],
                "needs_verification": False,
                "hold_reason": "held_missing_option_no_fragment"}
    if len(fragments) > shortfall:
        return {"status": "held", "stem": stem_text, "options": [],
                "key": key_letter,
                "notes": ["found %d fragment(s), need %d"
                          % (len(fragments), shortfall)],
                "needs_verification": False,
                "hold_reason": "held_ambiguous_fragment_count"}
    fragment_texts = {text for _, text in fragments}
    labeled_texts = {text for _, _, text in labeled}
    if fragment_texts & labeled_texts:
        return {"status": "held", "stem": stem_text, "options": [],
                "key": key_letter,
                "notes": ["fragment repeats an existing option"],
                "needs_verification": False,
                "hold_reason": "held_fragment_duplicates_option"}
    by_position: list[tuple[int, str]] = []
    for index, _, text in labeled:
        by_position.append((index, text))
    by_position.extend(fragments)
    by_position.sort(key=lambda item: item[0])
    options = [text for _, text in by_position]
    if len(options) != expected_options:
        return {"status": "held", "stem": stem_text, "options": [],
                "key": key_letter,
                "notes": ["rebuilt %d options, expected %d"
                          % (len(options), expected_options)],
                "needs_verification": False,
                "hold_reason": "held_option_count_mismatch"}
    key = (key_letter or "").strip().upper()
    key_index = ord(key) - ord("A") if len(key) == 1 and "A" <= key <= "H" else -1
    if key_index < 0 or key_index >= len(options):
        return {"status": "held", "stem": clean_stem, "options": options,
                "key": key_letter,
                "notes": ["key %s is outside the repaired option list"
                          % key_letter],
                "needs_verification": False,
                "hold_reason": "held_key_out_of_range"}
    return {"status": "repaired", "stem": clean_stem, "options": options,
            "key": key_letter,
            "notes": ["rebuilt %d options from %d labeled plus %d fragment(s)"
                      % (len(options), len(labeled), len(fragments)),
                      "key letter kept unchanged; it indexes reading order"],
            "needs_verification": True, "hold_reason": None}
