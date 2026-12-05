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
- --out: the mapping report (JSON).
- --out-questions: optional output file for the questions with domains
  applied. Mapped questions carry "domain"; unmapped questions carry no
  domain key at all.

A row naming a domain that is not in the allowed list fails the run: no
question is assigned, the report lists the error, and the exit code is 2.
Conflicting rows for one question (two different domains) fail the same
way. Exit 0 only when every question is mapped.

ORDER-020 W3: a row with status held_out_of_scope (or domain
held_out_of_scope) marks a question the current guide excludes. It
carries a citation naming the guide rule, not a domain. Such a row is
reported under held_out_of_scope and never counts as unmapped, so the
status stays "mapped" when every exported question is mapped. A row
that names a question which IS in the site file is an error: a held
question cannot be exported, so the two records contradict each other.
Row keys must use the same form as the site file (exam-prefixed).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path


def _load_json(path: Path) -> object:
    return json.loads(path.read_text(encoding="utf-8"))


def load_allowed_domains(path: Path) -> set[str]:
    """Allowed domain names from an official domain-list file."""
    data = _load_json(path)
    names: set[str] = set()
    rows: list = []
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        if isinstance(data.get("domains"), list):
            rows = data["domains"]
        elif isinstance(data.get("domain_names"), list):
            rows = data["domain_names"]
    for row in rows:
        if isinstance(row, str):
            name = row.strip()
        elif isinstance(row, dict):
            name = str(row.get("domain_name") or row.get("name") or "").strip()
        else:
            name = ""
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
        domain = str(row.get("domain") or row.get("domain_name") or row.get("name") or "").strip()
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
        if not domain:
            errors.append(f"mapping row names no question or no domain: {row!r}")
            continue
        if qid in mapping and mapping[qid] != domain:
            errors.append(
                f"conflicting reviewed rows for {qid}: "
                f"'{mapping[qid]}' and '{domain}'"
            )
            continue
        mapping[qid] = domain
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
                  out_of_scope: dict[str, str] | None = None) -> tuple[dict, list[dict]]:
    """Apply reviewed rows. Returns (report, questions with domains set).

    ORDER-020 W3: out-of-scope rows are informational, not errors:
    they name held questions, which are never in the site file, so
    they never count as unmapped and never change the status. A row
    that names a question which IS in the site file is an error: a
    held question cannot be exported.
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
    for qid in sorted((out_of_scope or {})):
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
        if domain is None:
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
    report = {
        "schema_version": 2,
        "status": status,
        "reason": (
            "every question is mapped from a reviewed row naming an official domain"
            if status == "mapped"
            else "one or more questions have no reviewed row, or a reviewed row is invalid"
        ),
        "official_domain_count": len(allowed),
        "question_count": len(questions),
        "mapped_count": len(mapped),
        "unmapped_count": len(unmapped),
        "mapped": mapped,
        "unmapped": unmapped,
        "held_out_of_scope": held_out_of_scope,
        "errors": errors,
        "promotion_blocker": status != "mapped",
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
    args = ap.parse_args(argv)
    errors: list[str] = []
    try:
        allowed = load_allowed_domains(args.domains)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        report = {
            "schema_version": 2, "status": "error",
            "reason": f"official domain list could not be read: {exc}",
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
    if not allowed:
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
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    report, out_questions = apply_mapping(questions, mapping, allowed, out_of_scope)
    report["errors"] = errors + report["errors"]
    if report["errors"]:
        report["status"] = "error"
        report["promotion_blocker"] = True
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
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
        "held_out_of_scope_count": len(report.get("held_out_of_scope") or []),
        "promotion_blocker": report["promotion_blocker"],
    }))
    return 0 if report["status"] == "mapped" else 2


if __name__ == "__main__":
    raise SystemExit(main())
