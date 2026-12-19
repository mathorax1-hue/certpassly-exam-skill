#!/usr/bin/env python3
"""Offline, private PDF evidence intake and optional layout-specific review staging."""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import csv
from hashlib import sha256
import io
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import tempfile
import unicodedata

ROOT = Path(__file__).resolve().parents[1]
SCHEMA = ROOT / "docs/musi/site-types/04ff67b84/question.schema.json"
SCHEMA_SHA = "a946be9df045ee5c335b56a91723c81dfd10242d06af4f70436d2cbde2d8c55d"
ORDINAL = re.compile(r"[1-9]|[1-4][0-9]|50")
INLINE_ORDINAL = re.compile(r"([1-9]|[1-4][0-9]|50)\. (.+)")
SCREEN_ORDINAL = re.compile(r"(\d{1,2}) out of 50", re.I)
CONTEXT = re.compile(
    r"(?i)\b(?:control panel|base case|workbook|case study|assumptions (?:listed|provided)|"
    r"information (?:above|below)|exhibit|(?:chart|graph|table|model|shown) (?:above|below)|"
    r"(?:worst|best) case drivers)\b"
)
SCREEN_CHROME = {"Return to Questions", "Scroll down for more", "Submit", "Review Later", "Exit Exam"}
MAX_PDF_BYTES = 128 * 1024 * 1024


def digest(data: bytes) -> str:
    return sha256(data).hexdigest()


def payload(data) -> bytes:
    return (json.dumps(data, ensure_ascii=False, sort_keys=True, indent=2, allow_nan=False) + "\n").encode()


def clean(s: str) -> str:
    return " ".join(unicodedata.normalize("NFC", s).split())


def atomic_bytes(path: Path, b: bytes, *, replace=False) -> str:
    with tempfile.NamedTemporaryFile(dir=path.parent, delete=False) as fd:
        fd.write(b)
        fd.flush()
        os.fsync(fd.fileno())
        temp = Path(fd.name)
    try:
        if replace:
            os.replace(temp, path)
        else:
            os.link(temp, path)
    finally:
        temp.unlink(missing_ok=True)
    if path.read_bytes() != b:
        raise ValueError("saved bytes differ")
    return digest(b)


def atomic_json(path: Path, data, *, replace=False) -> str:
    return atomic_bytes(path, payload(data), replace=replace)


def private_dir(p: Path) -> None:
    if not p.is_dir() or p.is_symlink() or p.stat().st_uid != os.geteuid() or p.stat().st_mode & 0o077:
        raise ValueError("private directory must be owner-only and not a symlink")


def verify_sources(manifest: Path, source: Path):
    m = json.loads(manifest.read_text())
    rows = m.get("pdf_files", [])
    if not isinstance(rows, list) or not 1 <= len(rows) <= 64:
        raise ValueError("invalid PDF manifest")
    seen = set()
    for row in rows:
        name, h, size = row["name"], row["sha256"], row["bytes"]
        if (not isinstance(name, str) or not name.lower().endswith(".pdf")
                or name in seen or Path(name).name != name or "\\" in name
                or not isinstance(h, str) or not re.fullmatch(r"[a-f0-9]{64}", h)
                or type(size) is not int or not 0 < size <= MAX_PDF_BYTES):
            raise ValueError("invalid PDF entry")
        seen.add(name)
        path = source / name
        fd = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        with os.fdopen(fd, "rb") as f:
            st = os.fstat(f.fileno())
            if not stat.S_ISREG(st.st_mode) or st.st_size != size:
                raise ValueError("file type or PDF byte count differs")
            b = f.read(size + 1)
        if len(b) != size or digest(b) != h:
            raise ValueError("PDF hash or byte count differs")
        yield m, name, h, b


def ocr_version(mode: str) -> str:
    if mode == "off":
        return "disabled"
    out = subprocess.run(["tesseract", "--version"], capture_output=True, check=True, timeout=10)
    return out.stdout.decode().splitlines()[0]


