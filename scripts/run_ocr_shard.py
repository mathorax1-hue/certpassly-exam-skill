#!/usr/bin/env python3
"""Run the OCR ensemble on one page-range shard (FULL-PLAN section 12, step 8).

Input: shards.json (from scripts/split_page_ranges.py), a shard
index, and the image directory. Runs scripts/ocr_ensemble.py on
that shard's images only, with the cache keyed by image sha256
plus model plus version.

Output: shard-<k>/ensemble.json (the ensemble report for this
shard, same shape as the single-job report), shard-<k>/timing.json
(wall time, images read, images held, per-model seconds), and a
cache folder the workflow can upload as an artifact so a retry or
the next shard reuses it.

Hard time guard: stop cleanly before the job limit (config,
default 80 minutes). Before each image, the job checks the
remaining budget against the wall time since the shard started
plus DEFAULT_SECONDS_PER_IMAGE (5 seconds) as the estimate for
the next uncached image, plus a safety margin. Model timings are
not used: a cache hit has near-zero model time, so an average
built from them would say the budget is fine while slow reads
eat it. The first image is always read. When the budget is about
to run out, the job stops, marks the unread images as held with
reason ocr_time_budget, and still writes the outputs. A shard
that hits the guard is not a failure; the merge carries the held
images forward for Musi review.

Usage:
  python scripts/run_ocr_shard.py --shards-file <out>/shards.json \
    --shard-index 0 --images-dir <media/src> --out <out> \
    --config config/ensemble.json --cache <out>/ocr-cache \
    --time-budget-minutes 80
"""
from __future__ import annotations

import argparse
import json
import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import ocr_ensemble as OE

DEFAULT_TIME_BUDGET_MINUTES = 80
# Conservative seconds per image before any image has been read.
DEFAULT_SECONDS_PER_IMAGE = 5.0
# Stop when the remaining budget is below this many seconds per
# unread image, so the last image is never cut off mid-read.
SAFETY_SECONDS_PER_IMAGE = 5.0


def load_shards(shards_path: Path) -> dict:
    return json.loads(Path(shards_path).read_text(encoding="utf-8"))


