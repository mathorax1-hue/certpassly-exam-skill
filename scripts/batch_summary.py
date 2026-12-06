#!/usr/bin/env python3
"""Batch summary (P7, ORDER-026).

Reads each exam's stored results under exams/<code>/runs/<run_id>/
and writes one batch summary JSON plus a markdown table.

For every exam the summary lists: exported count, each held item
with its reason code only (ORDER-027 item 2: public output
carries codes and counts, never OCR words, stems, options or
missing-word text; the full reasons stay in the private run
files), the validate_site result, and the gate results.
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
   "flagged": [{"id": ..., "flags": [...], "flag_reason": ...,
                "confidence_pct": N, "confidence_source": ...,
                "answer_status": ...}],
   "flagged_ready": N, "clean_ready": N, "ready_total": N,
   "flagged_not_in_ready": [...ids...],
   "nothing_exportable_yet": false, "hold_scope": "question_only",
   "validate_site": "pass", "gate_results": {"pass": N, "hold": N,
   "uncertain": N, "fail": N}, "source": "runner", "status": ...}],
 "combined_queue": [...tasks sorted by priority...],
 "cross_exam_duplicates": [{...P10 pairs...}]}

t436u (ORDER-027): a flagged ready item is counted separately
from clean ready items and from held items. The flag, reason
and confidence come from the ready-flags sidecar
(exams/<code>/review/ready-flags-<code>.json). A held item the
sidecar names is flagged, not held: it leaves the held list and
enters the flagged list. A sidecar entry naming an item that is
in neither the v2 file nor the held list is listed under
flagged_not_in_ready and counted nowhere else. A missing sidecar,
or a sidecar that does not name an item, means that item is
unflagged: no flag is invented.
ORDER-027 t438u: a hold applies only to that single question, so
held items never change the exam status on their own. An exam
with 0 exported and at least one held carries
nothing_exportable_yet true and hold_scope question_only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from question_fingerprint import load_held_reasons, load_json_file  # noqa: E402

GATE_KEYS = ("pass", "hold", "uncertain", "fail")

# Public-output rule (ORDER-027 item 2): public output carries only
# codes and counts. A hold reason is reduced to its machine-readable
# code; everything after it (OCR words, missing words, stem text,
# option text, media file names, citations) stays in the private
# run reports only. The same rule is applied in run_three_phase.py,
# batch_status.py and check_public_safety.py.
_QUOTED_RX = re.compile(r'"[^"]*"|\'[^\']*\'')
_BRACED_RX = re.compile(r"\{[^}]*\}|\[[^\]]*\]|\([^)]*\)")


def _public_reason(reason):
    """The public code for a hold reason, or "held".

    A reason shaped "code; detail" or "code: detail" gives the
    code. A sentence-shaped reason (for example the OCR reason
    "OCR words below 90: sample (50.0)") gives a known code by
    keyword, never the sentence itself. Anything else is "held".
    """
    text = _QUOTED_RX.sub("", str(reason or ""))
    text = _BRACED_RX.sub("", text)
    text = re.sub(r"\s+", " ", text).strip(" ;:,.").strip()
    head = text.split(";", 1)[0].strip()
    head = head.split(":", 1)[0].strip()
    head = re.sub(r"\([^)]*\)", "", head).strip()
    tokens = head.split()
    if not tokens:
        return "held"
    first = tokens[0]
    if re.fullmatch(r"[a-z][a-z0-9_]*", first) and "_" in first:
        return first
    if len(tokens) == 1 and re.fullmatch(r"[a-z][a-z0-9_]*", first):
        return first
    low = head.lower()
    if "ocr" in low:
        return "ocr_low"
    if "out of scope" in low or "out_of_scope" in low:
        return "held_out_of_scope"
    if "domain" in low and "unmapp" in low:
        return "domain_unmapped"
    if "source pdf" in low or "pdf page" in low:
        return "held_source_pdf_page"
    if "source image" in low or "exhibit image" in low or "exhibit" in low:
        return "held_source_image"
    if "duplicate" in low:
        return "duplicate"
    if "answer" in low and "not found" in low:
        return "answer_not_found"
    return "held"


# NEXT.json task fields that are safe for public output: codes,
# counts and flags only. reason, self_check, done_criteria,
# input_files and output paths can carry exam text, so they are
# dropped here; the full task stays in the private NEXT.json.
_TASK_FIELDS = ("id", "exam_code", "type", "priority", "status",
                "owner", "question_id")

# Cross-exam duplicate pair fields that are safe for public
# output: codes, the match score and the sha256 fingerprint (a
# hash, not text). Any other field (a stem or a note would be
# exam text) is dropped.
_DUPE_FIELDS = ("cert", "exam_a", "exam_b", "question_a",
                "question_b", "match_type", "score", "fingerprint")


def _public_task(task: dict) -> dict:
    return {k: task.get(k) for k in _TASK_FIELDS if k in task}


def _public_dupe(pair: dict) -> dict:
    return {k: pair.get(k) for k in _DUPE_FIELDS if k in pair}


def _normalize_flag_key(key, exam_code=""):
    """A question key with the exam prefix stripped, for matching."""
    key = str(key or "").strip()
    prefix = (exam_code or "").strip() + "-"
    if prefix and key.startswith(prefix):
        return key[len(prefix):]
    return key


def _clean_flag_entry(entry, exam_code=""):
    """One normalized sidecar entry, or None when it names no flag.

    A malformed entry never invents a flag: no question key, or no
    flag name, means the entry is skipped. A confidence value that
    is not an integer from 0 to 100 is dropped, not guessed.
    """
    if not isinstance(entry, dict):
        return None
    key = str(entry.get("question_key") or "").strip()
    if not key:
        return None
    raw_flags = entry.get("flags")
    flags = []
    if isinstance(raw_flags, list):
        flags = [str(f).strip() for f in raw_flags if str(f).strip()]
    elif isinstance(raw_flags, str) and raw_flags.strip():
        flags = [raw_flags.strip()]
    if not flags:
        return None
    pct = entry.get("confidence_pct")
    if isinstance(pct, bool) or not isinstance(pct, int) \
            or not 0 <= pct <= 100:
        pct = None
    return {
        "question_key": key,
        "flags": flags,
        "flag_reason": str(entry.get("flag_reason") or "").strip(),
        "confidence_pct": pct,
        "confidence_source":
            str(entry.get("confidence_source") or "").strip() or None,
        "reviewer_needed": bool(entry.get("reviewer_needed", True)),
        "answer_status":
            str(entry.get("answer_status") or "").strip() or None,
    }


def _ready_flags_from_value(data, exam_code=""):
    """{bare question key: flag entry} from a loaded sidecar value.

    Accepts a list of entries, a dict with an "items" list, a
    single entry dict, or a dict keyed by question key. Anything
    else, or an entry that names no flag, yields nothing for it.
    """
    rows = []
    if isinstance(data, list):
        rows = data
    elif isinstance(data, dict):
        if isinstance(data.get("items"), list):
            rows = data["items"]
        elif data.get("question_key") and data.get("flags") is not None:
            rows = [data]
        else:
            for key, value in data.items():
                if isinstance(value, dict):
                    row = dict(value)
                    row.setdefault("question_key", key)
                    rows.append(row)
    out = {}
    for row in rows:
        entry = _clean_flag_entry(row, exam_code)
        if entry is None:
            continue
        bare = _normalize_flag_key(entry["question_key"], exam_code)
        out.setdefault(bare, entry)
    return out


def _load_ready_flags_file(path, exam_code=""):
    """{bare question key: flag entry} from one sidecar file, or {}."""
    if not path:
        return {}
    return _ready_flags_from_value(load_json_file(Path(path)), exam_code)


def _find_ready_flags(run_dir, exam_code):
    """{bare question key: flag entry} from the ready-flags sidecar.

    The sidecar lives at exams/<code>/review/ready-flags-<code>.json,
    so for a run dir exams/<code>/runs/<run_id>/ the exam dir is
    two levels up. A missing sidecar means no item is flagged:
    nothing is invented.
    """
    run_dir = Path(run_dir)
    name = "ready-flags-%s.json" % exam_code
    exam_dir = run_dir.parent.parent
    candidates = [exam_dir / "review" / name, run_dir / "review" / name,
                  run_dir / name, exam_dir / name]
    for path in candidates:
        if path.is_file():
            flags = _load_ready_flags_file(path, exam_code)
            if flags:
                return flags
    return {}


def _site_question_keys(run_dir, exam_code):
    """{bare question key} from the v2 site file, or an empty set."""
    data = load_json_file(Path(run_dir) / ("%s.site-format.v2.json"
                                           % exam_code))
    if not isinstance(data, dict) or not isinstance(data.get("questions"),
                                                    list):
        return set()
    return {_normalize_flag_key(q.get("question_key"), exam_code)
            for q in data["questions"] if isinstance(q, dict)}

# ORDER-027 item 4: the status for an exam that exported nothing.
# A 0-exported exam is reported as nothing exportable yet, not as
# a failure and not as a success with items.
NOTHING_EXPORTABLE_YET = "nothing_exportable_yet"


def _hold_reason_counts(held: list[dict]) -> dict:
    """{hold reason code: count} for held items, codes only."""
    counts: dict[str, int] = {}
    for entry in held or []:
        reason = str((entry or {}).get("reason") or "")
        head = reason.split(";", 1)[0].strip() or "held"
        counts[head] = counts.get(head, 0) + 1
    return dict(sorted(counts.items()))


def _status_file_status(run_dir: Path) -> dict:
    """Status fields from the run status file, or {}.

    The runner writes out/<exam>/status.json for a nothing-yet
    run; a stored run dir carries the same file. Only the status
    and the hold reason counts are read here.
    """
    data = load_json_file(run_dir / "status.json")
    if not isinstance(data, dict):
        return {}
    out: dict = {}
    status = data.get("status")
    if isinstance(status, str) and status.strip():
        out["status"] = status.strip()
    counts = data.get("hold_reason_counts")
    if isinstance(counts, dict):
        out["hold_reason_counts"] = {
            str(k): int(v) for k, v in counts.items()
            if isinstance(v, int) or str(v).isdigit()}
    return out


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
                    row = _public_task(task)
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
            return [_public_dupe(p) for p in data["pairs"]
                    if isinstance(p, dict)]
        if isinstance(data, list):
            return [_public_dupe(p) for p in data if isinstance(p, dict)]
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
    held_all = load_held_reasons(run_dir)
    ready_flags = _find_ready_flags(run_dir, exam_code)
    site_keys = _site_question_keys(run_dir, exam_code)
    held_bare = {_normalize_flag_key(qid, exam_code)
                 for qid in held_all}
    held = [{"id": qid, "reason": _public_reason(reason)}
            for qid, reason in sorted(held_all.items())
            if _normalize_flag_key(qid, exam_code) not in ready_flags]
    flagged = []
    flagged_not_in_ready = []
    flagged_in_v2 = 0
    for bare in sorted(ready_flags):
        entry = ready_flags[bare]
        in_v2 = bare in site_keys
        in_held = bare in held_bare
        if not in_v2 and not in_held:
            flagged_not_in_ready.append(entry["question_key"])
            continue
        if in_v2:
            flagged_in_v2 += 1
        flagged.append({
            "id": entry["question_key"],
            "flags": list(entry["flags"]),
            "flag_reason": entry["flag_reason"],
            "confidence_pct": entry["confidence_pct"],
            "confidence_source": entry["confidence_source"],
            "answer_status": entry["answer_status"],
        })
    clean_ready = exported - flagged_in_v2
    # ORDER-027 item 4: a 0-exported exam is nothing exportable
    # yet, not a failure and not a success with items. The run
    # status file (written by the runner) wins when it names the
    # status; otherwise a finished run with 0 exported is derived
    # as nothing-yet. A stored "failed" status stays failed: a
    # run that failed for another reason is not a nothing-yet run.
    status_file = _status_file_status(run_dir)
    if status_file.get("status") == NOTHING_EXPORTABLE_YET:
        status = NOTHING_EXPORTABLE_YET
    elif exported == 0 and status in ("complete", "ok"):
        status = NOTHING_EXPORTABLE_YET
    hold_reason_counts = _hold_reason_counts(held)
    if status_file.get("hold_reason_counts"):
        hold_reason_counts = status_file["hold_reason_counts"]
    # ORDER-027 t438u: a hold applies only to that single question.
    # Held items never change the exam status on their own: the
    # status stays whatever the stored run says (complete or
    # failed). The summary says plainly when an exam has nothing
    # exportable yet (0 exported and at least one held) and that
    # every hold is scoped to its question only.
    nothing_exportable_yet = bool(exported == 0 and held)
    hold_scope = "question_only" if held else "none"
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
        "flagged": flagged,
        "flagged_ready": len(flagged),
        "clean_ready": clean_ready,
        "ready_total": clean_ready + len(flagged),
        "flagged_not_in_ready": flagged_not_in_ready,
        "hold_reason_counts": hold_reason_counts,
        "export_status": (NOTHING_EXPORTABLE_YET if exported == 0
                          else "exported"),
        "nothing_exportable_yet": nothing_exportable_yet,
        "hold_scope": hold_scope,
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
        "nothing_exportable_yet": [
            e["exam_code"] for e in exams
            if e["status"] == NOTHING_EXPORTABLE_YET],
        "combined_queue": queue,
        "cross_exam_duplicates": dupes,
    }


def render_table(payload: dict) -> str:
    lines = ["# Batch summary %s" % payload["batch_id"], "",
             "Generated at %s" % payload["generated_at"], "",
             "| exam | source | status | exported | held | flagged ready | clean ready | validate_site | gates pass/hold/uncertain/fail |",
             "| --- | --- | --- | --- | --- | --- | --- | --- | --- |"]
    for exam in payload["exams"]:
        gates = exam["gate_results"]
        held_text = ", ".join("%s (%s)" % (h["id"], h["reason"] or "no reason")
                              for h in exam["held"]) or "none"
        flagged_text = ", ".join(
            "%s (%s, %s%%)" % (f["id"], ", ".join(f["flags"]),
                               f["confidence_pct"]
                               if f["confidence_pct"] is not None else "?")
            for f in exam.get("flagged") or []) or "none"
        lines.append("| %s | %s | %s | %s | %s | %s | %s | %s | %s/%s/%s/%s |" % (
            exam["exam_code"], exam["source"], exam["status"],
            exam["exported"], held_text, flagged_text,
            exam.get("clean_ready", exam["exported"]),
            exam["validate_site"],
            gates["pass"], gates["hold"], gates["uncertain"], gates["fail"]))
    lines.extend(["", "## Flagged ready items (t436u: ready, not held)", ""])
    any_flagged = False
    for exam in payload["exams"]:
        for item in exam.get("flagged") or []:
            if not any_flagged:
                lines.append("| exam | question | flags | confidence | reason |")
                lines.append("| --- | --- | --- | --- | --- |")
            any_flagged = True
            pct = item["confidence_pct"]
            pct_text = ("%s%%" % pct) if pct is not None \
                else "no confidence"
            lines.append("| %s | %s | %s | %s | %s |" % (
                exam["exam_code"], item["id"],
                ", ".join(item["flags"]), pct_text,
                item["flag_reason"] or ""))
    if not any_flagged:
        lines.append("None.")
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
    nothing = [e for e in payload["exams"]
               if e.get("status") == NOTHING_EXPORTABLE_YET]
    if nothing:
        lines.extend(["", "## Nothing exportable yet", ""])
        for exam in nothing:
            counts = ", ".join(
                "%s: %s" % (code, count)
                for code, count in
                sorted((exam.get("hold_reason_counts") or {}).items()))
            lines.append("- %s: 0 exported, held reasons: %s"
                         % (exam["exam_code"], counts or "none"))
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
        "flagged_total": sum(e.get("flagged_ready", 0)
                             for e in payload["exams"]),
        "clean_ready_total": sum(e.get("clean_ready", e["exported"])
                                 for e in payload["exams"]),
        "nothing_exportable_yet": payload["nothing_exportable_yet"],
        "queued_tasks": len(payload["combined_queue"]),
        "cross_exam_duplicates": len(payload["cross_exam_duplicates"]),
        "out": str(args.out),
    }, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