def read_page(args):
    import pymupdf as fitz

    b, n, cfg, asset_dir = args
    with fitz.open(stream=b, filetype="pdf") as doc:
        p = doc[n]
        rows = []
        for block in p.get_text("dict", flags=fitz.TEXTFLAGS_TEXT)["blocks"]:
            for line in block.get("lines", ()):
                s = clean("".join(t["text"] for t in line["spans"]))
                if s:
                    rows.append([n + 1, [round(v, 3) for v in line["bbox"]], s])
        rows.sort(key=lambda line: (round(line[1][1], 1), line[1][0]))
        media = [{"bbox": list(im["bbox"]), "pixel_fingerprint": im["digest"].hex(),
                  "width": im["width"], "height": im["height"]}
                 for im in p.get_image_info(hashes=True)]
        if cfg["save_image_crops"]:
            for im in media:
                rect = fitz.Rect(im["bbox"]) & p.rect
                if rect.width < 32 or rect.height < 24 or im["width"] < 100 or im["height"] < 60:
                    continue
                if rect.get_area() * (cfg["dpi"] / 72)**2 > 25_000_000:
                    raise ValueError("image crop exceeds raster budget")
                data = p.get_pixmap(clip=rect, dpi=cfg["dpi"], alpha=False).tobytes("png")
                name = digest(data) + ".png"
                atomic_bytes(asset_dir / name, data, replace=True)
                im["crop_sha256"] = name[:-4]
                im["crop_bbox"] = list(rect)
        ocr = None
        raster = None
        if cfg["ocr"] == "all" or cfg["ocr"] == "missing" and (media or sum(len(t[2]) for t in rows) < 50):
            w = p.rect.width * cfg["dpi"] / 72
            h = p.rect.height * cfg["dpi"] / 72
            if w * h > 25_000_000 or min(w, h) <= 0:
                raise ValueError("page exceeds raster budget")
            px = p.get_pixmap(dpi=cfg["dpi"], colorspace=fitz.csGRAY, alpha=False)
            png = px.tobytes("png")
            raster = digest(png)
            out = subprocess.run(
                ["tesseract", "stdin", "stdout", "-l", cfg["language"], "--psm", "11", "tsv"],
                input=png, capture_output=True, env={**os.environ, "OMP_THREAD_LIMIT": "1"},
                check=True, timeout=90,
            )
            ocr = []
            scale = 72 / cfg["dpi"]
            for t in csv.DictReader(io.StringIO(out.stdout.decode()), delimiter="\t", quoting=csv.QUOTE_NONE):
                if t["level"] != "5" or not t.get("text"):
                    continue
                x, y, w, h = (int(t[k]) for k in ("left", "top", "width", "height"))
                ocr.append({"text": t["text"], "confidence": float(t["conf"]),
                            "bbox": [round(v * scale, 3) for v in (x, y, x + w, y + h)]})
        return {"page": n + 1, "width": p.rect.width, "height": p.rect.height,
                "native": rows, "images": media, "ocr": ocr, "render_sha256": raster}


def init_scan_worker(b, sig, asset_dir):
    global _scan_worker_inputs
    _scan_worker_inputs = (b, sig, asset_dir)


def read_worker_page(n):
    b, cfg, dest = _scan_worker_inputs
    return read_page((b, n, cfg, dest))


def scan(name, h, b, cache: Path, asset_dir: Path, settings: dict, workers: int):
    import pymupdf as fitz

    # Include the reader implementation, engine, input bytes and extraction settings.
    # Output/profile choices do not invalidate reusable page extraction.
    sig = {**settings, "pdf_sha256": h, "pymupdf": fitz.VersionBind,
           "reader_sha256": digest(Path(__file__).read_bytes())}
    key = digest(payload(sig))
    p = cache / (key + ".json")
    if p.exists():
        if p.is_symlink() or p.stat().st_mode & 0o077:
            raise ValueError("unsafe cache entry")
        wrapper = json.loads(p.read_bytes())
        cached = wrapper["record"]
        if wrapper["sha256"] != digest(payload(cached)) or cached["config"] != sig:
            raise ValueError("cache checksum or identity mismatch")
        pages = cached["pages"]
        if [r["page"] for r in pages] != list(range(1, cached["page_count"] + 1)):
            raise ValueError("cache page sequence mismatch")
        for h_crop in {i["crop_sha256"] for pg in pages for i in pg["images"] if "crop_sha256" in i}:
            if not re.fullmatch(r"[a-f0-9]{64}", h_crop):
                raise ValueError("invalid image crop digest")
            asset = asset_dir / (h_crop + ".png")
            if asset.is_symlink() or asset.stat().st_mode & 0o077 or digest(asset.read_bytes()) != h_crop:
                raise ValueError("cached image crop failed verification")
        return {"name": name, "sha256": h, "pages": pages}, True
    with fitz.open(stream=b, filetype="pdf") as doc:
        count = len(doc)
        if doc.needs_pass or not 1 <= count <= 1600:
            raise ValueError("encrypted PDF or invalid page count")
    if workers == 1:
        pages = [read_page((b, n, sig, asset_dir)) for n in range(count)]
    else:
        # PyMuPDF calls are isolated in worker processes; threads are not safe.
        from concurrent.futures import ProcessPoolExecutor
        with ProcessPoolExecutor(max_workers=workers, initializer=init_scan_worker,
                                 initargs=(b, sig, asset_dir)) as pool:
            pages = list(pool.map(read_worker_page, range(count)))
    rec = {"config": sig, "page_count": count, "pages": pages}
    atomic_json(p, {"record": rec, "sha256": digest(payload(rec))}, replace=True)
    return {"name": name, "sha256": h, "pages": pages}, False


