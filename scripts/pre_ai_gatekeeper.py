#!/usr/bin/env python3
"""Phase 1.5: read-only deterministic checks before any AI bundle is exported.

This module applies the same source-occurrence and forbidden-content checks as
signed_exam_package. It never changes question text or source evidence.
"""
from __future__ import annotations

import argparse
import json
from pathlib import Path
import re
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
from automation_common import load, policy_reason, safe_code, sha
import automated_builder as ab
import content_pack
import fleet_recovery as fr
import preflight_hygiene
import question_reuse as qr
import question_triage as qt

STATUSES = ("ready_for_ai", "exam_held_pre_ai", "partial_pre_quarantined")


def forbidden_matches(value):
    """Return forbidden claims using the exact normalization used before signing."""
    found = []
    for item in content_pack.walk(value):
        if isinstance(item, str):
            normalized = re.sub(r"[-_]+", " ", unicodedata.normalize("NFKC", item))
            for match in content_pack.CLAIM.finditer(normalized):
                text = match.group(0)
                if text not in found:
                    found.append(text)
    return found


def source_problems(questions, verification):
    """Mirror the signed package's whole-exam source verification requirement."""
    problems = []
    keys = [q.get("question_key") for q in questions]
    if not isinstance(verification, list):
        return [{"question_key": None, "reason": "source_verification_missing"}]
    source = {}
    duplicates = set()
    for row in verification:
        if not isinstance(row, dict) or not isinstance(row.get("question_key"), str):
            problems.append({"question_key": None, "reason": "source_verification_invalid"})
            continue
        key = row["question_key"]
        if key in source:
            duplicates.add(key)
        source[key] = row
    for key in sorted(duplicates):
        problems.append({"question_key": key, "reason": "source_verification_duplicate"})
    for key in keys:
        if key not in source:
            problems.append({"question_key": key, "reason": "source_verification_missing"})
    for key, row in source.items():
        if key not in set(keys):
            problems.append({"question_key": key, "reason": "source_verification_unknown_question"})
        elif row.get("status") != "source_match":
            problems.append({"question_key": key,
                             "reason": "source_verification_unresolved: " + str(row.get("status"))})
    return problems


def recovery_root(directory):
    directory = Path(directory)
    if (directory / "phase1/private-draft.site-format.v2.json").is_file():
        return directory / "phase1"
    return directory


def load_recovery(code, directory):
    root = recovery_root(directory)
    receipt = ab.read_recovery(root)
    if receipt.get("exam_code") != code:
        raise ValueError("phase 1 exam mismatch: " + code)
    draft_path = root / "private-draft.site-format.v2.json"
    source_path = root / "phase3/source-verification.json"
    artifacts = receipt.get("artifacts", {})
    for rel in ("private-draft.site-format.v2.json", "phase3/source-verification.json"):
        if rel not in artifacts:
            raise ValueError("phase 1 receipt does not bind " + rel)
    draft = load(draft_path)
    if draft.get("exam", {}).get("exam_code") != code:
        raise ValueError("phase 1 draft exam mismatch: " + code)
    return draft, load(source_path), receipt


