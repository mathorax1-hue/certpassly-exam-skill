#!/usr/bin/env python3
"""P26 worker state (ORDER-026, FULL-PLAN 21.16).

Reads and writes a worker state file in the workers/<name>/STATE.json
format, with heartbeat and claim-expiry logic. Claims expire after
2 hours without a heartbeat, so a stuck task returns to the queue.

State schema (exact):
  {"worker": "musi", "current_task": "task-id or null",
   "step": "...", "last_sha_seen": "...", "last_run_checked": "...",
   "next_action": "...", "heartbeat_at": "2026-12-06T12:00:00Z",
   "claims": ["task-id"]}

Usage:
  python scripts/worker_state.py --state workers/musi/STATE.json show
  python scripts/worker_state.py --state workers/musi/STATE.json heartbeat
  python scripts/worker_state.py --state workers/musi/STATE.json claim --task task-id
  python scripts/worker_state.py --state workers/musi/STATE.json expire
  python scripts/worker_state.py --state workers/musi/STATE.json init --worker musi

Standard library only. No network.
"""

from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

CLAIM_TIMEOUT = timedelta(hours=2)

STATE_FIELDS = (
    "worker", "current_task", "step", "last_sha_seen",
    "last_run_checked", "next_action", "heartbeat_at", "claims",
)


def parse_time(value: str) -> datetime:
    text = value.strip()
    if text.endswith("Z"):
        text = text[:-1] + "+00:00"
    parsed = datetime.fromisoformat(text)
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def format_time(moment: datetime) -> str:
    return moment.astimezone(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def new_state(worker: str) -> dict:
    return {
        "worker": worker,
        "current_task": None,
        "step": "idle",
        "last_sha_seen": "",
        "last_run_checked": "",
        "next_action": "read the queue",
        "heartbeat_at": format_time(datetime.now(timezone.utc)),
        "claims": [],
    }


def load_state(path: Path) -> dict:
    data = json.loads(path.read_text(encoding="utf-8"))
    for field in STATE_FIELDS:
        if field not in data:
            raise ValueError(f"state file is missing field: {field}")
    if not isinstance(data["claims"], list):
        raise ValueError("state file claims must be a list")
    return data


def save_state(path: Path, state: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    text = json.dumps(state, indent=2, sort_keys=True) + "\n"
    path.write_text(text, encoding="utf-8")


def heartbeat(state: dict, now: datetime | None = None) -> dict:
    state["heartbeat_at"] = format_time(now or datetime.now(timezone.utc))
    return state


def claim_task(state: dict, task_id: str,
               now: datetime | None = None) -> dict:
    if task_id not in state["claims"]:
        state["claims"].append(task_id)
    state["current_task"] = task_id
    state["step"] = "claimed"
    state["next_action"] = f"work task {task_id}"
    heartbeat(state, now)
    return state


def claim_expired(state: dict, now: datetime | None = None) -> bool:
    moment = now or datetime.now(timezone.utc)
    try:
        last = parse_time(str(state.get("heartbeat_at") or ""))
    except ValueError:
        return True
    return moment - last > CLAIM_TIMEOUT


def expire_claims(state: dict, now: datetime | None = None) -> list[str]:
    """Expire stale claims. Returns the task ids returned to the queue."""
    if not claim_expired(state, now):
        return []
    released = list(state["claims"])
    state["claims"] = []
    state["current_task"] = None
    state["step"] = "idle"
    state["next_action"] = "read the queue"
    return released


def resume_summary(state: dict) -> str:
    task = state.get("current_task")
    if task:
        return (f"Resume mid-task: {task} at step "
                f"'{state.get('step')}'. Next action: {state.get('next_action')}.")
    return "No current task. Next action: read the queue."


def queue_action(tasks: list[dict]) -> dict:
    """Decide what a wake does with a queue.

    An empty queue, or a queue with owner-only items, does nothing
    and writes nothing. The caller must not write a state file and
    must not append to REPORTS.md in that case. Otherwise the
    action is to work the first task that is not owner-only.
    """
    for task in tasks:
        if not task.get("owner_only"):
            return {"action": "work", "task": task.get("id")}
    return {"action": "nothing", "task": None}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--state", type=Path, required=True,
                    help="path to the STATE.json file")
    ap.add_argument("action", choices=["show", "heartbeat", "claim",
                                       "expire", "init"],
                    help="what to do")
    ap.add_argument("--task", default=None, help="task id for claim")
    ap.add_argument("--worker", default="musi", help="worker name for init")
    args = ap.parse_args(argv)

    if args.action == "init":
        state = new_state(args.worker)
        save_state(args.state, state)
        print(f"Wrote state file: {args.state}")
        return 0

    if not args.state.is_file():
        print(f"ERROR: state file not found: {args.state}", file=sys.stderr)
        return 2
    try:
        state = load_state(args.state)
    except (OSError, ValueError) as exc:
        print(f"ERROR: cannot read state file: {exc}", file=sys.stderr)
        return 2

    if args.action == "show":
        print(json.dumps(state, indent=2, sort_keys=True))
        print(resume_summary(state))
        return 0
    if args.action == "heartbeat":
        heartbeat(state)
        save_state(args.state, state)
        print(f"Heartbeat written at {state['heartbeat_at']}")
        return 0
    if args.action == "claim":
        if not args.task:
            print("ERROR: claim needs --task", file=sys.stderr)
            return 2
        claim_task(state, args.task)
        save_state(args.state, state)
        print(f"Claimed task {args.task}")
        return 0
    if args.action == "expire":
        released = expire_claims(state)
        save_state(args.state, state)
        if released:
            print(f"Expired claims, returned to queue: {', '.join(released)}")
        else:
            print("No expired claims.")
        return 0
    return 2


if __name__ == "__main__":
    raise SystemExit(main())