def spans(rows):
    return [{"page": p, "bbox": box} for p, box, _ in rows]


def windows(rows, markers):
    for (i, n), (end, _) in zip(markers, markers[1:] + [(len(rows), None)]):
        yield n, rows[i + 1:end]


def choice(file, number, stems, options, route, complete, interaction):
    return {"file": file["name"], "source_sha256": file["sha256"], "ordinal": number,
            "stem": clean(" ".join(line[2] for line in stems)), "options": [line[2] for line in options],
            "stem_spans": spans(stems), "option_spans": spans(options),
            "route": route, "complete": complete, "interaction": interaction}


def cfi_sections(file):
    rows = [line for p in file["pages"] for line in p["native"]]
    cut = next((i for i, r in enumerate(rows) if r[2] == "Scores By Category"), None)
    if cut is None or not any(r[2] == "Correct Answer" for r in rows[cut:]):
        return [], []
    rr, markers = [], []
    for p, box, s in rows[:cut]:
        if 375 < box[0] < 410 and ORDINAL.fullmatch(s):
            markers.append((len(rr), int(s)))
            rr.append([p, box, s])
            continue
        m = INLINE_ORDINAL.fullmatch(s)
        if box[0] < 105 and m:
            markers.append((len(rr), int(m[1])))
            rr.append([p, box, ""])
            s = m[2]
        rr.append([p, box, s])
    choices = []
    for num, w in windows(rr, markers):
        idx = [i for i, t in enumerate(w) if t[2] == "Review Later"]
        st, opt = (w[:idx[0]], w[idx[0] + 1:]) if len(idx) == 1 else ([], [])
        complete = bool(st and len(opt) == 4 and all(76 <= t[1][0] < 110 for t in opt))
        interaction = "multiple_selection_or_unknown" if asks_many(" ".join(x[2] for x in st)) else "single_choice_candidate"
        choices.append(choice(file, num, st, opt, "printed_choice_feedback", complete, interaction))
    f = rows[cut:]
    marks = [(i, int(s)) for i, (_, box, s) in enumerate(f) if 375 < box[0] < 410 and ORDINAL.fullmatch(s)]
    keys = []
    for num, w in windows(f, marks):
        txt = [r[2] for r in w]
        if txt.count("Your Answer") != 1 or txt.count("Correct Answer") != 1:
            continue
        y, k = txt.index("Your Answer"), txt.index("Correct Answer")
        if not (y > 0 and k == y + 2 and k + 2 < len(w) and txt[k + 2] == "Explanation"):
            continue
        keys.append({"file": file["name"], "source_sha256": file["sha256"], "ordinal": num,
                     "stem": clean(" ".join(txt[:y])), "key": txt[k + 1],
                     "stem_spans": spans(w[:y]), "key_spans": spans([w[k + 1]])})
    return choices, keys


def asks_many(s: str) -> bool:
    return bool(re.search(r"(?i)\b(?:select all|choose all|pick all|(?:select|pick|choose) (?:two|three|four|[2-9]))\b", s))


def screen_markers(page):
    out = []
    for i, (_, box, s) in enumerate(page["native"]):
        m = SCREEN_ORDINAL.fullmatch(s)
        if m and 175 < box[0] < 215 and 1 <= int(m[1]) <= 50:
            out.append((i, int(m[1])))
    return out


def screen_option(line) -> bool:
    return 215 < line[1][0] < 231 and line[2] not in SCREEN_CHROME


