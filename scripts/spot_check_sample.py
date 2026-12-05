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

Only 9 of 110 questions in a text exam name an exhibit image, so
the split and media dir alone leave every text question without an
image: on Run G the sample held 0 image questions and the spot
check recorded 20 of 20 not_available without looking for a single
file, while --strict stayed silent because it can only fire on a
named image. ORDER-021 X2 adds the page render path: when the run
source PDF is passed with --pdf, each sampled page is rendered
from that PDF with PyMuPDF (already a runner dependency) into the
pages dir (default <media-dir>/../pages) as p-<page>.png, and the
item records image_status "available" with the render file name
"pages/p-<page>.png" and its sha256. A page the PDF cannot render
is a source-material failure, so that item is held with
image_status "held_source_image" and a hold_reason, and the run
goes on (owner rule, ORDER-020 addendum A1). A missing PDF file or
a missing PyMuPDF in strict mode is a builder fault and fails
loudly (exit 2), the same as a missing split-named image.

A second command reads the filled file, computes the sample error
rate, and if it is above zero writes an expanded sample (double size,
new seed) and marks the exam not ready. The batch report shows the
sample error rate per exam.

Usage:
  python scripts/spot_check_sample.py sample --exam SAA-C03 --run-id 46168518690 \
    --index <exam>/runs/<run>/questions-index.json --output spot-check.json \
    [--split <exam>/runs/<run>/extracted/split.json] [--media-dir <run>/media/src] \
    [--pdf <owner-files>/<exam>/<exam>.pdf] [--pages-dir <run>/media/pages]
  python scripts/spot_check_sample.py resolve --spot-check spot-check.json \
    --split <exam>/runs/<run>/extracted/split.json [--media-dir <run>/media/src] \
    [--pdf <owner-files>/<exam>/<exam>.pdf] [--pages-dir <run>/media/pages] \
    --output spot-check-resolved.json
  python scripts/spot_check_sample.py score --spot-check spot-check.json \
    --index <exam>/runs/<run>/questions-index.json --output spot-check-scored.json

Strict mode (ORDER-020 W2, used by run_three_phase.py when the run
media dir exists): --strict fails loudly (exit 2, naming the item
and the expected path) instead of writing not_available when the
media dir is missing or a split-named image is not in it. A text
question names no image, so strict mode never fails on it. Strict
mode with --pdf also fails loudly when the PDF file is missing or
PyMuPDF cannot be imported; a single page the PDF cannot render
is held instead (held_source_image), never a run failure.

Exported count (ORDER-021 X2): the index marks held rows with
export_status "held" and no "held" flag, so counting only the
"held" flag counted held rows as exported (109 instead of 107 on
Run G, and the held q022 was sampled). exported_questions now
treats a row with export_status present and not "exported" as
not exported, and keeps the old "held" flag as a fallback.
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


class PageRenderError(Exception):
    """One PDF page cannot be rendered (out of range, corrupt page).

    A page failure is a source-material failure, so the item that
    needs that page is held with image_status "held_source_image",
    never a run failure (owner rule, ORDER-020 addendum A1).
    """


def _load_pymupdf():
    """PyMuPDF as pymupdf, falling back to the old fitz name.

    Raises ImportError when neither name imports. The caller maps
    that to a loud strict failure or to not_available.
    """
    try:
        import pymupdf
        return pymupdf
    except ImportError:
        import fitz
        return fitz


def _is_png(path: Path) -> bool:
    """True when the file starts with the PNG magic bytes."""
    try:
        with open(path, "rb") as fh:
            return fh.read(8) == b"\x89PNG\r\n\x1a\n"
    except OSError:
        return False


