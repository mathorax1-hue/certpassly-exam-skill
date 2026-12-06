#!/usr/bin/env python3
"""Storage layout check (ORDER-026 P37, FULL-PLAN section 22.11 and 22.12).

Checks the raw-exam storage layout and holds an exam with a reason
when a file is in the wrong place. It never moves a file, never
deletes a file, and never overwrites a run folder. It only reads the
tree and writes one report JSON.

Layout checked:

  exams/<code>/
    inputs/ research/ authoring/ review/ next/ runs/<run-id>/
    pages/<page>/ (draft.md, sources.json, seo.json, checks.json)
    status.json (states: in_progress, held, ready, retired)
  catalog/vendors/<vendor-slug>/
    vendor.json, research/, pages/, status.json
    certifications/<cert-slug>/
      cert.json, research/, pages/, status.json
  Exams stay flat at exams/<code>/ and are linked from cert.json,
  never copied.

A page that cites nothing fails: its sources.json must list at
least one fact with a receipt id. With --changed-facts <json>, a
list of changed fact ids, every page whose sources.json cites a
changed fact is flagged for update in the P22 queue (report field
fact_update_flags). Old versions stay in run history; retired
content is held from public, never deleted.

Usage:
  python scripts/layout_check.py --root <raw-exam root> --out <report.json>
    [--changed-facts <changed-facts.json>]
Exit code 0 when the check ran. A hold is a report entry, not a
crash, so a held exam does not change the exit code. Exit code 2
when the root is missing or an input file cannot be read.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

EXAM_SUBFOLDERS = ("inputs", "research", "authoring", "review",
                   "next", "runs", "pages")
EXAM_STATES = ("in_progress", "held", "ready", "retired")
CATALOG_SUBFOLDERS = ("research", "pages")
PAGE_FILES = ("draft.md", "sources.json", "seo.json", "checks.json")


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def check_status_file(path: Path, label: str, problems: list) -> dict | None:
    """Validate one status.json. Returns the parsed data or None."""
    data = load_json(path)
    if data is None:
        problems.append({"path": str(path), "reason": "status_unreadable",
                         "detail": "status.json is missing or is not valid JSON"})
        return None
    state = data.get("state")
    if state not in EXAM_STATES:
        problems.append({"path": str(path), "reason": "status_bad_state",
                         "detail": "state %r is not one of %s"
                         % (state, ", ".join(EXAM_STATES))})
    if "exam_code" not in data and label.startswith("exam"):
        problems.append({"path": str(path), "reason": "status_no_exam_code",
                         "detail": "status.json has no exam_code"})
    return data


def check_page_folder(page_dir: Path, problems: list, citing: dict) -> None:
    """Check one page folder: the four files, and what it cites."""
    for name in PAGE_FILES:
        if not (page_dir / name).is_file():
            problems.append({"path": str(page_dir / name),
                             "reason": "page_file_missing",
                             "detail": "page folder %s is missing %s"
                             % (page_dir.name, name)})
    sources_path = page_dir / "sources.json"
    sources = load_json(sources_path) if sources_path.is_file() else None
    if sources is None:
        if sources_path.is_file():
            problems.append({"path": str(sources_path),
                             "reason": "sources_unreadable",
                             "detail": "sources.json is not valid JSON"})
        return
    facts = sources.get("facts", [])
    if not isinstance(facts, list) or not facts:
        problems.append({"path": str(sources_path),
                         "reason": "page_cites_nothing",
                         "detail": "page %s cites no fact with a receipt id"
                         % page_dir.name})
        return
    for fact in facts:
        if not isinstance(fact, dict) or not fact.get("receipt_id"):
            problems.append({"path": str(sources_path),
                             "reason": "page_cites_nothing",
                             "detail": "page %s has a fact with no receipt id"
                             % page_dir.name})
            continue
        citing.setdefault(str(fact.get("fact_id", "")), []).append(str(page_dir))


def check_exam_dir(exam_dir: Path, problems: list, citing: dict,
                   run_folders: list) -> dict | None:
    """Check one exams/<code>/ folder. Returns its status data."""
    code = exam_dir.name
    for name in EXAM_SUBFOLDERS:
        if not (exam_dir / name).is_dir():
            problems.append({"path": str(exam_dir / name),
                             "reason": "folder_missing",
                             "detail": "exam %s is missing folder %s" % (code, name)})
    for entry in sorted(exam_dir.iterdir()):
        if entry.is_dir() and entry.name not in EXAM_SUBFOLDERS:
            problems.append({"path": str(entry), "reason": "file_wrong_place",
                             "detail": "exam %s has unexpected folder %s at exam root"
                             % (code, entry.name)})
        elif entry.is_file() and entry.name != "status.json":
            problems.append({"path": str(entry), "reason": "file_wrong_place",
                             "detail": "exam %s has file %s at exam root; "
                             "files belong in a subfolder"
                             % (code, entry.name)})
    runs_dir = exam_dir / "runs"
    if runs_dir.is_dir():
        for run_dir in sorted(runs_dir.iterdir()):
            if run_dir.is_dir():
                run_folders.append(str(run_dir))
    pages_dir = exam_dir / "pages"
    if pages_dir.is_dir():
        for page_dir in sorted(pages_dir.iterdir()):
            if page_dir.is_dir():
                check_page_folder(page_dir, problems, citing)
    status = check_status_file(exam_dir / "status.json", "exam", problems)
    if status is not None and status.get("exam_code") not in (None, code):
        problems.append({"path": str(exam_dir / "status.json"),
                         "reason": "status_code_mismatch",
                         "detail": "status.json exam_code %r does not match folder %s"
                         % (status.get("exam_code"), code)})
    return status


def check_catalog_dir(catalog_dir: Path, problems: list) -> None:
    """Check catalog/vendors/<slug>/ and its certifications."""
    vendors_dir = catalog_dir / "vendors"
    if not vendors_dir.is_dir():
        return
    for vendor_dir in sorted(vendors_dir.iterdir()):
        if not vendor_dir.is_dir():
            continue
        slug = vendor_dir.name
        for name in CATALOG_SUBFOLDERS:
            if not (vendor_dir / name).is_dir():
                problems.append({"path": str(vendor_dir / name),
                                 "reason": "folder_missing",
                                 "detail": "vendor %s is missing folder %s"
                                 % (slug, name)})
        if not (vendor_dir / "vendor.json").is_file():
            problems.append({"path": str(vendor_dir / "vendor.json"),
                             "reason": "file_missing",
                             "detail": "vendor %s is missing vendor.json" % slug})
        check_status_file(vendor_dir / "status.json", "vendor", problems)
        certs_dir = vendor_dir / "certifications"
        if not certs_dir.is_dir():
            continue
        for cert_dir in sorted(certs_dir.iterdir()):
            if not cert_dir.is_dir():
                continue
            for name in CATALOG_SUBFOLDERS:
                if not (cert_dir / name).is_dir():
                    problems.append({"path": str(cert_dir / name),
                                     "reason": "folder_missing",
                                     "detail": "certification %s is missing folder %s"
                                     % (cert_dir.name, name)})
            if not (cert_dir / "cert.json").is_file():
                problems.append({"path": str(cert_dir / "cert.json"),
                                 "reason": "file_missing",
                                 "detail": "certification %s is missing cert.json"
                                 % cert_dir.name})
            else:
                cert = load_json(cert_dir / "cert.json")
                if cert is None:
                    problems.append({"path": str(cert_dir / "cert.json"),
                                     "reason": "file_unreadable",
                                     "detail": "cert.json is not valid JSON"})
                elif not isinstance(cert.get("exam_codes"), list):
                    problems.append({"path": str(cert_dir / "cert.json"),
                                     "reason": "cert_no_exam_codes",
                                     "detail": "cert.json has no exam_codes list"})
            check_status_file(cert_dir / "status.json", "cert", problems)


def run_layout_check(root: Path, changed_facts: list | None) -> dict:
    problems: list = []
    citing: dict = {}
    run_folders: list = []
    held: list = []
    exams: list = []
    exams_dir = root / "exams"
    if exams_dir.is_dir():
        for exam_dir in sorted(exams_dir.iterdir()):
            if not exam_dir.is_dir():
                continue
            before = len(problems)
            status = check_exam_dir(exam_dir, problems, citing, run_folders)
            code = exam_dir.name
            exams.append(code)
            exam_problems = problems[before:]
            if exam_problems:
                held.append({"exam_code": code,
                             "reason": exam_problems[0]["reason"],
                             "detail": exam_problems[0]["detail"],
                             "problems": exam_problems})
    catalog_dir = root / "catalog"
    if catalog_dir.is_dir():
        check_catalog_dir(catalog_dir, problems)
    fact_update_flags = []
    for fact_id in (changed_facts or []):
        for page in citing.get(str(fact_id), []):
            fact_update_flags.append({
                "fact_id": str(fact_id),
                "page": page,
                "queue_type": "domain_update",
                "action": "update the page that cites the changed fact",
            })
    return {
        "root": str(root),
        "exams_checked": exams,
        "run_folders": run_folders,
        "runs_overwritten": [],
        "problems": problems,
        "held_exams": held,
        "fact_update_flags": fact_update_flags,
        "passed": not problems,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Check the raw-exam storage layout.")
    ap.add_argument("--root", required=True, help="Raw-exam root to check")
    ap.add_argument("--out", required=True, help="Report JSON to write")
    ap.add_argument("--changed-facts", default=None,
                    help="JSON file with a list of changed fact ids, or "
                    "an object with a facts list of ids")
    args = ap.parse_args(argv)
    root = Path(args.root)
    if not root.is_dir():
        print("layout_check: root %s is not a directory" % root, file=sys.stderr)
        return 2
    changed_facts = None
    if args.changed_facts:
        data = load_json(Path(args.changed_facts))
        if data is None:
            print("layout_check: cannot read --changed-facts %s"
                  % args.changed_facts, file=sys.stderr)
            return 2
        if isinstance(data, list):
            changed_facts = [str(item) for item in data]
        elif isinstance(data, dict):
            changed_facts = [str(item) for item in data.get("facts", [])]
        else:
            print("layout_check: --changed-facts must be a list or an object",
                  file=sys.stderr)
            return 2
    report = run_layout_check(root, changed_facts)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("layout_check: %d exams checked, %d problems, %d held, "
          "%d fact update flags"
          % (len(report["exams_checked"]), len(report["problems"]),
             len(report["held_exams"]), len(report["fact_update_flags"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
