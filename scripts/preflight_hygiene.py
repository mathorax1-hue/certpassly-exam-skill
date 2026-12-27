#!/usr/bin/env python3
"""Deterministic Phase 1 PDF extraction, media restoration and structural checks."""
from __future__ import annotations

import argparse
from collections import defaultdict
import io
import json
import os
from pathlib import Path
import re
import shutil
import subprocess
import sys
import tempfile

sys.path.insert(0, str(Path(__file__).resolve().parent))
from automation_common import child_env, ident, load, new_dir, policy_reason, safe_code, sha, write


def run_tool(args, timeout=120):
    if not shutil.which(args[0]):
        raise ValueError("required PDF tool unavailable: " + args[0])
    p = subprocess.run(args, capture_output=True, timeout=timeout, env=child_env())
    if p.returncode:
        raise ValueError(f"{args[0]} failed with exit code {p.returncode}")
    return p.stdout


def image_ok(data):
    from PIL import Image
    try:
        with Image.open(io.BytesIO(data)) as im:
            im.verify()
        with Image.open(io.BytesIO(data)) as im:
            im.load()
            return im.width > 0 and im.height > 0
    except Exception:
        return False


def extract_pdf(pdf, output, expected=None):
    """Extract text, embedded images and vector-diagram pages into a private directory."""
    import pymupdf
    pdf = Path(pdf)
    if pdf.is_symlink() or not pdf.is_file():
        raise ValueError("PDF must be a regular file")
    data = pdf.read_bytes()
    digest = sha(data)
    if expected and digest != expected:
        raise ValueError("PDF hash mismatch")
    if not data.startswith(b"%PDF-"):
        raise ValueError("invalid PDF")
    out = new_dir(output)
    text = run_tool(["pdftotext", "-layout", "-enc", "UTF-8", str(pdf), "-"])
    write(out / "text.txt", text)
    pages = text.decode("utf-8").split("\f")
    images = []
    diagrams = []
    with tempfile.TemporaryDirectory(prefix="exam-pdf-media-") as tmp:
        tmp = Path(tmp)
        listing = run_tool(["pdfimages", "-list", str(pdf)]).decode("utf-8", errors="replace")
        rows = []
        for line in listing.splitlines()[2:]:
            cols = line.split()
            if len(cols) >= 3 and cols[0].isdigit() and cols[1].isdigit():
                rows.append({"page": int(cols[0]), "number": int(cols[1]), "type": cols[2]})
        if rows:
            run_tool(["pdfimages", "-png", str(pdf), str(tmp / "image")])
            extracted = sorted(tmp.glob("image-*"))
            if len(extracted) != len(rows):
                raise ValueError("embedded PDF image inventory mismatch")
            for row, path in zip(rows, extracted):
                blob = path.read_bytes()
                if not image_ok(blob):
                    raise ValueError("broken embedded PDF image")
                name = f"embedded-p{row['page']}-{row['number']}-{sha(blob)[:12]}.png"
                write(out / name, blob)
                images.append({**row, "file": name, "sha256": sha(blob), "source_sha256": digest})
        with pymupdf.open(stream=data, filetype="pdf") as doc:
            if doc.needs_pass or not len(doc):
                raise ValueError("encrypted or empty PDF")
            for i, page in enumerate(doc):
                drawings = page.get_drawings()
                # Ignore isolated rules; retain pages with a meaningful vector drawing.
                if len(drawings) >= 3:
                    prefix = tmp / f"diagram-{i + 1}"
                    run_tool(["pdftoppm", "-png", "-r", "120", "-f", str(i + 1), "-l", str(i + 1),
                              "-singlefile", str(pdf), str(prefix)])
                    blob = prefix.with_suffix(".png").read_bytes()
                    if not image_ok(blob):
                        raise ValueError("broken rendered PDF diagram")
                    name = f"diagram-p{i + 1}-{sha(blob)[:12]}.png"
                    write(out / name, blob)
                    diagrams.append({"page": i + 1, "file": name, "sha256": sha(blob),
                                     "source_sha256": digest, "vector_paths": len(drawings)})
            count = len(doc)
    result = {"schema": "pdf-extraction-v1", "source_sha256": digest, "pages": count,
              "text_sha256": sha(text), "text_pages": sum(bool(p.strip()) for p in pages),
              "images": images, "diagrams": diagrams}
    write(out / "extraction.json", result)
    return result