def leading_continuation(page, following, nth, stem, opts, chunk):
    """Conservative positive profile: continuation below fold into next numbered card."""
    if (not following or not stem or not 1 <= len(opts) < 4
            or following["page"] != page["page"] + 1 or nth >= 50
            or page["width"] != following["width"] or page["height"] != following["height"]
            or opts[-1][1][1] < page["height"] * .78 or asks_many(" ".join(t[2] for t in stem))):
        return []
    markers = screen_markers(following)
    if not markers or markers[0][1] != nth + 1:
        return []
    prefix = [t for t in following["native"][:markers[0][0]] if t[2] not in SCREEN_CHROME]
    if (len(prefix) + len(opts) != 4 or not prefix or prefix[0][1][1] > following["height"] * .14
            or not all(screen_option(t) for t in prefix)):
        return []
    known = {id(t) for t in stem + opts}
    if any(id(t) not in known and t[2] not in SCREEN_CHROME for t in chunk):
        return []
    if not all(abs(t[1][0] - opts[0][1][0]) < 1.5 for t in prefix):
        return []
    # No position-only splice when vertical row rhythm changes across the fold.
    if any(not 37 <= b[1][1] - a[1][1] <= 49 for a,b in zip(prefix, prefix[1:])):
        return []
    return prefix


def cfi_screens(file):
    out = []
    pages = file["pages"]
    for j, p in enumerate(pages):
        rr = p["native"]
        marks = screen_markers(p)
        for (start,num), (end,_) in zip(marks, marks[1:] + [(len(rr), None)]):
            w = rr[start + 1:end]
            st = [t for t in w if 202 < t[1][0] < 214 and t[2] not in SCREEN_CHROME]
            opt = [t for t in w if screen_option(t)]
            many = asks_many(" ".join(t[2] for t in st))
            route = "screen_same_page"
            if end == len(rr) and not many:
                more = leading_continuation(p, pages[j+1] if j+1 < len(pages) else None, num, st, opt, w)
                if more:
                    opt += more
                    route = "screen_cross_page"
            complete = bool(st and len(opt) == 4
                            and max(t[1][1] for t in st) < opt[0][1][1])
            out.append(choice(file, num, st, opt, route, complete,
                              "multiple_selection_or_unknown" if many else "single_choice_candidate"))
    return out


def link(choices, keys):
    by = defaultdict(list)
    for k in keys:
        by[k["stem"]].append(k)
    ledger = []
    drafts = []
    for c in choices:
        possible = by[c["stem"]]
        options = c["options"]
        values = {k["key"] for k in possible}
        matching = [i for i, s in enumerate(options) if s in values]
        if c["interaction"] != "single_choice_candidate":
            code = "interaction_needs_review"
        elif not c["complete"] or len(set(options)) != len(options):
            code = "choices_or_stem_incomplete"
        elif not possible:
            code = "no_exact_explicit_feedback"
        elif len(values) != 1:
            code = "conflicting_explicit_feedback"
        elif len(matching) != 1:
            code = "feedback_not_unique_displayed_choice"
        else:
            code = "private_review_draft"
        identity = [c["source_sha256"], c["stem_spans"], c["option_spans"]]
        review_id = "pdf-review-" + digest(payload(identity))[:32] if c["stem_spans"] else None
        # Layout candidates are not a corpus identity or proof of a full exam.
        entry = {"review_id": review_id, "choice": c, "feedback": possible,
                 "disposition": code, "context_flag": bool(CONTEXT.search(c["stem"])),
                 "scoring_excluded": True, "reviewer_needed": True}
        ledger.append(entry)
        if code == "private_review_draft":
            drafts.append((entry, matching[0]))
    return ledger, drafts


def site_doc(exam_code, drafts):
    def rich(s):
        return [{"type":"paragraph", "content":[{"text":s}]}]
    out = []
    for entry, index in drafts:
        c = entry["choice"]
        out.append({
            "question_key": entry["review_id"], "version": 1, "type": "single_choice",
            "domain": "Unassigned",
            "learner": {"stem": rich(c["stem"]), "choices": [rich(s) for s in c["options"]]},
            "answer": {"answer_key": [index], "status": "owner_key", "scoring_excluded": True,
                       "reviewer_needed": True, "source": "Explicit feedback in supplied source; transcription only."},
        })
    if len({q["question_key"] for q in out}) != len(out):
        raise ValueError("non-unique review IDs")
    return {"exam": {"vendor":"CFI", "certification":exam_code, "exam_code":exam_code, "name":exam_code},
            "questions":out}


