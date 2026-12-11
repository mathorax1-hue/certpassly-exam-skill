#!/usr/bin/env python3
"""Map exported questions to official exam domains, from reviewed rows only.

No keyword matching, no token overlap, no guessing. A question gets a
domain only when a reviewed mapping row names that question and one
official domain. If the row is missing, the question stays held with
reason domain_unmapped. The word "Unassigned" is never written.

Inputs, all explicit paths:
- --questions: a site-format v2 file ({"exam": ..., "questions": [...]})
  or a bare JSON list of questions, or {"questions": [...]}.
- --domains: the official list of allowed domain names, in the
  docs/musi/domains/<exam>.json format ({"domains": [{"domain_key",
  "domain_name", ...}, ...]}), a bare list of domain objects, or
  {"domain_names": [...]}. The file is copied into the workspace by
  scripts/prepare_exam_workspace.py at <workspace>/domains.json, and the
  mapper reads that copy. It is only a list of allowed names; copying it
  assigns no question.
- --mapping: the reviewed per-question mapping file, a JSON list of rows
  {"question_key": "q001", "domain": "<official domain name>"} (a row may
  also use "id" for the question and "domain_name" for the domain). The
  conventional path is <workspace>/review/domain-mapping.json. Omit it
  when no reviewed mapping exists: every question stays domain_unmapped.
  A row matches by its exact site key first, then by the bare key
  (0.2.81 p079): a row keyed "q001" maps the site question
  "EXAM-q001", the same as the vendor export; the exact form wins
  when both exist, and no domain is ever guessed.
- --out: the mapping report (JSON).
- --out-questions: optional output file for the questions with domains
  applied. Mapped questions carry "domain"; unmapped questions carry no
  domain key at all.

A row naming a domain that is not in the allowed list fails the run: no
question is assigned, the report lists the error, and the exit code is 2.
Conflicting rows for one question (two different domains) fail the same
way. Exit 0 only when every question is mapped.
0.2.81 (p079): a 0-question run never reports "mapped". "mapped" is
vacuous with nothing to map, and it hid the missing input (CKA run
47709112304: status "mapped" with 0 counts while the domains file
could not be read). A 0-question run reports status "error" and names
the missing input explicitly: the list could not be read (when it
could not), 0 questions, nothing mapped.

ORDER-020 W3: a row with status held_out_of_scope (or domain
held_out_of_scope) marks a question the current guide excludes. It
carries a citation naming the guide rule, not a domain. Such a row is
reported under held_out_of_scope and never counts as unmapped, so the
status stays "mapped" when every exported question is mapped. A row
that names a question which IS in the site file is an error: a held
question cannot be exported, so the two records contradict each other.
Row keys must use the same form as the site file (exam-prefixed).
ORDER-027 t436u (0.2.78): --flag-unmapped turns a missing domain
row from a hold into a flagged ready item. In that mode an unmapped
question keeps the label domain "Unassigned" in the mapped output,
gets answer.reviewer_needed true in the file, and is listed in a
ready-flags sidecar (exams/<CODE>/review/ready-flags-<CODE>.json)
with flag domain_unmapped, a reason and a confidence_pct from the
C1 to C4 rules in the audit (Z7, researched key, score, fallback).
ORDER-029 item 6 (0.2.80): in --flag-unmapped mode a missing or
unreadable official domain list is no longer an error with 0
counts. The list is the only source of allowed names, and no list
exists for most exams yet (docs/musi/domains/<exam>.json holds
only the pilot), so erroring left every exported question
Unassigned with no flag and no count. With the list missing the
mapper treats the allowed list as empty, flags every question
domain_unmapped with its reason and confidence, and records
"official_domain_list": "missing" in the report, so the gap stays
visible and the research step that writes the list is still owed.
A reviewed mapping row still cannot be validated without the
list, so any row present fails the run as before (no row is
trusted without the official list). Without --flag-unmapped the
old behaviour stands: a missing list is an error, exit 2.
ORDER-028 addendum A1 ruling 1 (0.2.79): the sidecar entry also
carries "citation", the official guide URL that was consulted for
the domain list (guide.source_url from the --domains file, or the
citation on a mapping row). The citation is an official source
only, never invented: when no official source URL is available
in the inputs, the citation is "" and the entry still ships with
its flag, reason and confidence.
No domain is invented: the value is the Unassigned label, never a
guessed domain name, and no field is added to the v2 schema and
question.tags is never used for flags. The default mode is
unchanged: without --flag-unmapped an unmapped question is a hold,
exit 2, promotion blocked, and the word Unassigned is never
written. The audit open question 1 (what value the v2 domain field
carries for a flagged item) still needs an owner ruling; this mode
records the task decision, domain Unassigned, and the sidecar is
the record a reviewer reads.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

FLAG_REASON = (
    "Domain is not mapped to an official domain. The question text, "
    "options and key are verified, but no reviewed domain row names "
    "this question, so the domain is unverified.")

# Answer statuses that count as at least one independent verification
# for the C4 fallback confidence (audit rule C4).
VERIFIED_ANSWER_STATUSES = (
    "owner_key", "researched_official", "researched_unverified")


def resolve_flag_confidence(question: dict,
                            confidence_map: dict[str, int] | None = None) -> tuple[int, str]:
    """Confidence pct and source for a flagged item, C1 to C4 order.

    C1: a Z7 pct from the confidence map (or the question's
    review_confidence_pct). C2: a researched-key pct on the
    question (answer_confidence_pct). C3: a score_confidence
    score on the question. C4: fallback 50 when at least one
    independent check verifies the item (a verified answer
    status, a verified flag, or evidence), else 30 (PDF only).
    The pct is clamped to 30 to 97 and is never 100.
    """
    qid = str(question.get("question_key") or question.get("id") or "").strip()
    z7 = None
    if confidence_map and qid in confidence_map:
        z7 = confidence_map[qid]
    elif isinstance(question.get("review_confidence_pct"), (int, float)):
        z7 = question["review_confidence_pct"]
    if isinstance(z7, (int, float)) and not isinstance(z7, bool):
        return max(30, min(97, int(z7))), "z7"
    researched = question.get("answer_confidence_pct")
    if isinstance(researched, (int, float)) and not isinstance(researched, bool):
        return max(30, min(97, int(researched))), "researched_key"
    score = None
    confidence = question.get("confidence")
    if isinstance(confidence, dict):
        score = confidence.get("score")
    elif isinstance(question.get("confidence_score"), (int, float)):
        score = question["confidence_score"]
    if isinstance(score, (int, float)) and not isinstance(score, bool):
        return max(30, min(97, int(score))), "score_confidence"
    answer = question.get("answer")
    verified = False
    if isinstance(answer, dict):
        if str(answer.get("status") or "") in VERIFIED_ANSWER_STATUSES:
            verified = True
    if question.get("verified") is True or question.get("evidence"):
        verified = True
    return (50, "c4_fallback") if verified else (30, "c4_fallback")


def build_ready_flags(unmapped: list[dict],
                      questions_by_key: dict[str, dict],
                      confidence_map: dict[str, int] | None = None,
                      citation: str = "") -> list[dict]:
    """Ready-flags sidecar items for unmapped questions.

    Shape per item (audit): {"question_key", "flags":
    ["domain_unmapped"], "flag_reason", "confidence_pct",
    "confidence_source", "reviewer_needed", "answer_status",
    "citation", "domain"}. The domain field records the
    Unassigned label, never a guessed domain name. The citation
    is the official guide URL consulted for the domain list, or
    "" when no official source URL is available in the inputs.
    """
    items: list[dict] = []
    for row in unmapped:
        qid = row.get("question_key", "")
        question = questions_by_key.get(qid, {})
        pct, source = resolve_flag_confidence(question, confidence_map)
        answer = question.get("answer")
        answer_status = ""
        if isinstance(answer, dict):
            answer_status = str(answer.get("status") or "")
        items.append({
            "question_key": qid,
            "flags": ["domain_unmapped"],
            "flag_reason": FLAG_REASON,
            "confidence_pct": pct,
            "confidence_source": source,
            "reviewer_needed": True,
            "answer_status": answer_status,
            "citation": str(citation or ""),
            "domain": "Unassigned",
        })
    return items


def guide_source_url(path: Path) -> str:
    """The official guide URL behind a domains file, or "".

    Reads guide.source_url from a research_exam_domains.py
    domains.json, else the source_url on the first domain row.
    "" is returned when the file has no official source URL;
    no URL is ever invented.
    """
    try:
        data = _load_json(path)
    except (OSError, ValueError, json.JSONDecodeError):
        return ""
    if isinstance(data, dict):
        guide = data.get("guide")
        if isinstance(guide, dict):
            url = str(guide.get("source_url") or "").strip()
            if url:
                return url
        rows = data.get("domains")
        if isinstance(rows, list):
            for row in rows:
                if isinstance(row, dict):
                    url = str(row.get("source_url") or "").strip()
                    if url:
                        return url
    return ""


def first_mapping_citation(path: Path) -> str:
    """The first non-empty citation on a reviewed mapping row, or "".

    Mapping rows written by research_exam_domains.py carry
    "citation": guide_url. This is only a fallback when the
    domains file names no guide source URL.
    """
    try:
        data = _load_json(path)
    except (OSError, ValueError, json.JSONDecodeError):
        return ""
    rows: list = []
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        for key in ("mappings", "rows", "mapping"):
            if isinstance(data.get(key), list):
                rows = data[key]
                break
    for row in rows:
        if isinstance(row, dict):
            url = str(row.get("citation") or "").strip()
            if url:
                return url
    return ""


def load_confidence_map(path: Path) -> dict[str, int]:
    """{question_key: confidence_pct} from a JSON file.

    Accepts a bare mapping, or {"items": [{"question_key",
    "confidence_pct"}]}, or values that are {"confidence_pct": n}.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    rows: list = []
    mapping: dict[str, int] = {}
    if isinstance(data, dict):
        if isinstance(data.get("items"), list):
            rows = data["items"]
        else:
            for key, value in data.items():
                if isinstance(value, dict) and isinstance(
                        value.get("confidence_pct"), (int, float)):
                    mapping[str(key)] = int(value["confidence_pct"])
                elif isinstance(value, (int, float)):
                    mapping[str(key)] = int(value)
            return mapping
    elif isinstance(data, list):
        rows = data
    for row in rows:
        if isinstance(row, dict):
            qid = str(row.get("question_key") or row.get("id") or "").strip()
            pct = row.get("confidence_pct")
            if qid and isinstance(pct, (int, float)):
                mapping[qid] = int(pct)
    return mapping


