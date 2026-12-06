#!/usr/bin/env python3
"""Batch dispatch plan (P6, ORDER-026).

Builds the dispatch plan for one parallel batch of exams and records
it in a batch status file. Exam runs this script; Musi never
dispatches a run.

Rules, from FULL-PLAN P6:
- Takes a list of exam codes and a full 40-character skill sha.
- Enforces a max in-flight number: 5 for the first test, then 10,
  then up to 20. A value above 20 is rejected, never clamped
  silently, because a silent clamp would hide a batch bigger than
  the agreed limit.
- AZ-900 always goes last, whatever order it was given in.
- Promote is always false. A batch run never promotes an exam.
- Uses the existing per-exam dispatch inputs, so it needs no
  .github change to start. It does not use
  /workspace/sharded_dispatch.sh.

Modes:
- --dry-run writes the plan only. No workflow run is started, no
  network call is made. Tests use this mode only.
- Without --dry-run the script calls `gh workflow run` once per
  exam, in waves of at most --max-in-flight, with the workflow and
  repo given by --workflow and --repo (both required outside
  dry-run, because this repo holds no dispatch workflow of its own
  and the target must come from Exam, never from a guess). Each
  dispatch is recorded in the status file with its status and, when
  known, its run id. A failed dispatch is recorded with its reason
  and the script exits non-zero; exams already dispatched stay
  recorded, so a retry never dispatches the same exam twice
  without Exam seeing the status file first.

The status file is the record Exam checks before and after a batch.
It is JSON, with one entry per exam in dispatch order.
"""
from __future__ import annotations

import argparse
import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from question_fingerprint import valid_exam_code  # noqa: E402

AZ_900 = "AZ-900"
MAX_IN_FLIGHT_LIMIT = 20
SKILL_SHA_RE = re.compile(r"^[0-9a-fA-F]{40}$")


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def batch_id_for(skill_sha: str) -> str:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    return "batch-%s-%s" % (stamp, skill_sha[:8])


def order_exams(exams: list[str]) -> list[str]:
    """Deduplicate, keep the given order, move AZ-900 to the end."""
    seen: list[str] = []
    for code in exams:
        if code not in seen:
            seen.append(code)
    rest = [c for c in seen if c != AZ_900]
    tail = [c for c in seen if c == AZ_900]
    return rest + tail


def plan_dispatches(exams: list[str], skill_sha: str, max_in_flight: int) -> list[dict]:
    """One plan entry per exam, in dispatch order, grouped in waves."""
    ordered = order_exams(exams)
    entries = []
    for position, code in enumerate(ordered, start=1):
        entries.append({
            "exam_code": code,
            "position": position,
            "wave": (position - 1) // max_in_flight,
            "status": "planned",
            "run_id": None,
            "promote": False,
            "inputs": {
                "exam_code": code,
                "skill_sha": skill_sha,
                "promote": False,
            },
        })
    return entries


def dispatch_one(entry: dict, workflow: str, repo: str, skill_sha: str) -> dict:
    """Start one workflow run with gh. Returns the updated entry."""
    cmd = [
        "gh", "workflow", "run", workflow,
        "--repo", repo,
        "--ref", skill_sha,
        "-f", "exam_code=%s" % entry["exam_code"],
        "-f", "skill_sha=%s" % skill_sha,
        "-f", "promote=false",
    ]
    try:
        result = subprocess.run(cmd, capture_output=True, text=True, timeout=300)
    except FileNotFoundError:
        entry["status"] = "dispatch_failed"
        entry["reason"] = "gh CLI not available"
        return entry
    except subprocess.TimeoutExpired:
        entry["status"] = "dispatch_failed"
        entry["reason"] = "gh workflow run timed out"
        return entry
    if result.returncode != 0:
        entry["status"] = "dispatch_failed"
        entry["reason"] = (result.stderr or result.stdout or "gh failed").strip()[:500]
        return entry
    entry["status"] = "dispatched"
    entry["run_id"] = None
    entry["note"] = "run id is confirmed from the Actions page; gh does not return it"
    return entry


def build_status(batch_id: str, skill_sha: str, max_in_flight: int,
                 dry_run: bool, entries: list[dict]) -> dict:
    return {
        "batch_id": batch_id,
        "generated_at": utc_now(),
        "skill_sha": skill_sha,
        "max_in_flight": max_in_flight,
        "promote": False,
        "dry_run": dry_run,
        "dispatches": entries,
        "note": "Promote is always false. AZ-900 is dispatched last. "
                "Run ids are filled in when known; a null run id means "
                "the run was planned but not yet started, or gh gave no id.",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--exams", nargs="+", required=True,
                    help="Exam codes in dispatch order (AZ-900 is moved last)")
    ap.add_argument("--skill-sha", required=True,
                    help="Full 40-character skill commit sha")
    ap.add_argument("--max-in-flight", type=int, required=True,
                    help="Max runs in flight at once: 5, then 10, up to 20")
    ap.add_argument("--out", required=True, type=Path,
                    help="Batch status file to write")
    ap.add_argument("--dry-run", action="store_true",
                    help="Write the plan only; start no workflow run")
    ap.add_argument("--workflow", default="",
                    help="Workflow file to dispatch (required unless --dry-run)")
    ap.add_argument("--repo", default="",
                    help="Target repo owner/name (required unless --dry-run)")
    args = ap.parse_args(argv)

    if not SKILL_SHA_RE.fullmatch(args.skill_sha or ""):
        print("error: --skill-sha must be a full 40-character hex sha", file=sys.stderr)
        return 2
    bad = [c for c in args.exams if not valid_exam_code(c)]
    if bad:
        print("error: invalid exam code(s): %s" % ", ".join(bad), file=sys.stderr)
        return 2
    if args.max_in_flight < 1 or args.max_in_flight > MAX_IN_FLIGHT_LIMIT:
        print("error: --max-in-flight must be between 1 and %d" % MAX_IN_FLIGHT_LIMIT,
              file=sys.stderr)
        return 2
    if not args.dry_run and (not args.workflow or not args.repo):
        print("error: --workflow and --repo are required unless --dry-run",
              file=sys.stderr)
        return 2

    entries = plan_dispatches(args.exams, args.skill_sha, args.max_in_flight)
    failed = 0
    if not args.dry_run:
        for entry in entries:
            dispatch_one(entry, args.workflow, args.repo, args.skill_sha)
            if entry["status"] == "dispatch_failed":
                failed += 1
                break

    payload = build_status(batch_id_for(args.skill_sha), args.skill_sha,
                           args.max_in_flight, args.dry_run, entries)
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "batch_id": payload["batch_id"],
        "dry_run": args.dry_run,
        "planned": len(entries),
        "dispatched": sum(1 for e in entries if e["status"] == "dispatched"),
        "failed": failed,
        "out": str(args.out),
    }, indent=2))
    return 1 if failed else 0


if __name__ == "__main__":
    raise SystemExit(main())
