"""Validate private P05/P06 evidence proposals; never execute or admit cards."""
from __future__ import annotations

import json
import math
import os
import stat
import re
import subprocess
import unicodedata

import phase1_pdf_intake as pdf

SCHEMA = pdf.ROOT / "schemas/practical-evidence-review.schema.json"
MIME_SUFFIX = {"text/plain": ".txt", "text/csv": ".csv", "application/pdf": ".pdf",
               "application/vnd.openxmlformats-officedocument.spreadsheetml.sheet": ".xlsx"}
DEPENDENCY = re.compile(r"\b(?:attached|provided|supplied|required|accompanying|prerequisite|exhibit)\b", re.I)


def private_bytes(path, limit):
    flags = os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK
    with os.fdopen(os.open(path, flags), "rb") as f:
        info = os.fstat(f.fileno())
        if not stat.S_ISREG(info.st_mode) or info.st_uid != os.geteuid() or info.st_mode & 0o077 or info.st_size > limit:
            raise ValueError("expected bounded owner-only regular file")
        result = f.read(limit + 1)
    if len(result) > limit:
        raise ValueError("private input exceeds bound")
    return result


def unique_keys(entries):
    result = dict(entries)
    if len(result) != len(entries):
        raise ValueError("duplicate JSON key")
    return result


def saved_json(path, limit=1024 * 1024):
    return json.loads(private_bytes(path, limit), object_pairs_hook=unique_keys)


def exact_crop(data, page, bbox):
    import pymupdf

    if not all(math.isfinite(x) for x in bbox):
        raise ValueError("non-finite crop coordinates")
    with pymupdf.open(stream=data, filetype="pdf") as doc:
        if not 1 <= page <= len(doc):
            raise ValueError("unknown source page")
        p = doc[page - 1]
        rect = pymupdf.Rect(bbox)
        if rect.is_empty or not p.rect.contains(rect) or rect.get_area() * (270 / 72)**2 > 5_000_000:
            raise ValueError("crop outside exact page or above raster budget")
        return p.get_pixmap(clip=rect, dpi=270, alpha=False).tobytes("png")


def normalized(value):
    return " ".join(unicodedata.normalize("NFC", value).split())


def read_crop_ocr(crop):
    result = subprocess.run(["tesseract", "stdin", "stdout", "-l", "eng", "--psm", "11"],
                            input=crop, capture_output=True, check=True, timeout=45)
    return result.stdout.decode("utf-8")


def intersects_private(card, page, bbox):
    marker = card["private_boundary"]
    # Fully within the bounded prompt, never on the heading/solution line.
    start = card["heading"]
    return (marker is None or page < start["page"] or page > marker["page"]
            or page == start["page"] and bbox[1] < start["bbox"][3]
            or page == marker["page"] and bbox[3] > marker["bbox"][1])


def inspect_review(root, packet, packet_digest, sources, spec):
    from jsonschema import Draft202012Validator

    Draft202012Validator(json.loads(SCHEMA.read_bytes())).validate(spec)
    if spec["packet_sha256"] != packet_digest:
        raise ValueError("review bound to another immutable packet")
    assets = root / "practical-evidence-inputs"
    if assets.exists() or assets.is_symlink():
        if assets.is_symlink():
            raise ValueError("symlink evidence directory")
        pdf.private_dir(assets)
    cards = {card["review_id"]: card for card in packet["cards"]}
    if len(cards) != len(packet["cards"]):
        raise ValueError("duplicate packet task identity")
    by_id = {}
    remaining_crop_budget = 32
    for item in spec["tasks"]:
        task_id = item["review_id"]
        if task_id not in cards or task_id in by_id:
            raise ValueError("unknown or repeated task reference")
        card = cards[task_id]
        data = sources[card["source_sha256"]]
        if pdf.digest(data) != card["source_sha256"]:
            raise ValueError("source bytes are not pinned to task")
        issues = set(card["hold_reasons"])
        issues.update(("independent_review_required", "no_release_authority"))
        if not item["scope"] or not item["criteria"]:
            issues.add("rubric_missing")
        if item["rights"] == "not_for_learner_use":
            issues.add("build_separate_original_scenario")
        if any(DEPENDENCY.search(row["text"]) for row in card["prompt_lines"]) and not item["requirements"]:
            issues.add("prerequisite_or_exhibit_undeclared")
        verified = {}
        for ev in item["evidence"]:
            evidence_id = ev["id"]
            if evidence_id in verified:
                raise ValueError("duplicate evidence ID")
            if ev["kind"] == "required_file":
                if ev["label"] not in MIME_SUFFIX:
                    raise ValueError("unsupported required file type")
                path = assets / (ev["sha256"] + MIME_SUFFIX[ev["label"]])
                if not path.exists() and not path.is_symlink():
                    issues.add("required_file_missing")
                    continue
                if pdf.digest(private_bytes(path, 16 * 1024 * 1024)) != ev["sha256"]:
                    raise ValueError("required file digest mismatch")
                result = "file_bytes_verified_not_executed"
            else:
                remaining_crop_budget -= 1
                if remaining_crop_budget < 0:
                    raise ValueError("crop review budget exceeded")
                crop = exact_crop(data, ev["page"], ev["bbox"])
                if pdf.digest(crop) != ev["sha256"]:
                    raise ValueError("exact source crop digest mismatch")
                if ev["role"] != "private_solution" and intersects_private(card, ev["page"], ev["bbox"]):
                    raise ValueError("candidate exhibit crosses private boundary")
                expected = normalized(ev["transcription"])
                observed = normalized(read_crop_ocr(crop))
                if not expected or expected != observed:
                    issues.add("ocr_transcription_not_verified")
                    result = "ocr_missing_or_mismatch"
                else:
                    result = "ocr_text_match_needs_human_visual_review"
            verified[evidence_id] = {"id": evidence_id, "kind": ev["kind"], "role": ev["role"],
                                     "sha256": ev["sha256"], "verification": result,
                                     "learner_visible": False}
        for requirement in item["requirements"]:
            matched = verified.get(requirement["evidence_id"])
            if not matched or matched["role"] == "private_solution" or matched["verification"] == "ocr_missing_or_mismatch":
                issues.add("prerequisite_or_exhibit_unverified")
        criterion_ids = set()
        for criterion in item["criteria"]:
            if criterion["id"] in criterion_ids:
                raise ValueError("duplicate rubric criterion ID")
            criterion_ids.add(criterion["id"])
            for evidence_id in criterion["scope_evidence_ids"]:
                # Evidence supporting the task scope cannot come from a worked solution.
                if evidence_id not in verified or verified[evidence_id]["role"] not in ("task_exhibit", "prerequisite") or verified[evidence_id]["verification"] == "ocr_missing_or_mismatch":
                    issues.add("rubric_task_scope_evidence_unverified")
        by_id[task_id] = {"review_id": task_id, "source_sha256": card["source_sha256"],
                          "scope": item["scope"], "requirements": item["requirements"],
                          "rights_claim": item["rights"], "criteria": item["criteria"],
                          "evidence": list(verified.values()), "hold_reasons": sorted(issues)}
    return {"version": 1, "packet_sha256": packet_digest, "producer_ref": spec["producer_ref"],
            "review_status": "pending_independent_review", "tasks": list(by_id.values()),
            "review_checklist": ["task_scope", "observable_outcomes", "original_source", "learner_use_rights"],
            "unreviewed_task_ids": sorted(cards.keys() - by_id.keys()),
            "can_import": False, "can_execute": False, "can_publish": False}


