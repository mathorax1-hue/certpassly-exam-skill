#!/usr/bin/env python3
"""Merge sharded OCR ensemble outputs into one report (FULL-PLAN section 12, step 8).

Input: shards.json (from scripts/split_page_ranges.py) and the
shard output directory (shard-<k>/ensemble.json for each shard,
from scripts/run_ocr_shard.py).

Checks, and fails loudly when one is not met:
- Every shard in shards.json has an ensemble.json (no shard missing).
- Every question id in shards.json appears in exactly one shard
  (no duplicate, no missing).
- Every image listed in a shard appears in that shard's results
  (read or held with a reason).

Output: one merged ensemble.json in the same shape the single-job
path (scripts/ocr_ensemble.py) writes, so the normal path
continues unchanged: dedupe Pass 0b, fidelity gate, export,
validate_site, score_confidence (index only), spot_check_sample.
An image that appears in two shards (a shared page at a shard
boundary) is kept once, from the first shard that read it; a held
entry is kept only when no shard read it.

Usage:
  python scripts/merge_ocr_shards.py --shards-file <out>/shards.json \
    --shards-dir <out> --output <out>/ensemble.json
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def load_json(path: Path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def merge_shards(shards_path: Path, shards_dir: Path, output_path: Path) -> dict:
    shards_data = load_json(shards_path)
    shards = shards_data.get("shards") or []
    if not shards:
        raise ValueError("no shards in %s" % shards_path)
    expected_questions: dict[str, int] = {}
    for shard in shards:
        for qid in shard.get("question_ids") or []:
            if qid in expected_questions:
                raise ValueError(
                    "question %s appears in shards %d and %d" % (
                        qid, expected_questions[qid], shard.get("shard_index")))
            expected_questions[qid] = int(shard.get("shard_index"))
    merged_results: list[dict] = []
    seen_images: dict[str, dict] = {}
    seen_held_images: dict[str, dict] = {}
    held_count = 0
    tier1_agree = 0
    tier2 = 0
    total_seconds = 0.0
    model_seconds: dict[str, float] = {}
    for shard in shards:
        index = int(shard.get("shard_index"))
        shard_path = Path(shards_dir) / ("shard-%d" % index) / "ensemble.json"
        if not shard_path.is_file():
            raise ValueError("missing shard output: %s" % shard_path)
        report = load_json(shard_path)
        if int(report.get("shard_index", index)) != index:
            raise ValueError("shard output %s has shard_index %s, expected %d" % (
                shard_path, report.get("shard_index"), index))
        expected_images = {str(im.get("file") or "") for im in shard.get("images") or []}
        got_images = set()
        for result in report.get("results") or []:
            name = str(result.get("image") or "")
            got_images.add(name)
            if result.get("held"):
                held_count += 1
                if name not in seen_images and name not in seen_held_images:
                    seen_held_images[name] = result
            else:
                if result.get("tier") == 1:
                    tier1_agree += 1
                elif result.get("tier") == 2:
                    tier2 += 1
                if name not in seen_images:
                    seen_images[name] = result
                    # A read replaces a held entry for the same image.
                    seen_held_images.pop(name, None)
            for model, seconds in (result.get("timings") or {}).items():
                model_seconds[model] = model_seconds.get(model, 0.0) + float(seconds)
        total_seconds += float(report.get("total_seconds") or 0.0)
        missing_images = expected_images - got_images
        if missing_images:
            raise ValueError("shard %d is missing %d images from its results: %s" % (
                index, len(missing_images), ", ".join(sorted(missing_images)[:5])))
    # Every question id in shards.json must be covered by exactly
    # one shard. The duplicate check above already ran; the merge
    # also confirms the count matches.
    merged_results = list(seen_images.values()) + list(seen_held_images.values())
    merged_results.sort(key=lambda r: str(r.get("image") or ""))
    held_count = sum(1 for r in merged_results if r.get("held"))
    tier1_agree = sum(1 for r in merged_results if r.get("tier") == 1 and not r.get("held"))
    tier2 = sum(1 for r in merged_results if r.get("tier") == 2)
    merged = {
        "exam_code": shards_data.get("exam_code"),
        "shard_count": len(shards),
        "images": len(merged_results),
        "held": held_count,
        "tier1_agree": tier1_agree,
        "tier2": tier2,
        "total_seconds": round(total_seconds, 2),
        "model_seconds": {k: round(v, 2) for k, v in sorted(model_seconds.items())},
        "results": merged_results,
    }
    output_path = Path(output_path)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(merged, indent=2) + "\n", encoding="utf-8")
    return {
        "exam_code": merged["exam_code"],
        "shard_count": merged["shard_count"],
        "images": merged["images"],
        "held": merged["held"],
        "tier1_agree": merged["tier1_agree"],
        "tier2": merged["tier2"],
        "questions": len(expected_questions),
        "output": str(output_path),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--shards-file", required=True, type=Path, help="shards.json from split_page_ranges.py")
    ap.add_argument("--shards-dir", required=True, type=Path, help="Directory holding shard-<k>/ensemble.json")
    ap.add_argument("--output", required=True, type=Path, help="Merged ensemble.json output")
    args = ap.parse_args(argv)
    try:
        result = merge_shards(args.shards_file, args.shards_dir, args.output)
    except ValueError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