def run(a):
    private_dir(a.private_root)
    root = a.private_root.resolve()
    if root.is_relative_to(ROOT) or ROOT.is_relative_to(root):
        raise ValueError("use a private workspace outside the builder checkout")
    cache = root / "pdf-evidence-cache"
    cache.mkdir(mode=0o700, exist_ok=True)
    private_dir(cache)
    asset_dir = root / "pdf-evidence-images"
    if a.save_image_crops:
        asset_dir.mkdir(mode=0o700, exist_ok=True)
        private_dir(asset_dir)
    if not re.fullmatch(r"[A-Za-z0-9_-]{1,64}", a.run) or a.run in {cache.name, asset_dir.name}:
        raise ValueError("invalid run label")
    out = root / a.run
    out.mkdir(mode=0o700)
    settings = {"ocr": a.ocr, "dpi": a.dpi, "language": a.language, "ocr_version": ocr_version(a.ocr), "save_image_crops": a.save_image_crops}
    documents, hits, code = [], 0, ""
    for manifest, name, h, b in verify_sources(a.manifest, a.source_dir):
        code = manifest["exam_code"]
        if not isinstance(code, str) or not re.fullmatch(r"[A-Za-z0-9_.-]{1,96}", code):
            raise ValueError("invalid exam identifier")
        doc, cached = scan(name, h, b, cache, asset_dir, settings, a.workers)
        documents.append(doc)
        hits += cached
    options, keys = [], []
    if a.profile == "cfi-feedback":
        for f in documents:
            cs, ks = cfi_sections(f)
            options.extend(cs)
            keys.extend(ks)
            if not ks:
                options.extend(cfi_screens(f))
    ledger, drafts = link(options, keys)
    assets_hash = atomic_json(out / "private-page-evidence.json", documents)
    ledger_hash = atomic_json(out / "private-candidate-ledger.json", ledger)
    site_hash = None
    if drafts:
        from jsonschema import Draft202012Validator
        schema = SCHEMA.read_bytes()
        if digest(schema) != SCHEMA_SHA:
            raise ValueError("unexpected site schema pin")
        v = Draft202012Validator(json.loads(schema))
        data = site_doc(code, drafts)
        v.validate(data)
        stage = out / "DO-NOT-IMPORT.review-only.site-v2.json"
        site_hash = atomic_json(stage, data)
        b = stage.read_bytes()
        v.validate(json.loads(b))
        if digest(b) != site_hash:
            raise ValueError("site draft readback diverged")
    report = {"stage":"phase1_pdf_review_intake", "profile":a.profile, "pdfs":len(documents),
              "pages":sum(len(d["pages"]) for d in documents),
              "ocr_pages":sum(p["ocr"] is not None for d in documents for p in d["pages"]),
              "image_placements":sum(len(p["images"]) for d in documents for p in d["pages"]),
              "image_crop_placements":sum("crop_sha256" in im for d in documents for p in d["pages"] for im in p["images"]),
              "cache_hits":hits, "detected_choice_windows":len(ledger), "explicit_feedback_keys":len(keys),
              "counts":dict(Counter(e["disposition"] for e in ledger)),
              "routes":dict(Counter(e["choice"]["route"] for e, _ in drafts)),
              "page_evidence_sha256":assets_hash,"candidate_ledger_sha256":ledger_hash,
              "site_v2_review_draft_sha256":site_hash,
              "coverage":"detected windows only; full source item reconciliation not established",
              "phase1_pass":False, "importable":False, "promotion":False}
    atomic_json(out / "receipt.json", report)
    return report


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--manifest", type=Path, required=True)
    p.add_argument("--source-dir", type=Path, required=True)
    p.add_argument("--private-root", type=Path, required=True)
    p.add_argument("--run", required=True)
    p.add_argument("--profile", choices=["audit", "cfi-feedback"], default="audit")
    p.add_argument("--ocr", choices=["off", "missing", "all"], default="missing")
    p.add_argument("--dpi", type=int, choices=range(150, 401), default=270, metavar="150..400")
    p.add_argument("--language", choices=["eng", "eng+ara"], default="eng")
    p.add_argument("--save-image-crops", action="store_true", help="Save private evidence crops, not learner media")
    p.add_argument("--workers", type=int, choices=range(1, 9), default=1)
    a = p.parse_args(argv)
    try:
        print(json.dumps(run(a), sort_keys=True))
    except Exception as e:
        # Exceptions from third-party tools may include source content; do not echo them.
        print(json.dumps({"stage":"phase1_pdf_review_intake", "status":"failed", "error_type":type(e).__name__}))
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
