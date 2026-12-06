#!/usr/bin/env python3
"""OCR confidence per page (ORDER-026 P15).

Reads a per-page OCR report produced by the free local OCR
ensemble (scripts/ocr_ensemble.py) and writes a per-page
confidence record. Pages below the config threshold go to the
review pack with a crop. Pages at or above the threshold are not
queued for this reason.

This script does no OCR itself and calls no OCR API, paid or
free: it only records the confidence values the local ensemble
already reported. Free local models only, never a paid OCR API.

Input report JSON, one of:
  {"pages": [{"page": 1, "confidence": 0.93,
              "image": "p-1.png",
              "crop": {"box": [0.0, 0.0, 1.0, 1.0]}}]}
  [{"page": 1, "confidence": 92.5, "image": "p-1.png"}]
A confidence above 1 is read as a 0 to 100 percentage and divided
by 100, because the ensemble reports 0 to 100. A page entry may
name its image with "image", "page_image" or "file". A crop may
be a dict with a "box" list of four numbers from 0 to 1, or a
bare list of four numbers. A below-threshold page with no crop
gets the full page as its crop (box [0, 0, 1, 1]).

Output JSON:
  {"exam": <code or null>, "threshold": 0.90,
   "pages": [{"page": 1, "confidence": 0.93,
              "below_threshold": false, "image": "p-1.png",
              "crop": null, "queued_for_review": false}],
   "review_pack": [{"page": 2, "confidence": 0.71,
                    "image": "p-2.png",
                    "crop": {"image": "p-2.png",
                             "box": [0.1, 0.2, 0.9, 0.8]}}]}
"crop" on a page is the crop that page would carry if it were
queued; "review_pack" holds only the below-threshold pages, each
with its crop. Confidence is recorded for every page, queued or
not. A missing page number, a missing confidence, or a
confidence outside 0 to 1 (or 0 to 100 before scaling) fails
loudly and writes no output.

Usage:
  python scripts/ocr_confidence.py --ocr-report <report.json>
    --out <confidence.json> [--threshold 0.90]
    [--config config/ocr_confidence.yaml] [--exam ACM-100]
Exit code 0 on success, 2 on a validation failure.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

DEFAULT_THRESHOLD = 0.90


class ValidationError(ValueError):
    """An OCR report or threshold that fails the rules."""


def _default_config():
    return (Path(__file__).resolve().parent.parent
            / "config" / "ocr_confidence.yaml")


def load_threshold(config_path=None):
    """The OCR page threshold: config file, or the 0.90 default.

    A missing config file means the default. A present file must
    hold ocr_page_threshold as a number from 0 to 1.
    """
    path = Path(config_path) if config_path else _default_config()
    if not path.is_file():
        return DEFAULT_THRESHOLD
    value = None
    found = False
    for raw_line in path.read_text(encoding="utf-8").splitlines():
        line = raw_line.strip()
        if not line or line.startswith("#"):
            continue
        if ":" not in line:
            raise ValidationError(
                "config %s: no key on line %r" % (path, raw_line))
        key, _, rest = line.partition(":")
        if key.strip() != "ocr_page_threshold":
            continue
        found = True
        text = rest.strip()
        try:
            value = float(text)
        except ValueError:
            raise ValidationError(
                "config %s: ocr_page_threshold must be a number, "
                "got %r" % (path, text))
    if not found:
        return DEFAULT_THRESHOLD
    if not 0 <= value <= 1:
        raise ValidationError(
            "config %s: ocr_page_threshold must be from 0 to 1, "
            "got %r" % (path, value))
    return value


def _normalise_confidence(raw, page):
    """A report confidence as a 0 to 1 float.

    Values above 1 are read as 0 to 100 percentages. Anything
    else outside range, or not a number, fails loudly.
    """
    if isinstance(raw, bool) or not isinstance(raw, (int, float)):
        raise ValidationError(
            "page %s: confidence must be a number, got %r"
            % (page, raw))
    value = float(raw)
    if value > 1:
        if value > 100:
            raise ValidationError(
                "page %s: confidence %r is above 100" % (page, raw))
        value = value / 100.0
    if not 0 <= value <= 1:
        raise ValidationError(
            "page %s: confidence %r is outside 0 to 1" % (page, raw))
    return round(value, 4)


def _normalise_crop(entry, page):
    """The crop for one page entry, or None.

    A dict crop needs a "box" list of four numbers from 0 to 1;
    a list crop is the box itself. The image is taken from the
    crop dict when present, else from the page entry.
    """
    raw = entry.get("crop")
    if raw is None:
        return None
    if isinstance(raw, list):
        box = raw
        image = None
    elif isinstance(raw, dict):
        box = raw.get("box")
        image = raw.get("image")
    else:
        raise ValidationError(
            "page %s: crop must be a box list or a dict with a box"
            % page)
    if (not isinstance(box, list) or len(box) != 4
            or any(isinstance(v, bool) or not isinstance(v, (int, float))
                   for v in box)
            or any(not 0 <= float(v) <= 1 for v in box)):
        raise ValidationError(
            "page %s: crop box must be four numbers from 0 to 1, "
            "got %r" % (page, box))
    out = {"box": [float(v) for v in box]}
    if image is not None:
        out["image"] = str(image)
    return out


def _page_image(entry):
    for key in ("image", "page_image", "file"):
        value = entry.get(key)
        if isinstance(value, str) and value.strip():
            return value.strip()
    return None


def build_record(report, threshold, exam=None):
    """The per-page confidence record for one OCR report.

    Returns the output dict. Raises ValidationError on any bad
    input, before any output is written.
    """
    if isinstance(report, dict):
        pages = report.get("pages")
    elif isinstance(report, list):
        pages = report
    else:
        raise ValidationError(
            "OCR report must be a JSON object with a pages list, "
            "or a bare list of pages")
    if not isinstance(pages, list):
        raise ValidationError(
            "OCR report pages must be a list")
    seen = set()
    records = []
    review_pack = []
    for entry in pages:
        if not isinstance(entry, dict):
            raise ValidationError("each page entry must be an object")
        page = entry.get("page")
        if isinstance(page, bool) or not isinstance(page, int):
            raise ValidationError(
                "each page entry needs an integer page number, "
                "got %r" % (page,))
        if page in seen:
            raise ValidationError("duplicate page %s" % page)
        seen.add(page)
        if "confidence" not in entry:
            raise ValidationError(
                "page %s: confidence is missing" % page)
        confidence = _normalise_confidence(entry["confidence"], page)
        image = _page_image(entry)
        crop = _normalise_crop(entry, page)
        below = confidence < threshold
        queued_crop = None
        if below:
            if crop is None:
                queued_crop = {"box": [0.0, 0.0, 1.0, 1.0]}
                if image is not None:
                    queued_crop["image"] = image
            else:
                queued_crop = dict(crop)
                if "image" not in queued_crop and image is not None:
                    queued_crop["image"] = image
            review_pack.append({
                "page": page,
                "confidence": confidence,
                "image": image,
                "crop": queued_crop,
            })
        records.append({
            "page": page,
            "confidence": confidence,
            "below_threshold": below,
            "image": image,
            "crop": queued_crop,
            "queued_for_review": below,
        })
    records.sort(key=lambda r: r["page"])
    review_pack.sort(key=lambda r: r["page"])
    return {
        "exam": exam,
        "threshold": threshold,
        "pages": records,
        "review_pack": review_pack,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(
        description="Record free local OCR confidence per page and "
                    "queue below-threshold pages for the review pack. "
                    "Exit 0 on success, 2 on a validation failure.")
    ap.add_argument("--ocr-report", required=True,
                    help="Per-page OCR report JSON from the free "
                         "local OCR ensemble")
    ap.add_argument("--out", required=True,
                    help="Output per-page confidence JSON file")
    ap.add_argument("--threshold", type=float, default=None,
                    help="Page threshold, 0 to 1 (default: config "
                         "ocr_page_threshold, else 0.90)")
    ap.add_argument("--config", default=None,
                    help="Threshold config (default "
                         "config/ocr_confidence.yaml)")
    ap.add_argument("--exam", default=None,
                    help="Exam code recorded in the output")
    args = ap.parse_args(argv)
    try:
        if args.threshold is not None:
            if not 0 <= args.threshold <= 1:
                raise ValidationError(
                    "threshold must be from 0 to 1, got %r"
                    % args.threshold)
            threshold = args.threshold
        else:
            threshold = load_threshold(args.config)
        with open(args.ocr_report, encoding="utf-8") as fh:
            report = json.load(fh)
        record = build_record(report, threshold, exam=args.exam)
    except ValidationError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    except (OSError, ValueError) as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    out_path = Path(args.out)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    with open(out_path, "w", encoding="utf-8") as fh:
        json.dump(record, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    print(json.dumps({
        "pages": len(record["pages"]),
        "queued_for_review": len(record["review_pack"]),
        "threshold": threshold,
        "out": str(out_path)}))
    return 0


if __name__ == "__main__":
    sys.exit(main())
