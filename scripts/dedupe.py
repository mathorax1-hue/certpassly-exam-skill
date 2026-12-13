#!/usr/bin/env python3
"""Phase 0 dedupe: Pass 0a (exact) and Pass 0b (combined score).

This is rollout step 5 (FULL-PLAN section 3, "Phase 0 dedupe"). It runs
on every exam, every time, in two passes. A duplicate never fails the
whole exam. The first copy is kept, the later copy is held with
duplicate_of, and a dedupe report is written.

Pass 0a (before extract): exact sha256 of each image and of the
normalized PDF text layer per question. Exact repeats are caught with
no model. An exact-text match only counts when both questions have
real content: the stem, after instruction boilerplate is stripped,
must still be at least 12 characters, and the match must be backed
by matching options, a matching key, or a shared image hash. Empty
or very short stems are never marked duplicate, and two questions
whose stems are only shared boilerplate (for example the HOTSPOT
yes/no instruction) are never marked duplicate, even when their
full text is identical. The real content of those questions lives
in the images, not in the text stem.

Pass 0b (after the text layer or Tier 1 read, before Tier 2): a
combined score, not Jaccard alone. Four features:
  stem similarity: Jaccard on normalized stem words.
  option similarity: soft option match. For each option in A, the best
    word Jaccard with any option in B, averaged both directions, so
    reordered or partly changed option sets still score high.
  same key: whether the answer keys match.
  image hash: Hamming distance between the image hashes (threshold 13
    from config). An image hash match alone is NOT a duplicate; it
    needs a text or option match too.

Rule: duplicate only when the stem similarity and the option similarity
both pass their thresholds and the key matches. Same stem with
different options or a different key is a stem collision: keep both
and record it.

Site rule check: the same rule the site uses (normalise the stem only
with letters and digits, minimum 12 characters). A hit with identical
choices and key is a true duplicate. A hit with different choices or
key is a stem collision: keep both, record both in the dedupe report
as stem_collision, because the site will warn on them (and hold them
if the site policy is set to hold). Our validator compares stem plus
choices plus interaction plus content blocks, so it passes a pair that
shares a stem and differs in choices, while the site warns on the same
pair. The site rule check is the proof for the site, not our validator.

Pass 0b runs again on the site file after export (a check, it must
find zero). The report holds question ids, hashes and similarity
scores only. No question text.

Input: a question list JSON. Three formats are accepted:
  extracted (questions.json): {"questions": [{"question_key", "stem",
    "options" (dict of letter to text), "answer_raw", "question_type",
    "question_images"}]}.
  split (split.json): a dict keyed by question key, each value a
    question dict with the same fields as the extracted format.
  site file (v2): {"questions": [{"question_key", "type", "learner":
    {"stem", "choices", "interaction", "content_blocks"}, "answer":
    {"answer_key"}, "media"}]}.
Image hashes come from the question_images entries (sha256) when
present, else from the media entries. When no image hash is given,
the image feature is skipped for that pair.

Runs locally only. Standard library only. No network. No site code.
No paid AI. Read only on the inputs; writes the JSON report only when
--report is given.

Exit codes: 0 the report was written (or, with --check-only, zero
duplicates were found), 1 the input file is missing or invalid (or,
with --check-only, duplicates were found), 2 usage error. The exit
code does not say the exam is clean; read the report.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

# Site rule: minimum stem length after normalisation.
SITE_MIN_STEM_LENGTH = 12

# Minimum stem content length for an exact-text duplicate. After
# boilerplate is stripped, the stem must still have at least this
# many characters, or the question has no real text to match on.
# A topic fragment such as "azure service" (13 chars) passes this
# floor but is still blocked by the identifying-content rule in
# pass_0a, because it has no options, no key and no shared image.
MIN_STEM_CONTENT_LEN = 12

# Instruction boilerplate that appears in many Microsoft exam
# questions and carries no question content. The real content of
# these questions lives in the images (statements, sentences,
# drag-drop pairs). Patterns are matched against the normalised
# stem (lowercase, letters and digits only, single spaces).
# A stem that is only boilerplate must never identify a duplicate.
BOILERPLATE_PATTERNS = [
    # Type labels at the start of the stem.
    r"\bhotspot\b",
    r"\bdrag drop\b",
    # The hot area marker.
    r"\bhot area\b",
    # Drag-drop footer.
    r"\bselect and place\b",
    # Yes/no matrix instruction, both point wordings.
    r"for each of the following statements select yes if the "
    r"statement is true otherwise select no",
    r"note each correct selection is worth one point",
    r"note each correct match is worth one point",
    # Sentence completion instructions.
    r"to complete the sentence select the appropriate option "
    r"in the answer area",
    r"select the answer that correctly completes the sentence",
    # Generic answer-area instructions.
    r"to answer select the appropriate options in the answer area",
    r"select the appropriate options in the answer area",
    # Drop-down instruction.
    r"use the drop down menus to select the answer choice that "
    r"completes the statement based on the information presented "
    r"in the graphic",
    # Drag-drop instruction, with the topic noun varying.
    r"instructions to answer drag the appropriate [a-z ]+? from "
    r"the column on the left to its descriptions? on the right "
    r"each [a-z ]+? may be used once more than once or not at all",
    # Drag-drop match instruction, with the topic varying.
    r"match the [a-z ]+? to the correct descriptions?",
    # A bare "instructions" label left over after the above.
    r"\binstructions\b",
]

_BOILERPLATE_RES = [re.compile(p) for p in BOILERPLATE_PATTERNS]


def strip_boilerplate(text):
    """Remove instruction boilerplate from a normalised stem.

    Returns the stem with every boilerplate pattern removed and
    whitespace collapsed. A stem that was only boilerplate comes
    back empty. Real question content is left alone.
    """
    out = normalize_text(text)
    for rx in _BOILERPLATE_RES:
        out = rx.sub(" ", out)
    return re.sub(r"\s+", " ", out).strip()

# Default thresholds, replaced by the measured values in
# config/dedupe_thresholds.json (computed from the dedupe test set).
DEFAULT_STEM_THRESHOLD = 0.6
DEFAULT_OPTION_THRESHOLD = 0.5
DEFAULT_IMAGE_HAMMING_THRESHOLD = 13

# Low-option-count guard (0.2.48, ORDER-008 Phase B, DEV-401). When
# both questions have at most LOW_OPTION_COUNT options (or rows), the
# option similarity carries no evidence: two True/False questions
# always score 1.0, and so do two questions sharing a True/False/
# Depends set, whatever they ask. A near duplicate then needs a
# near-identical stem as well, not just a stem over the normal
# threshold. Measured on DEV-401: the three false positives score
# stem 0.6923, 0.75 and 0.8286 with option 1.0, while the correct
# hold scores stem 1.0 and the questionable pair (held for a human
# call) scores 0.9677, so LOW_OPTION_STEM_THRESHOLD 0.9 sits in the
# gap. The guard only ever keeps a pair, never merges one, and it
# does not apply to 4-option questions, so the SAA-C03 and SC-900
# near-duplicate holds (all 4 options) are unchanged.
LOW_OPTION_COUNT = 3
LOW_OPTION_STEM_THRESHOLD = 0.9


def normalize_text(text):
    """Lowercase, keep letters and digits only, collapse spaces."""
    text = (text or "").lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return re.sub(r"\s+", " ", text).strip()


def normalize_words(text):
    return set(normalize_text(text).split())


def jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def rich_text(blocks):
    """Plain text from a rich text block list, dict or string.

    A block is a dict with a type and content (a list of inline
    nodes). Only the content is text; the type name is not."""
    if isinstance(blocks, str):
        return blocks
    if isinstance(blocks, dict):
        if "text" in blocks and isinstance(blocks["text"], str):
            return blocks["text"]
        # A block without text: recurse into content only, not the
        # type name or other metadata.
        if "content" in blocks:
            return rich_text(blocks["content"])
        return " ".join(rich_text(v) for k, v in blocks.items()
                        if k != "type")
    if isinstance(blocks, list):
        return " ".join(rich_text(b) for b in blocks)
    return str(blocks) if blocks is not None else ""


def all_text(obj):
    """Recursively collect every 'text' string in a nested structure."""
    out = []
    if isinstance(obj, dict):
        for k, v in obj.items():
            if k == "text" and isinstance(v, str):
                out.append(v)
            else:
                out.extend(all_text(v))
    elif isinstance(obj, list):
        for item in obj:
            out.extend(all_text(item))
    return out


def normalize_key(key):
    """Normalise an answer key to a sorted tuple of strings.

    Handles a list of indices ([0, 2]), a single letter ("A"), a
    string of letters ("AC"), and a matrix dict ({"r1": "no"}).
    """
    if key is None:
        return ()
    if isinstance(key, dict):
        return tuple(sorted(f"{k}={v}" for k, v in key.items()))
    if isinstance(key, (list, tuple)):
        return tuple(sorted(str(k).lower() for k in key))
    if isinstance(key, str):
        key = key.strip()
        if not key:
            # An absent key is no key, not an empty-string key. Two
            # questions with no key must not count as "same key".
            return ()
        if len(key) > 1 and key.isalpha():
            return tuple(sorted(key.lower()))
        return (key.lower(),)
    return (str(key).lower(),)


def rows_from_ocr_table(ocr_table):
    """Matrix row texts from an extract-stage ocr_table.

    The table is a list of rows; each row is a list of cells. For
    a yes/no matrix (and the other table types) the first cell
    holds the row text (the statement). Header rows are skipped:
    an empty first cell, or a first cell that is a table label
    (Statements, Answer Area, Answer Options, Hot Area). A row
    whose first cell is a bare option letter (A., B., ...) is
    not a statement either. This is the 0.2.36 item 2 companion
    fix: the dedupe never saw the matrix rows, so two questions
    with the same boilerplate stem and the same statements
    (AZ-900 q166 and q178 in run 46200368944) were kept, and the
    site validator then failed the run on the duplicate.
    """
    headers = {"statements", "answer area", "answer options",
               "hot area", "yes", "no"}
    rows = []
    for row in ocr_table or []:
        if not isinstance(row, (list, tuple)) or not row:
            continue
        first = str(row[0] or "").strip()
        if not first:
            continue
        if first.lower().rstrip(".") in headers:
            continue
        if re.fullmatch(r"[A-Za-z]\.?", first):
            continue
        rows.append(first)
    return rows


def normalize_question(q, visual=None):
    """Normalise a question (extracted or v2 format) to one dict.

    Returns question_key, stem, options (list of plain text), rows
    (matrix row texts), answer_key (normalised tuple), full_text
    (normalised stem content plus options plus rows plus key, with
    instruction boilerplate stripped from the stem), stem_content_norm
    (the stem with boilerplate removed), and image_hashes (list of
    sha256 strings, may be empty).
    """
    key = str(q.get("question_key") or "")
    learner = q.get("learner") or {}
    if learner:
        # v2 site file format.
        stem = rich_text(learner.get("stem"))
        choices = [rich_text(c) for c in (learner.get("choices") or [])]
        inter = learner.get("interaction") or {}
        matrix = inter.get("matrix") or {}
        rows = [rich_text(r.get("text")) for r in matrix.get("rows", [])]
        # Cloze text and dropdown options are the real content of a
        # dropdown question (0.2.47, ORDER-008 Phase B, SC-900):
        # learner.stem is only the instruction boilerplate ("HOTSPOT -
        # Select the answer that correctly completes the sentence. Hot
        # Area:") and learner.choices is empty, the options living in
        # the cloze blanks. Without them every dropdown sharing a
        # template and a key looks identical, so the site-rule check
        # reports false duplicates (q026/q038, q188/q190/q220) and the
        # stem collisions are boilerplate noise. Append the cloze
        # sentence text to the stem and the blank options to the
        # choices, so the stem, the options and the full text carry
        # the question's own content. Non-cloze questions are
        # unchanged: no cloze means no text and no options to add.
        cloze = inter.get("cloze") or {}
        segments = cloze.get("segments") or []
        cloze_text = " ".join(
            rich_text(s.get("text")) for s in segments
            if isinstance(s, dict) and s.get("text"))
        if cloze_text.strip():
            stem = (stem + " " + cloze_text).strip() if stem else cloze_text
        for blank in (cloze.get("blanks") or []):
            if not isinstance(blank, dict):
                continue
            for opt in (blank.get("options") or []):
                text = (rich_text(opt.get("text")) if isinstance(opt, dict)
                        else str(opt))
                if text and text.strip():
                    choices.append(text)
        answer = q.get("answer") or {}
        answer_key = normalize_key(answer.get("answer_key"))
        media = q.get("media") or []
        image_hashes = [str(m.get("sha256") or m.get("hash") or "")
                        for m in media if isinstance(m, dict)]
        image_hashes = [h for h in image_hashes if h]
        full_parts = [stem] + choices + rows
    else:
        # Extracted questions.json format.
        stem = str(q.get("stem") or "")
        options = q.get("options") or {}
        if isinstance(options, dict):
            choices = [str(v) for _, v in sorted(options.items())]
        elif isinstance(options, list):
            choices = [str(v) for v in options]
        else:
            choices = []
        # Matrix rows live in the extract-stage ocr_table, not in
        # the stem or options. Without them the dedupe cannot tell
        # two boilerplate-stem matrix questions apart (0.2.36 item
        # 2: AZ-900 q166/q178). When the visual draft has rows for
        # this item (built by stage 2b from the Tesseract OCR
        # lines), those win: they are the clean rows the export
        # uses, while the ocr_table rows carry OCR noise (a merged
        # word, a glyph fragment) that breaks the exact match, so
        # two identical questions are kept and the site validator
        # then fails the run on the duplicate (0.2.42: AZ-900
        # q059/q136, whose ocr_table rows differ on "serviceis"
        # and "preview, e)" but whose visual rows are identical).
        rows = None
        if visual:
            vis = visual.get(str(q.get("question_key") or "")) or {}
            # Prefer the alt_read rows (the sharper 4x answer-area
            # pass) when present: they are the complete rows the
            # export uses when the alternate-read rescue fires, while
            # the top-level rows can be fragments (0.2.42: AZ-900
            # q136 top-level r2/r3 are fragments, alt_read r2/r3 are
            # complete and identical to q059). Then the top-level
            # rows, then the ocr_table.
            for src_rows in (((vis.get("alt_read") or {}).get("rows") or []),
                             (vis.get("rows") or [])):
                if isinstance(src_rows, list) and len(src_rows) >= 2:
                    cand = [str(r.get("text") or "") for r in src_rows
                            if isinstance(r, dict)
                            and str(r.get("text") or "").strip()]
                    if len(cand) >= 2:
                        rows = cand
                        break
        if not rows:
            rows = rows_from_ocr_table(q.get("ocr_table"))
        answer_key = normalize_key(q.get("answer_raw"))
        images = q.get("question_images") or []
        image_hashes = []
        for img in images:
            if isinstance(img, dict):
                h = img.get("sha256") or img.get("hash") or ""
                if h:
                    image_hashes.append(str(h))
            elif isinstance(img, str):
                image_hashes.append(img)
        full_parts = [stem] + choices
    # The exact match is stem plus choices plus key (FULL-PLAN section
    # 3). Two questions with the same stem and options but a different
    # key are NOT exact duplicates. The stem used here is the stem
    # with instruction boilerplate stripped: for screenshot questions
    # the text stem is only the instruction (for example the HOTSPOT
    # yes/no wording), while the real content lives in the images.
    # A stem that is only boilerplate has no content to match on.
    stem_content_norm = strip_boilerplate(stem)
    full_parts = [stem_content_norm] + choices + rows
    full_text = normalize_text(" ".join(
        p for p in full_parts if p) + " " + " ".join(answer_key))
    return {
        "question_key": key,
        "stem": stem,
        "stem_norm": normalize_text(stem),
        "stem_words": normalize_words(stem),
        "stem_content_norm": stem_content_norm,
        "stem_content_words": normalize_words(stem_content_norm),
        "options": choices,
        "rows": rows,
        "answer_key": answer_key,
        "full_text": full_text,
        "full_sha256": hashlib.sha256(full_text.encode("utf-8")).hexdigest(),
        "image_hashes": image_hashes,
    }


def stem_similarity(a, b):
    """Stem similarity on the boilerplate-stripped stem words.

    Two questions that share only an instruction template have no
    stem content words in common, so they score 0 and are never a
    near duplicate or a stem collision on text alone. Falls back to
    the raw stem words when the dict was built without
    stem_content_words (for example the threshold script's
    hand-built pairs, whose stems carry no boilerplate).
    """
    a_words = (a["stem_content_words"] if "stem_content_words" in a
               else a.get("stem_words") or set())
    b_words = (b["stem_content_words"] if "stem_content_words" in b
               else b.get("stem_words") or set())
    return jaccard(a_words, b_words)


def option_similarity(a, b):
    """Soft option match: for each option in A, the best word Jaccard
    with any option in B, averaged both directions. Matrix questions
    use their row texts as the options."""
    a_opts = a["options"] or a["rows"]
    b_opts = b["options"] or b["rows"]
    if not a_opts or not b_opts:
        return 0.0
    a_words = [normalize_words(o) for o in a_opts]
    b_words = [normalize_words(o) for o in b_opts]

    def best_match(words_list, target):
        return max((jaccard(w, target) for w in words_list), default=0.0)

    a_to_b = sum(best_match(b_words, w) for w in a_words) / len(a_words)
    b_to_a = sum(best_match(a_words, w) for w in b_words) / len(b_words)
    return (a_to_b + b_to_a) / 2


def same_key(a, b):
    return bool(a["answer_key"]) and a["answer_key"] == b["answer_key"]


def key_answer_words(q):
    """Word set of the option text(s) at the key letter(s) or index(es).

    A single-letter key (A-Z, the extracted format) resolves to an
    option by letter. A v2 numeric key (an index such as "2", the site
    file format) resolves to an option by 0-based index (0.2.47,
    ORDER-008 Phase B, SC-900: q167 and q204 share key index [2] with
    q142 and q168, but the option at that index names a different
    answer, so the check must compare the option text, not fall back
    to the key itself). A key that is neither a letter nor an index
    (a matrix key such as r1=no, or a dropdown blank-to-option map)
    has no option text here and yields an empty set; same_key_answer
    falls back to the key itself for those.
    """
    words = set()
    choices = q["options"] or q["rows"]
    if not choices:
        return words
    for part in (q["answer_key"] or ()):
        if isinstance(part, bool):
            continue
        if isinstance(part, int):
            i = part
        elif isinstance(part, str) and part.strip().isdigit():
            i = int(part.strip())
        elif (isinstance(part, str) and len(part) == 1
                and "A" <= part.upper() <= "Z"):
            i = ord(part.upper()) - ord("A")
        else:
            continue
        if 0 <= i < len(choices):
            words |= normalize_words(choices[i])
    return words


def same_key_answer(a, b):
    """Whether the two questions have the same correct answer text.

    The key letter alone is not the answer. Two templated scenario
    questions can share a key letter while the option at that letter
    names a different service (0.2.45, ORDER-008 Phase B, SAA-C03:
    q248 and q099 are both key D, but D is FSx for Windows File
    Server in one and FSx for Lustre in the other, so they are
    different questions, not duplicates). Compare the option text at
    the key letter instead. One copy may carry extra qualifier words
    (for example Multi-AZ), so the test is that one key word set is a
    subset of the other, not that they are identical. When neither
    question has key option text (a matrix key, or a dropdown
    blank-to-option map), fall back to the key itself, which same_key
    already confirmed is equal, so those pairs keep the old behaviour.
    """
    aw = key_answer_words(a)
    bw = key_answer_words(b)
    if not aw or not bw:
        return True
    return aw <= bw or bw <= aw


def image_distance(a, b):
    """Minimum Hamming distance between the two image hash sets.

    The hashes are hex strings (sha256 or a 64 bit average hash).
    Returns None when either question has no image hash.
    """
    if not a["image_hashes"] or not b["image_hashes"]:
        return None
    best = None
    for ha in a["image_hashes"]:
        for hb in b["image_hashes"]:
            if len(ha) != len(hb):
                continue
            try:
                dist = bin(int(ha, 16) ^ int(hb, 16)).count("1")
            except ValueError:
                continue
            if best is None or dist < best:
                best = dist
    return best


def has_identifying_content(q, other=None):
    """Whether a question has content that can identify it.

    A duplicate needs matching stem AND matching options, or a
    matching key, or a shared image. A question with no options, no
    key and no shared image has only its stem, and a stem that is
    only boilerplate (or a short topic fragment) does not identify
    it. When other is given, a shared image hash counts; an image
    the other question does not share does not count.
    """
    if q["options"] or q["rows"]:
        return True
    if q["answer_key"]:
        return True
    if other is not None:
        shared = set(q["image_hashes"]) & set(other["image_hashes"])
        if shared:
            return True
        return False
    if q["image_hashes"]:
        return True
    return False


def pass_0a(questions):
    """Exact duplicates: same normalized full text sha256, or the same
    image sha256. Returns a list of (kept_key, held_key, kind, detail).

    An exact-text match only counts when both questions have real
    content to match on: a stem that is still at least
    MIN_STEM_CONTENT_LEN characters after boilerplate is stripped,
    or matrix rows, options or a key, and the match must be backed
    by matching options, a matching key, or a shared image hash.
    Empty or very short stems are never marked duplicate, and two
    questions whose stems are only shared boilerplate are never
    marked duplicate, even when their full text is identical,
    unless their rows (or options or key) identify them as the
    same question.
    """
    seen_text = {}
    seen_image = {}
    pairs = []
    for q in questions:
        key = q["question_key"]
        full_sha = q["full_sha256"]
        # Real content to match on: a stem that still has at least
        # MIN_STEM_CONTENT_LEN characters after boilerplate is
        # stripped, or matrix rows. A boilerplate stem alone (for
        # example the HOTSPOT yes/no instruction) is not content,
        # but the matrix rows are: two questions with the same rows
        # are the same question even when their stem is only
        # boilerplate (0.2.36 item 2: AZ-900 q166/q178). Options or
        # a key alone do not count: a short stem with matching
        # options and key is still not a duplicate.
        # A question with an empty stem and no rows still never
        # matches.
        content_ok = (len(q["stem_content_norm"]) >=
                      MIN_STEM_CONTENT_LEN or bool(q["rows"]))
        kept = seen_text.get(full_sha)
        if (content_ok and kept is not None and
                kept["question_key"] != key and
                has_identifying_content(q, kept)):
            pairs.append({
                "kept": kept["question_key"], "held": key,
                "kind": "exact_text",
                "detail": "same normalized full text sha256",
            })
        else:
            seen_text.setdefault(full_sha, q)
        for h in q["image_hashes"]:
            prior = seen_image.get(h)
            if prior is not None and prior["question_key"] != key:
                # t183: a shared image alone does not make two
                # distinct questions duplicates. An exhibit image
                # can serve many questions. The image match counts
                # only with the same stem content, and never as a
                # second pair for a question already paired.
                same_stem = (
                    q["stem_content_norm"]
                    and q["stem_content_norm"]
                    == prior["stem_content_norm"])
                already = any(pair["held"] == key for pair in pairs)
                if same_stem and not already:
                    pairs.append({
                        "kept": prior["question_key"], "held": key,
                        "kind": "exact_image",
                        "detail": "same image sha256 and same stem",
                    })
            else:
                seen_image.setdefault(h, q)
    return pairs


def pass_0b(questions, stem_threshold, option_threshold,
            image_threshold, *, protected_keys=(), deferred=None, reanchor=None):
    """Combined score duplicates and stem collisions.

    Returns (duplicates, stem_collisions). A duplicate needs the stem
    similarity and the option similarity both at or above their
    thresholds and the same key. A stem collision is a pair with the
    same normalized stem (or a stem similarity at or above the
    threshold) but different options or a different key: keep both.
    """
    duplicates = []
    collisions = []
    held = set()
    protected = set(protected_keys)
    for i, a in enumerate(questions):
        if a["question_key"] in held:
            continue
        for b in questions[i + 1:]:
            if b["question_key"] in held:
                continue
            # A very short stem has no content to match on. Two
            # questions that share only a few stem words are not a
            # duplicate and not a collision.
            if (len(a.get("stem_content_norm") or "") <
                    MIN_STEM_CONTENT_LEN or
                    len(b.get("stem_content_norm") or "") <
                    MIN_STEM_CONTENT_LEN):
                continue
            stem_sim = stem_similarity(a, b)
            opt_sim = option_similarity(a, b)
            key_match = same_key(a, b)
            img_dist = image_distance(a, b)
            stems_equal = (a["stem_content_norm"] and
                           a["stem_content_norm"] ==
                           b["stem_content_norm"])
            # An image hash match supports a duplicate but is never
            # enough on its own.
            image_match = (img_dist is not None and
                           img_dist <= image_threshold)
            # 0.2.45: the key letter alone is not the answer. A
            # duplicate needs the same correct answer text, not just
            # the same letter at a similar stem and options.
            # 0.2.48: with few options the option similarity carries
            # no evidence (two True/False questions always score
            # 1.0), so a near duplicate also needs a near-identical
            # stem; a merely similar stem is not enough.
            low_option = (len(a["options"] or a["rows"]) <=
                          LOW_OPTION_COUNT and
                          len(b["options"] or b["rows"]) <=
                          LOW_OPTION_COUNT)
            stem_ok = (stem_sim >= LOW_OPTION_STEM_THRESHOLD
                       if low_option else
                       stem_sim >= stem_threshold)
            is_dup = (stem_ok and
                      opt_sim >= option_threshold and key_match and
                      same_key_answer(a, b))
            if (is_dup and b["question_key"] in protected
                    and (reanchor is None or not reanchor(a, b))):
                if deferred is not None:
                    deferred.append({
                        "candidate_kept": a["question_key"],
                        "protected_anchor": b["question_key"],
                        "reason": "direct_evidence_required_for_exact_group",
                    })
                continue
            if is_dup:
                duplicates.append({
                    "kept": a["question_key"], "held": b["question_key"],
                    "kind": "near_duplicate",
                    "stem_similarity": round(stem_sim, 4),
                    "option_similarity": round(opt_sim, 4),
                    "same_key": True,
                    "same_key_answer": True,
                    "image_distance": img_dist,
                    "image_match": image_match,
                })
                held.add(b["question_key"])
            elif stems_equal or stem_sim >= stem_threshold:
                # ORDER-027 item 8: a stem collision is reported, not
                # held. The two questions share a stem but differ in
                # options or key, so both are kept (they go to ready)
                # and the pair is recorded here for the owner to see
                # in the dedupe report and the run summary. Only an
                # exact or near duplicate is held, with duplicate_of.
                # Never delete or auto-drop a collision.
                collisions.append({
                    "question_a": a["question_key"],
                    "question_b": b["question_key"],
                    "kind": "stem_collision",
                    "stem_similarity": round(stem_sim, 4),
                    "option_similarity": round(opt_sim, 4),
                    "same_key": key_match,
                    "image_distance": img_dist,
                })
    return duplicates, collisions


def site_rule_check(questions):
    """Run the site rule exactly: normalise the stem only with letters
    and digits, minimum 12 characters. A hit with identical choices
    and key is a true duplicate. A hit with different choices or key
    is a stem collision. Returns (duplicates, collisions)."""
    seen = {}
    duplicates = []
    collisions = []
    for q in questions:
        stem = q["stem_norm"]
        if len(stem) < SITE_MIN_STEM_LENGTH:
            continue
        key = q["question_key"]
        if stem in seen:
            other = seen[stem]
            same_options = (sorted(q["options"]) == sorted(other["options"])
                            and sorted(q["rows"]) == sorted(other["rows"]))
            if same_options and same_key(q, other):
                duplicates.append({
                    "kept": other["question_key"], "held": key,
                    "kind": "site_rule_duplicate",
                    "detail": "same normalized stem, identical choices "
                              "and key",
                })
            else:
                collisions.append({
                    "question_a": other["question_key"],
                    "question_b": key,
                    "kind": "stem_collision",
                    "stem_similarity": round(stem_similarity(q, other), 4),
                    "option_similarity": round(option_similarity(q, other), 4),
                    "same_key": same_key(q, other),
                    "image_distance": image_distance(q, other),
                    "detail": "same normalized stem, different choices "
                              "or key (site warns)",
                })
        else:
            seen[stem] = q
    return duplicates, collisions


def dedupe_exam(questions, thresholds, exam_code):
    """Run Pass 0a, Pass 0b and the site rule check on one exam.

    Returns the dedupe report. The first copy is kept, the later copy
    is held with duplicate_of. A duplicate never fails the exam.
    """
    stem_threshold = thresholds.get("stem_jaccard_threshold", {}).get(
        "threshold", DEFAULT_STEM_THRESHOLD)
    option_threshold = thresholds.get("option_jaccard_threshold", {}).get(
        "threshold", DEFAULT_OPTION_THRESHOLD)
    image_threshold = thresholds.get("image_hamming_threshold", {}).get(
        "threshold", DEFAULT_IMAGE_HAMMING_THRESHOLD)

    exact = pass_0a(questions)
    held_exact = {p["held"] for p in exact}
    remaining = [q for q in questions
                 if q["question_key"] not in held_exact]
    deferred = []
    exact_groups = {}
    by_key = {q["question_key"]: q for q in questions}
    rewritten = {}
    for pair in exact:
        exact_groups.setdefault(pair["kept"], []).append(pair)

    def reanchor(a, b):
        # Similarity is not transitive. Each removed member must
        # independently clear the same near rule against the final root.
        # Keep the old edge in the result as evidence, not disposition.
        proposed = {}
        for pair in exact_groups[b["question_key"]]:
            member = by_key[pair["held"]]
            direct, _ = pass_0b([a, member], stem_threshold,
                               option_threshold, image_threshold)
            if len(direct) != 1:
                return False
            proposed[pair["held"]] = dict(direct[0], prior_exact=dict(pair))
        rewritten.update(proposed)
        return True

    near, collisions = pass_0b(
        remaining, stem_threshold, option_threshold, image_threshold,
        protected_keys=exact_groups, deferred=deferred, reanchor=reanchor)
    exact = [rewritten.get(p["held"], p) for p in exact]
    held_near = {p["held"] for p in near}
    # The site rule check runs on the questions that will reach the
    # site file (after Pass 0a and Pass 0b). A question already held
    # as a duplicate is not in the site file, so the site rule does
    # not need to flag it.
    kept_questions = [q for q in remaining
                      if q["question_key"] not in held_near]
    site_dups, site_collisions = site_rule_check(kept_questions)

    # Merge the site rule collisions with the Pass 0b collisions,
    # keeping each pair once.
    seen_collision = {(c["question_a"], c["question_b"])
                      for c in collisions}
    for c in site_collisions:
        pair = (c["question_a"], c["question_b"])
        if pair not in seen_collision and (pair[1], pair[0]) not in seen_collision:
            collisions.append(c)
            seen_collision.add(pair)

    # ORDER-027 item 8: stem collisions are NOT held. held_keys
    # holds exact and near duplicates only; every stem collision
    # pair stays in kept_keys, so both questions reach the site
    # file. The collisions are reported in the dedupe report and
    # in the run summary (dedupe_stem_collision) for the owner.
    held_keys = sorted(held_exact | held_near)
    kept = [q["question_key"] for q in questions
            if q["question_key"] not in held_keys]
    counts = {
        "questions_in": len(questions),
        "questions_kept": len(kept),
        "duplicates_held": len(held_keys),
        "exact_text": sum(1 for p in exact if p["kind"] == "exact_text"),
        "exact_image": sum(1 for p in exact if p["kind"] == "exact_image"),
        "near_duplicate": len(near) + len(rewritten),
        "stem_collision": len(collisions),
        "site_rule_duplicate": len(site_dups),
    }
    return {
        "exam_code": exam_code,
        "counts": counts,
        "thresholds": {
            "stem_jaccard": stem_threshold,
            "option_jaccard": option_threshold,
            "image_hamming": image_threshold,
        },
        "duplicates": exact + near,
        "near_duplicate_deferred": deferred,
        "held_keys": held_keys,
        "kept_keys": kept,
        "stem_collisions": collisions,
        "site_rule_duplicates": site_dups,
    }


def load_questions(path, visual=None):
    data = json.loads(Path(path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        items = data.get("questions") or []
        if not items:
            # split.json: a dict keyed by question key, each value a
            # question dict. This is what the dedupe stage reads.
            values = [v for v in data.values() if isinstance(v, dict)]
            if values and all(v.get("question_key") for v in values):
                items = values
    elif isinstance(data, list):
        items = data
    else:
        items = []
    return [normalize_question(q, visual=visual) for q in items]


def load_thresholds(path):
    if path and Path(path).exists():
        return json.loads(Path(path).read_text(encoding="utf-8"))
    return {}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Phase 0 dedupe: Pass 0a (exact) and Pass 0b "
                    "(combined score), plus the site rule check.")
    parser.add_argument("questions",
                        help="Question list JSON (extracted questions.json "
                             "or a v2 site file).")
    parser.add_argument("--exam", required=True, help="Exam code.")
    parser.add_argument("--thresholds",
                        help="Thresholds JSON (config/dedupe_thresholds.json).")
    parser.add_argument("--report", help="Write the dedupe report JSON here.")
    parser.add_argument("--visual",
                        help="Visual draft JSON (extracted/visual_draft.json). "
                             "When given, its clean yes/no rows are used for "
                             "the dedupe instead of the noisy ocr_table rows.")
    parser.add_argument("--check-only", action="store_true",
                        help="Run Pass 0b on a site file after export. "
                             "The report must find zero duplicates; if it "
                             "finds any, fail with a clear count (no "
                             "question text) and exit 1.")
    args = parser.parse_args(argv)

    if not Path(args.questions).exists():
        print("question file not found: %s" % args.questions,
              file=sys.stderr)
        return 1
    visual = None
    if args.visual and Path(args.visual).exists():
        try:
            visual = json.loads(Path(args.visual).read_text(encoding="utf-8"))
        except Exception:
            visual = None
        if not isinstance(visual, dict):
            visual = None
    questions = load_questions(args.questions, visual=visual)
    if not questions:
        print("no questions found in %s" % args.questions, file=sys.stderr)
        return 1
    thresholds = load_thresholds(args.thresholds)
    report = dedupe_exam(questions, thresholds, args.exam)
    if args.check_only:
        held = (report.get("counts") or {}).get("duplicates_held") or 0
        if held:
            print("dedupe check-only: %d duplicates found in %s"
                  % (held, args.questions))
            return 1
        print("dedupe check-only: 0 duplicates in %s" % args.questions)
        return 0
    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=2) + "\n",
                                     encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
