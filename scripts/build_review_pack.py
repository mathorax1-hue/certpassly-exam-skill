#!/usr/bin/env python3
"""Review pack builder (step 8b Phase 1).

Reads a run's held list (the fidelity report), the split (built
stem, options, marked answer, pages, images), the ensemble report
when present, and the run media. For each held item it writes one
item file review/<run>/items/<qid>.json with the qid, exam, hold
reasons, cropped page image paths (PNG, max 1600 px wide), built
stem, options and marked answer, a local OCR best guess (free
models only), and one question chosen from the hold reason by a
fixed table. It also writes review/<run>/manifest.json with the
counts and the owner/research queue split.

The question table is fixed and deterministic; no model and no
paid AI writes any question:
  low OCR words or pass disagreement -> "Is this text right?"
      (yes / edit)
  key not certain -> "Which answer does the page mark?"
      (pick one of the options)
  nothing built / no type rule -> "Type the question, choices
      and answer" (form, prefilled with the local OCR guess)
  exhibit name low confidence -> "Is this file name right?"
      (yes / edit)

Routing (03:00 owner rule): an item with no marked answer, or
whose key is uncertain, goes to the research queue, not to the
owner. An item a person can judge (a built question with a
marked answer, or a page image where a human must confirm what
is circled) goes to the owner queue. The item file carries a
"queue" field ("owner" or "research").

Deterministic, no network, no paid AI. Images are copied from
the run media and resized to at most 1600 px wide as PNG; the
source media is never modified. The output lives in private
raw-exam only; add review/ to check_public_safety.

Usage:
  python scripts/build_review_pack.py --run-dir <run dir> \\
    --exam-code <CODE> --run-id <id> --out-dir review/<run>
    [--fidelity-report <fidelity.json>] [--split <split.json>]
    [--ensemble-report <ensemble.json>] [--media-dir <media/src>]
    [--max-images 3] [--max-width 1600]
"""
from __future__ import annotations

import argparse
import json
import os
import re
import sys
from pathlib import Path

# Question kinds in the fixed table.
QUESTION_TEXT_RIGHT = "text_right"
QUESTION_WHICH_ANSWER = "which_answer"
QUESTION_TYPE_IT = "type_it"
QUESTION_FILE_NAME_RIGHT = "file_name_right"

QUESTION_TEXT = {
    QUESTION_TEXT_RIGHT: "Is this text right?",
    QUESTION_WHICH_ANSWER: "Which answer does the page mark?",
    QUESTION_TYPE_IT: "Type the question, choices and answer",
    QUESTION_FILE_NAME_RIGHT: "Is this file name right?",
}

MAX_IMAGES_DEFAULT = 3
MAX_WIDTH_DEFAULT = 1600


