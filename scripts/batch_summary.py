#!/usr/bin/env python3
"""Batch summary (P7, ORDER-026).

Reads each exam's stored results under exams/<code>/runs/<run_id>/
and writes one batch summary JSON plus a markdown table.

For every exam the summary lists: exported count, each held item
with its reason, the validate_site result, and the gate results.
It reads stored files only. It never predicts a runner count from
a local measurement: every number carries a "source" field, either
"runner" (the stored files came from a runner run) or "local" (the
stored files came from a local run). A failed exam is still
summarised with the numbers its stored files hold, so one failure
never hides the other exams.

Stored files read per run dir (all optional except the dir itself):
- summary.json: exam_code, run_id, exported, source
  ("runner" or "local"), status ("complete" or "failed"),
  validate_site, gate_results.
- <code>.site-format.v2.json: question count, used as the exported
  count when summary.json gives none.
- export/cannot-convert.json: held items with reasons.
- validate_site.json: {"result": "pass"|"fail"|...}, used when
  summary.json gives no validate_site result.
- gates.json: {"pass": N, "hold": N, "uncertain": N, "fail": N},
  used when summary.json gives no gate results.
- failed.json: presence marks the exam failed when summary.json
  gives no status.
- NEXT.json (in the exam dir, exams/<code>/NEXT.json, or in the
  run dir): per-exam work queue tasks, combined below.
- cross_exam_duplicates.json (in the run dir or the exam dir):
  P10 pairs, combined below.

The combined queue merges every exam's NEXT.json tasks and sorts
them by priority, 1 highest to 5 lowest, then by exam code, then
by task id. Owner-only tasks (owner true) stay in the queue with
their flag; this script never starts work on them.

Output JSON shape:
{"batch_id": ..., "generated_at": ..., "exams": [
  {"exam_code": ..., "exported": N,
   "held": [{"id": ..., "reason": ...}],
   "validate_site": "pass", "gate_results": {"pass": N, "hold": N,
   "uncertain": N, "fail": N}, "source": "runner", "status": ...}],
 "combined_queue": [...tasks sorted by priority...],
 "cross_exam_duplicates": [{...P10 pairs...}]}
"""
from __future__ import annotations

import argparse
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from question_fingerprint import load_held_reasons, load_json_file  # noqa: E402

GATE_KEYS = ("pass", "hold", "uncertain", "fail")


def utc_now() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _gate_results(data: dict | None) -> dict:
    out = {k: 0 for k in GATE_KEYS}
    if isinstance(data, dict):
        for key in GATE_KEYS:
            try:
                out[key] = int(data.get(key) or 0)
            except (TypeError, ValueError):
                out[key] = 0
    return out


def _site_exported(run_dir: Path, exam_code: str) -> int | None:
    data = load_json_file(run_dir / ("%s.site-format.v2.json" % exam_code))
    if isinstance(data, dict) and isinstance(data.get("questions"), list):
        return len(data["questions"])
    return None


def _validate_site(run_dir: Path, summary: dict | None) -> str:
    if isinstance(summary, dict) and summary.get("validate_site"):
        return str(summary["validate_site"])
    data = load_json_file(run_dir / "validate_site.json")
    if isinstance(data, dict) and data.get("result"):
        return str(data["result"])
    return "not_run"


def _load_next(run_dir: Path) -> tuple[list[dict], str]:
    """NEXT.json tasks for one exam. Returns (tasks, exam_code or "")."""
    exam_dir = run_dir.parent.parent
    candidates = [exam_dir / "NEXT.json", run_dir / "NEXT.json"]
    for path in candidates:
        data = load_json_file(path)
        if isinstance(data, dict) and isinstance(data.get("tasks"), list):
            tasks = []
            for task in data["tasks"]:
                if isinstance(task, dict):
                    row = dict(task)
                    row.setdefault("exam_code", data.get("exam_code") or "")
                    tasks.append(row)
            return tasks, str(data.get("exam_code") or "")
    return [], ""


def _load_dupes(run_dir: Path) -> list[dict]:
    exam_dir = run_dir.parent.parent
    for path in (run_dir / "cross_exam_duplicates.json",
                 exam_dir / "cross_exam_duplicates.json"):
        data = load_json_file(path)
        if isinstance(data, dict) and isinstance(data.get("pairs"), list):
            return [p for p in data["pairs"] if isinstance(p, dict)]
        if isinstance(data, list):
            return [p for p in data if isinstance(p, dict)]
    return []


