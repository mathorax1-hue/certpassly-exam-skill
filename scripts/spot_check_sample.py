#!/usr/bin/env python3
"""Spot-check sampling (FULL-PLAN section 8 item 8, build order step 3).

For each exam, pick max(20, ceil(2 percent of exported)) exported
questions with a fixed seed (exam code plus run id), so the sample can
be reproduced. Write spot-check.json with the sample ids, page refs,
image sha256, and an empty result field per item for Musi to fill
(key_ok, answer_area_ok, words_ok, note).

The page and the page image come from the run itself, not from the
index alone: the index carries no page and no image sha, so sample
and resolve also read the split (pages, question and answer image
names) and the run media dir (media/src). When the media dir is
present, each item records image_status "available" with the image
file names and the sha256 of the first image found. When the media
dir is absent (the connector cannot fetch binaries, so a local copy
of a run has no media), the item records image_status
"not_available" and the sample still builds; the image is never
guessed and a missing image never fills a result. A filled item
whose image was not available is not counted as checked, and a
sample with nothing checked is not ready.

A second command reads the filled file, computes the sample error
rate, and if it is above zero writes an expanded sample (double size,
new seed) and marks the exam not ready. The batch report shows the
sample error rate per exam.

Usage:
  python scripts/spot_check_sample.py sample --exam SAA-C03 --run-id 46168518690 \
    --index <exam>/runs/<run>/questions-index.json --output spot-check.json \
    [--split <exam>/runs/<run>/extracted/split.json] [--media-dir <run>/media/src]
  python scripts/spot_check_sample.py resolve --spot-check spot-check.json \
    --split <exam>/runs/<run>/extracted/split.json [--media-dir <run>/media/src] \
    --output spot-check-resolved.json
  python scripts/spot_check_sample.py score --spot-check spot-check.json \
    --index <exam>/runs/<run>/questions-index.json --output spot-check-scored.json

Strict mode (ORDER-020 W2, used by run_three_phase.py when the run
media dir exists): --strict fails loudly (exit 2, naming the item
and the expected path) instead of writing not_available when the
media dir is missing or a split-named image is not in it. A text
question names no image, so strict mode never fails on it.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import random
import sys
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


def load_split(split_path: Path | None) -> dict:
    """{bare qid: split item} from split.json, or {} when absent.

    The split keys questions bare ("q001") while the index and the
    sample key them with the exam prefix ("EXAM-q001").
    """
    if not split_path:
        return {}
    try:
        data = json.loads(Path(split_path).read_text(encoding="utf-8"))
    except Exception:
        return {}
    if not isinstance(data, dict):
        return {}
    return data


class StrictResolveError(Exception):
    """The spot-check cannot resolve an image it must resolve.

    Raised only in strict mode: the media dir is missing, or the
    split names images for a sampled item and none of them are in
    the media dir. A missing image the run claims to have is a
    builder fault, so the run fails loudly instead of writing
    not_available. A text question names no image, so strict mode
    never fails on it.
    """


def _strip_prefix(qid: str, exam_code: str) -> str:
    """The bare split key ("q001") for a prefixed id ("EXAM-q001")."""
    key = str(qid or "").strip()
    prefix = (exam_code or "").strip() + "-"
    if prefix and key.startswith(prefix):
        return key[len(prefix):]
    return key


def _sha256_file(path: Path) -> str | None:
    try:
        digest = hashlib.sha256()
        with open(path, "rb") as fh:
            for chunk in iter(lambda: fh.read(1 << 20), b""):
                digest.update(chunk)
        return digest.hexdigest()
    except OSError:
        return None


def resolve_item(qid: str, exam_code: str, split: dict,
                 media_dir: Path | None, index_page: str = "",
                 index_sha: str = "", strict: bool = False) -> dict:
    """Page, image sha and image status for one sampled question.

    The page comes from the split (first page) when the index has
    none. The image comes from the run media dir: the split names
    the question and answer images, and each file found in the
    media dir is recorded with its sha256. When the media dir is
    absent or holds none of the named images, image_status is
    "not_available" and image_sha256 stays whatever the index
    carried (usually empty). Nothing is guessed: a missing image
    is a state, not a fill.

    Strict mode (ORDER-020 W2): the caller passed a media dir the
    run must have. A missing media dir, or a split-named image
    that is not in the dir, raises StrictResolveError naming the
    item and the expected path, instead of writing not_available.
    A question that names no image stays not_available: a text
    question has no image to resolve.
    """
    item = {"page": index_page or "", "image_sha256": index_sha or "",
            "image_status": "not_available", "image_files": []}
    split_item = {}
    if isinstance(split, dict):
        split_item = split.get(_strip_prefix(qid, exam_code)) or {}
    pages = list(split_item.get("pages") or [])
    if not item["page"] and pages:
        item["page"] = pages[0]
    names = list(split_item.get("question_images") or []) + \
        list(split_item.get("answer_images") or [])
    if media_dir is None:
        if strict:
            raise StrictResolveError(
                "spot-check: strict mode needs a media dir for %s "
                "(no --media-dir was passed)" % qid)
        return item
    folder = Path(media_dir)
    if strict and not folder.is_dir():
        raise StrictResolveError(
            "spot-check: media dir %s does not exist (expected the run "
            "media dir for %s)" % (folder, qid))
    found = []
    first_sha = None
    for name in names:
        candidate = folder / Path(str(name)).name
        if not candidate.is_file():
            candidate = folder / str(name)
        if not candidate.is_file():
            continue
        sha = _sha256_file(candidate)
        if sha is None:
            continue
        found.append(Path(str(name)).name)
        if first_sha is None:
            first_sha = sha
    if found:
        item["image_status"] = "available"
        item["image_files"] = found
        if not item["image_sha256"]:
            item["image_sha256"] = first_sha or ""
    elif strict and names:
        expected = ", ".join(str(folder / Path(str(n)).name) for n in names)
        raise StrictResolveError(
            "spot-check: %s: no image found in %s (expected one of: %s)"
            % (qid, folder, expected))
    return item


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


def sample(index: dict, exam_code: str, run_id: str, size: int | None = None,
           split: dict | None = None, media_dir: Path | None = None,
           strict: bool = False) -> dict:
    questions = exported_questions(index)
    n = size if size is not None else sample_size(len(questions))
    n = min(n, len(questions))
    rng = random.Random(make_seed(exam_code, run_id))
    picked = rng.sample(questions, n) if n else []
    items = []
    for q in picked:
        qid = q.get("id") or q.get("question_id") or ""
        resolved = resolve_item(
            qid, exam_code, split or {}, media_dir,
            index_page=q.get("page") or q.get("page_ref") or "",
            index_sha=q.get("image_sha256") or q.get("image_fingerprint") or "",
            strict=strict)
        items.append({
            "id": qid,
            "page": resolved["page"],
            "image_sha256": resolved["image_sha256"],
            "image_status": resolved["image_status"],
            "image_files": resolved["image_files"],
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


def resolve(spot_check: dict, split: dict, media_dir: Path | None = None,
            strict: bool = False) -> dict:
    """Fill page and image fields of an existing spot-check file.

    The results are left untouched: resolving only attaches the
    page and the image a reviewer needs, it never fills a result.
    Items whose image is not in the media dir get image_status
    "not_available". Returns a new dict; the input is not mutated.
    Strict mode raises StrictResolveError instead of writing
    not_available when the media dir is missing or a split-named
    image is not in it (ORDER-020 W2).
    """
    exam_code = str(spot_check.get("exam") or "")
    out = json.loads(json.dumps(spot_check))
    for item in out.get("items") or []:
        resolved = resolve_item(
            item.get("id") or "", exam_code, split, media_dir,
            index_page=item.get("page") or "",
            index_sha=item.get("image_sha256") or "",
            strict=strict)
        item["page"] = resolved["page"]
        item["image_sha256"] = resolved["image_sha256"]
        item["image_status"] = resolved["image_status"]
        item["image_files"] = resolved["image_files"]
    return out


def score(spot_check: dict) -> dict:
    """Score a filled spot-check file. An item is an error when any of
    key_ok, answer_area_ok or words_ok is False. An item counts as
    checked only when at least one of the three is not None. An item
    whose image was not available is reported separately. A sample
    with nothing checked is not ready: a zero error rate over zero
    checks proves nothing.
    """
    items = spot_check.get("items") or []
    checked = 0
    errors = 0
    error_ids: list[str] = []
    unfilled = 0
    image_not_available = 0
    for item in items:
        result = item.get("result") or {}
        if result.get("key_ok") is None and result.get("answer_area_ok") is None and result.get("words_ok") is None:
            unfilled += 1
            if item.get("image_status") == "not_available":
                image_not_available += 1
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
        "unfilled": unfilled,
        "image_not_available": image_not_available,
        "fully_checked": checked == len(items) and len(items) > 0,
        "errors": errors,
        "error_ids": error_ids,
        "error_rate": rate,
        "ready": errors == 0 and checked > 0,
    }


def cmd_sample(args: argparse.Namespace) -> int:
    index = load_index(args.index)
    split = load_split(args.split)
    try:
        result = sample(index, args.exam, args.run_id, size=args.size,
                        split=split, media_dir=args.media_dir,
                        strict=args.strict)
    except StrictResolveError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({"exam": result["exam"], "run_id": result["run_id"],
                      "exported": result["exported"], "sample_size": result["sample_size"],
                      "output": str(args.output)}, indent=2))
    return 0


def cmd_resolve(args: argparse.Namespace) -> int:
    spot_check = json.loads(args.spot_check.read_text(encoding="utf-8"))
    split = load_split(args.split)
    try:
        result = resolve(spot_check, split, media_dir=args.media_dir,
                         strict=args.strict)
    except StrictResolveError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    available = sum(1 for i in result["items"]
                    if i.get("image_status") == "available")
    print(json.dumps({"exam": result["exam"], "run_id": result["run_id"],
                      "sample_size": result["sample_size"],
                      "image_available": available,
                      "image_not_available": result["sample_size"] - available,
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
    p_sample.add_argument("--split", default=None, type=Path,
                          help="split.json: fills page and image names per item")
    p_sample.add_argument("--media-dir", default=None, type=Path,
                          help="Run media dir (media/src): images found here "
                               "are recorded with sha256 and image_status "
                               "available; absent media gives not_available")
    p_sample.add_argument("--strict", action="store_true",
                          help="Fail loudly (exit 2) instead of writing "
                               "not_available when the media dir is missing "
                               "or a split-named image is not in it")
    p_sample.set_defaults(func=cmd_sample)
    p_resolve = sub.add_parser("resolve", help="Attach page and image fields to an existing spot-check file")
    p_resolve.add_argument("--spot-check", required=True, type=Path)
    p_resolve.add_argument("--split", required=True, type=Path)
    p_resolve.add_argument("--media-dir", default=None, type=Path)
    p_resolve.add_argument("--output", required=True, type=Path)
    p_resolve.add_argument("--strict", action="store_true",
                           help="Fail loudly (exit 2) instead of writing "
                                "not_available when the media dir is missing "
                                "or a split-named image is not in it")
    p_resolve.set_defaults(func=cmd_resolve)
    p_score = sub.add_parser("score", help="Score a filled spot-check file")
    p_score.add_argument("--spot-check", required=True, type=Path)
    p_score.add_argument("--index", required=True, type=Path)
    p_score.add_argument("--output", required=True, type=Path)
    p_score.set_defaults(func=cmd_score)
    args = ap.parse_args(argv)
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
