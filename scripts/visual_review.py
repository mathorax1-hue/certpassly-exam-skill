#!/usr/bin/env python3
"""High-DPI diagram and table inspection with hash-bound visual transcriptions.

  python scripts/visual_review.py --pdf SOURCE.pdf --page 1 --output PRIVATE_NEW_DIR

OCR output always requires visual review. A separate transcription record can
document a completed inspection; it must match the PDF hash and page number.
Exit codes: 0 output written; 2 rejected input.
"""
from __future__ import annotations

import argparse
import csv
import io
import json
import os
from pathlib import Path
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from automation_common import load, new_dir, sha, write


def ocr(image, mode=11):
    import cv2
    ok, png = cv2.imencode(".png", image)
    if not ok:
        raise ValueError("image encoding failed")
    try:
        p = subprocess.run(["tesseract", "stdin", "stdout", "-l", "eng", "--psm", str(mode), "tsv"],
                           input=png.tobytes(), capture_output=True, timeout=45,
                           env={**os.environ, "OMP_THREAD_LIMIT": "1"})
    except subprocess.TimeoutExpired:
        return {"status": "timeout", "text": "", "mean_confidence": 0, "words": 0}
    if p.returncode:
        return {"status": "failed", "text": "", "mean_confidence": 0, "words": 0}
    groups, conf = {}, []
    for r in csv.DictReader(io.StringIO(p.stdout.decode("utf-8", "replace")), delimiter="\t",
                            quoting=csv.QUOTE_NONE):
        t = (r.get("text") or "").strip()
        if t:
            groups.setdefault((r["block_num"], r["par_num"], r["line_num"]), []).append(t)
            conf.append(float(r["conf"]))
    return {"status": "ok", "text": "\n".join(" ".join(v) for v in groups.values()),
            "mean_confidence": round(sum(conf) / len(conf), 2) if conf else 0,
            "words": len(conf)}


def save_png(path, image):
    import cv2
    ok, data = cv2.imencode(".png", image)
    if not ok:
        raise ValueError("image encoding failed")
    return write(path, data.tobytes())


