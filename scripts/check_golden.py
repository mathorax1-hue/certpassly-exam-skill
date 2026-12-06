#!/usr/bin/env python3
"""P13 frozen reference check (ORDER-025 item 3, FULL-PLAN 21.3).

The Run I 2V0-21.23 outputs from results commit
c54e116eb16d82a0107f8c0e2ca92d91c209fddd (short sha c54e116e) are
frozen as a golden set under tests/golden/ in this repo. The golden
set stores counts, question fingerprints and validator results only.
It contains no question text. Large or raw data stays in raw-exam.

Every skill release must reproduce the golden set exactly, or list
each difference with its reason. This script runs the reproduction
check: it derives counts, fingerprints and validator results from a
run dir (the frozen Run I stored inputs, or a fresh run) and compares
them to the golden files. A difference is a failure unless it is
listed in an --allow file with its reason.

Run dir layout (the frozen Run I stored inputs, or a run folder
exams/<CODE>/runs/<id>/):
  questions-index.json                 question fingerprints
  phase-reports/change-report.json     change counts and held ids
  validate-site.json                   validator results
  <CODE>.site-format.v2.json           site file (question count, version)

Golden dir layout (tests/golden/<CODE>/):
  counts.json        change counts, held ids, site question count, version
  fingerprints.json  one entry per question: id and three fingerprints
  validator.json     pass, question count, failure and held counts

Exit 0 when the run matches the golden set (or every difference is
listed in --allow), 1 when an unlisted difference exists, 2 on a
real error (missing input, bad JSON, missing golden file). A failure
is a release blocker, listed with its reason in REPORTS.

No question text, no answer keys, no real receipts and no secrets in
this script, its tests or the golden files. Standard library only.
No network. No AI.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

GOLDEN_SOURCE = "c54e116eb16d82a0107f8c0e2ca92d91c209fddd"


def _load(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def derive_counts(index: dict, change: dict, site: dict) -> dict:
    """Counts from the index, the change report and the site file."""
    counts = dict(change.get("counts") or {})
    held_ids = sorted(
        str(h.get("question_id") or "")
        for h in (change.get("held") or [])
        if isinstance(h, dict) and h.get("question_id"))
    kept = ""
    duplicates = change.get("duplicates") or []
    if isinstance(duplicates, list) and duplicates:
        first = duplicates[0]
        if isinstance(first, dict):
            kept = str(first.get("kept_id") or "")
    exam = site.get("exam") or {}
    return {
        "exam_code": str(index.get("exam_code") or exam.get("exam_code") or ""),
        "source_version": str(exam.get("version") or ""),
        "change_counts": {
            "same": int(counts.get("same") or 0),
            "changed": int(counts.get("changed") or 0),
            "new": int(counts.get("new") or 0),
            "retired": int(counts.get("retired") or 0),
            "duplicate": int(counts.get("duplicate") or 0),
            "export_status_changed": int(counts.get("export_status_changed") or 0),
            "held": int(counts.get("held") or 0),
            "exported": int(counts.get("exported") or 0),
            "incoming": int(counts.get("incoming") or 0),
        },
        "site_question_count": len(site.get("questions") or []),
        "held_question_ids": held_ids,
        "duplicate_kept_id": kept,
    }


def derive_fingerprints(index: dict) -> dict:
    """Fingerprints from the questions index (ids and hashes only)."""
    questions = []
    for q in index.get("questions") or []:
        if not isinstance(q, dict):
            continue
        questions.append({
            "question_id": str(q.get("question_id") or ""),
            "fingerprint": str(q.get("fingerprint") or ""),
            "stem_fingerprint": str(q.get("stem_fingerprint") or ""),
            "image_fingerprint": str(q.get("image_fingerprint") or ""),
            "status": str(q.get("status") or ""),
            "export_status": str(q.get("export_status") or ""),
        })
    questions.sort(key=lambda e: e["question_id"])
    return {
        "exam_code": str(index.get("exam_code") or ""),
        "question_count": len(questions),
        "questions": questions,
    }


def derive_validator(validate: dict) -> dict:
    """Validator results from validate-site.json."""
    return {
        "exam_code": str(validate.get("exam") or ""),
        "pass": bool(validate.get("pass")),
        "questions": int(validate.get("questions") or 0),
        "failure_count": len(validate.get("failures") or []),
        "held_count": len(validate.get("held") or []),
        "import_ready": validate.get("import_ready"),
    }


def _diff_counts(golden: dict, actual: dict) -> list[dict]:
    diffs: list[dict] = []
    if golden.get("exam_code") != actual.get("exam_code"):
        diffs.append({"where": "counts.exam_code",
                      "golden": golden.get("exam_code"),
                      "actual": actual.get("exam_code")})
    if golden.get("source_version") != actual.get("source_version"):
        diffs.append({"where": "counts.source_version",
                      "golden": golden.get("source_version"),
                      "actual": actual.get("source_version")})
    for field in ("same", "changed", "new", "retired", "duplicate",
                  "export_status_changed", "held", "exported", "incoming"):
        if golden.get("change_counts", {}).get(field) != actual.get(
                "change_counts", {}).get(field):
            diffs.append({"where": f"counts.change_counts.{field}",
                          "golden": golden.get("change_counts", {}).get(field),
                          "actual": actual.get("change_counts", {}).get(field)})
    if golden.get("site_question_count") != actual.get("site_question_count"):
        diffs.append({"where": "counts.site_question_count",
                      "golden": golden.get("site_question_count"),
                      "actual": actual.get("site_question_count")})
    if golden.get("held_question_ids") != actual.get("held_question_ids"):
        diffs.append({"where": "counts.held_question_ids",
                      "golden": golden.get("held_question_ids"),
                      "actual": actual.get("held_question_ids")})
    if golden.get("duplicate_kept_id") != actual.get("duplicate_kept_id"):
        diffs.append({"where": "counts.duplicate_kept_id",
                      "golden": golden.get("duplicate_kept_id"),
                      "actual": actual.get("duplicate_kept_id")})
    return diffs


def _diff_fingerprints(golden: dict, actual: dict) -> list[dict]:
    diffs: list[dict] = []
    if golden.get("exam_code") != actual.get("exam_code"):
        diffs.append({"where": "fingerprints.exam_code",
                      "golden": golden.get("exam_code"),
                      "actual": actual.get("exam_code")})
    if golden.get("question_count") != actual.get("question_count"):
        diffs.append({"where": "fingerprints.question_count",
                      "golden": golden.get("question_count"),
                      "actual": actual.get("question_count")})
    gmap = {q["question_id"]: q for q in golden.get("questions") or []}
    amap = {q["question_id"]: q for q in actual.get("questions") or []}
    for qid in sorted(set(gmap) | set(amap)):
        if qid not in amap:
            diffs.append({"where": f"fingerprints.{qid}",
                          "golden": "present", "actual": "missing"})
            continue
        if qid not in gmap:
            diffs.append({"where": f"fingerprints.{qid}",
                          "golden": "missing", "actual": "present"})
            continue
        for field in ("fingerprint", "stem_fingerprint",
                      "image_fingerprint", "status", "export_status"):
            if gmap[qid].get(field) != amap[qid].get(field):
                diffs.append({"where": f"fingerprints.{qid}.{field}",
                              "golden": gmap[qid].get(field),
                              "actual": amap[qid].get(field)})
    return diffs


def _diff_validator(golden: dict, actual: dict) -> list[dict]:
    diffs: list[dict] = []
    if golden.get("exam_code") != actual.get("exam_code"):
        diffs.append({"where": "validator.exam_code",
                      "golden": golden.get("exam_code"),
                      "actual": actual.get("exam_code")})
    for field in ("pass", "questions", "failure_count", "held_count",
                  "import_ready"):
        if golden.get(field) != actual.get(field):
            diffs.append({"where": f"validator.{field}",
                          "golden": golden.get(field),
                          "actual": actual.get(field)})
    return diffs


def compare(golden_dir: Path, index: dict, change: dict, site: dict,
            validate: dict, allowed: list[dict]) -> dict:
    """Compare derived values to the golden files. Returns the report."""
    allowed_where = {str(a.get("where") or ""): str(a.get("reason") or "")
                     for a in allowed if isinstance(a, dict)}
    counts = derive_counts(index, change, site)
    fingerprints = derive_fingerprints(index)
    validator = derive_validator(validate)
    diffs: list[dict] = []
    diffs.extend(_diff_counts(_load(golden_dir / "counts.json"), counts))
    diffs.extend(_diff_fingerprints(
        _load(golden_dir / "fingerprints.json"), fingerprints))
    diffs.extend(_diff_validator(
        _load(golden_dir / "validator.json"), validator))
    listed: list[dict] = []
    unlisted: list[dict] = []
    for diff in diffs:
        reason = allowed_where.get(diff["where"])
        if reason:
            listed.append({**diff, "reason": reason})
        else:
            unlisted.append(diff)
    return {
        "rule": "p13",
        "exam": counts.get("exam_code") or "",
        "golden_source": GOLDEN_SOURCE,
        "status": "passed" if not unlisted else "failed",
        "difference_count": len(diffs),
        "allowed_count": len(listed),
        "unlisted_count": len(unlisted),
        "differences": unlisted,
        "allowed_differences": listed,
        "derived": {
            "change_counts": counts["change_counts"],
            "site_question_count": counts["site_question_count"],
            "fingerprint_count": fingerprints["question_count"],
            "validator_pass": validator["pass"],
        },
    }


def resolve_run_files(run_dir: Path, index: Path | None,
                      change: Path | None, validate: Path | None,
                      site: Path | None) -> dict:
    """Resolve the four run inputs, explicit paths winning over the
    run-dir defaults."""
    resolved: dict[str, Path] = {}
    resolved["index"] = index or (run_dir / "questions-index.json")
    resolved["change"] = (change or
                          (run_dir / "phase-reports" / "change-report.json"))
    resolved["validate"] = validate or (run_dir / "validate-site.json")
    if site is not None:
        resolved["site"] = site
    else:
        found = sorted(run_dir.glob("*.site-format.v2.json"))
        resolved["site"] = found[0] if found else (
            run_dir / "site-format.v2.json")
    return resolved


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--golden", required=True, type=Path,
                    help="golden dir, tests/golden/<CODE>/")
    ap.add_argument("--run-dir", type=Path, default=None,
                    help="run dir holding the four inputs")
    ap.add_argument("--index", type=Path, default=None)
    ap.add_argument("--change-report", type=Path, default=None)
    ap.add_argument("--validate-site", type=Path, default=None)
    ap.add_argument("--site-file", type=Path, default=None)
    ap.add_argument("--allow", type=Path, default=None,
                    help="JSON list of {where, reason} differences that "
                    "are listed and accepted")
    ap.add_argument("--report", type=Path, default=None,
                    help="where to write the JSON report")
    args = ap.parse_args(argv)
    if args.run_dir is None and (args.index is None or args.change_report is None
                                 or args.validate_site is None
                                 or args.site_file is None):
        print("ERROR: give --run-dir or all four input paths",
              file=sys.stderr)
        return 2
    run_dir = args.run_dir or Path(".")
    files = resolve_run_files(run_dir, args.index, args.change_report,
                              args.validate_site, args.site_file)
    for name, path in files.items():
        if not path.is_file():
            print(f"ERROR: {name} not found: {path}", file=sys.stderr)
            return 2
    for name in ("counts.json", "fingerprints.json", "validator.json"):
        if not (args.golden / name).is_file():
            print(f"ERROR: golden file missing: {args.golden / name}",
                  file=sys.stderr)
            return 2
    allowed: list[dict] = []
    if args.allow is not None:
        if not args.allow.is_file():
            print(f"ERROR: allow file not found: {args.allow}",
                  file=sys.stderr)
            return 2
        allowed = _load(args.allow)
        if not isinstance(allowed, list):
            print("ERROR: allow file must be a JSON list",
                  file=sys.stderr)
            return 2
    try:
        index = _load(files["index"])
        change = _load(files["change"])
        site = _load(files["site"])
        validate = _load(files["validate"])
        report = compare(args.golden, index, change, site, validate, allowed)
    except (OSError, ValueError, KeyError) as exc:
        print(f"ERROR: cannot compare: {exc}", file=sys.stderr)
        return 2
    for diff in report["differences"]:
        print(f"DIFF {diff['where']}: golden={diff['golden']!r} "
              f"actual={diff['actual']!r}")
    for diff in report["allowed_differences"]:
        print(f"ALLOWED {diff['where']}: {diff['reason']}")
    print(f"status: {report['status']} "
          f"({report['difference_count']} differences, "
          f"{report['allowed_count']} listed, "
          f"{report['unlisted_count']} unlisted)")
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2) + "\n",
                               encoding="utf-8")
    return 0 if report["status"] == "passed" else 1


if __name__ == "__main__":
    raise SystemExit(main())
