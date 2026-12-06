#!/usr/bin/env python3
"""P32 post-publish feedback (ORDER-026 item 13, FULL-PLAN 22.6).

A student report that an answer is wrong becomes a task in the P22
queue (type correction_to_verify) with the question id, the reported
key, and the student's reason. A worker verifies it against official
sources, with a receipt. If the stored key is wrong, the correction
goes to the owner queue (task owner=true). If the stored key is right,
the task closes with its receipt. The stored key never changes without
the owner.

Report fixture (JSON):
  {"exam": "ACM-100", "question_id": "ACM-100-q001",
   "reported_key": "B", "reason": "student reason text"}

Receipt fixture (JSON, optional):
  {"question_id": "ACM-100-q001", "stored_key": "A",
   "verified_key": "B", "source_url": "https://docs.acme.example/...",
   "quote": "official quote text", "receipt_id": "ACM-100-R-001"}

The task is written to the exam's NEXT.json (created if missing) and
also to --out as a single task JSON. Without a receipt the task stays
not_started and waits for a worker to verify it. With a receipt whose
verified key matches the stored key, the task closes as done with the
receipt recorded. With a receipt whose verified key differs from the
stored key, the task is marked owner=true and stays not_started for
the owner pick-one card.

CLI: exit 0 on success, 2 on a real error (missing file, bad JSON,
receipt for a different question, missing required field). A wrong
stored key is not an error: it is the owner-queue outcome.

No question text, no answer keys, no real receipts and no secrets in
this script or its tests. Standard library only. No network. No AI.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

TASK_TYPE = "correction_to_verify"
DEFAULT_PRIORITY = 2

GUIDELINE_SECTION = "FULL-PLAN 22.6 (P32): verify against official sources with a receipt; the stored key never changes without the owner."
SELF_CHECK = "receipt recorded with source_url, quote and receipt_id; outcome is stored_key_correct (task done) or stored_key_wrong (owner=true)."
DONE_CRITERIA = "verified against an official source with a receipt, and either closed (stored key right) or sent to the owner queue (stored key wrong)."


def _load_json(path: Path, what: str) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"cannot read {what}: {exc}") from exc
    except ValueError as exc:
        raise ValueError(f"bad JSON in {what}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{what} must hold one JSON object")
    return data


def _require(record: dict, field: str, what: str) -> str:
    value = str(record.get(field) or "").strip()
    if not value:
        raise ValueError(f"{what} is missing required field: {field}")
    return value


def load_next(exam_dir: Path) -> dict:
    """Load the exam NEXT.json, or start an empty queue."""
    path = exam_dir / "NEXT.json"
    if not path.is_file():
        return {"tasks": []}
    data = _load_json(path, "NEXT.json")
    tasks = data.get("tasks")
    if not isinstance(tasks, list):
        raise ValueError("NEXT.json tasks must be a list")
    return data


def next_task_id(exam: str, tasks: list) -> str:
    """Next task id, ACM-100-task-001 style, one higher than the count."""
    return f"{exam}-task-{len(tasks) + 1:03d}"


def build_task(report: dict, exam: str, task_id: str) -> dict:
    """Build the correction_to_verify queue task from a student report."""
    question_id = _require(report, "question_id", "report")
    reported_key = _require(report, "reported_key", "report")
    reason = _require(report, "reason", "report")
    priority = report.get("priority", DEFAULT_PRIORITY)
    if not isinstance(priority, int) or not 1 <= priority <= 5:
        raise ValueError("report priority must be an integer from 1 to 5")
    return {
        "id": task_id,
        "type": TASK_TYPE,
        "question_id": question_id,
        "reported_key": reported_key,
        "reason": reason,
        "priority": priority,
        "dependencies": [],
        "status": "not_started",
        "input_files": [],
        "output_file": f"exams/{exam}/review/correction-{question_id}.md",
        "output_schema": "correction record: question_id, reported_key, stored_key, verified_key, receipt_id, source_url, quote, outcome",
        "guideline_section": GUIDELINE_SECTION,
        "self_check": SELF_CHECK,
        "done_criteria": DONE_CRITERIA,
        "owner": False,
    }


def apply_receipt(task: dict, receipt: dict) -> dict:
    """Record a verification outcome on the task. Returns the outcome."""
    question_id = _require(receipt, "question_id", "receipt")
    if question_id != task["question_id"]:
        raise ValueError(
            "receipt question_id does not match the report question_id")
    stored_key = _require(receipt, "stored_key", "receipt")
    verified_key = _require(receipt, "verified_key", "receipt")
    source_url = _require(receipt, "source_url", "receipt")
    quote = _require(receipt, "quote", "receipt")
    receipt_id = _require(receipt, "receipt_id", "receipt")
    record = {
        "receipt_id": receipt_id,
        "source_url": source_url,
        "quote": quote,
        "stored_key": stored_key,
        "verified_key": verified_key,
    }
    task["receipt"] = record
    if verified_key == stored_key:
        task["status"] = "done"
        task["outcome"] = "stored_key_correct"
    else:
        task["owner"] = True
        task["outcome"] = "stored_key_wrong_owner_queue"
    return record


def process(report_path: Path, exam_dir: Path,
            receipt_path: Path | None) -> tuple[dict, dict]:
    """Create the queue task and apply the receipt if given.

    Returns (task, queue). The caller writes NEXT.json and --out.
    """
    report = _load_json(report_path, "report")
    exam = str(report.get("exam") or exam_dir.name).strip()
    if not exam:
        raise ValueError("report has no exam and the exam dir has no name")
    queue = load_next(exam_dir)
    tasks = queue["tasks"]
    task = build_task(report, exam, next_task_id(exam, tasks))
    if receipt_path is not None:
        receipt = _load_json(receipt_path, "receipt")
        apply_receipt(task, receipt)
    tasks.append(task)
    queue.setdefault("exam", exam)
    return task, queue


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--report", type=Path, required=True,
                    help="student report JSON")
    ap.add_argument("--exam-dir", type=Path, required=True,
                    help="exam dir holding NEXT.json")
    ap.add_argument("--receipt", type=Path, default=None,
                    help="verification receipt JSON (optional)")
    ap.add_argument("--out", type=Path, required=True,
                    help="where to write the task JSON")
    args = ap.parse_args(argv)
    if not args.report.is_file():
        print(f"ERROR: report not found: {args.report}", file=sys.stderr)
        return 2
    if args.receipt is not None and not args.receipt.is_file():
        print(f"ERROR: receipt not found: {args.receipt}", file=sys.stderr)
        return 2
    try:
        task, queue = process(args.report, args.exam_dir, args.receipt)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    args.exam_dir.mkdir(parents=True, exist_ok=True)
    (args.exam_dir / "NEXT.json").write_text(
        json.dumps(queue, indent=2) + "\n", encoding="utf-8")
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(task, indent=2) + "\n", encoding="utf-8")
    outcome = task.get("outcome", "awaiting_verification")
    print(f"task {task['id']} ({task['question_id']}): {outcome}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