def _load_json(path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _norm_text(value):
    if value is None:
        return ""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        parts = []
        if value.get("text"):
            parts.append(str(value["text"]))
        for key in ("content", "spans", "items", "children"):
            if value.get(key):
                parts.append(_norm_text(value[key]))
        return " ".join(p for p in parts if p)
    if isinstance(value, list):
        return " ".join(p for p in (_norm_text(v) for v in value) if p)
    return str(value)


def _options_dict(options):
    """Normalise the split options to {letter: text}."""
    if not options:
        return {}
    if isinstance(options, dict):
        out = {}
        for key, val in options.items():
            text = _norm_text(val).strip()
            if text:
                out[str(key).lower()] = text
        return out
    if isinstance(options, list):
        out = {}
        for i, val in enumerate(options):
            text = _norm_text(val).strip()
            if text:
                out[chr(ord("a") + i)] = text
        return out
    return {}


def _stem_text(stem):
    return _norm_text(stem).strip()


def _hold_reasons(fidelity_row):
    """Split a fidelity reason string into a list of hold reasons."""
    reason = ""
    if isinstance(fidelity_row, dict):
        reason = str(fidelity_row.get("reason") or "")
    if not reason.strip():
        return ["held"]
    parts = [p.strip() for p in reason.split(";") if p.strip()]
    return parts or ["held"]


def choose_question(hold_reasons):
    """Pick one question kind from the hold reasons, by the fixed table.

    The first matching reason wins, in table order. A question with
    nothing built or no type rule gets the type-it form. A key
    problem gets the pick-one question. An OCR problem gets the
    text check. An exhibit file-name problem gets the file-name
    check. Anything else falls back to the text check.
    """
    blob = " ; ".join(hold_reasons).lower()
    if ("no type rule" in blob or "question was not built" in blob
            or "not built" in blob):
        return QUESTION_TYPE_IT
    if ("answer key is not certain" in blob or "key is not certain" in blob
            or "key not certain" in blob or "no text key" in blob
            or "pixel methods" in blob):
        return QUESTION_WHICH_ANSWER
    if "file name" in blob or "exhibit" in blob:
        return QUESTION_FILE_NAME_RIGHT
    return QUESTION_TEXT_RIGHT


def route_queue(split_item, fidelity_row, question_kind):
    """Route an item to the owner or the research queue.

    Research queue: no marked answer, or the key is uncertain.
    Owner queue: a built question a person can judge. The
    type-it question always goes to the owner queue, because
    only a person can type the question from the page.
    """
    answer_raw = str((split_item or {}).get("answer_raw") or "").strip()
    key_source = ""
    if isinstance(fidelity_row, dict):
        key_source = str(fidelity_row.get("key_source") or "")
    has_mark = bool(answer_raw) or key_source.startswith("pixel:")
    if question_kind == QUESTION_TYPE_IT:
        return "owner"
    if not has_mark:
        return "research"
    if question_kind == QUESTION_WHICH_ANSWER:
        return "research"
    return "owner"


def _ocr_best_guess(split_item, ensemble):
    """Local OCR best guess for the item, free models only.

    Preference: the ensemble report text for the item's images,
    else the split ocr_table text, else null. Never a paid model.
    """
    if ensemble and isinstance(ensemble, dict):
        results = ensemble.get("results") or {}
        images = []
        if isinstance(split_item, dict):
            images = list(split_item.get("question_images") or []) + \
                list(split_item.get("answer_images") or [])
        texts = []
        for name in images:
            entry = results.get(name) or results.get(os.path.basename(name))
            if isinstance(entry, dict):
                text = str(entry.get("text") or "").strip()
                if text:
                    texts.append(text)
        if texts:
            return " ".join(texts)
    if isinstance(split_item, dict):
        table = split_item.get("ocr_table") or []
        cells = []
        for row in table:
            if isinstance(row, list):
                for cell in row:
                    if isinstance(cell, str) and cell.strip():
                        cells.append(cell.strip())
        if cells:
            return " ".join(cells)
    return None


PNG_MAGIC = b"\x89PNG\r\n\x1a\n"


def _is_real_png(path):
    """Check the file starts with the PNG magic bytes.

    The pack writes real binary PNGs, never base64 text. A file
    that fails this check is not a PNG and must not ship.
    """
    try:
        with open(path, "rb") as fh:
            return fh.read(8) == PNG_MAGIC
    except OSError:
        return False


def _copy_image(src, dest, max_width):
    """Copy an image to dest as PNG, at most max_width wide.

    Returns the dest file name, or None when the source is
    missing or unreadable. The written file is checked for the
    PNG magic bytes before it is accepted. Never modifies the
    source.
    """
    try:
        from PIL import Image
    except ImportError:
        return None
    if not src or not os.path.isfile(src):
        return None
    try:
        with Image.open(src) as im:
            im = im.convert("RGB")
            w, h = im.size
            if w > max_width:
                im = im.resize((max_width, int(h * max_width / w)),
                               Image.LANCZOS)
            im.save(dest, "PNG")
        if not _is_real_png(dest):
            dest.unlink(missing_ok=True)
            return None
        return dest.name
    except Exception:
        return None


def build_pack(run_dir, exam_code, run_id, out_dir,
               fidelity_report=None, split_path=None,
               ensemble_report=None, media_dir=None,
               max_images=MAX_IMAGES_DEFAULT,
               max_width=MAX_WIDTH_DEFAULT):
    """Build the review pack. Returns the manifest dict."""
    run_dir = Path(run_dir)
    out_dir = Path(out_dir)
    split_path = Path(split_path) if split_path else \
        run_dir / "extracted" / "split.json"
    fidelity_path = Path(fidelity_report) if fidelity_report else \
        run_dir / "export" / "fidelity.json"
    media_dir = Path(media_dir) if media_dir else run_dir / "media" / "src"
    ensemble = None
    if ensemble_report:
        try:
            ensemble = _load_json(ensemble_report)
        except Exception:
            ensemble = None
    split = _load_json(split_path)
    fidelity = _load_json(fidelity_path)
    rows = []
    if isinstance(fidelity, dict):
        rows = fidelity.get("items") or []
    elif isinstance(fidelity, list):
        rows = fidelity
    held = [r for r in rows
            if isinstance(r, dict) and r.get("status") != "exported"]
    items_dir = out_dir / "items"
    images_dir = out_dir / "images"
    items_dir.mkdir(parents=True, exist_ok=True)
    images_dir.mkdir(parents=True, exist_ok=True)
    manifest_items = []
    owner_count = 0
    research_count = 0
    for row in held:
        qid = str(row.get("question_key") or row.get("qid") or "").strip()
        if not qid:
            continue
        split_item = {}
        if isinstance(split, dict):
            split_item = split.get(qid) or {}
        reasons = _hold_reasons(row)
        question_kind = choose_question(reasons)
        queue = route_queue(split_item, row, question_kind)
        if queue == "owner":
            owner_count += 1
        else:
            research_count += 1
        options = _options_dict(split_item.get("options"))
        stem = _stem_text(split_item.get("stem"))
        answer_raw = str(split_item.get("answer_raw") or "").strip()
        pages = list(split_item.get("pages") or [])
        # Copy up to max_images page images (question then answer).
        image_names = []
        sources = []
        for name in list(split_item.get("question_images") or []) + \
                list(split_item.get("answer_images") or []):
            sources.append(name)
            if len(sources) >= max_images:
                break
        for i, name in enumerate(sources):
            src = media_dir / os.path.basename(str(name))
            if not src.is_file():
                # The media dir may hold the image under its full name.
                src = media_dir / str(name)
            dest = images_dir / ("%s-%d.png" % (qid, i + 1))
            made = _copy_image(src, dest, max_width)
            if made:
                image_names.append("images/" + made)
        item = {
            "qid": qid,
            "exam": exam_code,
            "run": run_id,
            "queue": queue,
            "hold_reasons": reasons,
            "question_kind": question_kind,
            "question": QUESTION_TEXT[question_kind],
            "stem": stem,
            "options": options,
            "marked_answer": answer_raw or None,
            "key_source": str(row.get("key_source") or "") or None,
            "pages": pages,
            "image_paths": image_names,
            "ocr_best_guess": _ocr_best_guess(split_item, ensemble),
            "coverage_percent": row.get("coverage_percent"),
            "ocr_overall_confidence": row.get("ocr_overall_confidence"),
        }
        with open(items_dir / (qid + ".json"), "w",
                  encoding="utf-8") as fh:
            json.dump(item, fh, indent=1, ensure_ascii=False)
            fh.write("\n")
        manifest_items.append({"qid": qid, "queue": queue,
                               "question_kind": question_kind})
    manifest = {
        "exam": exam_code,
        "run": run_id,
        "held": len(manifest_items),
        "owner_queue": owner_count,
        "research_queue": research_count,
        "items": manifest_items,
    }
    with open(out_dir / "manifest.json", "w", encoding="utf-8") as fh:
        json.dump(manifest, fh, indent=1, ensure_ascii=False)
        fh.write("\n")
    return manifest


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-dir", required=True,
                    help="Run directory (holds extracted/, export/, media/)")
    ap.add_argument("--exam-code", required=True)
    ap.add_argument("--run-id", required=True)
    ap.add_argument("--out-dir", required=True,
                    help="Output directory, review/<run>")
    ap.add_argument("--fidelity-report", default=None)
    ap.add_argument("--split", default=None)
    ap.add_argument("--ensemble-report", default=None)
    ap.add_argument("--media-dir", default=None)
    ap.add_argument("--max-images", type=int, default=MAX_IMAGES_DEFAULT)
    ap.add_argument("--max-width", type=int, default=MAX_WIDTH_DEFAULT)
    args = ap.parse_args(argv)
    manifest = build_pack(
        args.run_dir, args.exam_code, args.run_id, args.out_dir,
        fidelity_report=args.fidelity_report, split_path=args.split,
        ensemble_report=args.ensemble_report, media_dir=args.media_dir,
        max_images=args.max_images, max_width=args.max_width)
    print(json.dumps({"held": manifest["held"],
                      "owner_queue": manifest["owner_queue"],
                      "research_queue": manifest["research_queue"],
                      "out": str(args.out_dir)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
