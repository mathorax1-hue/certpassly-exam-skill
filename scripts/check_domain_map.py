#!/usr/bin/env python3
"""Check a reviewed per-question domain map against the official list.

A question is mapped only when a reviewed row names it and one official
domain. The mapping file holds reviewed rows; the domains file holds the
official domain names (docs/musi/domains/<exam>.json). This script only
checks: it never assigns a domain and never writes Unassigned.

When the mapping file is missing, every question is listed as
domain_unmapped and promotion stays blocked (exit 1, with a
promotion_blocked flag in the report). A row naming a domain that is
not in the allowed list fails that question (domain_unmapped, with the
unknown domain named in the error).

ORDER-028 item B: --ready-flags names the ready-flags sidecar
(exams/<CODE>/review/ready-flags-<CODE>.json). A question the
sidecar flags domain_unmapped is reported under "flagged", not
under "unmapped": it goes to ready with its flag, never as held
and never as a promotion blocker. When every unmapped question
is flagged, the status is mapped_with_flags and the exit code
is 0. The sidecar is read through scripts/ready_flags.py, the
one sidecar reader; this script never assigns a domain and
never writes Unassigned.

Inputs are explicit CLI paths. Both the mapping file and the domains
file accept a plain list or an object holding the list, so the checked
formats are: rows as a list of {"question_key", "domain"} or an object
with a "rows", "mapped", "mapping" or "mappings" list (the research
step writes "mappings"); domains as a list of names,
a list of {"domain_name": ...} or {"name": ...} rows (the research
step writes "domain_name"), or an object with a "domains" list.

Usage:
  python scripts/check_domain_map.py --questions <site file.json>
      --mapping <reviewed mapping.json> --domains <official domains.json>
      --output <report.json> [--ready-flags <ready-flags-<CODE>.json>]
Exit codes: 0 every question mapped, or every unmapped question
flagged domain_unmapped in the sidecar, 1 one or more unmapped,
2 usage error.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from ready_flags import read_sidecar  # noqa: E402


def _load_json(path: Path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _question_keys(site: dict) -> list[str]:
    questions = site.get("questions")
    if not isinstance(questions, list):
        return []
    keys: list[str] = []
    for index, question in enumerate(questions):
        if isinstance(question, dict):
            key = str(question.get("question_key") or question.get("id") or "")
        else:
            key = ""
        keys.append(key or "index %d" % index)
    return keys


def _mapping_rows(data) -> list[dict]:
    """Reviewed rows from a list or an object holding the list."""
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        rows = None
        for field in ("rows", "mapped", "mapping", "mappings"):
            if isinstance(data.get(field), list):
                rows = data[field]
                break
        if rows is None:
            rows = []
    else:
        rows = []
    out = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = str(row.get("question_key") or row.get("id") or "").strip()
        domain = str(row.get("domain") or "").strip()
        if key:
            out.append({"question_key": key, "domain": domain})
    return out


def _domain_names(data) -> list[str]:
    """Official domain names from a list or an object holding the list."""
    if isinstance(data, dict):
        items = None
        for field in ("domains", "names"):
            if isinstance(data.get(field), list):
                items = data[field]
                break
        if items is None:
            items = []
    elif isinstance(data, list):
        items = data
    else:
        items = []
    names = []
    for item in items:
        if isinstance(item, str) and item.strip():
            names.append(item.strip())
        elif isinstance(item, dict):
            name = str(item.get("domain_name") or item.get("name")
                       or "").strip()
            if name:
                names.append(name)
    return names


def _flagged_unmapped(sidecar_path: Path | None) -> dict[str, dict]:
    """Sidecar entries flagged domain_unmapped, by question key.

    The sidecar is read through scripts/ready_flags.py, the one
    sidecar reader. A missing or unreadable sidecar means no
    item is flagged, so the check keeps today's behavior.
    """
    if sidecar_path is None:
        return {}
    try:
        data = read_sidecar(sidecar_path)
    except (OSError, ValueError):
        return {}
    out: dict[str, dict] = {}
    for entry in data.get("items") or []:
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("question_key") or "").strip()
        if key and "domain_unmapped" in (entry.get("flags") or []):
            out[key] = entry
    return out


def _flagged_row(key: str, entry: dict) -> dict:
    """A flagged-ready row for one sidecar-flagged question.

    The citation (ORDER-028 addendum A1 ruling 1) travels with
    the row when the sidecar entry carries one, so the reviewer
    sees the official guide URL behind the flag.
    """
    row: dict = {"question_key": key, "reason": "domain_unmapped",
                 "flag": "domain_unmapped"}
    reason = str(entry.get("flag_reason") or "").strip()
    if reason:
        row["flag_reason"] = reason
    pct = entry.get("confidence_pct")
    if isinstance(pct, int) and not isinstance(pct, bool):
        row["confidence_pct"] = pct
    citation = str(entry.get("citation") or "").strip()
    if citation:
        row["citation"] = citation
    return row


def check(questions_path: Path, mapping_path: Path,
          domains_path: Path,
          ready_flags_path: Path | None = None) -> dict:
    """Check the map. Returns the report dict."""
    report: dict = {
        "schema_version": 1,
        "status": "domain_unmapped",
        "reason": "",
        "mapping_file": str(mapping_path),
        "domains_file": str(domains_path),
        "question_count": 0,
        "mapped_count": 0,
        "unmapped_count": 0,
        "flagged_count": 0,
        "mapped": [],
        "unmapped": [],
        "flagged": [],
        "promotion_blocker": True,
        "promotion_blocked": True,
    }
    try:
        site = _load_json(questions_path)
    except (OSError, ValueError) as exc:
        report["reason"] = "cannot read questions file: %s" % exc
        return report
    if not isinstance(site, dict):
        report["reason"] = "questions file is not a JSON object"
        return report
    keys = _question_keys(site)
    report["question_count"] = len(keys)
    flagged = _flagged_unmapped(ready_flags_path)

    allowed: list[str] = []
    if domains_path.is_file():
        try:
            allowed = _domain_names(_load_json(domains_path))
        except (OSError, ValueError):
            allowed = []
    if not domains_path.is_file() or not allowed:
        report["reason"] = ("no official domain list is saved at %s"
                            % domains_path)
        for key in keys:
            if key in flagged:
                report["flagged"].append(
                    _flagged_row(key, flagged[key]))
            else:
                report["unmapped"].append(
                    {"question_key": key, "reason": "domain_unmapped",
                     "error": "no official domain list"})
        report["unmapped_count"] = len(report["unmapped"])
        report["flagged_count"] = len(report["flagged"])
        if not report["unmapped"]:
            report["status"] = "mapped_with_flags" \
                if report["flagged"] else "mapped"
            report["reason"] = (
                "%d of %d questions are flagged domain_unmapped "
                "and go to ready with a flag"
                % (len(report["flagged"]), len(keys))) \
                if report["flagged"] else \
                "every question names one official domain"
            report["promotion_blocker"] = False
            report["promotion_blocked"] = False
        return report

    rows: list[dict] = []
    mapping_missing = not mapping_path.is_file()
    if mapping_missing:
        report["reason"] = "reviewed mapping file is missing: %s" % mapping_path
    else:
        try:
            rows = _mapping_rows(_load_json(mapping_path))
        except (OSError, ValueError) as exc:
            report["reason"] = "cannot read mapping file: %s" % exc
            rows = []
    by_key: dict[str, str] = {}
    for row in rows:
        # A later reviewed row for the same question wins.
        by_key[row["question_key"]] = row["domain"]

    mapped: list[dict] = []
    unmapped: list[dict] = []
    flagged_rows: list[dict] = []
    for key in keys:
        domain = by_key.get(key)
        if domain is None or not domain:
            if key in flagged:
                flagged_rows.append(_flagged_row(key, flagged[key]))
            else:
                unmapped.append({"question_key": key,
                                 "reason": "domain_unmapped",
                                 "error": "no reviewed mapping row"})
        elif domain not in allowed:
            if key in flagged:
                flagged_rows.append(_flagged_row(key, flagged[key]))
            else:
                unmapped.append({"question_key": key,
                                 "reason": "domain_unmapped",
                                 "error": "unknown_domain: %s" % domain})
        else:
            mapped.append({"question_key": key, "domain": domain})
    report["mapped"] = mapped
    report["unmapped"] = unmapped
    report["flagged"] = flagged_rows
    report["mapped_count"] = len(mapped)
    report["unmapped_count"] = len(unmapped)
    report["flagged_count"] = len(flagged_rows)
    if not unmapped and not flagged_rows:
        report["status"] = "mapped"
        report["reason"] = "every question names one official domain"
        report["promotion_blocker"] = False
        report["promotion_blocked"] = False
    elif not unmapped:
        report["status"] = "mapped_with_flags"
        report["reason"] = (
            "%d of %d questions are flagged domain_unmapped and go "
            "to ready with a flag" % (len(flagged_rows), len(keys)))
        report["promotion_blocker"] = False
        report["promotion_blocked"] = False
    elif not report["reason"]:
        report["reason"] = "%d of %d questions are domain_unmapped" % (
            len(unmapped), len(keys))
    return report


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--questions", required=True, type=Path,
                    help="site v2 file with the questions to check")
    ap.add_argument("--mapping", required=True, type=Path,
                    help="reviewed per-question mapping file")
    ap.add_argument("--domains", required=True, type=Path,
                    help="official domain names file")
    ap.add_argument("--ready-flags", type=Path, default=None,
                    help="ready-flags sidecar JSON "
                    "(exams/<CODE>/review/ready-flags-<CODE>.json). "
                    "A question the sidecar flags domain_unmapped "
                    "is reported flagged, not unmapped, and does "
                    "not block promotion.")
    ap.add_argument("--output", required=True, type=Path,
                    help="write the JSON report to this path")
    args = ap.parse_args(argv)
    if not args.questions.is_file():
        print("ERROR: questions file not found: %s" % args.questions,
              file=sys.stderr)
        return 2
    report = check(args.questions, args.mapping, args.domains,
                   args.ready_flags)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(report, indent=2) + "\n",
                           encoding="utf-8")
    print(json.dumps({
        "status": report["status"],
        "question_count": report["question_count"],
        "mapped_count": report["mapped_count"],
        "unmapped_count": report["unmapped_count"],
        "flagged_count": report["flagged_count"],
        "promotion_blocked": report["promotion_blocked"],
        "output": str(args.output),
    }))
    return 0 if report["status"] in ("mapped", "mapped_with_flags") else 1


if __name__ == "__main__":
    raise SystemExit(main())
