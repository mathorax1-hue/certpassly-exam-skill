#!/usr/bin/env python3
"""Owner progress page (ORDER-026 P44, FULL-PLAN section 22.19).

Reads every exams/<code>/status.json and builds one status file:
owner-progress.json and a readable owner-progress.md, showing each
exam's stage, held items with reasons, and what needs the owner.
It is rebuilt on every run. It never edits a status.json. An exam
folder with no status.json is listed under missing_status, not
silently dropped.

status.json per exam:
  {"exam_code": "ACM-100", "state": "in_progress|held|ready|retired",
   "held_items": [{"id": "...", "reason": "..."}],
   "needs_owner": ["..."], "last_run": "...", "updated_at": "..."}

Usage:
  python scripts/owner_progress.py --exams-dir <exams dir>
    --out-dir <dir for owner-progress.json and owner-progress.md>
Exit code 0 when the files were built. Exit code 2 when the exams
dir is missing or unreadable.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

EXAM_STATES = ("in_progress", "held", "ready", "retired")


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def collect_exams(exams_dir: Path) -> tuple[list, list, list]:
    """Return (exams, missing_status, unreadable_status)."""
    exams = []
    missing = []
    unreadable = []
    for exam_dir in sorted(exams_dir.iterdir()):
        if not exam_dir.is_dir():
            continue
        code = exam_dir.name
        status_path = exam_dir / "status.json"
        if not status_path.is_file():
            missing.append(code)
            continue
        status = load_json(status_path)
        if not isinstance(status, dict):
            unreadable.append({"exam_code": code,
                               "reason": "status_unreadable",
                               "detail": "status.json is not valid JSON"})
            continue
        state = status.get("state")
        held_items = status.get("held_items")
        if not isinstance(held_items, list):
            held_items = []
        needs_owner = status.get("needs_owner")
        if not isinstance(needs_owner, list):
            needs_owner = []
        exams.append({
            "exam_code": str(status.get("exam_code", code)),
            "state": state if state in EXAM_STATES else "held",
            "state_note": "" if state in EXAM_STATES else
            "state %r is not a known state, shown as held" % (state,),
            "held_items": held_items,
            "needs_owner": needs_owner,
            "last_run": str(status.get("last_run", "") or ""),
            "updated_at": str(status.get("updated_at", "") or ""),
        })
    return exams, missing, unreadable


def build_markdown(report: dict) -> str:
    lines = ["# Owner progress", "",
             "Built %s. Rebuilt on every run from each exam status.json."
             % report["generated_at"], "",
             "## Exams", ""]
    for exam in report["exams"]:
        lines.append("### %s (%s)" % (exam["exam_code"], exam["state"]))
        if exam["state_note"]:
            lines.append("- Note: %s" % exam["state_note"])
        if exam["last_run"]:
            lines.append("- Last run: %s" % exam["last_run"])
        if exam["updated_at"]:
            lines.append("- Updated: %s" % exam["updated_at"])
        if exam["held_items"]:
            lines.append("- Held items:")
            for item in exam["held_items"]:
                if isinstance(item, dict):
                    lines.append("  - %s: %s" % (item.get("id", "?"),
                                                 item.get("reason", "?")))
                else:
                    lines.append("  - %s" % item)
        else:
            lines.append("- Held items: none")
        if exam["needs_owner"]:
            lines.append("- Needs owner:")
            for item in exam["needs_owner"]:
                lines.append("  - %s" % item)
        else:
            lines.append("- Needs owner: nothing")
        lines.append("")
    if report["missing_status"]:
        lines.append("## Missing status.json")
        lines.append("")
        for code in report["missing_status"]:
            lines.append("- %s: status.json is missing, listed here, not dropped"
                         % code)
        lines.append("")
    if report["unreadable_status"]:
        lines.append("## Unreadable status.json")
        lines.append("")
        for item in report["unreadable_status"]:
            lines.append("- %s: %s" % (item["exam_code"], item["detail"]))
        lines.append("")
    owner_items = [item for exam in report["exams"]
                   for item in exam["needs_owner"]]
    lines.append("## What needs the owner")
    lines.append("")
    if owner_items:
        for item in owner_items:
            lines.append("- %s" % item)
    else:
        lines.append("Nothing needs the owner right now.")
    lines.append("")
    return "\n".join(lines)


def run_owner_progress(exams_dir: Path) -> tuple[dict, str]:
    exams, missing, unreadable = collect_exams(exams_dir)
    report = {
        "generated_at": utc_now(),
        "exams": exams,
        "missing_status": missing,
        "unreadable_status": unreadable,
        "owner_items": [item for exam in exams
                        for item in exam["needs_owner"]],
        "counts_by_state": {state: sum(1 for exam in exams
                                       if exam["state"] == state)
                            for state in EXAM_STATES},
    }
    return report, build_markdown(report)


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Build the owner progress page.")
    ap.add_argument("--exams-dir", required=True, help="Dir holding exams/<code>/ folders")
    ap.add_argument("--out-dir", required=True, help="Dir for owner-progress.json and owner-progress.md")
    args = ap.parse_args(argv)
    exams_dir = Path(args.exams_dir)
    if not exams_dir.is_dir():
        print("owner_progress: exams dir %s is not a directory"
              % exams_dir, file=sys.stderr)
        return 2
    report, markdown = run_owner_progress(exams_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "owner-progress.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8")
    (out_dir / "owner-progress.md").write_text(markdown, encoding="utf-8")
    print("owner_progress: %d exams, %d missing status.json, %d owner items"
          % (len(report["exams"]), len(report["missing_status"]),
             len(report["owner_items"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
