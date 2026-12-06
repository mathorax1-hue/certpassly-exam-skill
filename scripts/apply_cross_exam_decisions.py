#!/usr/bin/env python3
"""Apply cross-exam pick-one decisions for one exam (P10, ORDER-028 item A).

Reads a cross-exam duplicates report (scripts/cross_exam_dupes.py)
and the owner-corrections files that hold the owner's pick-one
decisions, and writes the holds file for one exam. The kept
question stays; the dropped question is held with a reason
naming the decision; a keep-both or mark-as-variant decision
holds nothing. Without a decision the pair stays flagged only:
collisions are reported, never held (P10 flag-only rule).

The decision may have been recorded while answering either
exam's pack, so both exams' corrections files are read. The
canonical spots are exams/<CODE>/review/owner-corrections.json
under the workspace root, plus review/owner-corrections.json
under the root. Explicit --corrections paths come first and win
for the same fingerprint.

A hold applies only to that single question (t438u). This step
never fails a build: it always exits 0 when the report reads,
even when pairs are found or decisions are missing. Only a
missing or unreadable report fails, with exit 2.

Usage:
  python scripts/apply_cross_exam_decisions.py \\
    --report <cross_exam_duplicates.json> --exam-code <CODE> \\
    --out <cross-exam-holds-<CODE>.json> \\
    [--corrections <owner-corrections.json> ...] [--root <root>]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import cross_exam_decisions as ced  # noqa: E402


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def apply(report_path, exam_code, out_path, corrections=None,
          root=None) -> dict:
    """Apply decisions for one exam. Returns the holds document."""
    report = ced.load_report(report_path)
    if report is None:
        raise ValueError("cross-exam report not found or not valid JSON: %s"
                         % report_path)
    pairs = ced.pairs_from_report(report)
    cert = str(report.get("cert") or "").strip()
    exam_codes = []
    for pair in pairs:
        for code in (pair.get("exam_a"), pair.get("exam_b")):
            code = str(code or "").strip()
            if code and code not in exam_codes:
                exam_codes.append(code)
    files = ced.find_decision_files(root, exam_codes,
                                    explicit=corrections)
    decisions = ced.load_decisions(files)
    result = ced.apply_decisions(pairs, decisions, cert=cert)
    doc = {
        "exam": exam_code,
        "cert": cert,
        "generated_at": utc_now(),
        "report": str(report_path),
        "decision_files": [str(p) for p in files],
        "counts": {
            "pairs": len(pairs),
            "decided": result["decided"],
            "undecided": result["undecided"],
            "ignored": len(result["ignored"]),
            "held": len(ced.holds_for_exam(result, exam_code)),
            "kept": len(ced.kept_for_exam(result, exam_code)),
        },
        "holds": ced.holds_for_exam(result, exam_code),
        "kept": ced.kept_for_exam(result, exam_code),
        "ignored": result["ignored"],
    }
    out_path = Path(out_path)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    return doc


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--report", required=True, type=Path,
                    help="Cross-exam duplicates report JSON")
    ap.add_argument("--exam-code", required=True,
                    help="Exam the holds file is written for")
    ap.add_argument("--out", required=True, type=Path,
                    help="Holds JSON to write")
    ap.add_argument("--corrections", action="append", default=None,
                    help="Owner-corrections file holding decisions "
                         "(repeatable; explicit paths win)")
    ap.add_argument("--root", default=None,
                    help="Workspace root holding exams/<CODE>/review/ "
                         "and review/ owner-corrections files")
    args = ap.parse_args(argv)
    try:
        doc = apply(args.report, args.exam_code, args.out,
                    corrections=args.corrections, root=args.root)
    except ValueError as exc:
        print("error: %s" % exc, file=sys.stderr)
        return 2
    print(json.dumps({
        "exam": doc["exam"],
        "pairs": doc["counts"]["pairs"],
        "decided": doc["counts"]["decided"],
        "undecided": doc["counts"]["undecided"],
        "ignored": doc["counts"]["ignored"],
        "held": doc["counts"]["held"],
        "kept": doc["counts"]["kept"],
        "out": str(args.out),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
