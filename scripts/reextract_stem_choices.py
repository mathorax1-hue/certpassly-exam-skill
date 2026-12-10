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

t114 fix (ChatGPT section 11, Codex section 13, Dot section 14):
every result pins the source-span bytes (SHA-256 of the source
text) and the source origin, so a repair can be traced to the exact
stored bytes it came from. bind_repaired_options rebinds the
repaired options to exact graded option IDs before import and
fails on a missing, out-of-range or competing graded option.
accept_repaired converts a provisional repair to accepted only
when an independent source verification agrees on the same span;
without it the repair stays provisional. Disputed items stay held:
when the caller passes the item id in held_ids, reextract holds
it as held_disputed without attempting a repair.

This module reads stored source text only. It never fetches a PDF,
never calls a model, and never changes a key.
"""
from __future__ import annotations

import hashlib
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


def _norm_text(text: str) -> str:
    """Exact-text comparison form: whitespace collapsed, lowercased,
    trailing sentence punctuation stripped."""
    return " ".join(str(text).split()).lower().strip(" .")


def _span_sha256(source_text: str) -> str:
    return hashlib.sha256((source_text or "").encode("utf-8")).hexdigest()


def reextract(source_text: str, key_letter: str,
              expected_options: int = 4, source_origin: str | None = None,
              question_id: str | None = None,
              held_ids=None) -> dict:
    """Rebuild stem and options from stored source text.

    source_text is the raw PDF text layer for one question, one line
    per line. key_letter is the stored key letter, which indexes the
    true reading order. expected_options is the option count the
    question type requires (4 for a four-option single_choice).
    source_origin names where the text came from (run and file) and
    is recorded on the result with source_span_sha256, the SHA-256
    of the source text bytes. question_id with held_ids holds a
    disputed item as held_disputed without attempting a repair.

    Returns a dict with status "repaired", "unchanged" or "held",
    plus stem, options (list of texts in reading order), key,
    notes, needs_verification, source_span_sha256, source_origin,
    and hold_reason when held.
    """
    span = _span_sha256(source_text)
    if question_id is not None and held_ids and question_id in held_ids:
        return {"status": "held", "stem": "", "options": [],
                "key": key_letter, "notes": ["item is disputed; held"],
                "needs_verification": False,
                "hold_reason": "held_disputed",
                "source_span_sha256": span, "source_origin": source_origin}

    def out(status, stem, options, key, notes, needs, reason):
        return {"status": status, "stem": stem, "options": options,
                "key": key, "notes": notes,
                "needs_verification": needs, "hold_reason": reason,
                "source_span_sha256": span, "source_origin": source_origin}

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
        return out("held", "", [], key_letter, [], False,
                   "held_no_labeled_options")
    stem_lines = lines[:first_label_index]
    stem_text = " ".join(stem_lines).strip()
    shortfall = expected_options - len(labeled)
    if shortfall <= 0:
        options = [text for _, _, text in labeled]
        return out("unchanged", stem_text, options, key_letter,
                   ["option count already meets expected count"],
                   False, None)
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
        return out("held", stem_text, [], key_letter,
                   ["found %d fragment(s), need %d"
                    % (len(fragments), shortfall)],
                   False, "held_missing_option_no_fragment")
    if len(fragments) > shortfall:
        return out("held", stem_text, [], key_letter,
                   ["found %d fragment(s), need %d"
                    % (len(fragments), shortfall)],
                   False, "held_ambiguous_fragment_count")
    fragment_texts = {text for _, text in fragments}
    labeled_texts = {text for _, _, text in labeled}
    if fragment_texts & labeled_texts:
        return out("held", stem_text, [], key_letter,
                   ["fragment repeats an existing option"],
                   False, "held_fragment_duplicates_option")
    by_position: list[tuple[int, str]] = []
    for index, _, text in labeled:
        by_position.append((index, text))
    by_position.extend(fragments)
    by_position.sort(key=lambda item: item[0])
    options = [text for _, text in by_position]
    if len(options) != expected_options:
        return out("held", stem_text, [], key_letter,
                   ["rebuilt %d options, expected %d"
                    % (len(options), expected_options)],
                   False, "held_option_count_mismatch")
    key = (key_letter or "").strip().upper()
    key_index = ord(key) - ord("A") if len(key) == 1 and "A" <= key <= "H" else -1
    if key_index < 0 or key_index >= len(options):
        return out("held", clean_stem, options, key_letter,
                   ["key %s is outside the repaired option list"
                    % key_letter],
                   False, "held_key_out_of_range")
    return out("repaired", clean_stem, options, key_letter,
               ["rebuilt %d options from %d labeled plus %d fragment(s)"
                % (len(options), len(labeled), len(fragments)),
                "key letter kept unchanged; it indexes reading order"],
               True, None)


def bind_repaired_options(result: dict, graded_options: list[dict]) -> dict:
    """Rebind repaired options to exact graded option IDs before import.

    result is a reextract result with status "repaired". graded_options
    is the list of exact graded options from the package, each
    {"id": <stable graded option id>, "text": <exact option text>}.
    Every repaired option must match exactly one graded option by
    exact normalized text, and the stored key letter must point at
    one of them. A repaired option with no graded match fails as
    held_missing_graded_option; one matching two or more graded
    options fails as held_competing_graded_option; a key outside
    the bound list fails as held_key_out_of_range. Nothing is
    guessed: any failure holds the item for a human decision.
    """
    span = result.get("source_span_sha256") if isinstance(result, dict) else None
    origin = result.get("source_origin") if isinstance(result, dict) else None

    def held(reason, detail):
        return {"status": "held", "hold_reason": reason,
                "notes": [detail], "bindings": [],
                "key": result.get("key") if isinstance(result, dict) else None,
                "key_graded_option_id": None,
                "source_span_sha256": span, "source_origin": origin}

    if not isinstance(result, dict) or result.get("status") != "repaired":
        return held("held_not_repaired",
                    "only a repaired result can be bound to graded options")
    options = result.get("options") or []
    if not isinstance(graded_options, list) or not graded_options:
        return held("held_missing_graded_option",
                    "no graded options supplied for binding")
    bindings: list[dict] = []
    for index, text in enumerate(options):
        label = chr(ord("A") + index)
        matches = [row for row in graded_options
                   if isinstance(row, dict)
                   and _norm_text(row.get("text") or "") == _norm_text(text)
                   and str(row.get("id") or "").strip()]
        if not matches:
            return held("held_missing_graded_option",
                        "repaired option %s has no graded option with "
                        "the same exact text" % label)
        if len(matches) > 1:
            return held("held_competing_graded_option",
                        "repaired option %s matches %d graded options"
                        % (label, len(matches)))
        bindings.append({"label": label, "text": text,
                         "graded_option_id": matches[0]["id"]})
    key = str(result.get("key") or "").strip().upper()
    key_index = ord(key) - ord("A") if len(key) == 1 and "A" <= key <= "H" else -1
    if key_index < 0 or key_index >= len(bindings):
        return held("held_key_out_of_range",
                    "key %s is outside the bound option list" % key)
    return {"status": "bound", "hold_reason": None, "notes": [],
            "bindings": bindings, "key": key,
            "key_graded_option_id": bindings[key_index]["graded_option_id"],
            "source_span_sha256": span, "source_origin": origin}


def accept_repaired(result: dict, verification: dict | None) -> dict:
    """Convert a provisional repair to accepted only on verification.

    verification is the independent source verification:
    {"independent_read_agrees": bool, "source_span_sha256": str,
    "verified_by": str}. Accepted only when the result is a repair,
    the independent read agrees, the span matches the repair's
    pinned source-span bytes, and a verifier is named. A repair
    with no verification stays "provisional" (never accepted); an
    explicit disagreement or a span mismatch holds it.
    """
    letter = result.get("key") if isinstance(result, dict) else None
    span = result.get("source_span_sha256") if isinstance(result, dict) else None
    origin = result.get("source_origin") if isinstance(result, dict) else None
    base = {"key": letter, "source_span_sha256": span,
            "source_origin": origin}
    if not isinstance(result, dict) or result.get("status") != "repaired":
        return {"status": "held",
                "hold_reason": "held_not_repaired", **base}
    if not isinstance(verification, dict):
        return {"status": "provisional",
                "hold_reason": "held_no_independent_verification", **base}
    if verification.get("independent_read_agrees") is False:
        return {"status": "held",
                "hold_reason": "held_verification_disagrees", **base}
    if verification.get("independent_read_agrees") is not True:
        return {"status": "provisional",
                "hold_reason": "held_no_independent_verification", **base}
    if verification.get("source_span_sha256") != span:
        return {"status": "held",
                "hold_reason": "held_source_span_mismatch", **base}
    if not str(verification.get("verified_by") or "").strip():
        return {"status": "provisional",
                "hold_reason": "held_no_verifier", **base}
    return {"status": "accepted", "hold_reason": None,
            "verified_by": verification.get("verified_by"), **base}
