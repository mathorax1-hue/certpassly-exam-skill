#!/usr/bin/env python3
"""Overlay ensemble OCR text onto the extracted items (FULL-PLAN section 12, step 8).

Used by run_three_phase.py --ocr ensemble, after the upstream
pipeline's extract stage and before the dedupe and export stages.
It takes the merged ensemble report (scripts/merge_ocr_shards.py)
and writes the ensemble text into extracted/ocr.json and
extracted/split.json, in place of the old Tesseract read, for the
questions the ensemble read.

Rules:
- A question the ensemble held (no majority, time budget, image
  missing) is NOT filled from the ensemble. It goes to the held
  list with the reason, and its OCR text is removed (stem empty,
  options empty). No guessing. Text that came from the PDF text
  layer is kept, because it is not OCR text.
- The split record carries the source of its stem and options, so
  the overlay can tell OCR text from a real PDF text layer. The
  extract stage writes stem_filled_from_ocr and
  options_filled_from_ocr into each item in extracted/ocr.json;
  the overlay reads those flags and writes stem_source and
  options_source ("ocr_tesseract" or "pdf_text") into the split
  record. A stem or options filled by Tesseract are replaced by
  the ensemble text. A stem or options from the PDF text layer are
  kept; the ensemble confidence is still recorded as evidence.
- A question with no stem (or image_only) gets its stem from the
  ensemble lines, and a question with no options gets its options
  parsed from the ensemble lines, using the same stem and option
  parsers the upstream ocr_extract.py uses (imported from the
  upstream checkout, --upstream).
- The per-image OCR data in extracted/ocr.json is updated with
  the ensemble consensus (fid-8, 0.2.36 item 1): each image's
  text, words, mean/min confidence and passes are replaced by
  the ensemble read when it is good, so the fidelity gate
  scores the ensemble consensus and not Tesseract alone. A
  held image keeps its Tesseract data.
- The original ocr.json is kept as extracted/ocr-tesseract.json.
  The overlay writes extracted/ocr.json with source "ensemble" on
  the entries it filled, so the export stage and the fidelity gate
  see the ensemble text and can still hold it.

Usage:
  python scripts/apply_ensemble_ocr.py --ensemble-report <out>/ensemble.json \
    --out-dir <out>/<exam> --upstream <upstream checkout>
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def load_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def load_upstream_parsers(upstream: Path):
    """Import stem_from_lines and parse_options_from_lines from the
    upstream ocr_extract.py. Fails loudly when they cannot be imported,
    so the overlay never fills text with a weak fallback parser."""
    scripts_dir = Path(upstream) / "scripts"
    if not (scripts_dir / "ocr_extract.py").is_file():
        raise ValueError("upstream ocr_extract.py not found: %s" % scripts_dir)
    sys.path.insert(0, str(scripts_dir))
    try:
        import ocr_extract as OE
    except ImportError as exc:
        raise ValueError("cannot import upstream ocr_extract: %s" % exc) from exc
    return OE.stem_from_lines, OE.parse_options_from_lines


def _ensemble_words(text, confidence):
    """Split ensemble text into words, each with the model confidence."""
    words = []
    for tok in str(text or "").split():
        words.append({"text": tok, "conf": round(float(confidence), 1)})
    return words


def _update_ocr_image(ocr_image, read, agreement_threshold=0.95):
    """Replace one image's Tesseract OCR with the ensemble consensus.

    Returns True when the image was updated. Only a good ensemble
    read is used (not held, non-empty text, a model confidence).
    A held image keeps its Tesseract data, so the fidelity gate
    still sees the original OCR and can hold it.

    This is the fix for the 0.2.36 item 1 gap: the overlay used
    to update only the top-level ocr_item confidence, but the
    fidelity check (check_image_ocr, ocr_words_text) reads the
    per-image words and passes. Tesseract's per-word confidences
    (0.0, 7.0, 28.0) and its disagreeing passes stayed, so the
    fidelity gate scored Tesseract alone even when the ensemble
    had read the image well (agreement 0.96-1.0, confidence
    94-98). After this update the gate scores the ensemble
    consensus: high word confidences, one agreeing pass, and the
    ensemble words in the coverage source bag.
    """
    if read.get("held"):
        return False
    text = str(read.get("text") or "").strip()
    if not text:
        return False
    conf = read.get("model_confidence")
    if conf is None:
        return False
    conf = round(float(conf), 1)
    words = _ensemble_words(text, conf)
    ocr_image["text"] = text
    ocr_image["words"] = words
    ocr_image["mean_confidence"] = conf
    ocr_image["min_confidence"] = conf
    ocr_image["word_count"] = len(words)
    agreement = read.get("tier1_agreement")
    if agreement is not None and float(agreement) >= agreement_threshold:
        ocr_image["agree"] = True
        # One ensemble pass replaces the disagreeing Tesseract
        # passes, so the pass-agreement check sees a single read.
        ocr_image["passes"] = {
            "ensemble": {
                "text": text,
                "mean_confidence": conf,
                "min_confidence": conf,
                "word_count": len(words),
                "words": words,
            }
        }
    ocr_image["ensemble_source"] = "ensemble"
    return True


def apply_ensemble(ensemble_report_path: Path, out_dir: Path, upstream: Path) -> dict:
    out_dir = Path(out_dir)
    split_path = out_dir / "extracted" / "split.json"
    ocr_path = out_dir / "extracted" / "ocr.json"
    if not split_path.is_file():
        raise ValueError("missing extracted/split.json: %s" % split_path)
    if not ocr_path.is_file():
        raise ValueError("missing extracted/ocr.json: %s" % ocr_path)
    stem_from_lines, parse_options_from_lines = load_upstream_parsers(upstream)
    ensemble = load_json(ensemble_report_path)
    split = load_json(split_path)
    ocr = load_json(ocr_path)
    ocr_items = ocr.get("items") or {}
    # Ensemble reads keyed by image filename and by sha256.
    by_file: dict[str, dict] = {}
    by_sha: dict[str, dict] = {}
    for result in ensemble.get("results") or []:
        if result.get("image"):
            by_file[str(result["image"])] = result
        if result.get("image_sha256"):
            by_sha[str(result["image_sha256"])] = result
    filled = 0
    held: list[dict] = []
    kept_text_layer = 0
    for key, rec in split.items():
        if not isinstance(rec, dict):
            continue
        qid = str(rec.get("question_key") or key)
        image_names = list(rec.get("question_images") or []) + list(rec.get("answer_images") or [])
        reads = []
        hold_reason = ""
        for name in image_names:
            read = by_file.get(str(name))
            if read is None:
                # Fall back to the sha256 in the split, if present.
                sha = str(rec.get("image_sha256") or "")
                read = by_sha.get(sha) if sha else None
            if read is None:
                hold_reason = "ensemble_image_missing"
                break
            if read.get("held"):
                hold_reason = str(read.get("hold_reason") or "ocr_no_majority")
                break
            reads.append(read)
        # The extract stage marks, in extracted/ocr.json, whether the
        # stem and options came from Tesseract OCR
        # (stem_filled_from_ocr / options_filled_from_ocr). The split
        # record itself cannot tell OCR text from a real PDF text
        # layer, so the overlay reads those flags, writes the source
        # into the split record, and decides from the source.
        ocr_item = ocr_items.get(key) or {}
        stem_from_ocr = bool(ocr_item.get("stem_filled_from_ocr"))
        options_from_ocr = bool(ocr_item.get("options_filled_from_ocr"))
        rec["stem_source"] = "ocr_tesseract" if stem_from_ocr else "pdf_text"
        rec["options_source"] = "ocr_tesseract" if options_from_ocr else "pdf_text"
        if hold_reason:
            # Held: the ensemble did not read this question, so its
            # OCR text is removed (stem empty, options empty) and the
            # held reason is kept, as the docstring says. Text from
            # the PDF text layer is not OCR text, so it stays.
            if stem_from_ocr:
                rec["stem"] = ""
            if options_from_ocr:
                rec["options"] = {}
            held.append({"question_id": qid, "reason": hold_reason})
            continue
        # Ensemble text lines from the question images (for the stem)
        # and from all images (for the options). The upstream parsers
        # take lines as dicts with a 'text' key (the Tesseract line
        # format), not plain strings.
        q_image_names = list(rec.get("question_images") or [])
        q_lines: list[dict] = []
        all_lines: list[dict] = []
        confs: list[float] = []
        for read in reads:
            text = str(read.get("text") or "")
            lines = [{"text": ln} for ln in text.splitlines() if ln.strip()]
            all_lines.extend(lines)
            if str(read.get("image") or "") in q_image_names:
                q_lines.extend(lines)
            conf = read.get("model_confidence")
            if conf is not None:
                confs.append(float(conf))
        has_stem = bool((rec.get("stem") or "").strip())
        has_options = bool(rec.get("options"))
        # Replace a field only when its source is OCR (or it is
        # empty). A field from the PDF text layer is kept; the
        # ensemble text never overwrites real text-layer text.
        replace_stem = stem_from_ocr or not has_stem
        replace_options = options_from_ocr or not has_options
        if not replace_stem and not replace_options:
            kept_text_layer += 1
        else:
            if replace_stem:
                filled_stem = stem_from_lines(q_lines or all_lines, "")
                if filled_stem:
                    rec["stem"] = filled_stem
                    rec.pop("image_only", None)
                else:
                    # The ensemble read the question but its text did
                    # not parse into a stem. Do not keep the
                    # Tesseract stem; an empty stem holds the
                    # question downstream instead of shipping OCR text.
                    rec["stem"] = ""
            if replace_options:
                opts = parse_options_from_lines(all_lines)
                if opts:
                    rec["options"] = opts
                else:
                    rec["options"] = {}
            filled += 1
        # Update the ocr item: ensemble confidence and source, so the
        # export and the fidelity gate see the ensemble evidence.
        ocr_item["question_key"] = qid
        if confs:
            ocr_item["confidence"] = round(sum(confs) / len(confs), 1)
            ocr_item["min_confidence"] = round(min(confs), 1)
        ocr_item["source"] = "ensemble"
        ocr_item["ensemble_tier"] = max((int(r.get("tier") or 0) for r in reads), default=0)
        # Update the per-image OCR data with the ensemble consensus,
        # so the fidelity gate scores the ensemble read and not
        # Tesseract alone (0.2.36 item 1, fid-8). The top-level
        # confidence above is not enough: check_image_ocr and
        # ocr_words_text read the per-image words and passes.
        ocr_images = ocr_item.get("images") or []
        if isinstance(ocr_images, list):
            by_basename = {}
            for im in ocr_images:
                if isinstance(im, dict):
                    by_basename[str(im.get("file") or "").rsplit("/", 1)[-1]] = im
            for read in reads:
                im = by_basename.get(str(read.get("image") or ""))
                if im is not None:
                    _update_ocr_image(im, read)
            if ocr_images:
                ocr_item["agree"] = all(
                    bool(im.get("agree", True)) for im in ocr_images
                    if isinstance(im, dict))
        ocr_items[key] = ocr_item
    # Keep the original Tesseract ocr.json as a backup.
    backup_path = out_dir / "extracted" / "ocr-tesseract.json"
    if not backup_path.is_file():
        backup_path.write_text(json.dumps(ocr, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    ocr["items"] = ocr_items
    ocr["ensemble_source"] = "ensemble"
    ocr_path.write_text(json.dumps(ocr, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    split_path.write_text(json.dumps(split, indent=1, ensure_ascii=False) + "\n", encoding="utf-8")
    return {
        "exam_out_dir": str(out_dir),
        "questions": len(split),
        "filled_from_ensemble": filled,
        "kept_text_layer": kept_text_layer,
        "held": len(held),
        "held_reasons": held,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--ensemble-report", required=True, type=Path, help="Merged ensemble.json")
    ap.add_argument("--out-dir", required=True, type=Path, help="Run out dir (<out>/<exam>)")
    ap.add_argument("--upstream", required=True, type=Path, help="Upstream checkout (for the stem/option parsers)")
    args = ap.parse_args(argv)
    try:
        result = apply_ensemble(args.ensemble_report, args.out_dir, args.upstream)
    except ValueError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
