#!/usr/bin/env python3
"""Copy a fully gated exam draft into a private ready-exams checkout.

Promotion is never automatic. Every gate must pass, and the caller must pass
--promote. The destination receives the site v2 file plus a provenance note
that names the raw-exam commit. This script does not grant human review or
website publication.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import os
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

BLOCKING_CONTENT = {"blocked_needs_content", "blocked_violations"}


def _load_ready_flags(path):
    """Ready-flags sidecar entries by question key, or {}.

    A missing sidecar means no item is flagged, so every
    blocker applies exactly as before. A present sidecar is
    read through write_ready_flags.py when it imports, else
    through a local read of the {"items": [...]} shape.
    """
    if not path:
        return {}
    try:
        import write_ready_flags as _wrf
        return _wrf.load_sidecar(path)
    except ImportError:
        pass
    try:
        data = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    items = data.get("items") if isinstance(data, dict) else data
    out = {}
    if isinstance(items, list):
        for entry in items:
            if isinstance(entry, dict):
                key = str(entry.get("question_key") or "").strip()
                if key:
                    out[key] = entry
    return out


def _entry_key(entry):
    """A question key from a worklist entry (dict or string)."""
    if isinstance(entry, str):
        return entry.strip()
    if isinstance(entry, dict):
        for field in ("question_key", "id", "key"):
            value = entry.get(field)
            if isinstance(value, str) and value.strip():
                return value.strip()
    return ""


def _is_flagged(sidecar, key, flag=None):
    """True when the sidecar flags this question key.

    flag narrows the match to one flag name (for example
    domain_unmapped); without it, any flag on the item counts.
    A bare key (qNNN) matches a full key and vice versa.
    """
    if not sidecar or not key:
        return False
    entry = sidecar.get(key)
    if entry is None:
        bare = str(key).rsplit("-", 1)[-1]
        for full, cand in sidecar.items():
            if str(full).rsplit("-", 1)[-1] == bare:
                entry = cand
                break
    if entry is None:
        return False
    flags = entry.get("flags") or []
    if flag is None:
        return bool(flags)
    return flag in flags


def _domain_blocker_excused(domains, sidecar):
    """True when a domain mapping blocker is covered by flags.

    Under t436u a flagged domain_unmapped item is in the ready
    set, so the blocker must read the flag instead of refusing
    on the status alone. When the report lists the unmapped
    keys, every one must be flagged domain_unmapped. When it
    lists only a count, the sidecar must hold at least that
    many domain_unmapped flags.
    """
    if not sidecar:
        return False
    keys = []
    for field in ("unmapped", "unmapped_keys", "unmapped_items"):
        value = domains.get(field)
        if isinstance(value, list):
            keys = [_entry_key(v) for v in value]
            keys = [k for k in keys if k]
            break
    if keys:
        return all(_is_flagged(sidecar, k, "domain_unmapped")
                   for k in keys)
    count = domains.get("unmapped_count") or 0
    need = int(count) if isinstance(count, int) and count > 0 else 1
    flagged = sum(1 for entry in sidecar.values()
                  if isinstance(entry, dict)
                  and "domain_unmapped" in (entry.get("flags") or []))
    return flagged >= need



def _load(path: Path | None) -> dict:
    if not path or not path.is_file():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    return data if isinstance(data, dict) else {}


TEST_FIXTURE_CODES = {"QTYPE-FIXTURE"}
STAGING_TYPES = {"active_screen", "multimedia_stimulus", "testlet"}  # registry staging list; the four former staging types are publishable now
STAGING_TAG = "staging_draft_only"


def staging_items(site_file: Path | None) -> list[dict]:
    """Questions whose site type is not publishable. They must stay draft only."""
    if not site_file or not site_file.is_file():
        return []
    try:
        doc = json.loads(site_file.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return []
    rows = []
    for q in doc.get("questions") or []:
        typ = q.get("type")
        tags = q.get("tags") or []
        if typ in STAGING_TYPES or STAGING_TAG in tags:
            rows.append({"question_key": q.get("question_key"), "type": typ, "publication": "draft_only"})
    return rows


def is_test_fixture(exam: str, site_file: Path | None) -> bool:
    """Synthetic test fixtures (tests/fixtures) are never promoted."""
    code = (exam or "").upper()
    if code in TEST_FIXTURE_CODES or code.startswith("TEST-FIXTURE"):
        return True
    try:
        if site_file and site_file.is_file():
            exam_obj = json.loads(site_file.read_text(encoding="utf-8")).get("exam") or {}
            code = str(exam_obj.get("exam_code") or "").upper()
            return code in TEST_FIXTURE_CODES or code.startswith("TEST-FIXTURE") or bool(exam_obj.get("test_only"))
    except (ValueError, OSError, AttributeError):
        return False
    return False


sys.path.insert(0, str(Path(__file__).resolve().parent))
from canonical_package import canonical_site, strict_loads


def exportable(raw, exam):
    try:
        doc = strict_loads(raw.decode("utf-8"))
    except ValueError:
        return False
    if not canonical_site(doc, exam):
        return False
    text = re.sub(r"[-_.]+", " ", json.dumps(doc["exam"], ensure_ascii=False))
    return not re.search(r"(?<![a-z])cka(?![a-z])|certified\s+kubernetes\s+administrator", text, re.I)


def evaluate(args: argparse.Namespace) -> dict:
    reasons: list[str] = []
    site_sha = None
    worklist = _load(args.worklist)
    content = _load(args.content_gate)
    importer = _load(args.import_gate)
    domains = _load(args.domain_gate)
    publish = _load(args.publish_ready)
    # t436u: a flagged item is in the ready set, so a hold the
    # sidecar names does not block promotion. Only unflagged
    # held items and unflagged answer_not_found items block.
    sidecar = _load_ready_flags(getattr(args, "ready_flags", None))
    if args.publish_ready is not None:
        # ORDER-009 verification wiring: the publish-ready verdict
        # from check_publish_ready.py is a promotion gate. When the
        # report is passed, it must exist and its verdict must be
        # publish_ready; otherwise promotion is refused.
        if not publish:
            reasons.append("publish-ready report is missing")
        elif publish.get("verdict", {}).get("publish_ready") is not True:
            reasons.append("publish-ready verdict is not publish_ready")
    held = worklist.get("held") or []
    # ORDER-027 t438u: a hold applies only to that single question.
    # Held items are excluded from the promotion, never a blocker
    # for the whole exam: the site file already excludes them, so
    # the other questions still ship. They are listed in
    # held_excluded with their reasons instead of blocking.
    held_excluded = []
    for item in held:
        if isinstance(item, dict):
            item_reasons = item.get("reasons") or item.get("reason") or []
            if isinstance(item_reasons, str):
                item_reasons = [item_reasons]
            held_excluded.append({
                "id": str(item.get("question_key")
                          or item.get("id") or ""),
                "reasons": [str(r) for r in item_reasons],
            })
    held_excluded = [row for row in held_excluded if row["id"]]
    missing_keys = worklist.get("answer_not_found") or []
    unflagged_missing = [a for a in missing_keys
                         if not _is_flagged(sidecar, _entry_key(a))]
    if unflagged_missing:
        reasons.append(
            f"answer_not_found items remain: {len(unflagged_missing)}")
    if worklist.get("missing_exam_facts"):
        reasons.append("official exam facts are missing saved URL, sha256 and quote")
    if domains.get("promotion_blocker") or domains.get("unmapped_count") or (
        not domains or domains.get("status") in {"domain_unmapped", "no_official_domain_list"}
    ):
        if not domains:
            reasons.append("domain mapping report is missing")
        elif _domain_blocker_excused(domains, sidecar):
            # t436u: every unmapped item is flagged in the
            # sidecar, so the domain status alone does not block.
            pass
        else:
            reasons.append(
                "domain mapping: %s (%s unmapped)"
                % (domains.get("status") or "missing", domains.get("unmapped_count") or 0)
            )
    if content.get("status") in BLOCKING_CONTENT or not content:
        reasons.append(f"content gate: {content.get('status') or 'missing'}")
    if not importer or importer.get("status") != "passed":
        reasons.append(f"site import gate: {(importer or {}).get('status') or 'missing'}")
    elif not (importer.get("site_file_sha256") or "").strip():
        reasons.append("site import gate report is missing the site file sha256")
    elif not args.site_file.is_file():
        reasons.append("site v2 file is missing")
    else:
        raw = args.site_file.read_bytes()
        if not exportable(raw, args.exam):
            reasons.append("held exam or invalid canonical metadata")
        site_sha = hashlib.sha256(raw).hexdigest()
        report_sha = str(importer.get("site_file_sha256") or "").strip().lower()
        if report_sha != site_sha:
            reasons.append("site import gate sha256 does not match the site v2 file")
    if importer and importer.get("rejected"):
        reasons.append(f"importer rejected {len(importer['rejected'])} questions")
    if not args.site_file.is_file() and "site v2 file is missing" not in reasons:
        reasons.append("site v2 file is missing")
    if not args.raw_commit or len(args.raw_commit) != 40:
        reasons.append("raw-exam commit sha is missing or not a full SHA")
    if is_test_fixture(args.exam, args.site_file):
        reasons.append("test-only fixture exam (never promote)")
    integrity_status = "not_run"
    if args.promote:
        # t183: a direct caller cannot promote on partial
        # diagnostics. The strict package integrity result is
        # mandatory, must pass, and must name this site file.
        integrity_path = getattr(args, "package_integrity", None)
        integrity = _load(Path(integrity_path)) if integrity_path else {}
        if not integrity:
            reasons.append(
                "package integrity result is missing; strict "
                "integrity is mandatory before promotion")
        elif integrity.get("status") != "pass":
            reasons.append("package integrity did not pass")
        elif args.site_file.is_file() and integrity.get(
                "site_sha256") != hashlib.sha256(
                    args.site_file.read_bytes()).hexdigest():
            reasons.append(
                "package integrity site sha256 does not match the "
                "site v2 file")
        else:
            integrity_status = "pass"
    if not args.promote:
        reasons.append("promote flag was not set (auto promotion is forbidden)")
    staging = staging_items(args.site_file)
    status = "promoted" if not reasons and args.promote else "not_promoted"
    return {
        "schema_version": 1,
        "status": status,
        "exam_code": args.exam,
        "blockers": reasons,
        "held_excluded": held_excluded,
        "raw_exam_commit": args.raw_commit,
        "published": False,
        "ready_for_publication": False,
        "staging_draft_only": staging,
        "human_review_status": "pending",
        "package_integrity_status": integrity_status,
        "evaluated_site_sha256": site_sha,
        "editorial_process": "AI-assisted draft; independent human subject review pending",
    }


def promote(args: argparse.Namespace, decision: dict) -> dict:
    # t183: the writer itself refuses without a passing strict
    # integrity marker, before any destination is created. A
    # direct caller that skips evaluate() gets zero writes.
    if decision.get("package_integrity_status") != "pass":
        decision["blockers"].append(
            "package integrity did not pass; destination not created")
        decision["status"] = "not_promoted"
        return decision
    raw = args.site_file.read_bytes()
    if (not exportable(raw, args.exam) or decision.get("status") != "promoted"
            or decision.get("evaluated_site_sha256") != hashlib.sha256(raw).hexdigest()
            or decision.get("blockers") or not getattr(args, "promote", False)):
        decision["blockers"].append("held exam, invalid canonical metadata or unauthorized promotion")
        decision["status"] = "not_promoted"
        return decision
    dest_dir = args.ready_root / "exams" / args.exam
    if dest_dir.exists() and not args.force:
        decision["blockers"].append("destination exam folder already exists (pass --force to replace a draft)")
        decision["status"] = "not_promoted"
        return decision
    dest_dir.mkdir(parents=True, exist_ok=True)
    dest_file = dest_dir / args.site_file.name
    mode = os.O_WRONLY | os.O_CREAT | os.O_NOFOLLOW | (os.O_TRUNC if args.force else os.O_EXCL)
    with os.fdopen(os.open(dest_file, mode, 0o600), "wb") as output:
        os.fchmod(output.fileno(), 0o600)
        output.write(raw)
    sha = hashlib.sha256(dest_file.read_bytes()).hexdigest()
    # t436u: the ready-flags sidecar travels with the ready exam,
    # so the flags, reasons and confidence levels are next to the
    # promoted file. The copy is best effort: a missing sidecar
    # is recorded as absent, never a promotion failure.
    flags_name = None
    flags_path = getattr(args, "ready_flags", None)
    if flags_path and Path(flags_path).is_file():
        flags_name = Path(flags_path).name
        shutil.copy2(flags_path, dest_dir / flags_name)
    provenance = {
        "exam_code": args.exam,
        "raw_exam_commit": args.raw_commit,
        "raw_exam_repository": "mathorax1-hue/raw-exam",
        "site_file": dest_file.name,
        "site_file_sha256": sha,
        "site_file_bytes": dest_file.stat().st_size,
        "ready_flags_file": flags_name,
        "promoted_at_utc": datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ"),
        "published": False,
        "ready_for_publication": False,
        "human_review_status": "pending",
        "note": "Validated technical and import draft only. Not a website publication and not an independent human review.",
        "staging_draft_only": decision.get("staging_draft_only") or [],
        "publication_note": "Staging types stay draft only until the site publishable flag is on.",
    }
    (dest_dir / "provenance.json").write_text(json.dumps(provenance, indent=2) + "\n", encoding="utf-8")
    (dest_dir / "PROVENANCE.md").write_text(
        f"# Provenance for {args.exam}\n\n"
        f"This ready-exams draft came from private raw-exam commit `{args.raw_commit}`.\n\n"
        f"Site file: `{dest_file.name}`\n\n"
        f"SHA-256: `{sha}`\n\n"
        "Status: validated draft. published=false. ready_for_publication=false. "
        "Human review is still pending. This is not a live site import.\n"
        "Staging types stay draft only until the site publishable flag is on.\n",
        encoding="utf-8",
    )
    decision["destination"] = str(dest_dir)
    decision["site_file_sha256"] = sha
    return decision


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--exam", required=True)
    ap.add_argument("--site-file", required=True, type=Path)
    ap.add_argument("--ready-root", required=True, type=Path)
    ap.add_argument("--raw-commit", required=True)
    ap.add_argument("--worklist", type=Path)
    ap.add_argument("--content-gate", type=Path)
    ap.add_argument("--import-gate", type=Path)
    ap.add_argument("--domain-gate", type=Path)
    ap.add_argument("--publish-ready", type=Path,
                    help="publish-ready.json from check_publish_ready.py; "
                    "when passed, its verdict must be publish_ready")
    ap.add_argument("--ready-flags", type=Path,
                    help="ready-flags sidecar JSON "
                    "(exams/<CODE>/review/ready-flags-<CODE>.json, "
                    "written by write_ready_flags.py). A held or "
                    "answer_not_found item the sidecar flags does "
                    "not block promotion, and a domain mapping "
                    "blocker is excused when every unmapped item "
                    "is flagged. The sidecar is copied into the "
                    "destination next to the site file.")
    ap.add_argument("--package-integrity", type=Path,
                    help="strict package integrity result JSON from "
                    "the run finalizer; mandatory with --promote")
    ap.add_argument("--output", required=True, type=Path)
    ap.add_argument("--promote", action="store_true")
    ap.add_argument("--force", action="store_true")
    args = ap.parse_args(argv)
    decision = evaluate(args)
    if decision["status"] == "promoted":
        decision = promote(args, decision)
        if decision["status"] != "promoted":
            pass
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(decision, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": decision["status"],
        "exam_code": decision["exam_code"],
        "blocker_count": len(decision["blockers"]),
        "blockers": decision["blockers"],
        "raw_exam_commit": decision["raw_exam_commit"],
    }))
    return 0 if decision["status"] == "promoted" else 2


if __name__ == "__main__":
    raise SystemExit(main())