def structural_errors(q):
    import fleet_recovery as fr
    import question_reuse as qr
    errors = []
    learner = q.get("learner")
    if not isinstance(learner, dict):
        return ["learner_content_missing"]
    stem = fr.flat(learner.get("stem", []))
    if not stem.strip():
        errors.append("empty_stem")
    kind = q.get("type")
    if kind not in qr.CHOICE_TYPES:
        errors.append("unsupported_question_type")
        return errors
    choices = learner.get("choices")
    if not isinstance(choices, list) or not 2 <= len(choices) <= 12:
        errors.append("invalid_option_count")
        return errors
    values = [qr.normalize(fr.flat(c)) for c in choices]
    if any(not v for v in values):
        errors.append("empty_option")
    if len(set(values)) != len(values):
        errors.append("duplicate_options")
    if kind == "true_false" and len(choices) != 2:
        errors.append("invalid_true_false_options")
    answer = q.get("answer", {}).get("answer_key") if isinstance(q.get("answer"), dict) else None
    if (not isinstance(answer, list) or not answer
            or any(type(i) is not int or not 0 <= i < len(choices) for i in answer)
            or len(set(answer)) != len(answer)):
        errors.append("invalid_answer_key")
    elif kind in ("single_choice", "true_false") and len(answer) != 1:
        errors.append("single_answer_count_mismatch")
    elif kind == "multiple_select" and len(answer) < 2:
        errors.append("multiple_answer_count_mismatch")
    return errors


def discover_backup(root, code, draft, aliases=()):
    """Find a hash-bound backup containing every original media file for this exam."""
    if not root:
        return None
    import signed_exam_package as sp
    root = Path(root)
    if root.is_symlink() or not root.is_dir():
        raise ValueError("media backup root must be a regular directory")
    names = sorted({n for q in draft["questions"] for n in sp.original_names(code, q)})
    if not names:
        return None
    candidates = [code] + [c for c in aliases if c != code]
    for source in candidates:
        manifest = root / safe_code(source) / "manifest.json"
        if not manifest.is_file() or manifest.is_symlink():
            continue
        backup = {"root": str(root), "exam_code": code, "source_code": source,
                  "manifest_sha256": sha(manifest.read_bytes())}
        try:
            for name in names:
                _, _, data = sp.restore_original(code, name, backup)
                if not image_ok(data):
                    raise ValueError("broken backup image")
            return backup
        except (OSError, ValueError, KeyError, TypeError):
            continue
    return None


def check_exam(code, directory, media_backup=None):
    import automated_builder as ab
    import fleet_recovery as fr
    import question_reuse as qr
    import question_triage as qt
    import signed_exam_package as sp

    code = safe_code(code)
    reason = policy_reason(code)
    if reason:
        raise ValueError(reason)
    directory = Path(directory)
    receipt = ab.read_recovery(directory / "phase1")
    if receipt["exam_code"] != code:
        raise ValueError("phase 1 exam mismatch")
    draft = load(directory / "phase1/private-draft.site-format.v2.json")
    findings, blocking = [], []
    quarantine = {}
    sources = []

    for i, source in enumerate(receipt["sources"]):
        headers = source.get("headers", {})
        reason = policy_reason(*headers.get("exam code", []), *headers.get("exam name", []))
        if reason:
            raise ValueError(reason)
        pdf = directory / "phase1/backup" / f"source-{i + 1}.pdf"
        extracted = extract_pdf(pdf, directory / "hygiene" / f"source-{i + 1}", source["sha256"])
        sources.append(extracted)

    images = qt.source_images(directory, code)
    restored = []
    for key, media in sorted(images.items()):
        for n, im in enumerate(media, 1):
            if not image_ok(im["data"]):
                blocking.append("broken_source_image:" + key)
                continue
            name = f"{sha(key.encode())[:16]}-{n}-{im['sha256'][:12]}.png"
            write(directory / "hygiene/questions" / name, im["data"])
            restored.append({"question_key": key, "file": "hygiene/questions/" + name,
                             **{k: im[k] for k in ("sha256", "source_sha256", "page", "bbox")}})

    stems = defaultdict(list)
    seen_keys = set()
    for q in draft["questions"]:
        key = q["question_key"]
        if key in seen_keys:
            blocking.append("duplicate_question_key:" + key)
        seen_keys.add(key)
        errors = structural_errors(q)
        stems[qr.normalize(fr.flat(q.get("learner", {}).get("stem", [])))].append(q)
        try:
            names = list(sp.original_names(code, q))
        except ValueError as e:
            names = []
            errors.append("invalid_media_reference")
            blocking.append("invalid_media_reference:" + key)
        for name in names:
            if media_backup:
                try:
                    _, _, data = sp.restore_original(code, name, media_backup)
                    if not image_ok(data):
                        raise ValueError("broken image")
                    target = directory / "hygiene/original-media" / name
                    if not target.exists():
                        write(target, data)
                    restored.append({"question_key": key, "file": str(target.relative_to(directory)),
                                     "sha256": sha(data), "kind": "original_backup"})
                except (OSError, ValueError, KeyError, TypeError):
                    errors.append("broken_or_missing_original_image")
                    blocking.append("broken_or_missing_original_image:" + key)
            else:
                errors.append("original_image_backup_missing")
                blocking.append("original_image_backup_missing:" + key)
        if qt.needs_visual(q) and not q.get("learner", {}).get("media") and not images.get(key):
            errors.append("referenced_visual_missing")
        if errors:
            findings.append({"question_key": key, "kind": "structural", "errors": sorted(set(errors))})
            quarantine[key] = "; ".join(sorted(set(errors)))

    duplicates = []
    for stem, rows in stems.items():
        if len(rows) < 2:
            continue
        hashes = {qr.question_hash(q) for q in rows}
        kind = "exact_duplicate" if len(hashes) == 1 else "duplicate_stem_different_content"
        duplicates.append({"kind": kind, "question_keys": [q["question_key"] for q in rows]})
        findings.append({"kind": kind, "question_keys": [q["question_key"] for q in rows]})
    conflicts, _ = qr.conflict_hashes({code: draft})
    for q in draft["questions"]:
        if qr.question_hash(q) in conflicts:
            quarantine[q["question_key"]] = "conflicting_answers"

    return {"schema": "preflight-hygiene-v1", "exam_code": code,
            "status": "held" if blocking else "pass", "blocking": sorted(set(blocking)),
            "questions": len(draft["questions"]), "sources": sources,
            "restored_media": restored, "duplicates": duplicates,
            "findings": findings, "quarantine": quarantine}


