#!/usr/bin/env python3
"""Spot-check sampling (FULL-PLAN section 8 item 8, build order step 3).

For each exam, pick max(20, ceil(2 percent of exported)) exported
questions with a fixed seed (exam code plus run id), so the sample can
be reproduced. Write spot-check.json with the sample ids, page refs,
image sha256, and an empty result field per item for Musi to fill
(key_ok, answer_area_ok, words_ok, note).

A second command reads the filled file, computes the sample error
rate, and if it is above zero writes an expanded sample (double size,
new seed) and marks the exam not ready. The batch report shows the
sample error rate per exam.

Usage:
  python scripts/spot_check_sample.py sample --exam SAA-C03 --run-id 46168518690 \
    --index <exam>/runs/<run>/questions-index.json --output spot-check.json
  python scripts/spot_check_sample.py score --spot-check spot-check.json \
    --index <exam>/runs/<run>/questions-index.json --output spot-check-scored.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
from pathlib import Path


def sample_size(exported_count: int) -> int:
    """max(20, ceil(2 percent of exported))."""
    return max(20, math.ceil(exported_count * 0.02))


def make_seed(exam_code: str, run_id: str) -> int:
    digest = hashlib.sha256(("%s|%s" % (exam_code, run_id)).encode("utf-8")).hexdigest()
    return int(digest[:16], 16)


def load_index(index_path: Path) -> dict:
    data = json.loads(Path(index_path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        return data
    return {"questions": data}


def exported_questions(index: dict) -> list[dict]:
    """Exported questions are the ones in the index that are not held."""
    questions = index.get("questions") or index.get("items") or []
    out = []
    for q in questions:
        if not isinstance(q, dict):
            continue
        if q.get("held"):
            continue
        out.append(q)
    return out


def sample(index: dict, exam_code: str, run_id: str, size: int | None = None) -> dict:
    questions = exported_questions(index)
    n = size if size is not None else sample_size(len(questions))
    n = min(n, len(questions))
    rng = random.Random(make_seed(exam_code, run_id))
    picked = rng.sample(questions, n) if n else []
    items = []
    for q in picked:
        items.append({
            "id": q.get("id") or q.get("question_id") or "",
            "page": q.get("page") or q.get("page_ref") or "",
            "image_sha256": q.get("image_sha256") or q.get("image_fingerprint") or "",
            "result": {"key_ok": None, "answer_area_ok": None, "words_ok": None, "note": ""},
        })
    return {
        "exam": exam_code,
        "run_id": run_id,
        "seed": make_seed(exam_code, run_id),
        "exported": len(questions),
        "sample_size": n,
        "items": items,
    }


def score(spot_check: dict) -> dict:
    """Score a filled spot-check file. An item is an error when any of
    key_ok, answer_area_ok or words_ok is False."""
    items = spot_check.get("items") or []
    checked = 0
    errors = 0
    error_ids: list[str] = []
    for item in items:
        result = item.get("result") or {}
        if result.get("key_ok") is None and result.get("answer_area_ok") is None and result.get("words_ok") is None:
            continue
        checked += 1
        if result.get("key_ok") is False or result.get("answer_area_ok") is False or result.get("words_ok") is False:
            errors += 1
            error_ids.append(item.get("id") or "")
    rate = round(errors / checked, 4) if checked else 0.0
    return {
        "exam": spot_check.get("exam"),
        "run_id": spot_check.get("run_id"),
        "sample_size": len(items),
        "checked": checked,
        "errors": errors,
        "error_ids": error_ids,
        "error_rate": rate,
        "ready": errors == 0,
    }


def cmd_sample(args: argparse.Namespace) -> int:
    index = load_index(args.index)
    result = sample(index, args.exam, args.run_id, size=args.size)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"exam": result["exam"], "run_id": result["run_id"],
                      "exported": result["exported"], "sample_size": result["sample_size"],
                      "output": str(args.output)}, indent=2))
    return 0


def cmd_score(args: argparse.Namespace) -> int:
    spot_check = json.loads(args.spot_check.read_text(encoding="utf-8"))
    result = score(spot_check)
    expanded = None
    if result["errors"] > 0:
        # Error rate above zero: write an expanded sample (double size,
        # new seed) and mark the exam not ready.
        index = load_index(args.index)
        expanded_size = min(result["sample_size"] * 2, len(exported_questions(index)))
        expanded = sample(index, result["exam"], result["run_id"] + "-expanded", size=expanded_size)
        expanded_path = args.output.parent / (args.output.stem + "-expanded.json")
        expanded_path.parent.mkdir(parents=True, exist_ok=True)
        expanded_path.write_text(json.dumps(expanded, indent=2) + "\n", encoding="utf-8")
        result["expanded_sample"] = str(expanded_path)
        result["expanded_size"] = expanded_size
    result["ready"] = result["errors"] == 0
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(result, indent=2))
    return 0


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    p_sample = sub.add_parser("sample", help="Pick the spot-check sample for an exam")
    p_sample.add_argument("--exam", required=True)
    p_sample.add_argument("--run-id", required=True)
    p_sample.add_argument("--index", required=True, type=Path)
    p_sample.add_argument("--output", required=True, type=Path)
    p_sample.add_argument("--size", type=int, help="Override the sample size (for tests)")
    p_sample.set_defaults(func=cmd_sample)
    p_score = sub.add_parser("score", help="Score a filled spot-check file")
    p_score.add_argument("--spot-check", required=True, type=Path)
    p_score.add_argument("--index", required=True, type=Path)
    p_score.add_argument("--output", required=True, type=Path)
    p_score.set_defaults(func=cmd_score)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