def check(code, draft, verification, hygiene=None, evidence=None, extra_conflicts=()):
    """Evaluate one exam. A held exam contributes no questions to AI."""
    code = safe_code(code)
    result = {
        "schema": "pre-ai-gatekeeper-v3", "exam_code": code,
        "gatekeeper_status": "ready_for_ai", "excluded": False,
        "hold_reasons": [], "pre_quarantined": {}, "eligible_question_keys": [],
        "counts": {}, "new_model_calls": 0,
    }
    questions = draft.get("questions") if isinstance(draft, dict) else None
    exam = draft.get("exam", {}) if isinstance(draft, dict) else {}
    reason = policy_reason(code, exam.get("name"), exam.get("certification"),
                           (evidence or {}).get("official_title"), (evidence or {}).get("official_code"))
    if reason:
        result.update(gatekeeper_status="exam_held_pre_ai", excluded=True,
                      hold_reasons=[{"question_key": None, "reason": "policy_excluded: " + reason}])
        result["counts"] = {"original": len(questions or []), "pre_quarantined": 0, "eligible": 0}
        return result
    if not isinstance(questions, list):
        result.update(gatekeeper_status="exam_held_pre_ai",
                      hold_reasons=[{"question_key": None, "reason": "draft_questions_missing"}])
        result["counts"] = {"original": 0, "pre_quarantined": 0, "eligible": 0}
        return result

    holds = result["hold_reasons"]
    if exam.get("exam_code") != code:
        holds.append({"question_key": None, "reason": "draft_exam_mismatch"})
    seen = set()
    for q in questions:
        key = q.get("question_key") if isinstance(q, dict) else None
        if not isinstance(key, str) or not key:
            holds.append({"question_key": None, "reason": "question_key_missing"})
        elif key in seen:
            holds.append({"question_key": key, "reason": "duplicate_question_key"})
        else:
            seen.add(key)
    if holds:
        result["gatekeeper_status"] = "exam_held_pre_ai"
        result["counts"] = {"original": len(questions), "pre_quarantined": 0, "eligible": 0}
        return result

    holds.extend(source_problems(questions, verification))
    if hygiene:
        if hygiene.get("status") not in (None, "pass"):
            for item in hygiene.get("blocking") or ["preflight_hygiene_held"]:
                holds.append({"question_key": None, "reason": "preflight_hygiene: " + str(item)})
    hygiene_q = (hygiene or {}).get("quarantine", {})

    valid_for_conflicts = []
    for q in questions:
        if isinstance(q.get("learner"), dict):
            try:
                qr.question_hash(q)
                valid_for_conflicts.append(q)
            except (TypeError, ValueError, KeyError, AttributeError):
                pass
    conflicts, _ = qr.conflict_hashes({code: {"questions": valid_for_conflicts}})
    conflicts = set(conflicts) | set(extra_conflicts)
    source = {r["question_key"]: r for r in verification or []
              if isinstance(r, dict) and isinstance(r.get("question_key"), str)}

    for q in questions:
        key = q["question_key"]
        reasons = []
        src = source.get(key)
        if src is None or src.get("status") != "source_match":
            reasons.append("source_verification_unresolved: " +
                           (str(src.get("status")) if src else "missing"))
        try:
            errors = preflight_hygiene.structural_errors(q)
        except (TypeError, ValueError, KeyError, AttributeError):
            errors = ["malformed_question"]
        reasons.extend(errors)
        try:
            h = qr.question_hash(q)
        except (TypeError, ValueError, KeyError, AttributeError):
            h = None
            reasons.append("malformed_question")
        if h is not None:
            if not errors and not qr.reusable(q):
                reasons.append("unsupported_question_for_automated_authoring")
            if h in conflicts:
                reasons.append("conflicting_answers")
        for match in forbidden_matches(q):
            reasons.append("forbidden_or_held_content: matched " + repr(match))
        if key in hygiene_q:
            reasons.append("preflight_hygiene: " + str(hygiene_q[key]))
        if isinstance(q.get("learner"), dict):
            if qt.needs_visual(q):
                # The recorded two-pass bundle protocol has no independent visual review.
                reasons.append("visual_verification_required")
        if reasons:
            result["pre_quarantined"][key] = list(dict.fromkeys(reasons))
        else:
            result["eligible_question_keys"].append(key)

    if not questions:
        holds.append({"question_key": None, "reason": "exam_has_no_questions"})
    elif not result["eligible_question_keys"]:
        holds.append({"question_key": None, "reason": "no_eligible_questions"})

    if holds:
        result["gatekeeper_status"] = "exam_held_pre_ai"
        result["eligible_question_keys"] = []
    elif result["pre_quarantined"]:
        result["gatekeeper_status"] = "partial_pre_quarantined"
    result["counts"] = {
        "original": len(questions),
        "pre_quarantined": len(result["pre_quarantined"]),
        "eligible": len(result["eligible_question_keys"]),
    }
    return result


def check_directory(code, directory, evidence=None, extra_conflicts=(), evidence_store=None):
    reason = policy_reason(code)
    if reason:
        return check(code, {"exam": {"exam_code": code}, "questions": []}, [])
    try:
        draft, verification, receipt = load_recovery(code, directory)
        directory = Path(directory)
        hygiene_path = directory / "preflight-hygiene.json"
        hygiene = load(hygiene_path) if hygiene_path.is_file() else None
        for source in receipt.get("sources", []):
            headers = source.get("headers", {})
            reason = policy_reason(*headers.get("exam code", []), *headers.get("exam name", []))
            if reason:
                return _excluded(code, reason)
        result = check(code, draft, verification, hygiene, evidence, extra_conflicts)
        root = recovery_root(directory)
        result["phase1_draft_sha256"] = sha((root / "private-draft.site-format.v2.json").read_bytes())
        result["source_verification_sha256"] = sha((root / "phase3/source-verification.json").read_bytes())
        if evidence_store is not None:
            import source_issuer_identity
            if source_issuer_identity.entry(code) is not None:
                manifest_path = root / "original/manifest.json"
                binding = source_issuer_identity.binding(
                    code, receipt, load(manifest_path), evidence, evidence_store,
                    sha(manifest_path.read_bytes()))
                if binding is not None:
                    result["issuer_rename_binding"] = binding
        return result
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return {"schema": "pre-ai-gatekeeper-v3", "exam_code": code,
                "gatekeeper_status": "exam_held_pre_ai", "excluded": False,
                "hold_reasons": [{"question_key": None,
                                  "reason": "phase1_unavailable_or_invalid: " + str(exc)}],
                "pre_quarantined": {}, "eligible_question_keys": [],
                "counts": {"original": 0, "pre_quarantined": 0, "eligible": 0},
                "new_model_calls": 0}


def _excluded(code, reason):
    return {"schema": "pre-ai-gatekeeper-v3", "exam_code": code,
            "gatekeeper_status": "exam_held_pre_ai", "excluded": True,
            "hold_reasons": [{"question_key": None, "reason": "policy_excluded: " + reason}],
            "pre_quarantined": {}, "eligible_question_keys": [],
            "counts": {"original": 0, "pre_quarantined": 0, "eligible": 0},
            "new_model_calls": 0}


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--exam", required=True)
    ap.add_argument("--directory", required=True, help="Phase 1 recovery directory or its parent")
    args = ap.parse_args(argv)
    result = check_directory(args.exam, args.directory)
    print(json.dumps(result, ensure_ascii=False, indent=2, sort_keys=True))
    return 2 if result["gatekeeper_status"] == "exam_held_pre_ai" else 0


if __name__ == "__main__":
    raise SystemExit(main())