def _load_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def load_allowed_domains(path: Path) -> set[str]:
    """Allowed domain names from an official domain-list file.

    t84u CX-05 / M2-12: the staged domain lists name objectives
    by objective_id under an "objectives" list (M2-11), not by
    domain_name under "domains". Read both forms: an objective_id
    and a domain_name/name on one row name the same domain, so
    both go into the allowed set.
    """
    data = _load_json(path)
    names: set[str] = set()
    rows: list = []
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        for key in ("domains", "domain_names", "objectives"):
            if isinstance(data.get(key), list):
                rows.extend(data[key])
    for row in rows:
        if isinstance(row, str):
            name = row.strip()
            if name:
                names.add(name)
        elif isinstance(row, dict):
            for field in ("objective_id", "domain_name", "name"):
                name = str(row.get(field) or "").strip()
                if name:
                    names.add(name)
    return names


def load_reviewed_mapping(path: Path) -> tuple[dict[str, str], dict[str, str], list[str]]:
    """Reviewed rows as ({question_key: domain}, {question_key: citation}, errors).

    ORDER-020 W3: an out-of-scope row (status held_out_of_scope, or
    domain held_out_of_scope) is checked before the domain
    requirement, so a row with no domain is not an error. Its
    citation names the guide rule that excludes the question; a row
    with no citation still counts, with an empty citation.
    """
    data = _load_json(path)
    rows: list = []
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        for key in ("mappings", "rows", "mapping"):
            if isinstance(data.get(key), list):
                rows = data[key]
                break
    mapping: dict[str, str] = {}
    out_of_scope: dict[str, str] = {}
    errors: list[str] = []
    for row in rows:
        if not isinstance(row, dict):
            errors.append(f"mapping row is not an object: {row!r}")
            continue
        qid = str(row.get("question_key") or row.get("id") or row.get("question_id") or "").strip()
        status = str(row.get("status") or "").strip()
        # t84u CX-05 / M2-12: the staged mapping rows name the
        # domain by objective_id, not by domain/domain_name/name.
        # Read objective_id first; the old field names still work
        # only when they do not contradict it.
        objective_id = str(row.get("objective_id") or "").strip()
        old_domain = str(row.get("domain") or row.get("domain_name") or row.get("name") or "").strip()
        domain = objective_id or old_domain
        if not qid:
            errors.append(f"mapping row names no question or no domain: {row!r}")
            continue
        if status == "held_out_of_scope" or domain == "held_out_of_scope":
            citation = str(row.get("citation") or "").strip()
            if qid in out_of_scope and out_of_scope[qid] != citation:
                errors.append(
                    f"conflicting out-of-scope rows for {qid}"
                )
                continue
            out_of_scope[qid] = citation
            continue
        if objective_id and old_domain and objective_id != old_domain:
            errors.append(
                f"conflicting domain names for {qid}: "
                f"objective_id '{objective_id}' and "
                f"domain '{old_domain}'"
            )
            continue
        if not domain:
            errors.append(f"mapping row names no question or no domain: {row!r}")
            continue
        if qid in mapping and mapping[qid] != domain:
            errors.append(
                f"conflicting reviewed rows for {qid}: "
                f"'{mapping[qid]}' and '{domain}'; neither claim "
                "is trusted"
            )
            mapping.pop(qid, None)
            continue
        mapping[qid] = domain
    # t114 CX-05: a question claimed both as mapped and out of
    # scope is a contradiction: neither claim is trusted and the
    # run errors. This catches the same key form in both lists;
    # bare/full mixes of the same question are caught in
    # apply_mapping, which knows the exam.
    for qid in sorted(set(mapping) & set(out_of_scope)):
        errors.append(
            f"question {qid} is claimed both as mapped and "
            "out-of-scope; neither claim is trusted"
        )
        del mapping[qid]
        del out_of_scope[qid]
    return mapping, out_of_scope, errors