def run_shard(shards_path: Path, shard_index: int, images_dir: Path, out_dir: Path,
              config_path: Path | None = None, cache_dir: Path | None = None,
              time_budget_minutes: float = DEFAULT_TIME_BUDGET_MINUTES,
              adapters: dict | None = None) -> dict:
    shards_data = load_shards(shards_path)
    shards = shards_data.get("shards") or []
    if not (0 <= shard_index < len(shards)):
        raise ValueError("shard index %d out of range (0..%d)" % (shard_index, len(shards) - 1))
    shard = shards[shard_index]
    images_dir = Path(images_dir)
    out_dir = Path(out_dir)
    shard_dir = out_dir / ("shard-%d" % shard_index)
    shard_dir.mkdir(parents=True, exist_ok=True)
    config = OE.EnsembleConfig.from_file(config_path)
    if cache_dir:
        config.cache_dir = Path(cache_dir)
        config.cache_dir.mkdir(parents=True, exist_ok=True)
    ensemble = OE.Ensemble(adapters=adapters, config=config)
    budget_seconds = float(time_budget_minutes) * 60.0
    started = time.monotonic()
    image_entries = shard.get("images") or []
    results: list[dict] = []
    held_time_budget: list[str] = []
    read_count = 0
    for entry in image_entries:
        name = str(entry.get("file") or "")
        path = images_dir / name
        if not path.is_file():
            results.append({
                "image": name,
                "image_sha256": str(entry.get("sha256") or ""),
                "text": "",
                "tier": 0,
                "tier1_agreement": 0.0,
                "tier2_margin": 0.0,
                "model_confidence": None,
                "held": True,
                "hold_reason": "image_missing",
                "votes": [],
                "timings": {},
            })
            continue
        # Time guard on real wall time, not on model timings. Model
        # timings are near zero for cache hits, so an average built
        # from them says the budget is fine even while slow reads
        # eat it. The estimate for the next uncached image is
        # DEFAULT_SECONDS_PER_IMAGE. The first image is always read,
        # so a small budget still reads one image before stopping.
        elapsed = time.monotonic() - started
        remaining = budget_seconds - elapsed
        if read_count > 0 and remaining < DEFAULT_SECONDS_PER_IMAGE + SAFETY_SECONDS_PER_IMAGE:
            held_time_budget.append(name)
            results.append({
                "image": name,
                "image_sha256": str(entry.get("sha256") or ""),
                "text": "",
                "tier": 0,
                "tier1_agreement": 0.0,
                "tier2_margin": 0.0,
                "model_confidence": None,
                "held": True,
                "hold_reason": "ocr_time_budget",
                "votes": [],
                "timings": {},
            })
            continue
        vote = ensemble.read_image(path)
        read_count += 1
        results.append({
            "image": name,
            "image_sha256": vote.image_sha256,
            "text": vote.text,
            "tier": vote.tier,
            "tier1_agreement": vote.tier1_agreement,
            "tier2_margin": vote.tier2_margin,
            "model_confidence": vote.model_confidence,
            "held": vote.held,
            "hold_reason": vote.hold_reason,
            "votes": vote.votes,
            "timings": vote.timings,
        })
    wall_seconds = time.monotonic() - started
    held_count = sum(1 for r in results if r["held"])
    tier1_agree = sum(1 for r in results if r["tier"] == 1 and not r["held"])
    tier2 = sum(1 for r in results if r["tier"] == 2)
    model_seconds: dict[str, float] = {}
    for result in results:
        for model, seconds in (result.get("timings") or {}).items():
            model_seconds[model] = model_seconds.get(model, 0.0) + float(seconds)
    report = {
        "shard_index": shard_index,
        "exam_code": shards_data.get("exam_code"),
        "question_ids": shard.get("question_ids") or [],
        "page_start": shard.get("page_start"),
        "page_end": shard.get("page_end"),
        "images": len(results),
        "held": held_count,
        "held_time_budget": held_time_budget,
        "tier1_agree": tier1_agree,
        "tier2": tier2,
        "total_seconds": round(wall_seconds, 2),
        "model_seconds": {k: round(v, 2) for k, v in sorted(model_seconds.items())},
        "time_budget_minutes": float(time_budget_minutes),
        "time_budget_hit": bool(held_time_budget),
        "results": results,
    }
    (shard_dir / "ensemble.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    timing = {
        "shard_index": shard_index,
        "wall_seconds": round(wall_seconds, 2),
        "images": len(results),
        "read": read_count,
        "held": held_count,
        "held_time_budget": len(held_time_budget),
        "tier1_agree": tier1_agree,
        "tier2": tier2,
        "model_seconds": report["model_seconds"],
        "time_budget_minutes": float(time_budget_minutes),
        "time_budget_hit": bool(held_time_budget),
    }
    (shard_dir / "timing.json").write_text(json.dumps(timing, indent=2) + "\n", encoding="utf-8")
    return {
        "shard_index": shard_index,
        "shard_dir": str(shard_dir),
        "images": len(results),
        "read": read_count,
        "held": held_count,
        "held_time_budget": len(held_time_budget),
        "time_budget_hit": bool(held_time_budget),
        "wall_seconds": round(wall_seconds, 2),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--shards-file", required=True, type=Path, help="shards.json from split_page_ranges.py")
    ap.add_argument("--shard-index", required=True, type=int)
    ap.add_argument("--images-dir", required=True, type=Path, help="Directory holding the shard images")
    ap.add_argument("--out", required=True, type=Path, help="Output directory (shard-<k>/ goes here)")
    ap.add_argument("--config", type=Path, default=Path(__file__).resolve().parent.parent / "config" / "ensemble.json")
    ap.add_argument("--cache", type=Path, help="Ensemble cache directory (uploaded as an artifact)")
    ap.add_argument("--time-budget-minutes", type=float, default=DEFAULT_TIME_BUDGET_MINUTES)
    args = ap.parse_args(argv)
    try:
        result = run_shard(args.shards_file, args.shard_index, args.images_dir, args.out,
                           config_path=args.config, cache_dir=args.cache,
                           time_budget_minutes=args.time_budget_minutes)
    except ValueError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    print(json.dumps(result, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