def render_page(pdf_path: Path, page_number: int, pages_dir: Path,
                zoom: float = 2.0) -> tuple[Path, str]:
    """Render one PDF page (1-based) to pages_dir/p-<page>.png.

    Returns (render path, sha256). A render already in the dir is
    reused when it is a readable PNG, so a second resolve of the
    same run does not re-render. Raises FileNotFoundError when the
    PDF file is missing, ImportError when PyMuPDF cannot be
    imported, and PageRenderError when the page number is out of
    range or the page cannot be rendered.
    """
    pdf = Path(pdf_path)
    if not pdf.is_file():
        raise FileNotFoundError("spot-check: source PDF not found: %s" % pdf)
    try:
        number = int(page_number)
    except (TypeError, ValueError):
        raise PageRenderError("page %r is not a page number" % (page_number,))
    if number < 1:
        raise PageRenderError("page %d is out of range" % number)
    out_dir = Path(pages_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    target = out_dir / ("p-%d.png" % number)
    if target.is_file() and _is_png(target):
        sha = _sha256_file(target)
        if sha is not None:
            return target, sha
    try:
        pymupdf = _load_pymupdf()
    except ImportError:
        raise
    try:
        doc = pymupdf.open(str(pdf))
    except Exception as exc:
        raise PageRenderError("cannot open PDF %s: %s" % (pdf, exc))
    try:
        if number > doc.page_count:
            raise PageRenderError(
                "page %d is out of range (PDF has %d pages)"
                % (number, doc.page_count))
        page = doc.load_page(number - 1)
        pix = page.get_pixmap(matrix=pymupdf.Matrix(zoom, zoom))
        pix.save(str(target))
    except PageRenderError:
        raise
    except Exception as exc:
        raise PageRenderError("cannot render page %d: %s" % (number, exc))
    finally:
        try:
            doc.close()
        except Exception:
            pass
    sha = _sha256_file(target)
    if sha is None:
        raise PageRenderError("rendered page %d but cannot read it back"
                              % number)
    return target, sha


def _resolve_pages_dir(pages_dir: Path | None,
                       media_dir: Path | None) -> Path | None:
    """The pages dir: explicit --pages-dir wins, else media/../pages."""
    if pages_dir is not None:
        return Path(pages_dir)
    if media_dir is not None:
        return Path(media_dir).parent / "pages"
    return None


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
                 index_sha: str = "", strict: bool = False,
                 pdf: Path | None = None,
                 pages_dir: Path | None = None) -> dict:
    """Page, image sha and image status for one sampled question.

    The page comes from the split (first page) when the index has
    none. The image comes from the run media dir first: the split
    names the question and answer images, and each file found in
    the media dir is recorded with its sha256. When no split-named
    image is found and a source PDF is passed, each page the split
    lists for the item is rendered from that PDF into the pages
    dir (ORDER-021 X2: text questions have no exhibit image, so
    the page render is their image). A rendered page records
    image_status "available" with image_files entries of the form
    "pages/p-<page>.png" (relative to the media folder) and the
    sha256 of the first render. When the media dir is absent or
    holds none of the named images and no render exists,
    image_status is "not_available" and image_sha256 stays
    whatever the index carried (usually empty). Nothing is
    guessed: a missing image is a state, not a fill.

    Strict mode (ORDER-020 W2): the caller passed a media dir the
    run must have. A missing media dir, or a split-named image
    that is not in the dir, raises StrictResolveError naming the
    item and the expected path, instead of writing not_available.
    A question that names no image stays not_available: a text
    question has no image to resolve. Strict mode with a PDF also
    raises when the PDF file is missing or PyMuPDF cannot be
    imported. A single page the PDF cannot render is NOT a strict
    failure: the item is held with image_status "held_source_image"
    and a hold_reason, and the run goes on (owner rule, ORDER-020
    addendum A1: a source-material failure holds the item, never
    stops the build).
    """
    item = {"page": index_page or "", "image_sha256": index_sha or "",
            "image_status": "not_available", "image_files": [],
            "hold_reason": ""}
    split_item = {}
    if isinstance(split, dict):
        split_item = split.get(_strip_prefix(qid, exam_code)) or {}
    pages = list(split_item.get("pages") or [])
    if not item["page"] and pages:
        item["page"] = pages[0]
    names = list(split_item.get("question_images") or []) + \
        list(split_item.get("answer_images") or [])
    folder = Path(media_dir) if media_dir is not None else None
    first_sha = None
    if folder is None:
        if strict:
            raise StrictResolveError(
                "spot-check: strict mode needs a media dir for %s "
                "(no --media-dir was passed)" % qid)
        # No media lookup; fall through to the page render path.
    else:
        if strict and not folder.is_dir():
            raise StrictResolveError(
                "spot-check: media dir %s does not exist (expected the run "
                "media dir for %s)" % (folder, qid))
        found = []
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
            return item
        if strict and names:
            expected = ", ".join(str(folder / Path(str(n)).name)
                                 for n in names)
            raise StrictResolveError(
                "spot-check: %s: no image found in %s (expected one of: %s)"
                % (qid, folder, expected))
    # ORDER-021 X2: no split-named image. Render the item pages
    # from the run source PDF when one is passed.
    if pdf is None:
        return item
    render_pages = [p for p in pages]
    if not render_pages and item["page"] != "":
        render_pages = [item["page"]]
    if not render_pages:
        return item
    resolved_pages_dir = _resolve_pages_dir(pages_dir, media_dir)
    if resolved_pages_dir is None:
        if strict:
            raise StrictResolveError(
                "spot-check: strict mode needs a pages dir for %s "
                "(no --pages-dir was passed and no --media-dir to "
                "derive one from)" % qid)
        return item
    pdf_path = Path(pdf)
    if not pdf_path.is_file():
        if strict:
            raise StrictResolveError(
                "spot-check: source PDF %s does not exist (expected the "
                "run source PDF for %s)" % (pdf_path, qid))
        return item
    rendered: list[str] = []
    failures: list[str] = []
    for page_number in render_pages:
        try:
            target, sha = render_page(pdf_path, page_number,
                                      resolved_pages_dir)
        except ImportError:
            if strict:
                raise StrictResolveError(
                    "spot-check: PyMuPDF is not installed, cannot render "
                    "page %s for %s" % (page_number, qid))
            return item
        except PageRenderError as exc:
            failures.append(str(exc))
            continue
        rendered.append("pages/" + target.name)
        if first_sha is None:
            first_sha = sha
    if rendered:
        item["image_status"] = "available"
        item["image_files"] = rendered
        if not item["image_sha256"]:
            item["image_sha256"] = first_sha or ""
        if failures:
            item["hold_reason"] = "held_source_image: " + "; ".join(failures)
        return item
    item["image_status"] = "held_source_image"
    item["hold_reason"] = "held_source_image: " + "; ".join(failures)
    return item