def load_questions(path: Path) -> tuple[list[dict], object]:
    """Return (questions, wrapper). Wrapper is the site dict, else None."""
    data = _load_json(path)
    if isinstance(data, list):
        return data, None
    if isinstance(data, dict) and isinstance(data.get("questions"), list):
        return data["questions"], data
    raise ValueError("questions file must be a site v2 file or a list of questions")


def apply_mapping(questions: list[dict], mapping: dict[str, str],
                  allowed: set[str],
                  out_of_scope: dict[str, str] | None = None,
                  flag_unmapped: bool = False,
                  confidence_map: dict[str, int] | None = None,
                  citation: str = "",
                  exam: str | None = None,
                  domains_missing: bool = False) -> tuple[dict, list[dict]]:
    """Apply reviewed rows. Returns (report, questions with domains set).

    ORDER-020 W3: out-of-scope rows are informational, not errors:
    they name held questions, which are never in the site file, so
    they never count as unmapped and never change the status. A row
    that names a question which IS in the site file is an error: a
    held question cannot be exported.

    ORDER-027 t436u: with flag_unmapped True, an unmapped question
    is not a hold. It goes to ready flagged: the output question
    carries domain "Unassigned" (the label, never a guessed domain
    name) and answer.reviewer_needed true where an answer object
    exists, the report status is "mapped_with_flags", the
    promotion_blocker is False, and report["flagged"] holds the
    ready-flags sidecar items. Without flag_unmapped the old
    behaviour stands: unmapped is a hold and the word Unassigned
    is never written.

    0.2.81 (p079): a row is matched by its exact site key first,
    then by the bare key (the site key with the "<exam>-" prefix
    stripped, when the exam code is known). The vendor export
    already tries both forms, and a row keyed either way names
    the same question and the same official domain, so the
    mapper must not silently miss a bare-key row.
    t84u CX-05: when both forms name a row they must agree. Two
    rows naming different domains for one question contradict
    each other, so neither is trusted and the run errors;
    identical rows collapse to the one domain. No domain is
    ever guessed.
    """
    errors: list[str] = []
    mapped: list[dict] = []
    unmapped: list[dict] = []
    out_questions: list[dict] = []
    site_ids: set[str] = set()
    for q in questions:
        if isinstance(q, dict):
            qid = str(q.get("question_key") or q.get("id") or "").strip()
            if qid:
                site_ids.add(qid)
    held_out_of_scope: list[dict] = []
    foreign_keys: set[str] = set()
    if exam:
        # t114 CX-05: exact exam-scoped alias contract. A mapping
        # key is bare ("q001", an alias for "<exam>-q001") or
        # full ("<exam>-q001"). A key carrying another exam's
        # prefix ("OTHER-q001", or an ALT-run form such as
        # "<exam>-ALT-q001") is a foreign-exam alias: it names a
        # question from another exam or run, so it is rejected
        # instead of silently ignored. A question claimed both
        # as mapped and out of scope, in either key form, is a
        # contradiction: neither claim is trusted.
        exam_code = str(exam).strip()
        # A full mapping key is "<exam>-qNNN"; the prefix is the
        # text before the last "-qNNN" (string search, no import:
        # this function is also loaded standalone by the alias
        # contract tests, so module imports are not in scope).
        for key in sorted(mapping):
            idx = key.rfind("-q")
            if idx < 0 or not key[idx + 2:].isdigit():
                continue
            if key[:idx] != exam_code:
                errors.append(
                    f"foreign-exam alias in reviewed mapping for "
                    f"{exam_code}: '{key}' names exam "
                    f"'{key[:idx]}'; no domain assigned"
                )
                foreign_keys.add(key)
        for key in sorted(out_of_scope or {}):
            idx = key.rfind("-q")
            if idx < 0 or not key[idx + 2:].isdigit():
                continue
            if key[:idx] != exam_code:
                errors.append(
                    f"foreign-exam alias in out-of-scope rows for "
                    f"{exam_code}: '{key}' names exam "
                    f"'{key[:idx]}'"
                )
                foreign_keys.add(key)
        def _bare(k: str) -> str:
            return k[len(exam_code) + 1:] if k.startswith(exam_code + "-") else k
        mapped_bare = { _bare(k): k for k in mapping if k not in foreign_keys}
        oos_bare = {_bare(k): k for k in (out_of_scope or {}) if k not in foreign_keys}
        for b in sorted(set(mapped_bare) & set(oos_bare)):
            errors.append(
                f"question {b} is claimed both as mapped "
                f"({mapped_bare[b]}) and out-of-scope "
                f"({oos_bare[b]}); neither claim is trusted"
            )
    for qid in sorted((out_of_scope or {})):
        if qid in foreign_keys:
            continue
        citation = (out_of_scope or {})[qid]
        if qid in site_ids:
            errors.append(
                f"out-of-scope row names {qid}, which is in the site "
                "file; a held question cannot be exported"
            )
            continue
        held_out_of_scope.append({"question_key": qid, "citation": citation})
    for q in questions:
        if not isinstance(q, dict):
            errors.append(f"question entry is not an object: {q!r}")
            continue
        qid = str(q.get("question_key") or q.get("id") or "").strip()
        row = dict(q)
        row.pop("domain", None)
        if not qid:
            errors.append("question entry names no question_key or id")
            unmapped.append({"question_key": qid, "reason": "domain_unmapped"})
            out_questions.append(row)
            continue
        domain = mapping.get(qid)
        if exam:
            # 0.2.81 (p079): try the bare key too, so a row keyed
            # "q001" maps the site question "EXAM-q001". The
            # exact form is tried first.
            # t84u CX-05: when both forms name a row they must
            # agree. Two rows naming different domains for one
            # question contradict each other, so neither is
            # trusted: the question stays unmapped and the run
            # errors. Identical rows collapse to the one domain.
            prefix = str(exam).strip() + "-"
            if qid.startswith(prefix):
                bare_domain = mapping.get(qid[len(prefix):])
                if domain is not None and bare_domain is not None:
                    if bare_domain != domain:
                        errors.append(
                            f"conflicting reviewed rows for {qid}: "
                            f"exact key names '{domain}' and bare "
                            f"key names '{bare_domain}'; no domain "
                            "assigned"
                        )
                        domain = None
                elif domain is None:
                    domain = bare_domain
        if domain is None:
            if flag_unmapped:
                row["domain"] = "Unassigned"
                answer = row.get("answer")
                if isinstance(answer, dict):
                    answer = dict(answer)
                    answer["reviewer_needed"] = True
                    row["answer"] = answer
            unmapped.append({"question_key": qid, "reason": "domain_unmapped"})
        elif domain not in allowed:
            errors.append(
                f"reviewed row for {qid} names domain '{domain}', "
                "which is not in the official domain list; no question assigned"
            )
            unmapped.append({"question_key": qid, "reason": "domain_unmapped"})
        else:
            row["domain"] = domain
            mapped.append({"question_key": qid, "domain": domain})
        out_questions.append(row)
    status = "mapped" if not unmapped and not errors else "domain_unmapped"
    if errors:
        status = "error"
    if not questions:
        # 0.2.81 (p079): a 0-question run must not report
        # "mapped". "mapped" is vacuous with nothing to map,
        # and it hid the missing input (CKA run 47709112304:
        # status "mapped" with 0 counts while the domains file
        # could not be read). Report the missing input
        # explicitly instead: the list could not be read (when
        # it could not), 0 questions, nothing mapped.
        status = "error"
    flagged: list[dict] = []
    if flag_unmapped and unmapped and not errors:
        status = "mapped_with_flags"
        questions_by_key = {
            str(q.get("question_key") or q.get("id") or "").strip(): q
            for q in questions if isinstance(q, dict)}
        flagged = build_ready_flags(unmapped, questions_by_key,
                                    confidence_map, citation=citation)
    if not questions:
        reason = (
            "official domain list could not be read, so no question "
            "could be validated; 0 questions were found, nothing mapped"
            if domains_missing
            else "no questions were found in the site file, so nothing was mapped"
        )
    elif status == "mapped":
        reason = "every question is mapped from a reviewed row naming an official domain"
    elif status == "mapped_with_flags":
        reason = ("one or more questions are flagged domain_unmapped and go to "
                  "ready with a flag; no domain was invented")
    else:
        reason = "one or more questions have no reviewed row, or a reviewed row is invalid"
    report = {
        "schema_version": 2,
        "status": status,
        "reason": reason,
        "official_domain_count": len(allowed),
        "question_count": len(questions),
        "mapped_count": len(mapped),
        "unmapped_count": len(unmapped),
        "flagged_count": len(flagged),
        "flagged": flagged,
        "mapped": mapped,
        "unmapped": unmapped,
        "held_out_of_scope": held_out_of_scope,
        "errors": errors,
        "promotion_blocker": status != "mapped" and status != "mapped_with_flags",
    }
    return report, out_questions


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--questions", required=True, type=Path)
    ap.add_argument("--mapping", type=Path,
                    help="Reviewed per-question mapping file; omit when none exists")
    ap.add_argument("--domains", required=True, type=Path,
                    help="Official domain list, copied by prepare_exam_workspace.py to <workspace>/domains.json")
    ap.add_argument("--out", required=True, type=Path)
    ap.add_argument("--out-questions", type=Path,
                    help="Optional output file for the questions with domains applied")
    ap.add_argument("--flag-unmapped", action="store_true",
                    help="ORDER-027 t436u: an unmapped question goes to ready "
                    "flagged domain_unmapped (domain Unassigned, "
                    "answer.reviewer_needed true) instead of being held")
    ap.add_argument("--ready-flags-out", type=Path,
                    help="Write the ready-flags sidecar here; implies "
                    "--flag-unmapped. Shape: exams/<CODE>/review/"
                    "ready-flags-<CODE>.json")
    ap.add_argument("--exam", type=str, default=None,
                    help="Exam code for the ready-flags sidecar; default is "
                    "the exam_code in the questions file")
    ap.add_argument("--confidence-file", type=Path, default=None,
                    help="Optional {question_key: confidence_pct} JSON for "
                    "the C1 Z7 confidence of flagged items")
    args = ap.parse_args(argv)
    errors: list[str] = []
    flag_unmapped = bool(args.flag_unmapped or args.ready_flags_out)
    domains_missing = False
    domains_error = ""
    try:
        allowed = load_allowed_domains(args.domains)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        if not flag_unmapped:
            report = {
                "schema_version": 2, "status": "error",
                "reason": f"official domain list could not be read: {exc}",
                "official_domain_list": "missing",
                "official_domain_count": 0, "question_count": 0,
                "mapped_count": 0, "unmapped_count": 0,
                "mapped": [], "unmapped": [], "held_out_of_scope": [],
                "errors": [str(exc)],
                "promotion_blocker": True,
            }
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
            print(json.dumps({"status": "error", "mapped_count": 0,
                              "unmapped_count": 0, "promotion_blocker": True}))
            return 2
        # ORDER-029 item 6: in --flag-unmapped mode a missing
        # list flags every question domain_unmapped instead of
        # erroring with 0 counts. The missing list is recorded
        # in the report note, not in errors: it is a data gap
        # the research step still owes, not a builder fault,
        # and it must not flip the status to error. No reviewed
        # row can be validated without the list, so any row
        # present still fails the run below.
        allowed = set()
        domains_missing = True
        domains_error = str(exc)
    if not allowed and not domains_missing:
        errors.append("official domain list names no domains")
    mapping: dict[str, str] = {}
    out_of_scope: dict[str, str] = {}
    if args.mapping is not None:
        if not args.mapping.is_file():
            errors.append(f"reviewed mapping file not found: {args.mapping}")
        else:
            try:
                mapping, out_of_scope, load_errors = load_reviewed_mapping(args.mapping)
                errors.extend(load_errors)
            except (OSError, ValueError, json.JSONDecodeError) as exc:
                errors.append(f"reviewed mapping file could not be read: {exc}")
    try:
        questions, wrapper = load_questions(args.questions)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        # ORDER-027 t438u: a hold applies only to that single
        # question. When the site file is missing because every
        # question was held, there is nothing to map, so the step
        # writes a report saying so (0 questions) instead of
        # failing with no report. The later phases read this
        # report; without it they would see a stale or missing
        # domain mapping. A missing file is still named in the
        # note, so a typo is visible.
        # 0.2.81 (p079): a 0-question run must not report
        # "mapped" (vacuous with nothing to map; it hid the
        # missing input on CKA run 47709112304). The status is
        # "error" and the reason names the missing input
        # explicitly: the list could not be read (when it could
        # not), 0 questions, nothing mapped.
        if not args.questions.is_file():
            if domains_missing:
                reason = (
                    "official domain list could not be read: "
                    + domains_error
                    + "; no questions file was found, so 0 questions "
                    "were mapped, nothing mapped")
            else:
                reason = ("no questions file was found, so 0 questions "
                          "were mapped, nothing mapped")
            note = ("questions file not found: %s; every "
                    "question was held, so the site file holds "
                    "0 questions" % args.questions)
            if domains_missing:
                note += ("; official domain list could not be read: "
                         + domains_error)
            report = {
                "schema_version": 2,
                "status": "error",
                "reason": reason,
                "note": note,
                "official_domain_list": ("missing" if domains_missing
                                         else "found"),
                "official_domain_count": len(allowed),
                "question_count": 0,
                "mapped_count": 0,
                "unmapped_count": 0,
                "mapped": [],
                "unmapped": [],
                "held_out_of_scope": [],
                "errors": [],
                "promotion_blocker": True,
            }
            args.out.parent.mkdir(parents=True, exist_ok=True)
            args.out.write_text(json.dumps(report, indent=2) + "\n",
                                encoding="utf-8")
            print(json.dumps({
                "status": report["status"],
                "mapped_count": 0,
                "unmapped_count": 0,
                "held_out_of_scope_count": 0,
                "promotion_blocker": True,
            }))
            return 2
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    confidence_map: dict[str, int] = {}
    if args.confidence_file is not None:
        try:
            confidence_map = load_confidence_map(args.confidence_file)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            print(f"ERROR: confidence file could not be read: {exc}", file=sys.stderr)
            return 2
    exam_code = args.exam
    if not exam_code and isinstance(wrapper, dict):
        exam_block = wrapper.get("exam")
        if isinstance(exam_block, dict):
            exam_code = str(exam_block.get("exam_code") or "") or None
    report, out_questions = apply_mapping(questions, mapping, allowed, out_of_scope,
                                          flag_unmapped=flag_unmapped,
                                          confidence_map=confidence_map or None,
                                          citation=guide_source_url(args.domains)
                                          or (first_mapping_citation(args.mapping)
                                              if args.mapping is not None else ""),
                                          exam=exam_code,
                                          domains_missing=domains_missing)
    report["official_domain_list"] = ("missing" if domains_missing
                                      else "found")
    if domains_missing:
        # ORDER-029 item 6: the missing list stays visible in
        # the report. Every question is flagged domain_unmapped
        # because no official list exists to validate a domain
        # against, and the research step still owes the list.
        # 0.2.81 (p079): with 0 questions nothing is flagged,
        # so the note must not say "every question is flagged";
        # it names the missing list and the 0 count instead.
        if report.get("question_count", 0) == 0:
            report["note"] = (
                "official domain list could not be read: "
                + domains_error
                + "; 0 questions were found, nothing mapped")
        else:
            report["note"] = (
                "official domain list could not be read: "
                + domains_error
                + "; no question can be validated against an official "
                "list, so every question is flagged domain_unmapped")
        if report["status"] == "mapped_with_flags":
            report["reason"] = (
                "no official domain list was found, so every "
                "question is flagged domain_unmapped and goes to "
                "ready with a flag; no domain was invented")
    report["errors"] = errors + report["errors"]
    if report["errors"]:
        report["status"] = "error"
        report["promotion_blocker"] = True
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if args.ready_flags_out and report["flagged"]:
        exam_code = args.exam
        if not exam_code and isinstance(wrapper, dict):
            exam_block = wrapper.get("exam")
            if isinstance(exam_block, dict):
                exam_code = str(exam_block.get("exam_code") or "")
        sidecar = {
            "schema_version": 1,
            "exam": exam_code or "",
            "items": report["flagged"],
        }
        args.ready_flags_out.parent.mkdir(parents=True, exist_ok=True)
        args.ready_flags_out.write_text(json.dumps(sidecar, indent=2) + "\n",
                                        encoding="utf-8")
    if args.out_questions and not report["errors"]:
        if wrapper is not None:
            wrapper = {**wrapper, "questions": out_questions}
            args.out_questions.parent.mkdir(parents=True, exist_ok=True)
            args.out_questions.write_text(json.dumps(wrapper, indent=2) + "\n", encoding="utf-8")
        else:
            args.out_questions.parent.mkdir(parents=True, exist_ok=True)
            args.out_questions.write_text(json.dumps(out_questions, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": report["status"],
        "mapped_count": report["mapped_count"],
        "unmapped_count": report["unmapped_count"],
        "flagged_count": report["flagged_count"],
        "held_out_of_scope_count": len(report.get("held_out_of_scope") or []),
        "promotion_blocker": report["promotion_blocker"],
    }))
    return 0 if report["status"] in ("mapped", "mapped_with_flags") else 2


if __name__ == "__main__":
    raise SystemExit(main())