def detect_swaps(job):
    """Detect mismatched or exchanged PDFs across a job without changing source files."""
    import smart_intake
    import automated_builder as ab
    import canonical_aliases as ca

    rows = []
    for spec in job["exams"]:
        code = safe_code(spec["exam_code"])
        reason = policy_reason(code)
        if reason:
            rows.append({"exam_code": code, "status": "excluded", "findings": [{"kind": reason}]})
            continue
        try:
            cached = ab.previous_pages(spec["previous_recovery"], code) if spec.get("previous_recovery") else None
            alias = load(spec["identity_alias"]) if spec.get("identity_alias") else None
            result = smart_intake.check(spec["manifest"], spec["source_dir"],
                                        catalog=[s["exam_code"] for s in job["exams"]],
                                        cached=cached, alias=alias)
            for source in result["sources"]:
                h = source["headers"]
                reason = policy_reason(*h.get("exam code", []), *h.get("exam name", []))
                if reason:
                    result["status"] = "held"
                    result["findings"].append({"kind": "policy_hold", "reason": reason})
            rows.append(result)
        except (OSError, ValueError, KeyError, TypeError) as e:
            rows.append({"exam_code": code, "status": "held",
                         "findings": [{"kind": "intake_error", "reason": str(e)}]})

    by_code = {r["exam_code"]: r for r in rows}

    def matches(source, target):
        h = source.get("headers", {})
        codes = {ident(c) for c in h.get("exam code", [])}
        names = {ca.normalize_title(n) for n in h.get("exam name", [])}
        if ident(target) in codes:
            return True
        target_row = by_code[target]
        # The target's own filename is not trusted as proof; compare declared identifiers.
        return False

    for row in rows:
        if row["status"] != "held":
            continue
        for source in row.get("sources", []):
            for other in rows:
                if other["exam_code"] == row["exam_code"]:
                    continue
                if matches(source, other["exam_code"]):
                    reverse = any(matches(s, row["exam_code"]) for s in other.get("sources", []))
                    row["findings"].append({
                        "kind": "swapped_pdf" if reverse else "pdf_belongs_to_another_exam",
                        "source": source["name"], "source_sha256": source["sha256"],
                        "matching_exam": other["exam_code"]})
    return {"schema": "batch-intake-check-v1", "exams": rows}


def main(argv=None):
    os.umask(0o077)
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="action", required=True)
    a = sub.add_parser("check-job")
    a.add_argument("--job", required=True)
    a.add_argument("--output", required=True)
    b = sub.add_parser("extract")
    b.add_argument("--pdf", required=True)
    b.add_argument("--output", required=True)
    args = ap.parse_args(argv)
    try:
        if args.action == "check-job":
            result = detect_swaps(load(args.job))
            write(args.output, result)
            return 0 if all(r["status"] == "pass" for r in result["exams"]) else 2
        result = extract_pdf(args.pdf, args.output)
        print(json.dumps({"pages": result["pages"], "images": len(result["images"]),
                          "diagrams": len(result["diagrams"])}))
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as e:
        print(json.dumps({"status": "held", "error": str(e)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
