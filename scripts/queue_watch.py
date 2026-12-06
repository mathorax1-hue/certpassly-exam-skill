#!/usr/bin/env python3
"""Scheduled queue watch helper (ORDER-026 P23).

Helper for the scheduled queue watch in muse.ai, which runs every 10
minutes. Each run reads the combined queue and each exam's NEXT.json,
skips owner-marked tasks, claims the highest-priority open tasks in
the claims file, prints the briefs to follow, and appends a short
report.

When the queue is empty or holds only owner items, the run does
nothing and writes nothing: no claim, no report, no file at all.

This script never starts a run. It never opens an issue. It never
touches .github. It only reads NEXT.json files, writes claims, and
appends the report file when one is given.

Claims live in exams/<code>/review/claims.json:
  {"exam_code": "ACM-100", "claims": [{"task_id": "...", "claimed_by": "musi", "claimed_at": "2026-12-06T12:00:00Z"}]}
A claim expires after 2 hours without a heartbeat. See
config/worker_rules/claims.md.

Usage:
  python3 scripts/queue_watch.py --exams-dir exams/ --worker musi [--dry-run] [--report <file>]
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

CLAIM_TTL = timedelta(hours=2)
MAX_CLAIMS_PER_RUN = 3
OPEN_STATUSES = ("not_started", "failed")


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def parse_time(value: str) -> datetime | None:
    try:
        return datetime.strptime(value, "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=timezone.utc)
    except (ValueError, TypeError):
        return None


def load_json(path: Path, default):
    if not path.exists():
        return default
    return json.loads(path.read_text(encoding="utf-8"))


def load_claims(exam_dir: Path, exam_code: str) -> dict:
    path = exam_dir / "review" / "claims.json"
    data = load_json(path, None)
    if isinstance(data, dict) and isinstance(data.get("claims"), list):
        return data
    return {"exam_code": exam_code, "claims": []}


def save_claims(exam_dir: Path, data: dict) -> None:
    path = exam_dir / "review" / "claims.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def live_claims(data: dict, now: datetime) -> list:
    """Claims that have not expired. A claim older than 2 hours is dead."""
    live = []
    for claim in data.get("claims", []):
        claimed_at = parse_time(claim.get("claimed_at", ""))
        if claimed_at is None:
            continue
        if now - claimed_at <= CLAIM_TTL:
            live.append(claim)
    return live


def claim_task(exam_dir: Path, exam_code: str, task_id: str,
               worker: str, now: datetime | None = None) -> dict:
    """Claim one task. Returns {"ok": True} or {"ok": False, "error": ...}.

    A second claim on the same task is rejected as a conflict while
    the first claim is still live. An expired claim may be replaced.
    """
    now = now or datetime.now(timezone.utc)
    data = load_claims(exam_dir, exam_code)
    live = live_claims(data, now)
    for claim in live:
        if claim.get("task_id") == task_id:
            return {"ok": False, "error": "conflict: task %s already claimed by %s"
                    % (task_id, claim.get("claimed_by"))}
    data["claims"] = [c for c in live if c.get("task_id") != task_id]
    data["claims"].append({
        "task_id": task_id,
        "claimed_by": worker,
        "claimed_at": now.strftime("%Y-%m-%dT%H:%M:%SZ"),
    })
    save_claims(exam_dir, data)
    return {"ok": True}


def set_task_status(next_path: Path, task_id: str, status: str,
                    failure_reason: str | None = None) -> bool:
    """Set a task status inside NEXT.json. Returns True when found."""
    data = load_json(next_path, None)
    if not isinstance(data, dict):
        return False
    found = False
    for task in data.get("tasks", []):
        if task.get("id") == task_id:
            task["status"] = status
            if failure_reason is not None:
                task["failure_reason"] = failure_reason
            elif "failure_reason" in task:
                del task["failure_reason"]
            found = True
    if found:
        next_path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return found


def release_claim(exam_dir: Path, exam_code: str, task_id: str) -> None:
    data = load_claims(exam_dir, exam_code)
    data["claims"] = [c for c in data.get("claims", []) if c.get("task_id") != task_id]
    save_claims(exam_dir, data)


def complete_task(exam_dir: Path, exam_code: str, task_id: str,
                  self_check_passed: bool, reason: str = "") -> dict:
    """Finish a claimed task after its self-check.

    A passed self-check marks the task done and releases the claim.
    A failed self-check returns the task to the queue with its reason
    and releases the claim.
    """
    next_path = exam_dir / "NEXT.json"
    if self_check_passed:
        set_task_status(next_path, task_id, "done")
        release_claim(exam_dir, exam_code, task_id)
        return {"ok": True, "status": "done"}
    set_task_status(next_path, task_id, "failed", failure_reason=reason)
    release_claim(exam_dir, exam_code, task_id)
    return {"ok": True, "status": "failed", "reason": reason}


def read_queues(exams_dir: Path) -> list:
    """Read every exam NEXT.json under the exams dir. Returns task rows."""
    rows = []
    if not exams_dir.exists():
        return rows
    for exam_dir in sorted(exams_dir.iterdir()):
        if not exam_dir.is_dir():
            continue
        next_path = exam_dir / "NEXT.json"
        data = load_json(next_path, None)
        if not isinstance(data, dict):
            continue
        exam_code = data.get("exam_code", exam_dir.name)
        for task in data.get("tasks", []):
            rows.append({"exam_code": exam_code, "exam_dir": exam_dir,
                         "next_path": next_path, "task": task})
    return rows


def open_worker_tasks(exams_dir: Path, now: datetime | None = None) -> list:
    """Open, unclaimed, non-owner tasks, highest priority first."""
    now = now or datetime.now(timezone.utc)
    rows = read_queues(exams_dir)
    open_rows = []
    for row in rows:
        task = row["task"]
        if task.get("owner"):
            continue
        if task.get("status") not in OPEN_STATUSES:
            continue
        claims = load_claims(row["exam_dir"], row["exam_code"])
        claimed_ids = {c.get("task_id") for c in live_claims(claims, now)}
        if task.get("id") in claimed_ids:
            continue
        open_rows.append(row)
    open_rows.sort(key=lambda r: (r["task"].get("priority", 5), r["task"].get("id", "")))
    return open_rows


def watch(exams_dir: Path, worker: str, dry_run: bool = False,
          report_path: Path | None = None,
          now: datetime | None = None) -> dict:
    """One watch run. Returns a report dict.

    When the queue is empty or holds only owner items, this does
    nothing and writes nothing, and returns claimed=[].
    """
    now = now or datetime.now(timezone.utc)
    open_rows = open_worker_tasks(exams_dir, now)
    if not open_rows:
        return {"claimed": [], "skipped_owner": True, "did_nothing": True}

    picked = open_rows[:MAX_CLAIMS_PER_RUN]
    claimed = []
    for row in picked:
        task = row["task"]
        if dry_run:
            claimed.append({"exam_code": row["exam_code"], "task_id": task["id"],
                            "type": task["type"], "priority": task.get("priority"),
                            "brief": "exams/%s/next/%s.md" % (row["exam_code"], task["id"]),
                            "dry_run": True})
            continue
        result = claim_task(row["exam_dir"], row["exam_code"], task["id"], worker, now)
        if not result["ok"]:
            continue
        set_task_status(row["next_path"], task["id"], "claimed")
        claimed.append({"exam_code": row["exam_code"], "task_id": task["id"],
                        "type": task["type"], "priority": task.get("priority"),
                        "brief": "exams/%s/next/%s.md" % (row["exam_code"], task["id"])})

    report = {"claimed": claimed, "skipped_owner": False, "did_nothing": False,
              "worker": worker, "at": now.strftime("%Y-%m-%dT%H:%M:%SZ")}
    if report_path is not None and claimed:
        lines = []
        lines.append("## Queue watch %s" % report["at"])
        lines.append("")
        lines.append("Worker: %s" % worker)
        for item in claimed:
            lines.append("- claimed %s %s [%s] priority %s, brief: %s"
                         % (item["exam_code"], item["task_id"], item["type"],
                            item["priority"], item["brief"]))
        lines.append("")
        with report_path.open("a", encoding="utf-8") as handle:
            handle.write("\n".join(lines) + "\n")
    return report


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Scheduled queue watch helper (P23).")
    parser.add_argument("--exams-dir", required=True, help="exams/ dir holding per-exam NEXT.json")
    parser.add_argument("--worker", required=True, help="worker name, for example musi")
    parser.add_argument("--dry-run", action="store_true", help="pick tasks but claim nothing")
    parser.add_argument("--report", default=None, help="file to append a short report to")
    args = parser.parse_args(argv)

    exams_dir = Path(args.exams_dir)
    report_path = Path(args.report) if args.report else None
    report = watch(exams_dir, args.worker, dry_run=args.dry_run, report_path=report_path)

    if report["did_nothing"]:
        print("queue watch: nothing to do (queue empty or owner-only)")
        return 0
    for item in report["claimed"]:
        print("claimed %s %s [%s] priority %s" % (item["exam_code"], item["task_id"],
              item["type"], item["priority"]))
        print("  brief: %s" % item["brief"])
    return 0


if __name__ == "__main__":
    sys.exit(main())
