#!/usr/bin/env python3
"""Vendor change watch (ORDER-026 P38, FULL-PLAN section 22.13).

A weekly check of one official exam guide page against the stored
facts and receipts. It takes stored facts and a guide page snapshot
and flags a new guide version, a retirement notice, or changed
objectives. Each flag opens a task in the P22 queue (type
domain_update) to update domains.json and the pages that cite the
changed facts. The task is written into the exam NEXT.json file.

A retired exam is marked retired and held in its status.json: the
state becomes retired, a held item with reason retired is added,
and the exam is never deleted and never public. This builds on P16
(retired and new exam watch). The snapshot is an input file, so the
script makes no network call and no paid AI call.

Facts file (JSON):
  {"exam_code": "ACM-100", "guide_version": "1.0",
   "guide_url": "https://example.invalid/acme/guide",
   "objectives": ["Objective one", "Objective two"],
   "facts": [{"id": "fact-1", "text": "...", "receipt_id": "r-1"}]}

Guide snapshot file (JSON):
  {"guide_version": "1.1", "retired": false,
   "retirement_notice": "", "objectives": ["Objective one", ...]}

NEXT.json (written in the exam dir):
  {"exam_code": "ACM-100", "tasks": [<domain_update task>, ...]}
Task ids run ACM-100-task-001, ACM-100-task-002, and so on, one
number per task already in the file. Priority is an integer from
1 (highest) to 5 (lowest); a retirement is priority 1, a changed
version or changed objectives is priority 2.

Usage:
  python scripts/vendor_change_watch.py --facts <facts.json>
    --guide <snapshot.json> --exam-dir <exams/ACM-100>
    --out <report.json>
Exit code 0 when the check ran. A flag is a report entry, not a
crash. Exit code 2 when an input file is missing or unreadable.
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def next_task_id(tasks: list, exam_code: str) -> str:
    taken = set()
    for task in tasks:
        task_id = str(task.get("id", ""))
        prefix = exam_code + "-task-"
        if task_id.startswith(prefix):
            try:
                taken.add(int(task_id[len(prefix):]))
            except ValueError:
                pass
    number = 1
    while number in taken:
        number += 1
    return "%s-task-%03d" % (exam_code, number)


def make_task(task_id: str, reason: str, priority: int,
              changed: list, output_file: str) -> dict:
    return {
        "id": task_id,
        "type": "domain_update",
        "question_id": None,
        "reason": reason,
        "priority": priority,
        "dependencies": [],
        "status": "not_started",
        "input_files": [],
        "output_file": output_file,
        "output_schema": "domains.json plus the pages that cite the changed facts",
        "guideline_section": "P22 queue, domain_update",
        "self_check": "domains.json matches the new guide version and every citing page is updated",
        "done_criteria": "domains.json updated and every citing page updated or held with a reason",
        "owner": False,
        "changed_facts": changed,
    }


def mark_retired(exam_dir: Path, exam_code: str, notice: str) -> dict:
    """Mark the exam retired and held in status.json. Never deletes."""
    status_path = exam_dir / "status.json"
    status = load_json(status_path)
    if not isinstance(status, dict):
        status = {"exam_code": exam_code, "held_items": [],
                  "needs_owner": [], "last_run": "", "updated_at": ""}
    status["exam_code"] = exam_code
    status["state"] = "retired"
    held = status.get("held_items")
    if not isinstance(held, list):
        held = []
        status["held_items"] = held
    reason = "retired: " + (notice or "official guide page says the exam is retired")
    if not any(item.get("reason") == reason for item in held
               if isinstance(item, dict)):
        held.append({"id": exam_code + "-retired", "reason": reason})
    status["updated_at"] = utc_now()
    status_path.write_text(json.dumps(status, indent=2) + "\n",
                           encoding="utf-8")
    return status


def run_watch(facts: dict, guide: dict, exam_dir: Path) -> dict:
    exam_code = str(facts.get("exam_code", exam_dir.name))
    flags: list = []
    tasks_opened: list = []
    old_version = str(facts.get("guide_version", ""))
    new_version = str(guide.get("guide_version", ""))
    old_objectives = list(facts.get("objectives", []) or [])
    new_objectives = list(guide.get("objectives", []) or [])
    changed_objectives = [item for item in new_objectives
                          if item not in old_objectives]
    removed_objectives = [item for item in old_objectives
                          if item not in new_objectives]
    changed_facts = [str(item.get("id", "")) for item in
                     (facts.get("facts", []) or [])
                     if isinstance(item, dict) and item.get("id")]
    if guide.get("retired"):
        notice = str(guide.get("retirement_notice", "") or "")
        flags.append({"kind": "retirement",
                      "detail": notice or "guide page marks the exam retired"})
    if old_version and new_version and new_version != old_version:
        flags.append({"kind": "new_guide_version",
                      "detail": "guide version changed from %s to %s"
                      % (old_version, new_version)})
    if changed_objectives or removed_objectives:
        flags.append({"kind": "changed_objectives",
                      "detail": "added objectives: %s; removed objectives: %s"
                      % (changed_objectives, removed_objectives)})
    if not flags:
        return {"exam_code": exam_code, "flags": flags,
                "tasks_opened": tasks_opened, "retired": False}
    next_path = exam_dir / "NEXT.json"
    next_data = load_json(next_path)
    if not isinstance(next_data, dict) or not isinstance(
            next_data.get("tasks"), list):
        next_data = {"exam_code": exam_code, "tasks": []}
    tasks = next_data["tasks"]
    retired = False
    for flag in flags:
        if flag["kind"] == "retirement":
            retired = True
            mark_retired(exam_dir, exam_code, flag["detail"])
            reason = ("Exam retired: %s. Mark retired and held, "
                      "never deleted, never public. Update domains.json "
                      "and the pages that cite the exam."
                      % flag["detail"])
            priority = 1
        elif flag["kind"] == "new_guide_version":
            reason = ("New guide version: %s. Update domains.json and "
                      "the pages that cite the changed facts."
                      % flag["detail"])
            priority = 2
        else:
            reason = ("Changed objectives: %s. Update domains.json and "
                      "the pages that cite the changed facts."
                      % flag["detail"])
            priority = 2
        task_id = next_task_id(tasks, exam_code)
        task = make_task(task_id, reason, priority, changed_facts,
                         "exams/%s/NEXT.json" % exam_code)
        tasks.append(task)
        tasks_opened.append(task)
    next_data["exam_code"] = exam_code
    next_data["tasks"] = tasks
    next_path.parent.mkdir(parents=True, exist_ok=True)
    next_path.write_text(json.dumps(next_data, indent=2) + "\n",
                         encoding="utf-8")
    return {"exam_code": exam_code, "flags": flags,
            "tasks_opened": tasks_opened, "retired": retired}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Watch one official exam guide page for changes.")
    ap.add_argument("--facts", required=True, help="Stored facts JSON")
    ap.add_argument("--guide", required=True, help="Guide page snapshot JSON")
    ap.add_argument("--exam-dir", required=True, help="Exam dir holding NEXT.json and status.json")
    ap.add_argument("--out", required=True, help="Report JSON to write")
    args = ap.parse_args(argv)
    facts = load_json(Path(args.facts))
    guide = load_json(Path(args.guide))
    if facts is None:
        print("vendor_change_watch: cannot read --facts %s" % args.facts,
              file=sys.stderr)
        return 2
    if guide is None:
        print("vendor_change_watch: cannot read --guide %s" % args.guide,
              file=sys.stderr)
        return 2
    exam_dir = Path(args.exam_dir)
    if not exam_dir.is_dir():
        print("vendor_change_watch: exam dir %s is not a directory"
              % exam_dir, file=sys.stderr)
        return 2
    report = run_watch(facts, guide, exam_dir)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("vendor_change_watch: %s: %d flags, %d tasks opened, retired=%s"
          % (report["exam_code"], len(report["flags"]),
             len(report["tasks_opened"]), report["retired"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
