#!/usr/bin/env python3
"""Compute dedupe thresholds from the dedupe test set.

This is build order step 1 (FULL-PLAN appendix "Step 1 (golden test
set)" and section 4). It reads the dedupe test set (docs/golden/ in
raw-exam), computes the text Jaccard similarity for every text pair
and the image hash Hamming distance for every image pair, and picks
the thresholds that give zero false merges first, then maximum
recall. The thresholds are written to a JSON file (config/
dedupe_thresholds.json). They are computed, never guessed.

Text similarity: Jaccard on normalized word sets (lowercase, strip
punctuation). A pair is merged when the similarity is at or above
the text threshold.

Image similarity: average hash (aHash) on an 8 by 8 grayscale
resize, 64 bits. A pair is merged when the Hamming distance is at
or below the image threshold. The crops are generated from the
source image with Pillow, using the crop boxes in the test set.

Selection rule: among all candidate thresholds, keep only those
with zero false merges (no not_duplicate pair merged). From those,
pick the one with the highest recall (most duplicate pairs merged).
If several give the same recall, pick the one with the largest
margin to the nearest not_duplicate pair.

Input: --golden <golden set dir>, --bench <bench image dir>.
Output: --out <thresholds JSON file>. No network. No site code.
No paid AI. Read only on the inputs.

Exit codes: 0 the thresholds were written, 1 the input is missing
or invalid, 2 usage error.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None


def normalize_words(text):
    text = (text or "").lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return set(text.split())


def jaccard(a, b):
    if not a or not b:
        return 0.0
    return len(a & b) / len(a | b)


def average_hash(image):
    """64 bit average hash of an image (PIL Image)."""
    small = image.convert("L").resize((8, 8), Image.LANCZOS)
    pixels = list(small.tobytes())
    mean = sum(pixels) / len(pixels)
    bits = 0
    for pixel in pixels:
        bits = (bits << 1) | (1 if pixel > mean else 0)
    return bits


def hamming(a, b):
    return bin(a ^ b).count("1")


def crop_image(image, box):
    """Crop by fractional box (left, top, right, bottom)."""
    width, height = image.size
    left = int(box["left"] * width)
    top = int(box["top"] * height)
    right = int(box["right"] * width)
    bottom = int(box["bottom"] * height)
    return image.crop((left, top, right, bottom))


def pick_text_threshold(pairs):
    """Pick the Jaccard threshold: zero false merges, then max recall."""
    scored = []
    for pair in pairs:
        a = normalize_words(pair["item_a"]["text"])
        b = normalize_words(pair["item_b"]["text"])
        scored.append((pair["pair_id"], pair["expected"],
                       round(jaccard(a, b), 4)))
    # Candidate thresholds: every observed similarity, plus 0 and 1.
    candidates = sorted({s for _, _, s in scored} | {0.0, 1.0})
    best = None
    for threshold in candidates:
        false_merges = [p for p, e, s in scored
                        if e == "not_duplicate" and s >= threshold]
        true_merges = [p for p, e, s in scored
                       if e == "duplicate" and s >= threshold]
        expected = sum(1 for _, e, _ in scored if e == "duplicate")
        if false_merges:
            continue
        recall = len(true_merges) / expected if expected else 1.0
        # Margin: distance to the nearest not_duplicate similarity.
        not_dup = [s for _, e, s in scored if e == "not_duplicate"]
        margin = (threshold - max(not_dup)) if not_dup else 1.0
        key = (recall, round(margin, 4))
        if best is None or key > best[0]:
            best = (key, threshold, len(true_merges), expected)
    if best is None:
        return None, scored
    _, threshold, true_merges, expected = best
    return {
        "threshold": threshold,
        "true_merges": true_merges,
        "expected_merges": expected,
        "recall": round(true_merges / expected, 4) if expected else 1.0,
        "false_merges": 0,
        "max_not_duplicate_similarity": max(
            s for _, e, s in scored if e == "not_duplicate"),
        "min_duplicate_similarity": min(
            s for _, e, s in scored if e == "duplicate"),
    }, scored


def pick_image_threshold(pairs, bench_dir):
    """Pick the Hamming threshold: zero false merges, then max recall."""
    if Image is None:
        return None, []
    scored = []
    for pair in pairs:
        image_path = Path(bench_dir) / Path(pair["image_path"]).name
        image = Image.open(image_path)
        hash_a = average_hash(crop_image(image, pair["crop_a"]))
        hash_b = average_hash(crop_image(image, pair["crop_b"]))
        scored.append((pair["pair_id"], pair["expected"],
                       hamming(hash_a, hash_b)))
    candidates = sorted({d for _, _, d in scored} | {0, 64})
    best = None
    for threshold in candidates:
        false_merges = [p for p, e, d in scored
                        if e == "not_duplicate" and d <= threshold]
        true_merges = [p for p, e, d in scored
                       if e == "duplicate" and d <= threshold]
        expected = sum(1 for _, e, _ in scored if e == "duplicate")
        if false_merges:
            continue
        recall = len(true_merges) / expected if expected else 1.0
        not_dup = [d for _, e, d in scored if e == "not_duplicate"]
        margin = (min(not_dup) - threshold) if not_dup else 64
        key = (recall, margin)
        if best is None or key > best[0]:
            best = (key, threshold, len(true_merges), expected)
    if best is None:
        return None, scored
    _, threshold, true_merges, expected = best
    return {
        "threshold": threshold,
        "true_merges": true_merges,
        "expected_merges": expected,
        "recall": round(true_merges / expected, 4) if expected else 1.0,
        "false_merges": 0,
        "min_not_duplicate_distance": min(
            d for _, e, d in scored if e == "not_duplicate"),
        "max_duplicate_distance": max(
            d for _, e, d in scored if e == "duplicate"),
    }, scored


def compute_thresholds(golden_dir, bench_dir):
    """Compute both thresholds from the dedupe test set."""
    golden_dir = Path(golden_dir)
    test_set = json.loads(
        (golden_dir / "dedupe_test_set.json").read_text(encoding="utf-8"))
    pairs = test_set["pairs"]
    text_pairs = [p for p in pairs if p["kind"] in
                  ("near_duplicate", "same_stem")]
    image_pairs = [p for p in pairs if p["kind"] == "same_image_crop"]
    text_result, text_scored = pick_text_threshold(text_pairs)
    image_result, image_scored = pick_image_threshold(image_pairs, bench_dir)
    return {
        "text_jaccard_threshold": text_result,
        "image_hash": "average_hash_8x8",
        "image_hamming_threshold": image_result,
        "text_pairs_scored": text_scored,
        "image_pairs_scored": image_scored,
        "test_set_pairs": len(pairs),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Compute dedupe thresholds from the dedupe test set.")
    parser.add_argument("--golden", required=True,
                        help="Golden set directory (dedupe_test_set.json).")
    parser.add_argument("--bench", required=True,
                        help="Bench image directory (the source images).")
    parser.add_argument("--out", required=True,
                        help="Write the thresholds JSON here.")
    args = parser.parse_args(argv)

    golden_dir = Path(args.golden)
    if not (golden_dir / "dedupe_test_set.json").exists():
        print("dedupe test set not found: %s" % golden_dir, file=sys.stderr)
        return 1
    if Image is None:
        print("Pillow is required for the image hash.", file=sys.stderr)
        return 1
    result = compute_thresholds(args.golden, args.bench)
    if result["text_jaccard_threshold"] is None:
        print("no text threshold gives zero false merges.", file=sys.stderr)
        return 1
    if result["image_hamming_threshold"] is None:
        print("no image threshold gives zero false merges.", file=sys.stderr)
        return 1
    Path(args.out).write_text(json.dumps(result, indent=2) + "\n",
                              encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