def inspect_page(data: bytes, page_number: int, output, dpi=400):
    import cv2
    import numpy as np
    import pymupdf

    if type(dpi) is not int or not 150 <= dpi <= 600:
        raise ValueError("DPI must be between 150 and 600")
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        if doc.needs_pass or type(page_number) is not int or not 1 <= page_number <= len(doc):
            raise ValueError("invalid PDF page")
        page = doc[page_number - 1]
        if page.rect.width * page.rect.height * (dpi / 72) ** 2 > 40_000_000:
            raise ValueError("page exceeds raster budget")
        pix = page.get_pixmap(dpi=dpi, colorspace=pymupdf.csRGB, alpha=False)
        rgb = np.frombuffer(pix.samples, dtype=np.uint8).reshape(pix.height, pix.width, 3).copy()
        gray = cv2.cvtColor(rgb, cv2.COLOR_RGB2GRAY)
        out = new_dir(output)
        save_png(out / "page.png", cv2.cvtColor(rgb, cv2.COLOR_RGB2BGR))
        binary = cv2.adaptiveThreshold(gray, 255, cv2.ADAPTIVE_THRESH_GAUSSIAN_C,
                                       cv2.THRESH_BINARY_INV, 31, 12)
        h, w = gray.shape
        horizontal = cv2.morphologyEx(binary, cv2.MORPH_OPEN,
                                      cv2.getStructuringElement(cv2.MORPH_RECT, (max(20, w // 25), 1)))
        vertical = cv2.morphologyEx(binary, cv2.MORPH_OPEN,
                                    cv2.getStructuringElement(cv2.MORPH_RECT, (1, max(20, h // 25))))
        grid = cv2.bitwise_or(horizontal, vertical)
        contours, _ = cv2.findContours(grid, cv2.RETR_EXTERNAL, cv2.CHAIN_APPROX_SIMPLE)
        regions = []
        for c in contours:
            x, y, cw, ch = cv2.boundingRect(c)
            if cw >= w * 0.03 and ch >= h * 0.02:
                regions.append([int(x), int(y), int(x + cw), int(y + ch)])

        scale = dpi / 72
        crops = []
        for im in page.get_image_info(xrefs=True):
            rect = pymupdf.Rect(im["bbox"]) & page.rect
            if rect.is_empty:
                continue
            box = [max(0, int(rect.x0 * scale)), max(0, int(rect.y0 * scale)),
                   min(w, int(rect.x1 * scale) + 1), min(h, int(rect.y1 * scale) + 1)]
            crops.append((box, {"embedded_width": im["width"], "embedded_height": im["height"]}))
        if not crops:
            crops = [(r, {}) for r in sorted(regions, key=lambda r: (r[1], r[0]))[:12]]
        if not crops and int(gray.min()) < 250:
            ys, xs = np.where(gray < 245)
            if len(xs):
                crops = [([int(xs.min()), int(ys.min()), int(xs.max()) + 1, int(ys.max()) + 1], {})]

        blank = int(gray.min()) >= 250
        records = []
        for i, (box, meta) in enumerate(crops[:20], 1):
            x0, y0, x1, y1 = box
            crop = gray[y0:y1, x0:x1]
            if crop.size == 0:
                continue
            enhanced = cv2.createCLAHE(clipLimit=2.0, tileGridSize=(8, 8)).apply(crop)
            if min(enhanced.shape) < 1000 and enhanced.size < 8_000_000:
                factor = min(3.0, 1000 / max(1, min(enhanced.shape)))
                enhanced = cv2.resize(enhanced, None, fx=factor, fy=factor, interpolation=cv2.INTER_CUBIC)
            enhanced = cv2.copyMakeBorder(enhanced, 20, 20, 20, 20, cv2.BORDER_CONSTANT,
                                          value=int(np.median(enhanced)))
            name = f"crop-{i}.png"
            digest = save_png(out / name, cv2.cvtColor(rgb[y0:y1, x0:x1], cv2.COLOR_RGB2BGR))
            attempts = [ocr(enhanced, 11), ocr(enhanced, 6)]
            if float(np.median(crop)) < 140:
                attempts.append(ocr(cv2.bitwise_not(enhanced), 11))
            best = max(attempts, key=lambda a: (a["mean_confidence"] >= 60, a["words"] * a["mean_confidence"]))
            low_resolution = bool(meta and (meta["embedded_width"] < 250 and meta["embedded_height"] < 300
                                            or meta["embedded_width"] < 200))
            records.append({"file": name, "sha256": digest, "bbox_pixels": box, **meta,
                            "low_resolution_source": low_resolution, "ocr": best})
        full = {"status": "blank", "text": "", "mean_confidence": 0, "words": 0} if blank else ocr(gray, 11)
        result = {"schema": "visual-review-v1", "source_sha256": sha(data), "page": page_number,
                  "dpi": dpi, "status": "blank" if blank else "visual_review_required",
                  "horizontal_line_pixels": int(cv2.countNonZero(horizontal)),
                  "vertical_line_pixels": int(cv2.countNonZero(vertical)),
                  "detected_grid_regions": regions[:50], "page_ocr": full, "crops": records}
        write(out / "inspection.json", result)
        return result


def validate_transcription(record, source_sha256, page_number):
    required = {"source_sha256", "page", "status", "transcription", "reviewer", "reviewed_at", "legibility"}
    if not isinstance(record, dict) or set(record) != required:
        raise ValueError("invalid visual transcription fields")
    if record["source_sha256"] != source_sha256 or record["page"] != page_number:
        raise ValueError("visual transcription source mismatch")
    if record["status"] not in ("reviewed", "partial") or record["legibility"] not in ("complete", "partial"):
        raise ValueError("invalid visual transcription status")
    if not isinstance(record["transcription"], str) or not record["transcription"].strip():
        raise ValueError("empty visual transcription")
    if not isinstance(record["reviewer"], str) or not record["reviewer"].strip():
        raise ValueError("visual reviewer missing")
    from official_snapshots import ISO
    from datetime import datetime
    if not isinstance(record["reviewed_at"], str) or not ISO.fullmatch(record["reviewed_at"]):
        raise ValueError("invalid visual review timestamp")
    datetime.fromisoformat(record["reviewed_at"].replace("Z", "+00:00"))
    if record["status"] == "reviewed" and record["legibility"] != "complete":
        raise ValueError("partial visual content cannot clear review")
    return record


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--pdf", required=True)
    ap.add_argument("--page", type=int, action="append", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--dpi", type=int, default=400)
    args = ap.parse_args(argv)
    try:
        data = Path(args.pdf).read_bytes()
        out = new_dir(args.output)
        summary = []
        for n in args.page:
            r = inspect_page(data, n, out / f"page-{n}", args.dpi)
            summary.append({"page": n, "status": r["status"], "crops": len(r["crops"])})
        print(json.dumps(summary))
        return 0
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as e:
        print(json.dumps({"status": "failed", "error": str(e)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
