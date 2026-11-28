#!/usr/bin/env python3
"""Split an exam into page-range shards for sharded OCR (FULL-PLAN section 12, step 8).

Input: the extracted item list (extracted/split.json), which the
pipeline has before OCR. Each question carries its pages and its
question and answer image filenames. When --media-dir is given
(the src image directory), the shard images are the src page images
in the shard's page range, with sha256 computed from the files.
Without --media-dir, the shard images are the question and answer
images listed in split.json, with sha256 left empty (the shard job
fills it in when it reads the image).

Output: shards.json with N shards. Config: max images per shard
(default 250, so AZ-900 with 1054 src images is 5 shards). A
question is never split across shards: a shard boundary only falls
between questions, in page order. A single question that alone
exceeds the max gets its own shard, with a warning.

Deterministic: same input gives the same shards. Questions are
sorted by (first page, question key); images within a shard are
sorted by filename.

Usage:
  python scripts/split_page_ranges.py --split <extracted/split.json> \
    --media-dir <media/src> --max-images-per-shard 250 \
    --exam AZ-900 --output <out>/shards.json
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

PAGE_RE = re.compile(r"^p-(\d+)_\d+\.(?:jpg|jpeg|png)$", re.IGNORECASE)
IMAGE_EXTS = {".jpg", ".jpeg", ".png"}


def sha256_file(path: Path) -> str:
    h = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def list_media_images(media_dir: Path | None) -> dict[int, list[dict]]:
    """Src images grouped by page, from filenames p-<page>_<n>.ext.

    When --media-dir is given, it must exist and hold matching
    files. A missing dir or no matches is an error, never a silent
    fallback to the split.json question images: a silent fallback
    would split on 449 question images (2 shards for AZ-900)
    instead of 1054 src images (5 shards), and the run would look
    right while reading the wrong set.
    """
    by_page: dict[int, list[dict]] = {}
    if media_dir is None:
        return by_page
    media_dir = Path(media_dir)
    if not media_dir.is_dir():
        raise ValueError("media dir not found: %s" % media_dir)
    for path in sorted(media_dir.iterdir(), key=lambda p: p.name):
        if not path.is_file() or path.suffix.lower() not in IMAGE_EXTS:
            continue
        match = PAGE_RE.match(path.name)
        if not match:
            continue
        page = int(match.group(1))
        by_page.setdefault(page, []).append({
            "file": path.name,
            "sha256": sha256_file(path),
            "page": page,
        })
    if not by_page:
        raise ValueError("no p-<page>_<n> images in media dir: %s" % media_dir)
    return by_page


def load_split(split_path: Path) -> list[dict]:
    data = json.loads(Path(split_path).read_text(encoding="utf-8"))
    if isinstance(data, dict):
        items = []
        for key, rec in data.items():
            if isinstance(rec, dict):
                rec = dict(rec)
                rec.setdefault("question_key", key)
                items.append(rec)
        return items
    if isinstance(data, list):
        return [rec for rec in data if isinstance(rec, dict)]
    return []


def question_pages(question: dict) -> list[int]:
    pages = question.get("pages") or []
    return sorted({int(p) for p in pages if str(p).isdigit()})


def question_images(question: dict) -> list[str]:
    images = list(question.get("question_images") or []) + list(question.get("answer_images") or [])
    return sorted(set(str(i) for i in images if i))


def split_ranges(split_path: Path, media_dir: Path | None, max_images: int, exam: str) -> dict:
    questions = load_split(split_path)
    if not questions:
        raise ValueError("no questions in split file: %s" % split_path)
    questions.sort(key=lambda q: (min(question_pages(q) or [0]), str(q.get("question_key") or "")))
    media_by_page = list_media_images(media_dir) if media_dir else {}
    use_media = bool(media_by_page)

    def images_for_pages(start: int, end: int) -> list[dict]:
        images: list[dict] = []
        if use_media:
            for page in range(start, end + 1):
                images.extend(media_by_page.get(page, []))
            images.sort(key=lambda im: im["file"])
        return images

    def images_for_question(question: dict) -> list[dict]:
        if use_media:
            pages = question_pages(question)
            if not pages:
                return []
            return images_for_pages(min(pages), max(pages))
        return [{"file": name, "sha256": "", "page": None} for name in question_images(question)]

    shards: list[dict] = []
    current: dict | None = None
    warnings: list[str] = []
    for question in questions:
        qid = str(question.get("question_key") or question.get("id") or "")
        pages = question_pages(question)
        q_images = images_for_question(question)
        q_image_count = len(q_images)
        if current is None:
            current = {
                "shard_index": len(shards),
                "question_ids": [],
                "page_start": min(pages) if pages else None,
                "page_end": max(pages) if pages else None,
                "images": [],
            }
        # Image count if this question joins the current shard.
        # Count unique images (a question can share a page image
        # with another question in the same shard).
        if use_media:
            if pages:
                q_start, q_end = min(pages), max(pages)
                new_start = q_start if current["page_start"] is None else min(current["page_start"], q_start)
                new_end = q_end if current["page_end"] is None else max(current["page_end"], q_end)
            else:
                # This question has no pages; the shard range is unchanged.
                new_start, new_end = current["page_start"], current["page_end"]
            new_images = images_for_pages(new_start, new_end) if new_start is not None else []
            new_count = len({im["file"] for im in new_images})
        else:
            seen_files = {im["file"] for im in current["images"]}
            seen_files.update(im["file"] for im in q_images)
            new_count = len(seen_files)
            new_images = current["images"] + [im for im in q_images if im["file"] not in {i["file"] for i in current["images"]}]
        if current["question_ids"] and new_count > max_images:
            # Close the current shard; this question starts a new one.
            shards.append(current)
            current = {
                "shard_index": len(shards),
                "question_ids": [],
                "page_start": min(pages) if pages else None,
                "page_end": max(pages) if pages else None,
                "images": [],
            }
            if use_media:
                new_images = images_for_pages(current["page_start"], current["page_end"]) if pages else []
                new_count = len(new_images)
            else:
                new_images = q_images
                new_count = q_image_count
        if q_image_count > max_images and not current["question_ids"]:
            warnings.append(
                "question %s alone has %d images, over the max %d; it gets its own shard" % (
                    qid, q_image_count, max_images))
        current["question_ids"].append(qid)
        if pages:
            if current["page_start"] is None:
                current["page_start"] = min(pages)
            else:
                current["page_start"] = min(current["page_start"], min(pages))
            if current["page_end"] is None:
                current["page_end"] = max(pages)
            else:
                current["page_end"] = max(current["page_end"], max(pages))
        current["images"] = new_images
    if current is not None and current["question_ids"]:
        shards.append(current)
    for shard in shards:
        shard["image_count"] = len(shard["images"])
        # Deduplicate images by file, keep the first, sorted by file.
        seen: dict[str, dict] = {}
        for image in shard["images"]:
            seen.setdefault(str(image["file"]), image)
        shard["images"] = [seen[name] for name in sorted(seen)]
        shard["image_count"] = len(shard["images"])
    total_images = sum(s["image_count"] for s in shards)
    total_questions = sum(len(s["question_ids"]) for s in shards)
    media_files = sum(len(images) for images in media_by_page.values())
    return {
        "exam_code": exam,
        "max_images_per_shard": max_images,
        "total_questions": total_questions,
        "total_images": total_images,
        "media_files": media_files,
        "shard_count": len(shards),
        "image_source": "media_dir" if use_media else "split_json",
        "warnings": warnings,
        "shards": shards,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--split", required=True, type=Path, help="extracted/split.json")
    ap.add_argument("--media-dir", type=Path, help="Media src directory (p-<page>_<n> images)")
    ap.add_argument("--max-images-per-shard", type=int, default=250)
    ap.add_argument("--exam", required=True, help="Exam code")
    ap.add_argument("--output", required=True, type=Path, help="shards.json output")
    args = ap.parse_args(argv)
    if args.max_images_per_shard < 1:
        print("error: --max-images-per-shard must be at least 1", file=sys.stderr)
        return 2
    try:
        result = split_ranges(args.split, args.media_dir, args.max_images_per_shard, args.exam)
    except ValueError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "exam_code": result["exam_code"],
        "shard_count": result["shard_count"],
        "total_questions": result["total_questions"],
        "total_images": result["total_images"],
        "media_files": result["media_files"],
        "image_source": result["image_source"],
        "warnings": result["warnings"],
        "output": str(args.output),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
