#!/usr/bin/env python3
"""Compare two OCR result sets against the golden test set.

This is build order step 1 (FULL-PLAN appendix "Step 1 (golden test
set)" and section 4). It takes a baseline result set and a candidate
result set, scores each against the golden ground truth, and reports
per metric. The upgrade rule is in code: a candidate passes only if it
is equal or better on EVERY metric. Otherwise the verdict is reject.

Metrics:
  word_accuracy: 1 minus word error rate (WER). WER is computed from
    the difflib opcodes on normalized word lists: substitutions plus
    deletions plus insertions, divided by the number of truth words.
  cer: character error rate, the same computation on characters.
  reading_order: the longest common subsequence of words, divided by
    the number of truth words. Order sensitive: words present but in
    a different order score lower than words present in order.
  time_s: mean seconds per image. Lower is better.
  dedupe_precision: true merges divided by all merges, on the dedupe
    test set. A merge is true when the pair is labelled duplicate.
  dedupe_recall: true merges divided by expected merges.

Result set format (JSON):
  {"model": "PaddleOCR", "model_version": "2.7.0",
   "images": [{"image": "p-292_1.jpg", "kind": "matrix_q",
               "question_key": "q041", "text": "...", "time_s": 1.07}],
   "dedupe": [{"pair_id": "near_dup_01", "merged": true}]}

The golden set is a directory with manifest.json and one truth file
per image (docs/golden/ in raw-exam). The dedupe test set is read
from the same directory (dedupe_test_set.json).

Runs locally only. Standard library only. No network. No site code.
No paid AI. Read only on the inputs; writes the JSON report only when
--report is given.

Exit codes: 0 the report was written (the verdict may still be
reject), 1 the input file is missing or invalid, 2 usage error.
The exit code does not say the candidate passed; read the verdict.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

# Metric direction: True means higher is better, False means lower.
METRIC_HIGHER_BETTER = {
    "word_accuracy": True,
    "cer": False,
    "reading_order": True,
    "time_s": False,
    "dedupe_precision": True,
    "dedupe_recall": True,
}
METRICS = tuple(METRIC_HIGHER_BETTER.keys())


def normalize_words(text):
    """Lowercase, strip punctuation, split into words."""
    text = (text or "").lower()
    text = re.sub(r"[^a-z0-9]+", " ", text)
    return text.split()


def word_error_rate(truth_words, output_words):
    """WER from difflib opcodes: (S + D + I) / truth words."""
    if not truth_words:
        return 0.0
    matcher = difflib.SequenceMatcher(a=truth_words, b=output_words,
                                      autojunk=False)
    subs = dels = ins = 0
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "replace":
            subs += max(i2 - i1, j2 - j1)
        elif tag == "delete":
            dels += i2 - i1
        elif tag == "insert":
            ins += j2 - j1
    return (subs + dels + ins) / len(truth_words)


def char_error_rate(truth_text, output_text):
    """CER from difflib opcodes on normalized characters."""
    truth = re.sub(r"\s+", " ", (truth_text or "").lower()).strip()
    output = re.sub(r"\s+", " ", (output_text or "").lower()).strip()
    if not truth:
        return 0.0
    return word_error_rate(list(truth), list(output))


def reading_order_score(truth_words, output_words):
    """Longest common subsequence of words over truth words."""
    if not truth_words:
        return 1.0
    matcher = difflib.SequenceMatcher(a=truth_words, b=output_words,
                                      autojunk=False)
    matched = sum(size for _, _, size in matcher.get_matching_blocks())
    return matched / len(truth_words)


def read_truth_text(golden_dir, truth_file):
    """Read a truth file, returning only the visible text part.

    A truth file starts with a header (source, question_key, image,
    image_sha256, kind, optional marks and note lines) followed by a
    blank line and then the ground truth text. The truth_file path in
    the manifest is relative to the repo root (docs/golden/...); when
    the golden dir is the docs/golden directory itself, the basename
    is used.
    """
    path = Path(golden_dir) / truth_file
    if not path.exists():
        path = Path(golden_dir) / Path(truth_file).name
    text = path.read_text(encoding="utf-8")
    lines = text.split("\n")
    # The header ends at the first blank line.
    try:
        blank = lines.index("")
    except ValueError:
        return text.strip()
    return "\n".join(lines[blank + 1:]).strip()


def score_images(golden_dir, manifest, result):
    """Score the result set images against the golden truth."""
    truth_by_image = {}
    for item in manifest["images"]:
        truth_by_image[item["image"]] = read_truth_text(
            golden_dir, item["truth_file"])
    per_image = []
    for image in result.get("images", []):
        name = image.get("image")
        truth = truth_by_image.get(name)
        if truth is None:
            continue
        truth_words = normalize_words(truth)
        output_words = normalize_words(image.get("text"))
        wer = word_error_rate(truth_words, output_words)
        per_image.append({
            "image": name,
            "kind": image.get("kind"),
            "question_key": image.get("question_key"),
            "word_accuracy": round(1.0 - wer, 4),
            "cer": round(char_error_rate(truth, image.get("text")), 4),
            "reading_order": round(
                reading_order_score(truth_words, output_words), 4),
            "time_s": image.get("time_s"),
        })
    if not per_image:
        return None, []
    mean = lambda key: round(
        sum(r[key] for r in per_image) / len(per_image), 4)
    times = [r["time_s"] for r in per_image if r["time_s"] is not None]
    scores = {
        "word_accuracy": mean("word_accuracy"),
        "cer": mean("cer"),
        "reading_order": mean("reading_order"),
        "time_s": round(sum(times) / len(times), 4) if times else None,
        "images_scored": len(per_image),
    }
    return scores, per_image


def score_dedupe(golden_dir, result):
    """Score dedupe decisions against the dedupe test set."""
    test_path = Path(golden_dir) / "dedupe_test_set.json"
    if not test_path.exists():
        return None
    test_set = json.loads(test_path.read_text(encoding="utf-8"))
    expected = {p["pair_id"]: p["expected"] for p in test_set["pairs"]}
    decisions = {d["pair_id"]: bool(d.get("merged"))
                 for d in result.get("dedupe", [])}
    true_merges = 0
    all_merges = 0
    expected_merges = 0
    for pair_id, label in expected.items():
        if label == "duplicate":
            expected_merges += 1
        merged = decisions.get(pair_id)
        if merged is None:
            continue
        if merged:
            all_merges += 1
            if label == "duplicate":
                true_merges += 1
    if expected_merges == 0:
        return None
    precision = (true_merges / all_merges) if all_merges else 1.0
    recall = true_merges / expected_merges
    return {
        "dedupe_precision": round(precision, 4),
        "dedupe_recall": round(recall, 4),
        "true_merges": true_merges,
        "all_merges": all_merges,
        "expected_merges": expected_merges,
        "pairs_scored": len(decisions),
    }


def compare(baseline, candidate):
    """Compare two score dicts. Returns per metric pass/fail."""
    rows = {}
    for metric in METRICS:
        b = baseline.get(metric)
        c = candidate.get(metric)
        if b is None or c is None:
            rows[metric] = {
                "baseline": b, "candidate": c, "better": None,
                "pass": None, "note": "skipped (missing data)",
            }
            continue
        higher = METRIC_HIGHER_BETTER[metric]
        passed = (c >= b) if higher else (c <= b)
        rows[metric] = {
            "baseline": b, "candidate": c,
            "better": ("candidate" if c != b else "equal"),
            "pass": bool(passed),
            "note": "",
        }
    return rows


def run_compare(golden_dir, baseline_path, candidate_path):
    """Score both result sets and compare them. Returns the report."""
    golden_dir = Path(golden_dir)
    manifest = json.loads(
        (golden_dir / "manifest.json").read_text(encoding="utf-8"))
    baseline = json.loads(Path(baseline_path).read_text(encoding="utf-8"))
    candidate = json.loads(Path(candidate_path).read_text(encoding="utf-8"))

    base_images, base_per_image = score_images(golden_dir, manifest, baseline)
    cand_images, cand_per_image = score_images(golden_dir, manifest, candidate)
    base_dedupe = score_dedupe(golden_dir, baseline)
    cand_dedupe = score_dedupe(golden_dir, candidate)

    base_scores = {}
    cand_scores = {}
    if base_images:
        base_scores.update(base_images)
    if cand_images:
        cand_scores.update(cand_images)
    if base_dedupe:
        base_scores.update({k: base_dedupe[k] for k in
                            ("dedupe_precision", "dedupe_recall")})
    if cand_dedupe:
        cand_scores.update({k: cand_dedupe[k] for k in
                            ("dedupe_precision", "dedupe_recall")})

    rows = compare(base_scores, cand_scores)
    failed = [m for m, r in rows.items() if r["pass"] is False]
    verdict = "pass" if not failed else "reject"
    return {
        "baseline_model": baseline.get("model"),
        "baseline_version": baseline.get("model_version"),
        "candidate_model": candidate.get("model"),
        "candidate_version": candidate.get("model_version"),
        "golden_images": len(manifest["images"]),
        "baseline": base_scores,
        "candidate": cand_scores,
        "metrics": rows,
        "failed_metrics": failed,
        "verdict": verdict,
        "upgrade_rule": ("A candidate passes only if it is equal or "
                         "better on EVERY metric."),
    }


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Compare two OCR result sets against the golden set.")
    parser.add_argument("baseline", help="Baseline result set JSON file.")
    parser.add_argument("candidate", help="Candidate result set JSON file.")
    parser.add_argument("--golden", required=True,
                        help="Golden set directory (manifest.json plus "
                             "truth files).")
    parser.add_argument("--report", help="Write the JSON report here.")
    args = parser.parse_args(argv)

    golden_dir = Path(args.golden)
    if not (golden_dir / "manifest.json").exists():
        print("golden manifest not found: %s" % golden_dir, file=sys.stderr)
        return 1
    for label, path in (("baseline", args.baseline),
                        ("candidate", args.candidate)):
        if not Path(path).exists():
            print("%s result set not found: %s" % (label, path),
                  file=sys.stderr)
            return 1

    report = run_compare(args.golden, args.baseline, args.candidate)
    if args.report:
        Path(args.report).write_text(json.dumps(report, indent=2) + "\n",
                                     encoding="utf-8")
    print(json.dumps(report, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
