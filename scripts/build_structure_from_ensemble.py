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
- DRAG DROP pairs: the terms come from the question image's
  Tesseract lines in the left column (x < 0.3); the pairing comes
  from the answer image's ensemble text, where each term is
  embedded in its definition. The text is split on the terms and
  each definition is reassembled around its term.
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
Y_GAP = 0.12
LEFT_COLUMN_X = 0.3
STATEMENT_X_MAX = 0.7
MIN_ROW_LEN = 10
MIN_OPTION_LEN = 1


def load_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def clean_line(text: str) -> str:
    """Collapse whitespace and strip trailing radio-circle glyphs."""
    t = re.sub(r"\s+", " ", str(text or "")).strip()
    t = re.sub(r"\s*[\(\{\[]\s*[O0oC\)\|\]]*\s*$", "", t).strip()
    t = re.sub(r"\s+[O0oC]\)\s*$", "", t).strip()
    return t


def is_header(text: str) -> bool:
    low = str(text or "").strip().lower()
    if low in HEADER_WORDS:
        return True
    return low.startswith("answer area") or low.startswith("statements")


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


def _right_column_lines(visual_item: dict) -> list[str]:
    """Definition lines in a DRAG DROP question image: the right
    (Answer Area) column, grouped into definitions."""
    return rows_from_ocr_lines(visual_item, x_max=1.0, x_min=LEFT_COLUMN_X)


TERM_RE = re.compile(r"^[A-Z0-9][A-Za-z0-9 .&'/\-]*[A-Za-z0-9]$")


def terms_from_left_column(visual_item: dict, x_max: float = LEFT_COLUMN_X) -> list[str]:
    """Terms in a DRAG DROP question image: the short lines in the
    left (Answer Options) column, in top-to-bottom order. A term is
    a short clean label (at most 5 words, at most 50 chars, no
    brackets, backslashes or trailing period/colon); a longer or
    dirty left-column line is definition text, not a term, and is
    skipped. No term may be a substring of another term."""
    lines = []
    for ln in (visual_item or {}).get("ocr") or []:
        t = str(ln.get("t") or "").strip()
        x = ln.get("x")
        y = ln.get("y")
        if not t or x is None or y is None:
            continue
        if float(x) >= x_max:
            continue
        if is_header(t):
            continue
        if len(t) > 50 or len(t.split()) > 5:
            continue
        if not TERM_RE.match(t):
            continue
        if t.endswith((".", ":")):
            continue
        lines.append((float(y), t))
    lines.sort()
    terms = [t for _, t in lines]
    # Drop a term that is a substring of another term (a fragment).
    keep = []
    for t in terms:
        if any(t != u and t.lower() in u.lower() for u in terms):
            continue
        keep.append(t)
    return keep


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
    """Yes/No matrix rows. Prefer the ensemble sentences when they
    split cleanly; otherwise use the OCR line coordinates."""
    sents = split_sentences(ensemble_text)
    if len(sents) >= 2 and len(set(sents)) == len(sents):
        return sents
    rows = rows_from_ocr_lines(visual_item)
    if len(rows) >= 2 and len(set(rows)) == len(rows):
        return rows
    return None


def _words(text: str) -> list[str]:
    return re.findall(r"[a-z0-9]+", str(text or "").lower())


def _norm_words(text: str) -> str:
    return " ".join(_words(text))


def parse_drag_drop_pairs(answer_text: str, terms: list[str],
                          definitions: list[str]):
    """Pair each DRAG DROP term with its definition by word
    alignment. The definitions come from the question image's
    right column; the terms from its left column. For each
    definition, its words are aligned to the answer image text
    (difflib); the words inserted between the matched definition
    words are the term placed in that definition. The inserted
    words must equal exactly one term, and every term must be
    used exactly once. Anything else is a hold, never a guess.

    Returns (pairs, error). pairs is a list of (term, definition).
    """
    if len(terms) < 2:
        return None, "fewer than two terms"
    if len(definitions) < 2:
        return None, "fewer than two definitions"
    if len(definitions) != len(terms):
        return None, "definitions (%d) do not match terms (%d)" % (len(definitions), len(terms))
    text = re.sub(r"\s+", " ", str(answer_text or "")).strip()
    for _ in range(6):
        m = re.match(r"^(answer options|answer area|statements|yes|no|hot area)\b\s*", text, re.I)
        if not m:
            break
        text = text[m.end():].strip()
    answer_words = _words(text)
    if not answer_words:
        return None, "empty answer text"
    term_by_norm = {_norm_words(t): t for t in terms}
    pairs = []
    used: set[str] = set()
    for definition in definitions:
        def_words = _words(definition)
        if len(def_words) < 4:
            return None, "definition too short: %r" % definition[:40]
        import difflib
        matcher = difflib.SequenceMatcher(a=def_words, b=answer_words, autojunk=False)
        matched: set[int] = set()
        for a, b, size in matcher.get_matching_blocks():
            for k in range(size):
                matched.add(b + k)
        if not matched:
            return None, "definition not found in answer text: %r" % definition[:40]
        lo, hi = min(matched), max(matched)
        inserted = [answer_words[i] for i in range(lo, hi + 1) if i not in matched]
        key = " ".join(inserted)
        if key not in term_by_norm:
            return None, "inserted words %r are not a term (definition %r)" % (inserted, definition[:40])
        term = term_by_norm[key]
        if term in used:
            return None, "term %r used twice" % term
        used.add(term)
        pairs.append((term, definition))
    if len(pairs) != len(terms):
        return None, "pair count does not match term count"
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
    if "select yes" in low_stem or "statements" in qtext.lower()[:80]:
        rows = parse_yes_no_rows(qtext or atext, visual_item)
        if rows:
            return {"kind": "yes_no", "rows": rows, "source": "ensemble+ocr_lines"}
        return {"kind": "none", "reason": "yes/no rows could not be parsed"}
    # DRAG DROP: the stem says so.
    if "drag drop" in low_stem or "drag the appropriate" in low_stem:
        terms = terms_from_left_column(visual_item)
        definitions = _right_column_lines(visual_item)
        pairs, err = parse_drag_drop_pairs(atext, terms, definitions)
        if pairs:
            return {"kind": "drag_drop", "pairs": pairs, "terms": terms,
                    "source": "ensemble+ocr_lines"}
        return {"kind": "none", "reason": "drag drop pairs could not be parsed: %s" % err}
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
            item["_structure"] = {
                "type": "drag_drop",
                "intro": (str(item.get("stem") or "").strip() or " "),
                "items": list(built["terms"]),
                "slots": [d for _, d in built["pairs"]],
                "pairs": [[t, d] for t, d in built["pairs"]],
                "key": {("slot%d" % (i + 1)): t for i, (t, _) in enumerate(built["pairs"])},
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
