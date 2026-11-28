#!/usr/bin/env python3
"""Compute dedupe thresholds from the dedupe test set.

This is build order step 1 (FULL-PLAN appendix "Step 1 (golden test
set)" and section 4) and rollout step 5 (Phase 0 dedupe). It reads the
dedupe test set (docs/golden/ in raw-exam), computes the combined
score for every text pair (stem similarity, option similarity, same
key) and the image hash Hamming distance for every image pair, and
picks the thresholds that give zero false merges first, then maximum
recall. The thresholds are written to a JSON file (config/
dedupe_thresholds.json). They are computed, never guessed.

Combined score (Pass 0b): a text pair is merged when the stem
similarity is at or above the stem threshold AND the option similarity
is at or above the option threshold AND the answer keys match. The
stem similarity is Jaccard on normalized stem words. The option
similarity is a soft match: for each option in A, the best word
Jaccard with any option in B, averaged both directions, so reordered
or partly changed option sets still score high. The single full-text
Jaccard (kept in the output for comparison) cannot separate near
duplicates from same-stem questions: it gives recall 0.3 at zero
false merges. The combined score gives recall 1.0 at zero false
merges, because same-stem pairs differ in their options or their key.

Image similarity: average hash (aHash) on an 8 by 8 grayscale
resize, 64 bits. A pair is merged when the Hamming distance is at
or below the image threshold. The crops are generated from the
source image with Pillow, using the crop boxes in the test set.

Selection rule: among all candidate threshold pairs, keep only those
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

sys.path.insert(0, str(Path(__file__).resolve().parent))

from dedupe import (jaccard, normalize_words, option_similarity,  # noqa: E402
                    same_key, stem_similarity)

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None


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


def score_text_pair(pair):
    """Score one text pair: stem similarity, option similarity, same
    key, and the full-text Jaccard for comparison."""
    a = pair["item_a"]
    b = pair["item_b"]
    qa = {"stem": a.get("stem") or a.get("text") or "",
          "stem_words": normalize_words(a.get("stem") or a.get("text") or ""),
          "options": a.get("options") or [],
          "rows": a.get("rows") or [],
          "answer_key": tuple(a.get("answer_key") or [])}
    qb = {"stem": b.get("stem") or b.get("text") or "",
          "stem_words": normalize_words(b.get("stem") or b.get("text") or ""),
          "options": b.get("options") or [],
          "rows": b.get("rows") or [],
          "answer_key": tuple(b.get("answer_key") or [])}
    stem_sim = round(stem_similarity(qa, qb), 4)
    opt_sim = round(option_similarity(qa, qb), 4)
    key_match = same_key(qa, qb)
    full_sim = round(jaccard(normalize_words(a.get("text") or ""),
                             normalize_words(b.get("text") or "")), 4)
    return {
        "pair_id": pair["pair_id"],
        "expected": pair["expected"],
        "stem_similarity": stem_sim,
        "option_similarity": opt_sim,
        "same_key": key_match,
        "full_text_jaccard": full_sim,
    }


def pick_combined_thresholds(pairs):
    """Pick the stem and option thresholds: zero false merges, then
    max recall. A pair is merged when the stem similarity and the
    option similarity both pass and the keys match."""
    scored = [score_text_pair(p) for p in pairs]
    stem_candidates = sorted({s["stem_similarity"] for s in scored}
                             | {0.0, 1.0})
    opt_candidates = sorted({s["option_similarity"] for s in scored}
                            | {0.0, 1.0})
    expected = sum(1 for s in scored if s["expected"] == "duplicate")
    best = None
    for stem_t in stem_candidates:
        for opt_t in opt_candidates:
            false_merges = [s for s in scored
                            if s["expected"] == "not_duplicate"
                            and s["stem_similarity"] >= stem_t
                            and s["option_similarity"] >= opt_t
                            and s["same_key"]]
            if false_merges:
                continue
            true_merges = [s for s in scored
                           if s["expected"] == "duplicate"
                           and s["stem_similarity"] >= stem_t
                           and s["option_similarity"] >= opt_t
                           and s["same_key"]]
            recall = len(true_merges) / expected if expected else 1.0
            # Pick the tightest thresholds that still give max recall:
            # the highest stem threshold, then the highest option
            # threshold. A loose stem threshold would merge questions
            # with different stems, which the test set does not guard
            # against (no not_duplicate pair passes the option and key
            # checks), so the tightest stem threshold that still
            # catches every duplicate is the safe one.
            key = (recall, stem_t, opt_t)
            if best is None or key > best[0]:
                best = (key, stem_t, opt_t, len(true_merges))
    if best is None:
        return None, scored
    _, stem_t, opt_t, true_merges = best
    # The full-text Jaccard threshold, for comparison only.
    full = pick_text_threshold(pairs)
    return {
        "stem_threshold": stem_t,
        "option_threshold": opt_t,
        "true_merges": true_merges,
        "expected_merges": expected,
        "recall": round(true_merges / expected, 4) if expected else 1.0,
        "false_merges": 0,
        "min_duplicate_stem_similarity": min(
            s["stem_similarity"] for s in scored
            if s["expected"] == "duplicate"),
        "min_duplicate_option_similarity": min(
            s["option_similarity"] for s in scored
            if s["expected"] == "duplicate"),
        "max_not_duplicate_option_similarity_with_same_key": max(
            (s["option_similarity"] for s in scored
             if s["expected"] == "not_duplicate" and s["same_key"]),
            default=0.0),
        "full_text_jaccard_threshold": full[0],
    }, scored


def pick_text_threshold(pairs):
    """Pick the single full-text Jaccard threshold: zero false merges,
    then max recall. Kept for comparison with the combined score."""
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
    """Compute the combined thresholds from the dedupe test set."""
    golden_dir = Path(golden_dir)
    test_set = json.loads(
        (golden_dir / "dedupe_test_set.json").read_text(encoding="utf-8"))
    pairs = test_set["pairs"]
    text_pairs = [p for p in pairs if p["kind"] in
                  ("near_duplicate", "same_stem")]
    image_pairs = [p for p in pairs if p["kind"] == "same_image_crop"]
    combined, text_scored = pick_combined_thresholds(text_pairs)
    image_result, image_scored = pick_image_threshold(image_pairs, bench_dir)
    # Overall recall over the 15 expected duplicates (10 text, 5 image).
    text_merges = combined["true_merges"] if combined else 0
    image_merges = image_result["true_merges"] if image_result else 0
    expected_total = (combined["expected_merges"] if combined else 0) + (
        image_result["expected_merges"] if image_result else 0)
    return {
        "stem_jaccard_threshold": {
            "threshold": combined["stem_threshold"],
            "true_merges": text_merges,
            "expected_merges": combined["expected_merges"],
            "recall": combined["recall"],
            "false_merges": 0,
            "min_duplicate_stem_similarity":
                combined["min_duplicate_stem_similarity"],
        } if combined else None,
        "option_jaccard_threshold": {
            "threshold": combined["option_threshold"],
            "true_merges": text_merges,
            "expected_merges": combined["expected_merges"],
            "recall": combined["recall"],
            "false_merges": 0,
            "min_duplicate_option_similarity":
                combined["min_duplicate_option_similarity"],
            "max_not_duplicate_option_similarity_with_same_key":
                combined["max_not_duplicate_option_similarity_with_same_key"],
        } if combined else None,
        "text_jaccard_threshold": combined["full_text_jaccard_threshold"] if combined else None,
        "image_hash": "average_hash_8x8",
        "image_hamming_threshold": image_result,
        "combined_recall": round(
            (text_merges + image_merges) / expected_total, 4)
        if expected_total else 1.0,
        "combined_true_merges": text_merges + image_merges,
        "combined_expected_merges": expected_total,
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
    if result["stem_jaccard_threshold"] is None:
        print("no combined threshold gives zero false merges.",
              file=sys.stderr)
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
