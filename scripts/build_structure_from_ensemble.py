#!/usr/bin/env python3
"""Build question structure from ensemble OCR text (order 0.2.37).

Screenshot questions have a boilerplate stem, empty options and an
empty key in split.json; their real content is only in the page
images, read by the ensemble. The upstream type rules (build_learner)
read that structure from the visual layout (visual_draft.json) and
from the item's _structure field, and both are empty for these items,
so they stay unbuilt. This script parses the structure back out of
the ensemble text and the Tesseract OCR line coordinates, and writes
it into visual_draft.json (rows, pairs, blanks) and split.json
(_structure), so the existing type rules and the fidelity gate can
then build the question. No bar is lowered: a parse that is not
exact is not written, and the item stays held.

Parsers (all validated against AZ-900 run 46200368944):
- Yes/No matrix rows: the statement lines in visual_draft.json
  (Tesseract, with x/y) are grouped by y into rows; a group is
  merged with the next only when it has no terminal punctuation
  and the next group starts lowercase (a wrapped line). 63 of 63
  yes_no_matrix items parse.
- 0.2.40: the builder never overwrites rows the upstream visual
  analysis already built (run 46211438530: overwriting correct
  3-row matrices with 2 merged sentence rows broke 14 exported
  Yes/No items, the 3-value pixel key could not map, and the
  export fell from 43 to 28 while the offline rescore said 54).
  The sentence split and the coordinate grouping are
  cross-checked: when their counts disagree, the coordinate rows
  win, because the ensemble OCR drops the period between
  statements separated by a line break, merging two statements
  into one sentence.
- DRAG DROP pairs: the terms and definitions come from the
  question image's Tesseract OCR lines (split into a terms column
  and a definitions column by the largest x gap, which handles
  both the terms-left and the scenarios-left layouts) or, as a
  fallback, from the split item's ocr_table (row-aware grouping).
  A wrapped term is merged when a single-word line follows a
  multi-word vendor-prefixed term ('Azure Cognitive' + 'Services').
  The pairing aligns each definition to the answer image text at
  character level (so a merged OCR word does not break the match)
  and takes the term from the non-definition words around the
  definition's span (head before it, a wrapped fragment inside it,
  tail after it). Builds q001, q002, q003, q004 and q020 on the
  run; the other DRAG DROP items stay held (ordering items,
  distractors, missing answer reads, or per-layout tables).
- Choice options: A/B/C/D option lines parsed from the ensemble
  text, for no-type-rule items that are really choice questions.

Inputs are the run out dir (extracted/split.json,
extracted/visual_draft.json, ocr-ensemble/ensemble.json) or the
individual files. The script writes the enriched visual_draft.json
and split.json back in place by default, and always writes a
structure report (structure.json) listing what was built per
question and why the rest stayed held. Use --dry-run to write only
the report.

Usage:
  python scripts/build_structure_from_ensemble.py --run-dir <out>/<exam> [--dry-run]
  python scripts/build_structure_from_ensemble.py --split S --ensemble E --visual V --out O [--dry-run]
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

HEADER_WORDS = {"answer area", "statements", "yes", "no", "answer options", "hot area"}
# Header tokens that also appear as a term fragment in the middle of a
# column (for example 'Services' is the second line of
# 'Azure Cognitive Services'). A header is only filtered when it is
# near the top of the image (y < HEADER_Y_MAX); a matching line in
# the middle of a column is a real term part, not a header.
HEADER_Y_MAX = 0.15
DRAG_DROP_HEADERS = {
    "answer options", "answer area", "scenario", "microsoft 365 service",
    "microsoft 365 services", "services", "azure services", "description",
    "service", "solutions", "action", "workload", "feature", "levels",
    "servicing model", "servicing models", "team", "definition", "terms",
    "supported environments",
}
VENDOR_PREFIX = (
    "azure", "microsoft", "office", "windows", "dynamics", "power",
    "sharepoint", "onedrive", "teams", "exchange", "stream",
)
Y_GAP = 0.12
STATEMENT_X_MAX = 0.7
MIN_ROW_LEN = 10
MIN_OPTION_LEN = 1


def load_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def clean_line(text: str) -> str:
    """Collapse whitespace, strip leading drag-box brackets and
    quotes, strip trailing radio-circle glyphs, and fix the two
    common OCR misreads of Azure / IoT."""
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    t = re.sub(r"^[\[\]\\|\u2018\u2019\"']+\s*", "", t)
    t = re.sub(r"\s*[\]|]+\s*$", "", t)
    t = re.sub(r"\s*[\(\{\[]\s*[O0oC\)\|\]]*\s*$", "", t).strip()
    t = re.sub(r"\s+[O0oC]\)\s*$", "", t).strip()
    t = re.sub(r"^(eure|Adure|Azur|Azura)\b", "Azure", t)
    t = re.sub(r"\b(JoT|I0T)\b", "IoT", t)
    return t


def is_header(text: str) -> bool:
    low = str(text or "").strip().lower()
    if low in HEADER_WORDS:
        return True
    return low.startswith("answer area") or low.startswith("statements")


def is_drag_drop_header(text: str, y: float | None = None) -> bool:
    """A DRAG DROP header token. A multi-word header phrase is a
    header anywhere; a single-word token is only a header near the
    top of the image (y < HEADER_Y_MAX), because the same word can
    be a term fragment in the middle of a column ('Services' is the
    second line of 'Azure Cognitive Services')."""
    low = clean_line(text).lower()
    if low not in DRAG_DROP_HEADERS:
        return False
    if len(low.split()) >= 2:
        return True
    if y is None:
        return True
    return float(y) < HEADER_Y_MAX


def _is_junk_line(text: str) -> bool:
    """A line with no real word in it (bracket fragments, a single
    stray character, OCR noise)."""
    c = clean_line(text)
    if not c:
        return True
    if not re.search(r"[A-Za-z]{2,}", c):
        return True
    if len(c) == 1 and c not in ("A", "I"):
        return True
    return False


def rows_from_ocr_lines(visual_item: dict, x_max: float = STATEMENT_X_MAX,
                        y_gap: float = Y_GAP, x_min: float = 0.0) -> list[str]:
    """Group Tesseract OCR lines (with x/y) into statement rows.

    Lines in the given x range are sorted by y and grouped: a new
    group starts when the y gap from the previous line exceeds
    y_gap. A group is merged with the next only when it has no
    terminal punctuation and the next group starts with a
    lowercase letter (a wrapped line, not a new statement).
    """
    lines = []
    for ln in (visual_item or {}).get("ocr") or []:
        t = str(ln.get("t") or "").strip()
        x = ln.get("x")
        y = ln.get("y")
        if not t or x is None or y is None:
            continue
        if float(x) >= x_max or float(x) < x_min:
            continue
        if is_header(t):
            continue
        lines.append((float(y), t))
    lines.sort()
    groups: list[str] = []
    cur: list[str] = []
    prev_y = None
    for y, t in lines:
        if prev_y is not None and (y - prev_y) > y_gap and cur:
            groups.append(" ".join(cur))
            cur = []
        cur.append(t)
        prev_y = y
    if cur:
        groups.append(" ".join(cur))
    groups = [clean_line(g) for g in groups]
    groups = [g for g in groups if len(g) >= MIN_ROW_LEN]
    merged: list[str] = []
    i = 0
    while i < len(groups):
        g = groups[i]
        while i + 1 < len(groups) and g and g[-1] not in ".!?" and groups[i + 1][:1].islower():
            g = (g + " " + groups[i + 1]).strip()
            i += 1
        merged.append(g)
        i += 1
    return merged


def ocr_lines_text(visual_item: dict) -> str:
    """Flat text of the Tesseract OCR lines in reading order (y, then x).

    0.2.42: the pairing answer text when the ensemble answer text is
    empty or does not pair. The ensemble holds an answer image (no
    majority) so its text is empty, and it can also mis-order the placed
    terms so the pairing picks the same term twice (run 46229189870 q005).
    The Tesseract lines are the same image read by a local model, so the
    pairing still requires the exact term match and the >=70 percent
    definition match, and the fidelity gate still verifies the result.
    """
    lines = [ln for ln in (visual_item or {}).get("ocr") or [] if ln.get("t")]
    lines.sort(key=lambda ln: (float(ln.get("y") or 0), float(ln.get("x") or 0)))
    return " ".join(str(ln["t"]) for ln in lines).strip()


def _group_def_lines(lines: list[tuple[float, str]], y_gap: float = Y_GAP) -> list[str]:
    """Group definition lines (y, text) into definitions. A line
    joins the current definition only when the y gap is small AND
    the current text has no terminal punctuation AND the new line
    starts lowercase or is a short fragment (a wrapped line, not a
    new definition). The punctuation check happens during grouping,
    not after, so tightly packed definitions do not merge."""
    groups: list[list[str]] = []
    group_last_y: list[float] = []
    for y, t in sorted(lines):
        t = clean_line(t)
        if not t:
            continue
        if groups:
            prev = " ".join(groups[-1])
            gap = y - group_last_y[-1]
            if (gap <= y_gap and prev and not prev.rstrip().endswith((".", ":", "?", "!"))
                    and (t[0].islower() or len(t.split()) <= 3)):
                groups[-1].append(t)
                group_last_y[-1] = y
                continue
        groups.append([t])
        group_last_y.append(y)
    return [" ".join(g) for g in groups]


def _split_columns(lines: list[dict]) -> tuple[list[dict], list[dict]]:
    """Split Tesseract lines into a terms column and a definitions
    column by the largest x gap. The column with the shorter
    average item length is the terms column (short service names);
    the other is the definitions column (long sentences). This
    handles both layouts: terms left / definitions right, and
    scenarios left / terms right."""
    xs = sorted({round(float(ln["x"]), 1) for ln in lines})
    if len(xs) < 2:
        return lines, []
    gaps = [(xs[i + 1] - xs[i], i) for i in range(len(xs) - 1)]
    _, gi = max(gaps)
    left = [ln for ln in lines if round(float(ln["x"]), 1) <= xs[gi]]
    right = [ln for ln in lines if round(float(ln["x"]), 1) > xs[gi]]

    def avg_words(ls: list[dict]) -> float:
        ws = [len(clean_line(ln.get("t") or "").split()) for ln in ls
              if clean_line(ln.get("t") or "")]
        return sum(ws) / len(ws) if ws else 0.0

    if avg_words(left) <= avg_words(right):
        return left, right
    return right, left


def _merge_term_fragments(items: list[dict]) -> list[str]:
    """Merge wrapped term lines into complete terms. Each item is
    {'text': str, 'merge_ok': bool}: merge_ok is True only when the
    line can be a continuation of the previous term (for OCR lines:
    the y gap to the previous term line is small; for ocr_table:
    the row's definition cell is empty). A single-word line merges
    only when the previous term is multi-word and starts with a
    vendor prefix (a wrapped service name, for example
    'Azure Cognitive' + 'Services'). A single word that does not
    follow such a term starts a new term (for example the risk
    levels 'Low', 'Medium', 'High', or the acronyms 'GDPR', 'ISO',
    'NIST' after 'Azure Government')."""
    terms: list[str] = []
    for it in items:
        t = it["text"]
        if not t:
            continue
        words = t.split()
        if terms and len(words) == 1 and it.get("merge_ok"):
            prev = terms[-1]
            pw = prev.split()
            if len(pw) >= 2 and pw[0].lower().startswith(VENDOR_PREFIX):
                terms[-1] = prev + " " + t
                continue
        terms.append(t)
    return terms


def terms_defs_from_ocr_lines(visual_item: dict) -> tuple[list[str], list[str]]:
    """Terms and definitions from the question image's Tesseract
    OCR lines (with x/y). Returns (terms, definitions)."""
    raw = (visual_item or {}).get("ocr") or []
    dlines = [ln for ln in raw
              if ln.get("t") and (ln.get("c") or 0) >= 40
              and not is_drag_drop_header(ln.get("t") or "", ln.get("y"))
              and not _is_junk_line(ln.get("t") or "")]
    tlines = [ln for ln in raw
              if ln.get("t")
              and not is_drag_drop_header(ln.get("t") or "", ln.get("y"))
              and not _is_junk_line(ln.get("t") or "")]
    if not dlines:
        return [], []
    terms_col, defs_col = _split_columns(dlines)
    # The terms column uses the wider line set (term lines may have
    # confidence 0 when the text is cut at the image edge).
    if defs_col:
        def_xs = {round(float(ln["x"]), 1) for ln in defs_col}
        cut = max(round(float(ln["x"]), 1) for ln in terms_col) if terms_col else None
        if cut is not None and min(def_xs) <= cut:
            term_lines = [ln for ln in tlines if round(float(ln["x"]), 1) > cut]
        elif cut is not None:
            term_lines = [ln for ln in tlines if round(float(ln["x"]), 1) <= cut]
        else:
            term_lines = tlines
    else:
        term_lines = tlines
    def_lines = [(float(ln["y"]), str(ln.get("t") or "")) for ln in defs_col]
    definitions = _group_def_lines(def_lines)
    definitions = [d for d in definitions if d]
    term_items: list[dict] = []
    prev_y: float | None = None
    for ln in sorted(term_lines, key=lambda L: float(L["y"])):
        t = clean_line(ln.get("t") or "")
        if not t or _is_junk_line(t):
            continue
        # A term is a short label (at most 5 words, at most 50
        # chars). A longer line in the terms column is definition
        # text, not a term, and is skipped.
        if len(t) > 50 or len(t.split()) > 5:
            continue
        y = float(ln["y"])
        merge_ok = prev_y is not None and (y - prev_y) <= Y_GAP
        term_items.append({"text": t, "merge_ok": merge_ok})
        prev_y = y
    terms = _merge_term_fragments(term_items)
    return terms, definitions


def terms_defs_from_ocr_table(split_item: dict) -> tuple[list[str], list[str]]:
    """Terms and definitions from the split item's ocr_table (the
    PDF text-layer table). The terms column is the one with the
    shortest average cell length; the definitions column the
    longest. A definition cell starts a new definition when its
    row also has a term cell (a new table row); otherwise it
    continues the previous definition when it has no terminal
    punctuation and starts lowercase or is a short fragment."""
    tab = split_item.get("ocr_table") or []
    if not tab:
        return [], []
    ncols = max((len(r) for r in tab), default=0)
    cols: list[list[str]] = []
    for ci in range(ncols):
        cols.append([(row[ci] if ci < len(row) else "") for row in tab])

    def avg_words(cells: list[str]) -> float:
        ws = [len(clean_line(c).split()) for c in cells
              if clean_line(c) and not is_drag_drop_header(c) and not _is_junk_line(c)]
        return sum(ws) / len(ws) if ws else 0.0

    valid = [ci for ci in range(ncols) if avg_words(cols[ci]) > 0]
    if len(valid) < 2:
        return [], []
    scored = sorted(valid, key=lambda ci: avg_words(cols[ci]))
    tci, dci = scored[0], scored[-1]
    terms_col, defs_col = cols[tci], cols[dci]

    def is_header_cell(ri: int, cell: str) -> bool:
        return ri < 2 and is_drag_drop_header(cell)

    term_items: list[dict] = []
    for ri, c in enumerate(terms_col):
        if is_header_cell(ri, c):
            continue
        t = clean_line(c)
        if not t or _is_junk_line(t):
            continue
        # A term cell is a continuation of the previous term only
        # when its row has no definition cell of its own (a wrapped
        # term occupies the next row, and the definition stays on
        # the first row).
        def_cell = clean_line(defs_col[ri]) if ri < len(defs_col) else ""
        merge_ok = not def_cell
        term_items.append({"text": t, "merge_ok": merge_ok})
    terms = _merge_term_fragments(term_items)
    definitions: list[str] = []
    for ri, cell in enumerate(defs_col):
        t = clean_line(cell)
        if not t or _is_junk_line(t) or is_header_cell(ri, cell):
            continue
        term_here = clean_line(terms_col[ri]) if ri < len(terms_col) else ""
        term_here = term_here if term_here and not is_drag_drop_header(term_here) and not _is_junk_line(term_here) else ""
        if definitions:
            prev = definitions[-1]
            if term_here:
                definitions.append(t)
            elif prev and not prev.rstrip().endswith((".", ":", "?", "!")) and (t[0].islower() or len(t.split()) <= 3):
                definitions[-1] = prev + " " + t
            else:
                definitions.append(t)
        else:
            definitions.append(t)
    definitions = [d for d in definitions if d]
    return terms, definitions


def split_sentences(text: str) -> list[str]:
    """Split flat OCR text into sentences on periods."""
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    # Strip the answer-area header tokens from the start, in any order.
    for _ in range(6):
        m = re.match(r"^(answer options|answer area|statements|yes|no|hot area)\b\s*", t, re.I)
        if not m:
            break
        t = t[m.end():].strip()
    parts = re.split(r"\.\s+|\.(?=[A-Z])", t)
    out = []
    for p in parts:
        p = p.strip().rstrip(".").strip()
        if len(p) >= MIN_ROW_LEN:
            out.append(p)
    return out


def parse_yes_no_rows(ensemble_text: str, visual_item: dict) -> list[str] | None:
    """Yes/No matrix rows. The sentence split and the coordinate
    grouping are both computed and cross-checked. The ensemble
    sentences are preferred when they agree with the coordinate
    rows on the count, because the ensemble text is cleaner. When
    the counts disagree, the coordinate rows win: the ensemble OCR
    drops the period between statements that are separated by a
    line break in the image, so two statements merge into one
    sentence and the row count is wrong (run 46211438530: 14
    Yes/No items got 2 rows instead of 3, the upstream rows were
    overwritten, and the 3-value pixel key could not map, so the
    items were held as key not certain). The coordinate grouping
    uses the visual layout (y position), not punctuation, so its
    count is the ground truth for row boundaries."""
    sents = split_sentences(ensemble_text)
    sent_rows = (sents if len(sents) >= 2 and len(set(sents)) == len(sents)
                 else None)
    coord_rows = rows_from_ocr_lines(visual_item)
    coord_rows = (coord_rows if len(coord_rows) >= 2
                  and len(set(coord_rows)) == len(coord_rows) else None)
    if sent_rows is not None and coord_rows is not None:
        if len(sent_rows) == len(coord_rows):
            return sent_rows
        return coord_rows
    if coord_rows is not None:
        return coord_rows
    return sent_rows


def _norm_text(text: str) -> str:
    return re.sub(r"\s+", " ", re.sub(r"[^a-z0-9 ]", " ", str(text or "").lower())).strip()


def parse_drag_drop_pairs(answer_text: str, terms: list[str],
                          definitions: list[str]):
    """Pair each DRAG DROP term with its definition by character
    alignment to the answer image text. Each definition is found
    in the answer text in order (character-level difflib, so a
    merged OCR word such as 'anazure' does not break the match).
    The term for a definition is the non-definition words around
    its span: the head before it, a wrapped fragment inside it,
    and the tail after it. The candidate combinations are tried in
    order (before + inside, before + inside + after, before,
    inside, after, before + after, inside + after, then prefixes
    of the combined words). The words must equal exactly one term,
    every definition must pair, and no term may be used twice.
    Distractor terms (in the list but never placed) are allowed:
    they are simply unused. Anything else is a hold, never a
    guess. Returns (pairs, error). pairs is a list of
    (term, definition).
    """
    if len(terms) < 2:
        return None, "fewer than two terms"
    if len(definitions) < 2:
        return None, "fewer than two definitions"
    if len(terms) != len(definitions):
        # The term count must match the definition count. More
        # terms than definitions could be a distractor (a term
        # never placed), but it could also be a missing definition
        # (a scenario the sources do not show, as in q023, which
        # has 3 services and only 2 scenarios in every source).
        # The builder cannot tell the two apart, so it holds the
        # item rather than exporting an incomplete question.
        return None, "terms (%d) do not match definitions (%d)" % (len(terms), len(definitions))
    text = _norm_text(answer_text)
    for _ in range(6):
        m = re.match(r"^(answer options|answer area|statements|yes|no|hot area)\s+", text)
        if not m:
            break
        text = text[m.end():]
    if not text:
        return None, "empty answer text"
    term_by_norm = {_norm_text(t): t for t in terms}
    # Definition character spans in the answer text, in order.
    spans: list[tuple[int, int, set[int]]] = []
    search_from = 0
    for definition in definitions:
        dn = _norm_text(definition)
        if len(dn) < 10:
            return None, "definition too short: %r" % definition[:40]
        sub = text[search_from:]
        import difflib
        matcher = difflib.SequenceMatcher(a=dn, b=sub, autojunk=False)
        blocks = [b for b in matcher.get_matching_blocks() if b.size > 0]
        if not blocks:
            return None, "definition not found in answer text: %r" % definition[:40]
        matched_chars = sum(b.size for b in blocks)
        if matched_chars < 0.7 * len(dn):
            return None, "definition only %.0f%% matched: %r" % (100 * matched_chars / len(dn), definition[:40])
        lo = search_from + blocks[0].b
        hi = search_from + blocks[-1].b + blocks[-1].size
        matched_abs: set[int] = set()
        for a, b, size in blocks:
            for k in range(size):
                matched_abs.add(search_from + b + k)
        spans.append((lo, hi, matched_abs))
        search_from = hi
    # Word list; mark which words belong to a definition.
    words: list[str] = []
    wspans: list[tuple[int, int]] = []
    for m in re.finditer(r"\S+", text):
        words.append(m.group(0))
        wspans.append((m.start(), m.end()))
    def_word = [False] * len(words)
    for (lo, hi, matched_abs) in spans:
        for wi, (ws, we) in enumerate(wspans):
            overlap = len([c for c in range(ws, we) if c in matched_abs])
            if we > ws and overlap >= 0.5 * (we - ws):
                def_word[wi] = True
    def_range: list[tuple[int, int]] = []
    for (lo, hi, matched_abs) in spans:
        idxs = [wi for wi, (ws, we) in enumerate(wspans)
                if ws >= lo and we <= hi and def_word[wi]]
        def_range.append((min(idxs), max(idxs)) if idxs else (0, -1))
    pairs: list[tuple[str, str]] = []
    used: set[str] = set()
    for i, (dlo, dhi) in enumerate(def_range):
        before: list[str] = []
        j = dlo - 1
        while j >= 0 and not def_word[j] and len(before) < 6:
            before.insert(0, words[j])
            j -= 1
        within = [words[wi] for wi in range(dlo, dhi + 1) if not def_word[wi]]
        after: list[str] = []
        k = dhi + 1
        while k < len(words) and not def_word[k] and len(after) < 6:
            after.append(words[k])
            k += 1
        combined = before + within + after
        cands: list[str] = []
        for combo in (before + within, before + within + after, before,
                      within, after, before + after, within + after):
            if combo:
                cands.append(" ".join(combo))
        for n in range(1, len(combined) + 1):
            cands.append(" ".join(combined[:n]))
        found = None
        for cand in cands:
            if cand in term_by_norm:
                found = term_by_norm[cand]
                break
        if found is None:
            cw = sorted(combined)
            for tn, t in term_by_norm.items():
                if sorted(tn.split()) == cw:
                    found = t
                    break
        if found is None:
            return None, "term not found for definition %r (before %r within %r after %r)" % (
                definitions[i][:40], before, within, after)
        if found in used:
            return None, "term %r used twice" % found
        used.add(found)
        pairs.append((found, definitions[i]))
    if len(pairs) != len(definitions):
        return None, "pair count does not match definition count"
    return pairs, ""


OPTION_RE = re.compile(r"\b([A-E])[.)]\s+([^A-E]+?)(?=\s+[A-E][.)]\s+|$)")


def parse_choice_options(text: str) -> dict | None:
    """Parse A/B/C/D options out of flat ensemble text."""
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    opts: dict[str, str] = {}
    for m in OPTION_RE.finditer(t):
        key = m.group(1).lower()
        val = re.sub(r"\s+", " ", m.group(2)).strip().rstrip(".").strip()
        if key not in opts and len(val) >= MIN_OPTION_LEN:
            opts[key] = val
    if len(opts) < 2:
        return None
    keys = sorted(opts)
    if keys != [chr(ord("a") + i) for i in range(len(keys))]:
        return None
    return opts


def build_structure_for_item(qid, split_item, visual_item, ensemble_by_image):
    """Build the structure for one split item. Returns a dict with
    kind (yes_no / drag_drop / choice / none), the parsed fields,
    and a reason when nothing was built."""
    stem = str(split_item.get("stem") or "")
    qimgs = list(split_item.get("question_images") or [])
    aimgs = list(split_item.get("answer_images") or [])
    texts = {}
    for img in qimgs + aimgs:
        read = ensemble_by_image.get(str(img))
        if read and not read.get("held") and str(read.get("text") or "").strip():
            texts[str(img)] = str(read["text"])
    qtext = " ".join(texts.get(str(i), "") for i in qimgs).strip()
    atext = " ".join(texts.get(str(i), "") for i in aimgs).strip()
    low_stem = stem.lower()
    # Yes/No matrix: the stem says so, or the text has a Statements Yes No header.
    # ORDER-029 item 1 (p067): the shorter instruction ("choose Yes
    # or No", "select Yes or No") is the same grid; "select yes"
    # alone already covers "select Yes if..." and "select Yes or No".
    if ("select yes" in low_stem or "choose yes" in low_stem
            or "statements" in qtext.lower()[:80]):
        # Never overwrite rows the upstream visual analysis already
        # built. The builder fills gaps (items the upstream held for
        # unreadable rows); it must not replace rows that already
        # export. Run 46211438530: the builder overwrote the
        # upstream's correct 3 rows with 2 merged sentence rows on
        # 14 items, the 3-value pixel key could not map, and those
        # items fell from exported to key not certain.
        existing = (visual_item or {}).get("rows") or []
        if isinstance(existing, list) and len(existing) >= 2:
            return {"kind": "none",
                    "reason": "rows already present in visual draft; not overwritten"}
        rows = parse_yes_no_rows(qtext or atext, visual_item)
        if rows:
            return {"kind": "yes_no", "rows": rows, "source": "ensemble+ocr_lines"}
        return {"kind": "none", "reason": "yes/no rows could not be parsed"}
    # DRAG DROP: the stem says so. "Drag and drop" does not contain
    # the substring "drag drop", so it is checked on its own
    # (ORDER-029 item 1, p067).
    if ("drag drop" in low_stem or "drag and drop" in low_stem
            or "drag the appropriate" in low_stem):
        # Try the Tesseract line coordinates first, then the
        # ocr_table as a fallback. Each method returns (terms,
        # definitions); the pairing decides which one builds, and
        # anything unbuilt stays held.
        candidates: list[tuple[list[str], list[str], str]] = []
        t_terms, t_defs = terms_defs_from_ocr_lines(visual_item)
        if t_terms and t_defs:
            candidates.append((t_terms, t_defs, "ocr_lines"))
        o_terms, o_defs = terms_defs_from_ocr_table(split_item)
        if o_terms and o_defs and (o_terms, o_defs) != (t_terms, t_defs):
            candidates.append((o_terms, o_defs, "ocr_table"))
        # 0.2.42: pair with the ensemble answer text first; when it
        # fails (empty because the ensemble held the answer image, or
        # a mis-ordered placed term), try the Tesseract OCR-lines
        # text (same image, local model) for the same candidate.
        fallback = ocr_lines_text(visual_item)
        last_err = "no terms or definitions extracted"
        for terms, definitions, src in candidates:
            pairs, err = parse_drag_drop_pairs(atext, terms, definitions)
            if pairs:
                return {"kind": "drag_drop", "pairs": pairs, "terms": terms,
                        "source": "ensemble+%s" % src}
            last_err = err
            if fallback and fallback != atext:
                pairs, err = parse_drag_drop_pairs(fallback, terms, definitions)
                if pairs:
                    return {"kind": "drag_drop", "pairs": pairs, "terms": terms,
                            "source": "ocr_lines+%s" % src}
                last_err = err
        return {"kind": "none", "reason": "drag drop pairs could not be parsed: %s" % last_err}
    # Choice question: options in the ensemble text.
    opts = parse_choice_options(qtext or atext)
    if opts:
        return {"kind": "choice", "options": opts, "source": "ensemble"}
    return {"kind": "none", "reason": "no structure rule matched"}


def build_structure(split_path: Path, ensemble_path: Path, visual_path: Path,
                    out_path: Path | None, dry_run: bool = False) -> dict:
    split = load_json(split_path)
    ensemble = load_json(ensemble_path)
    visual = load_json(visual_path) if visual_path.is_file() else {}
    by_image: dict[str, dict] = {}
    for result in ensemble.get("results") or []:
        if result.get("image"):
            by_image[str(result["image"])] = result
    report: dict[str, dict] = {}
    counts: dict[str, int] = {"yes_no": 0, "drag_drop": 0, "choice": 0, "none": 0}
    for qid, item in split.items():
        if not isinstance(item, dict):
            continue
        built = build_structure_for_item(qid, item, visual.get(qid) or {}, by_image)
        kind = built.get("kind") or "none"
        counts[kind] = counts.get(kind, 0) + 1
        entry: dict = {"kind": kind, "source": built.get("source", "")}
        if kind == "none":
            entry["reason"] = built.get("reason", "")
        elif kind == "yes_no":
            entry["rows"] = built["rows"]
        elif kind == "drag_drop":
            entry["pairs"] = [[t, d] for t, d in built["pairs"]]
            entry["terms"] = built["terms"]
        elif kind == "choice":
            entry["options"] = built["options"]
        report[qid] = entry
        if dry_run or kind == "none":
            continue
        # Write the structure where the export reads it.
        vis = visual.setdefault(qid, {})
        if kind == "yes_no":
            vis["rows"] = [{"id": "r%d" % (i + 1), "text": r}
                           for i, r in enumerate(built["rows"])]
            vis["columns"] = [{"id": "yes", "text": "Yes"}, {"id": "no", "text": "No"}]
            vis["kind"] = "yes_no"
        elif kind == "drag_drop":
            _term_index = {t: i for i, t in enumerate(built["terms"])}
            item["_structure"] = {
                "type": "drag_drop",
                "intro": (str(item.get("stem") or "").strip() or " "),
                "items": list(built["terms"]),
                "slots": [d for _, d in built["pairs"]],
                "pairs": [[t, d] for t, d in built["pairs"]],
                # 0.2.41: key must be item-index -> slot-index, the same shape
                # the upstream text detector writes
                # (text_structures._pair_struct) and the fidelity gate checks
                # ("key must place every item"). The old slot-label ->
                # term-text shape {"slot1": "ISO", ...} failed that check,
                # so every builder drag_drop item was held even though the
                # pairs were correct. pairs[i] is (term, slot i), so the
                # slot index of pair i is i and the item index is the
                # term's position in terms.
                # 0.2.43 (p013): stable string ids. A JSON object whose keys
                # are the consecutive strings "0","1","2",... is read by PHP
                # json_decode as a list, so the site rejects the key as not
                # an object. item-<i> -> slot-<j> keeps the same pairing.
                "key": {"item-%d" % _term_index[t]: "slot-%d" % i
                        for i, (t, _) in enumerate(built["pairs"])},
            }
        elif kind == "choice":
            item["options"] = dict(built["options"])
            item["options_source"] = "ensemble_structure"
    summary = {"built": {k: v for k, v in counts.items() if k != "none"},
               "held": counts.get("none", 0), "total": len(report)}
    result = {"summary": summary, "items": report}
    if out_path is not None:
        out_path = Path(out_path)
        out_path.parent.mkdir(parents=True, exist_ok=True)
        out_path.write_text(json.dumps(result, indent=1, ensure_ascii=False),
                            encoding="utf-8")
    if not dry_run:
        visual_path.write_text(json.dumps(visual, indent=1, ensure_ascii=False),
                               encoding="utf-8")
        split_path.write_text(json.dumps(split, indent=1, ensure_ascii=False),
                              encoding="utf-8")
    return result


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-dir", help="run out dir with extracted/ and ocr-ensemble/")
    ap.add_argument("--split", help="split.json path")
    ap.add_argument("--ensemble", help="ensemble.json path")
    ap.add_argument("--visual", help="visual_draft.json path")
    ap.add_argument("--out", help="structure report path (default: <run-dir>/structure.json)")
    ap.add_argument("--dry-run", action="store_true",
                    help="write only the report; do not modify split.json or visual_draft.json")
    args = ap.parse_args(argv)
    if args.run_dir:
        run = Path(args.run_dir)
        split_path = run / "extracted" / "split.json"
        ensemble_path = run / "ocr-ensemble" / "ensemble.json"
        visual_path = run / "extracted" / "visual_draft.json"
        out_path = Path(args.out) if args.out else run / "structure.json"
    else:
        if not (args.split and args.ensemble and args.visual):
            ap.error("--run-dir or --split/--ensemble/--visual is required")
        split_path = Path(args.split)
        ensemble_path = Path(args.ensemble)
        visual_path = Path(args.visual)
        out_path = Path(args.out) if args.out else None
    for p in (split_path, ensemble_path):
        if not p.is_file():
            print("missing input: %s" % p, file=sys.stderr)
            return 2
    if not visual_path.is_file():
        # No visual layout: the coordinate parsers cannot run, so
        # nothing is built from coordinates. The ensemble-sentence
        # parsers still run; the rest stays held with a reason.
        # This is not an error: the extract stage may not have
        # written a visual draft (for example a text-only exam).
        print("no visual draft: %s (coordinate parsers skipped)" % visual_path,
              file=sys.stderr)
    result = build_structure(split_path, ensemble_path, visual_path, out_path,
                             dry_run=args.dry_run)
    s = result["summary"]
    print("built: %s" % s["built"])
    print("held: %d of %d" % (s["held"], s["total"]))
    if out_path is not None:
        print("report: %s" % out_path)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