def save_review(root, out, packet, packet_digest, documents, spec_path):
    if spec_path.is_symlink() or not spec_path.resolve().is_relative_to(root):
        raise ValueError("review spec must stay in private root")
    spec = saved_json(spec_path)
    report = inspect_review(root, packet, packet_digest,
                            {sha: data for _, _, sha, data in documents}, spec)
    path = out / "private-practical-evidence-proposal.json"
    digest = pdf.atomic_json(path, report)
    if pdf.digest(path.read_bytes()) != digest or saved_json(path) != report:
        raise ValueError("private review changed on readback")
    receipt = {"private_evidence_proposal_sha256": digest, "review_status": report["review_status"],
               "proposal_count": len(report["tasks"]),
               "tasks_without_proposal": len(report["unreviewed_task_ids"]),
               "can_import": False, "can_execute": False, "can_publish": False}
    pdf.atomic_json(out / "practical-evidence-receipt.json", receipt)
    return receipt


def review_existing(root, run, spec, manifest, source, source_kind):
    from jsonschema import Draft202012Validator
    from phase1_practical_intake import SCHEMA as PACKET_SCHEMA

    out = root / run
    if out.is_symlink():
        raise ValueError("unexpected run-directory symlink")
    pdf.private_dir(out)
    receipt = saved_json(out / "practical-receipt.json")
    packet_bytes = private_bytes(out / "private-practical-review.json", 8 * 1024 * 1024)
    digest = pdf.digest(packet_bytes)
    if digest != receipt["private_packet_sha256"]:
        raise ValueError("existing practical packet digest mismatch")
    packet = json.loads(packet_bytes, object_pairs_hook=unique_keys)
    Draft202012Validator(json.loads(PACKET_SCHEMA.read_bytes())).validate(packet)
    if packet["source_kind"] != source_kind:
        raise ValueError("existing packet has a different source profile")
    documents = list(pdf.verify_sources(manifest, source))
    # Bind the recovered cards to the private extraction receipt and original
    # input. A caller-written proposal is data, never a source of task cards.
    audit = private_bytes(out / "private-page-evidence.json", 128 * 1024 * 1024)
    if pdf.digest(audit) != saved_json(out / "receipt.json")["page_evidence_sha256"]:
        raise ValueError("existing source audit digest mismatch")
    docs = json.loads(audit, object_pairs_hook=unique_keys)
    from phase1_practical_intake import raw_rows, split
    reconstructed = []
    for _, name, sha, data in documents:
        page_doc = next((doc for doc in docs if doc["sha256"] == sha and doc["name"] == name), None)
        if page_doc is None:
            raise ValueError("original source is not in the pinned extraction")
        reconstructed.extend(split(sha, raw_rows(data), page_doc["pages"]))
    if reconstructed != packet["cards"]:
        raise ValueError("original source and reconstructed packet differ")
    return save_review(root, out, packet, digest, documents, spec)