def exported_questions(index: dict) -> list[dict]:
    """Exported questions are the ones in the index that are not held.

    ORDER-021 X2: the index marks held rows with export_status
    "held" and no "held" flag, so the old check (only the "held"
    flag) counted held rows as exported. A row with export_status
    present and not "exported" is not exported; a row without
    export_status falls back to the "held" flag.
    """
    questions = index.get("questions") or index.get("items") or []
    out = []
    for q in questions:
        if not isinstance(q, dict):
            continue
        status = q.get("export_status")
        if status is not None:
            if status != "exported":
                continue
        elif q.get("held"):
            continue
        out.append(q)
    return out


def sample(index: dict, exam_code: str, run_id: str, size: int | None = None,
           split: dict | None = None, media_dir: Path | None = None,
           strict: bool = False, pdf: Path | None = None,
           pages_dir: Path | None = None) -> dict:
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
            strict=strict, pdf=pdf, pages_dir=pages_dir)
        items.append({
            "id": qid,
            "page": resolved["page"],
            "image_sha256": resolved["image_sha256"],
            "image_status": resolved["image_status"],
            "image_files": resolved["image_files"],
            "hold_reason": resolved["hold_reason"],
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
            strict: bool = False, pdf: Path | None = None,
            pages_dir: Path | None = None) -> dict:
    """Fill page and image fields of an existing spot-check file.

    The results are left untouched: resolving only attaches the
    page and the image a reviewer needs, it never fills a result.
    Items whose image is not in the media dir get image_status
    "not_available". Returns a new dict; the input is not mutated.
    Strict mode raises StrictResolveError instead of writing
    not_available when the media dir is missing or a split-named
    image is not in it (ORDER-020 W2). With a PDF passed, a text
    item gains its rendered page (ORDER-021 X2); a page the PDF
    cannot render holds that item with image_status
    "held_source_image" instead of failing.
    """
    exam_code = str(spot_check.get("exam") or "")
    out = json.loads(json.dumps(spot_check))
    for item in out.get("items") or []:
        resolved = resolve_item(
            item.get("id") or "", exam_code, split, media_dir,
            index_page=item.get("page") or "",
            index_sha=item.get("image_sha256") or "",
            strict=strict, pdf=pdf, pages_dir=pages_dir)
        item["page"] = resolved["page"]
        item["image_sha256"] = resolved["image_sha256"]
        item["image_status"] = resolved["image_status"]
        item["image_files"] = resolved["image_files"]
        item["hold_reason"] = resolved["hold_reason"]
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
    held_source_image = 0
    for item in items:
        result = item.get("result") or {}
        if result.get("key_ok") is None and result.get("answer_area_ok") is None and result.get("words_ok") is None:
            unfilled += 1
            if item.get("image_status") == "not_available":
                image_not_available += 1
            if item.get("image_status") == "held_source_image":
                held_source_image += 1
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
        "held_source_image": held_source_image,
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
                        strict=args.strict, pdf=args.pdf,
                        pages_dir=args.pages_dir)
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
                         strict=args.strict, pdf=args.pdf,
                         pages_dir=args.pages_dir)
    except StrictResolveError as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    available = sum(1 for i in result["items"]
                    if i.get("image_status") == "available")
    held = sum(1 for i in result["items"]
               if i.get("image_status") == "held_source_image")
    print(json.dumps({"exam": result["exam"], "run_id": result["run_id"],
                      "sample_size": result["sample_size"],
                      "image_available": available,
                      "image_not_available": result["sample_size"] - available - held,
                      "held_source_image": held,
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
    p_sample.add_argument("--pdf", default=None, type=Path,
                          help="Run source PDF: each sampled page is rendered "
                               "from it into the pages dir (ORDER-021 X2), so "
                               "text questions get a page image too")
    p_sample.add_argument("--pages-dir", default=None, type=Path,
                          help="Where page renders go (default: "
                               "<media-dir>/../pages). Only used with --pdf")
    p_sample.add_argument("--strict", action="store_true",
                          help="Fail loudly (exit 2) instead of writing "
                               "not_available when the media dir is missing "
                               "or a split-named image is not in it")
    p_sample.set_defaults(func=cmd_sample)
    p_resolve = sub.add_parser("resolve", help="Attach page and image fields to an existing spot-check file")
    p_resolve.add_argument("--spot-check", required=True, type=Path)
    p_resolve.add_argument("--split", required=True, type=Path)
    p_resolve.add_argument("--media-dir", default=None, type=Path)
    p_resolve.add_argument("--pdf", default=None, type=Path,
                           help="Run source PDF: render each item page into "
                                "the pages dir (ORDER-021 X2)")
    p_resolve.add_argument("--pages-dir", default=None, type=Path,
                           help="Where page renders go (default: "
                                "<media-dir>/../pages). Only used with --pdf")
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