def summarise_run(run_dir: Path) -> dict:
    """One exam entry, from stored files only. Never raises for a bad dir."""
    run_dir = Path(run_dir)
    summary = load_json_file(run_dir / "summary.json")
    if not isinstance(summary, dict):
        summary = {}
    exam_code = str(summary.get("exam_code") or run_dir.parent.name or run_dir.name)
    status = str(summary.get("status") or "")
    if not status and (run_dir / "failed.json").is_file():
        status = "failed"
    if not status:
        status = "complete"
    exported = summary.get("exported")
    if exported is None:
        exported = _site_exported(run_dir, exam_code)
    if exported is None:
        exported = 0
    try:
        exported = int(exported)
    except (TypeError, ValueError):
        exported = 0
    held = [{"id": qid, "reason": reason}
            for qid, reason in sorted(load_held_reasons(run_dir).items())]
    gates = summary.get("gate_results")
    if not isinstance(gates, dict):
        gates = load_json_file(run_dir / "gates.json")
    source = str(summary.get("source") or "local")
    if source not in ("runner", "local"):
        source = "local"
    return {
        "exam_code": exam_code,
        "run_id": str(summary.get("run_id") or run_dir.name),
        "exported": exported,
        "held": held,
        "validate_site": _validate_site(run_dir, summary),
        "gate_results": _gate_results(gates if isinstance(gates, dict) else None),
        "source": source,
        "status": status,
    }


def build_summary(run_dirs: list[Path]) -> dict:
    exams = []
    queue: list[dict] = []
    dupes: list[dict] = []
    for run_dir in run_dirs:
        exams.append(summarise_run(run_dir))
        tasks, _code = _load_next(run_dir)
        queue.extend(tasks)
        dupes.extend(_load_dupes(run_dir))
    queue.sort(key=lambda t: (int(t.get("priority") or 5),
                              str(t.get("exam_code") or ""),
                              str(t.get("id") or "")))
    batch_id = "batch-" + "-".join(e["run_id"] for e in exams)
    return {
        "batch_id": batch_id,
        "generated_at": utc_now(),
        "exams": exams,
        "combined_queue": queue,
        "cross_exam_duplicates": dupes,
    }


def render_table(payload: dict) -> str:
    lines = ["# Batch summary %s" % payload["batch_id"], "",
             "Generated at %s" % payload["generated_at"], "",
             "| exam | source | status | exported | held | validate_site | gates pass/hold/uncertain/fail |",
             "| --- | --- | --- | --- | --- | --- | --- |"]
    for exam in payload["exams"]:
        gates = exam["gate_results"]
        held_text = ", ".join("%s (%s)" % (h["id"], h["reason"] or "no reason")
                              for h in exam["held"]) or "none"
        lines.append("| %s | %s | %s | %s | %s | %s | %s/%s/%s/%s |" % (
            exam["exam_code"], exam["source"], exam["status"],
            exam["exported"], held_text, exam["validate_site"],
            gates["pass"], gates["hold"], gates["uncertain"], gates["fail"]))
    lines.extend(["", "## Combined queue (priority 1 highest)", ""])
    if payload["combined_queue"]:
        lines.append("| priority | exam | task | type | owner only | status |")
        lines.append("| --- | --- | --- | --- | --- | --- |")
        for task in payload["combined_queue"]:
            lines.append("| %s | %s | %s | %s | %s | %s |" % (
                task.get("priority"), task.get("exam_code"), task.get("id"),
                task.get("type"), "yes" if task.get("owner") else "no",
                task.get("status")))
    else:
        lines.append("No queued tasks.")
    lines.extend(["", "## Cross-exam duplicates", ""])
    if payload["cross_exam_duplicates"]:
        lines.append("| cert | exam A | exam B | question A | question B | match | score |")
        lines.append("| --- | --- | --- | --- | --- | --- | --- |")
        for pair in payload["cross_exam_duplicates"]:
            lines.append("| %s | %s | %s | %s | %s | %s | %s |" % (
                pair.get("cert"), pair.get("exam_a"), pair.get("exam_b"),
                pair.get("question_a"), pair.get("question_b"),
                pair.get("match_type"), pair.get("score")))
    else:
        lines.append("None found.")
    return "\n".join(lines) + "\n"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-dirs", nargs="+", required=True, type=Path,
                    help="Stored run dirs, exams/<code>/runs/<run_id>/")
    ap.add_argument("--out", required=True, type=Path, help="Summary JSON to write")
    ap.add_argument("--table-out", type=Path, help="Markdown table to write")
    args = ap.parse_args(argv)
    missing = [str(d) for d in args.run_dirs if not Path(d).is_dir()]
    if missing:
        print("error: run dir not found: %s" % ", ".join(missing), file=sys.stderr)
        return 2
    payload = build_summary([Path(d) for d in args.run_dirs])
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(payload, indent=2) + "\n", encoding="utf-8")
    if args.table_out:
        args.table_out.parent.mkdir(parents=True, exist_ok=True)
        args.table_out.write_text(render_table(payload), encoding="utf-8")
    print(json.dumps({
        "batch_id": payload["batch_id"],
        "exams": len(payload["exams"]),
        "exported_total": sum(e["exported"] for e in payload["exams"]),
        "held_total": sum(len(e["held"]) for e in payload["exams"]),
        "queued_tasks": len(payload["combined_queue"]),
        "cross_exam_duplicates": len(payload["cross_exam_duplicates"]),
        "out": str(args.out),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
