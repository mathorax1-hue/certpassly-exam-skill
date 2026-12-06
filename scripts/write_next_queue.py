#!/usr/bin/env python3
"""Write the self-driving work queue for one exam (ORDER-026 P22).

Reads a run's held items and gate results from a run dir, plus the
pipeline steps, and writes exams/<code>/NEXT.json and NEXT.md, plus a
per-task brief file exams/<code>/next/<task-id>.md for every task.
A copy of NEXT.json, NEXT.md, and each brief is also stored in the run
folder, so the run record stays complete.

The queue covers every pipeline step for the exam (research, domain
research, key verification, domain mapping, explanation writing,
review suggestions, spot-checks, page prose, packaging, final checks),
each with dependencies and a status (not_started, blocked, claimed,
done, failed). A later step stays blocked until its earlier
dependencies are done or the blocking item is marked owner.

Every brief is fully self-contained. It carries the complete applicable
rules inline, read from config/worker_rules/*.md, the single source of
truth. When a rule in the config changes, the briefs regenerate on the
next run.

Owner-only items are marked owner and are never done by a worker.
They stay in the owner queue until the owner decides.

Usage:
  python3 scripts/write_next_queue.py --run-dir exams/ACM-100/runs/1 \
      --exam ACM-100 --out-dir exams/ACM-100

Run dir inputs (all optional, missing files mean no tasks of that kind):
  held_items.json      held items, each with id, reason, detail, owner
  gates.json           gate results, each with gate, status, reason
  corrections.json     post-publish feedback items to verify
  domain_updates.json  vendor guide changes that need a domain update
  difficulty.json      difficulty flags raised after launch

This script never touches .github, never deletes a file, never
dispatches a run, and never changes a stored answer key.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

# Step id -> task type used for a step-level task (no single question).
STEP_TASK_TYPE = {
    "research": "domain_research_missing",
    "domain_research": "domain_research_missing",
    "key_verification": "answer_key_to_verify",
    "domain_mapping": "domain_mapping_uncertain",
    "explanation_writing": "explanation_missing",
    "review_suggestions": "review_suggestion_to_fill",
    "spot_checks": "spot_check_to_fill",
    "page_prose": "page_prose_to_write",
    "packaging": "packaging_to_complete",
    "final_checks": "final_checks",
}

# Held-item reason -> (task type, step id, priority, owner).
REASON_MAP = {
    "answer_not_found": ("answer_key_to_verify", "key_verification", 1, False),
    "key_uncertain": ("answer_key_to_verify", "key_verification", 1, False),
    "answer_key_to_verify": ("answer_key_to_verify", "key_verification", 1, False),
    "explanation_missing": ("explanation_missing", "explanation_writing", 2, False),
    "explanation_style_failed": ("explanation_style_failed", "explanation_writing", 3, False),
    "domain_uncertain": ("domain_mapping_uncertain", "domain_mapping", 2, False),
    "domain_mapping_uncertain": ("domain_mapping_uncertain", "domain_mapping", 2, False),
    "domain_research_missing": ("domain_research_missing", "domain_research", 1, False),
    "spot_check_failed": ("spot_check_to_fill", "spot_checks", 3, False),
    "spot_check_to_fill": ("spot_check_to_fill", "spot_checks", 3, False),
    "review_suggestion": ("review_suggestion_to_fill", "review_suggestions", 3, False),
    "review_suggestion_to_fill": ("review_suggestion_to_fill", "review_suggestions", 3, False),
    "page_prose_missing": ("page_prose_to_write", "page_prose", 4, False),
    "page_prose_to_write": ("page_prose_to_write", "page_prose", 4, False),
    "packaging_incomplete": ("packaging_to_complete", "packaging", 4, False),
    "packaging_to_complete": ("packaging_to_complete", "packaging", 4, False),
    "final_checks_failed": ("final_checks", "final_checks", 4, False),
    "final_checks": ("final_checks", "final_checks", 4, False),
    "owner_decision_needed": ("owner_decision_needed", "review_suggestions", 2, True),
    "retired": ("owner_decision_needed", "review_suggestions", 2, True),
    "key_conflict": ("owner_decision_needed", "key_verification", 2, True),
    "correction_to_verify": ("correction_to_verify", "review_suggestions", 1, False),
    "domain_update": ("domain_update", "domain_research", 3, False),
    "difficulty_review": ("difficulty_review", "review_suggestions", 5, False),
}

WRITING_TYPES = {"explanation_missing", "explanation_style_failed", "page_prose_to_write"}

TASK_OUTPUT = {
    "domain_research_missing": "exams/{code}/research/domains.json",
    "answer_key_to_verify": "exams/{code}/review/researched-keys.json",
    "explanation_missing": "exams/{code}/authoring/explanations.json",
    "explanation_style_failed": "exams/{code}/authoring/explanations.json",
    "domain_mapping_uncertain": "exams/{code}/review/domain-map.json",
    "spot_check_to_fill": "exams/{code}/review/spot-check.json",
    "review_suggestion_to_fill": "exams/{code}/review/suggestions.json",
    "page_prose_to_write": "exams/{code}/pages/{code}-overview.md",
    "packaging_to_complete": "exams/{code}/review/package-manifest.json",
    "final_checks": "exams/{code}/review/final-checks.json",
    "owner_decision_needed": "exams/{code}/review/owner-queue.json",
    "correction_to_verify": "exams/{code}/review/corrections.json",
    "domain_update": "exams/{code}/research/domains.json",
    "difficulty_review": "exams/{code}/review/difficulty.json",
}

TASK_SELF_CHECK = {
    "domain_research_missing": "python3 scripts/verify_saved_receipts.py --exam {code}",
    "answer_key_to_verify": "python3 scripts/calc_review_confidence.py --exam {code}",
    "explanation_missing": "python3 scripts/check_explanation_style.py --exam {code}",
    "explanation_style_failed": "python3 scripts/check_explanation_style.py --exam {code}",
    "domain_mapping_uncertain": "python3 scripts/check_domain_map.py --exam {code}",
    "spot_check_to_fill": "python3 -m pytest tests/test_spot_check.py -v",
    "review_suggestion_to_fill": "python3 scripts/calc_review_confidence.py --exam {code}",
    "page_prose_to_write": "python3 scripts/check_content_gate.py --exam {code}",
    "packaging_to_complete": "python3 scripts/check_release.py --exam {code}",
    "final_checks": "python3 scripts/check_release.py --exam {code}",
    "owner_decision_needed": "owner decision, no worker self-check",
    "correction_to_verify": "python3 scripts/calc_review_confidence.py --exam {code}",
    "domain_update": "python3 scripts/check_domain_map.py --exam {code}",
    "difficulty_review": "python3 scripts/check_release.py --exam {code}",
}

TASK_GUIDELINE = {
    "domain_research_missing": "P21 domain rules",
    "answer_key_to_verify": "Z7 confidence rubric, research rules",
    "explanation_missing": "P18 style check, owner style guideline",
    "explanation_style_failed": "P18 style check, owner style guideline",
    "domain_mapping_uncertain": "P21 domain rules",
    "spot_check_to_fill": "spot-check rules, P18 style check",
    "review_suggestion_to_fill": "Z7 confidence rubric",
    "page_prose_to_write": "P18 style check, owner style guideline",
    "packaging_to_complete": "packaging rules, never-do list",
    "final_checks": "release check, never-do list",
    "owner_decision_needed": "owner queue, never-do list",
    "correction_to_verify": "Z7 confidence rubric, research rules",
    "domain_update": "P21 domain rules",
    "difficulty_review": "difficulty rules, Z7 confidence rubric",
}

TASK_SCHEMA_EXAMPLE = {
    "domain_research_missing": '{"domain": "Acme Cloud Basics", "weight": null, "receipt": {"url": "https://docs.acme.example/guide", "quote": "...", "read_on": "2026-12-06"}}',
    "answer_key_to_verify": '{"question_id": "q001", "pdf_answer": "B", "researched_answer": "B", "confidence": 92, "citation_url": "https://docs.acme.example/guide"}',
    "explanation_missing": '{"question_id": "q001", "explanation": "I explain why B is right and why the other options are wrong, in short simple sentences."}',
    "explanation_style_failed": '{"question_id": "q001", "explanation": "I explain why B is right and why the other options are wrong, in short simple sentences."}',
    "domain_mapping_uncertain": '{"question_id": "q001", "domain": "Acme Cloud Basics", "receipt": {"url": "https://docs.acme.example/guide", "quote": "..."}}',
    "spot_check_to_fill": '{"question_id": "q001", "checked": true, "errors": [], "checked_by": "musi"}',
    "review_suggestion_to_fill": '{"question_id": "q001", "suggestion": "B", "confidence": 88, "basis": "direct receipt quote"}',
    "page_prose_to_write": '{"page": "overview", "title": "Acme Cloud Basics", "body": "Short simple prose in the first person."}',
    "packaging_to_complete": '{"files": ["exams/ACM-100/review/package-manifest.json"], "missing": []}',
    "final_checks": '{"checks": ["release"], "passed": true}',
    "owner_decision_needed": '{"question_id": "q001", "decision": "owner pick-one", "options": ["A", "B"]}',
    "correction_to_verify": '{"question_id": "q001", "report": "student report text", "verified": true, "receipt": {"url": "https://docs.acme.example/guide", "quote": "..."}}',
    "domain_update": '{"domain": "Acme Cloud Basics", "old_receipt": {"url": "..."}, "new_receipt": {"url": "..."}}',
    "difficulty_review": '{"question_id": "q001", "difficulty": "medium", "reason": "student feedback"}',
}


def utcnow() -> str:
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def load_list(path: Path, key: str) -> list:
    """Load a JSON list from a file that holds either a list or {key: [...]}."""
    if not path.exists():
        return []
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return data
    if isinstance(data, dict):
        value = data.get(key, [])
        return value if isinstance(value, list) else []
    return []


def parse_steps(rules_dir: Path) -> list:
    """Parse the steps table in config/worker_rules/queue-steps.md."""
    text = (rules_dir / "queue-steps.md").read_text(encoding="utf-8")
    steps = []
    for line in text.splitlines():
        match = re.match(r"\|\s*(\d+)\s*\|\s*(\S+)\s*\|\s*([^|]+?)\s*\|\s*([^|]*?)\s*\|", line)
        if not match:
            continue
        number, step_id, name, deps = match.groups()
        if not step_id or step_id == "Step id":
            continue
        dep_list = [d.strip() for d in deps.split(",") if d.strip() and d.strip() != "(none)"]
        steps.append({"id": step_id, "name": name.strip(), "dependencies": dep_list, "order": int(number)})
    steps.sort(key=lambda s: s["order"])
    return steps


def load_rules(rules_dir: Path) -> dict:
    """Read every rule file in the rules dir. This is the source of truth."""
    rules = {}
    for path in sorted(rules_dir.glob("*.md")):
        rules[path.stem] = path.read_text(encoding="utf-8")
    return rules


def step_order(steps: list, step_id: str) -> int:
    for step in steps:
        if step["id"] == step_id:
            return step["order"]
    return 99


def build_tasks(exam_code: str, run_dir: Path, steps: list) -> list:
    """Build the task list from the run dir inputs, in pipeline step order."""
    raw_tasks = []

    for item in load_list(run_dir / "held_items.json", "held_items"):
        reason = str(item.get("reason", "")).strip()
        task_type, step_id, priority, owner = REASON_MAP.get(
            reason, ("owner_decision_needed", "review_suggestions", 2, True)
        )
        if item.get("owner"):
            owner = True
            task_type = "owner_decision_needed"
        raw_tasks.append({
            "type": task_type,
            "question_id": item.get("question_id") or item.get("id"),
            "reason": str(item.get("detail") or reason),
            "priority": priority,
            "step": step_id,
            "owner": owner,
            "input_files": item.get("input_files") or [],
        })

    for gate in load_list(run_dir / "gates.json", "gates"):
        if str(gate.get("status", "")).lower() != "failed":
            continue
        gate_id = str(gate.get("gate", "")).strip()
        task_type = STEP_TASK_TYPE.get(gate_id)
        if task_type is None:
            continue
        raw_tasks.append({
            "type": task_type,
            "question_id": None,
            "reason": "gate %s failed: %s" % (gate_id, gate.get("reason", "no reason given")),
            "priority": 3,
            "step": gate_id,
            "owner": False,
            "input_files": [],
        })

    for item in load_list(run_dir / "corrections.json", "corrections"):
        raw_tasks.append({
            "type": "correction_to_verify",
            "question_id": item.get("question_id") or item.get("id"),
            "reason": str(item.get("reason", "student report to verify")),
            "priority": 1,
            "step": "review_suggestions",
            "owner": False,
            "input_files": item.get("input_files") or [],
        })

    for item in load_list(run_dir / "domain_updates.json", "domain_updates"):
        raw_tasks.append({
            "type": "domain_update",
            "question_id": None,
            "reason": str(item.get("reason", "vendor guide changed")),
            "priority": 3,
            "step": "domain_research",
            "owner": False,
            "input_files": item.get("input_files") or [],
        })

    for item in load_list(run_dir / "difficulty.json", "difficulty"):
        raw_tasks.append({
            "type": "difficulty_review",
            "question_id": item.get("question_id") or item.get("id"),
            "reason": str(item.get("reason", "difficulty flag")),
            "priority": 5,
            "step": "review_suggestions",
            "owner": False,
            "input_files": item.get("input_files") or [],
        })

    # Sort by pipeline step order, then priority, so dependencies are
    # always created before the tasks that depend on them.
    raw_tasks.sort(key=lambda t: (step_order(steps, t["step"]), t["priority"]))

    tasks = []
    for index, raw in enumerate(raw_tasks, start=1):
        task_id = "%s-task-%03d" % (exam_code, index)
        tasks.append({
            "id": task_id,
            "type": raw["type"],
            "question_id": raw["question_id"],
            "reason": raw["reason"],
            "priority": raw["priority"],
            "dependencies": [],
            "status": "not_started",
            "input_files": raw["input_files"],
            "output_file": TASK_OUTPUT[raw["type"]].format(code=exam_code),
            "output_schema": TASK_SCHEMA_EXAMPLE[raw["type"]],
            "guideline_section": TASK_GUIDELINE[raw["type"]],
            "self_check": TASK_SELF_CHECK[raw["type"]].format(code=exam_code),
            "done_criteria": "Output file written in the schema shown, self-check command passes, no rule in the brief broken.",
            "owner": raw["owner"],
            "_step": raw["step"],
        })

    # Dependencies: a task depends on every earlier task whose step is a
    # dependency of this task's step, for the same question or for the
    # whole exam (question_id null).
    step_deps = {s["id"]: s["dependencies"] for s in steps}
    by_id = {t["id"]: t for t in tasks}
    for task in tasks:
        deps = []
        for other in tasks:
            if other["id"] == task["id"]:
                continue
            if other["_step"] not in step_deps.get(task["_step"], []):
                continue
            if other["question_id"] is not None and task["question_id"] is not None \
                    and other["question_id"] != task["question_id"]:
                continue
            deps.append(other["id"])
        task["dependencies"] = sorted(set(deps))

    # Status: a task whose dependencies are not done is blocked. At
    # generation time no task is done, so any task with dependencies is
    # blocked. Owner tasks stay not_started in the owner queue.
    for task in tasks:
        if task["dependencies"] and not task["owner"]:
            task["status"] = "blocked"
    return tasks


def step_statuses(steps: list, tasks: list) -> list:
    """Compute each pipeline step status from its tasks and dependencies."""
    open_status = {"not_started", "blocked", "claimed", "failed"}
    task_by_step: dict = {}
    for task in tasks:
        task_by_step.setdefault(task["_step"], []).append(task)
    done_steps = set()
    result = []
    for step in steps:
        step_tasks = task_by_step.get(step["id"], [])
        open_tasks = [t for t in step_tasks if t["status"] in open_status]
        if not open_tasks:
            status = "done"
        elif any(d not in done_steps for d in step["dependencies"]):
            status = "blocked"
        elif any(t["status"] == "claimed" for t in open_tasks):
            status = "claimed"
        elif any(t["status"] == "failed" for t in open_tasks):
            status = "failed"
        else:
            status = "not_started"
        if status == "done":
            done_steps.add(step["id"])
        result.append({"id": step["id"], "name": step["name"],
                       "dependencies": step["dependencies"], "status": status})
    return result


def public_task(task: dict) -> dict:
    """The task dict as written to NEXT.json (no internal fields)."""
    return {
        "id": task["id"],
        "type": task["type"],
        "question_id": task["question_id"],
        "reason": task["reason"],
        "priority": task["priority"],
        "dependencies": task["dependencies"],
        "status": task["status"],
        "input_files": task["input_files"],
        "output_file": task["output_file"],
        "output_schema": task["output_schema"],
        "guideline_section": task["guideline_section"],
        "self_check": task["self_check"],
        "done_criteria": task["done_criteria"],
        "owner": task["owner"],
    }


def brief_steps(task: dict) -> str:
    """Step-by-step instructions for one task type."""
    qid = task["question_id"] or "the whole exam"
    lines = [
        "1. Read this brief in full before you start. Do not skip a section.",
        "2. Claim the task first. See config/worker_rules/claims.md.",
        "3. Read every input file listed above.",
        "4. Do the work for %s, following the rules below." % qid,
        "5. Write the output file in the schema shown below.",
        "6. Run the self-check command. Fix what it flags.",
        "7. Only when the self-check passes, mark the task done and push under the push rules.",
    ]
    return "\n".join(lines)


def render_brief(exam_code: str, task: dict, rules: dict) -> str:
    """Render one self-contained brief from the config source of truth."""
    parts = []
    parts.append("# Task %s" % task["id"])
    parts.append("")
    parts.append("Exam: %s" % exam_code)
    parts.append("Type: %s" % task["type"])
    parts.append("Question: %s" % (task["question_id"] or "whole exam"))
    parts.append("Reason: %s" % task["reason"])
    parts.append("Priority: %d (1 is highest, 5 is lowest)" % task["priority"])
    parts.append("Dependencies: %s" % (", ".join(task["dependencies"]) or "none"))
    parts.append("Status: %s" % task["status"])
    parts.append("Owner only: %s" % ("yes" if task["owner"] else "no"))
    parts.append("Input files: %s" % (", ".join(task["input_files"]) or "none listed, use the run dir"))
    parts.append("Output file: %s" % task["output_file"])
    parts.append("Guideline section: %s" % task["guideline_section"])
    parts.append("")
    parts.append("## Step-by-step instructions")
    parts.append("")
    parts.append(brief_steps(task))
    parts.append("")
    if task["type"] in WRITING_TYPES:
        parts.append("## Writing rules")
        parts.append("")
        parts.append(rules["writing-rules"].strip())
        parts.append("")
    parts.append("## Research rules")
    parts.append("")
    parts.append(rules["research-rules"].strip())
    parts.append("")
    parts.append("## Confidence rubric (Z7)")
    parts.append("")
    parts.append(rules["confidence-rubric"].strip())
    parts.append("")
    parts.append("## Domain rules (P21)")
    parts.append("")
    parts.append(rules["domain-rules"].strip())
    parts.append("")
    parts.append("## Output schema")
    parts.append("")
    parts.append("Write the output file in this schema. Example:")
    parts.append("")
    parts.append("```json")
    parts.append(task["output_schema"])
    parts.append("```")
    parts.append("")
    parts.append("## Self-check")
    parts.append("")
    parts.append("Run this command from the skill repo root:")
    parts.append("")
    parts.append("```")
    parts.append(task["self_check"])
    parts.append("```")
    parts.append("")
    parts.append("## Done criteria")
    parts.append("")
    parts.append(task["done_criteria"])
    parts.append("")
    parts.append("## Push rules and never-do list")
    parts.append("")
    parts.append(rules["never-do"].strip())
    parts.append("")
    parts.append("## Claims")
    parts.append("")
    parts.append(rules["claims"].strip())
    parts.append("")
    return "\n".join(parts)


def render_next_md(exam_code: str, run_id: str, generated_at: str,
                   steps: list, tasks: list) -> str:
    lines = []
    lines.append("# Next queue for %s" % exam_code)
    lines.append("")
    lines.append("Run: %s" % run_id)
    lines.append("Generated: %s" % generated_at)
    lines.append("")
    lines.append("## Pipeline steps")
    lines.append("")
    lines.append("| Step | Status | Depends on |")
    lines.append("|------|--------|------------|")
    for step in steps:
        deps = ", ".join(step["dependencies"]) or "none"
        lines.append("| %s | %s | %s |" % (step["name"], step["status"], deps))
    lines.append("")
    worker_tasks = [t for t in tasks if not t["owner"]]
    owner_tasks = [t for t in tasks if t["owner"]]
    lines.append("## Worker tasks (%d)" % len(worker_tasks))
    lines.append("")
    if not worker_tasks:
        lines.append("No open worker tasks.")
    for task in sorted(worker_tasks, key=lambda t: (t["priority"], t["id"])):
        lines.append("- %s [%s] priority %d status %s: %s (brief: next/%s.md)"
                     % (task["id"], task["type"], task["priority"], task["status"],
                        task["reason"], task["id"]))
    lines.append("")
    lines.append("## Owner tasks (%d)" % len(owner_tasks))
    lines.append("")
    if not owner_tasks:
        lines.append("No owner tasks.")
    for task in sorted(owner_tasks, key=lambda t: (t["priority"], t["id"])):
        lines.append("- %s [%s] priority %d status %s: %s (brief: next/%s.md)"
                     % (task["id"], task["type"], task["priority"], task["status"],
                        task["reason"], task["id"]))
    lines.append("")
    return "\n".join(lines)


def write_queue(exam_code: str, run_dir: Path, out_dir: Path,
                rules_dir: Path, generated_at: str | None = None) -> dict:
    """Build the queue and write NEXT.json, NEXT.md, and briefs.

    Returns the NEXT.json data. Writes to out_dir and also stores a
    copy in the run dir.
    """
    generated_at = generated_at or utcnow()
    run_id = run_dir.name
    steps = parse_steps(rules_dir)
    rules = load_rules(rules_dir)
    tasks = build_tasks(exam_code, run_dir, steps)
    step_list = step_statuses(steps, tasks)

    data = {
        "exam_code": exam_code,
        "generated_at": generated_at,
        "run_id": run_id,
        "steps": step_list,
        "tasks": [public_task(t) for t in tasks],
        "worker_tasks": [t["id"] for t in tasks if not t["owner"]],
        "owner_tasks": [t["id"] for t in tasks if t["owner"]],
    }

    next_md = render_next_md(exam_code, run_id, generated_at, step_list, tasks)

    out_dir.mkdir(parents=True, exist_ok=True)
    (out_dir / "NEXT.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    (out_dir / "NEXT.md").write_text(next_md, encoding="utf-8")

    brief_dir = out_dir / "next"
    brief_dir.mkdir(parents=True, exist_ok=True)
    for task in tasks:
        brief = render_brief(exam_code, task, rules)
        (brief_dir / ("%s.md" % task["id"])).write_text(brief, encoding="utf-8")

    # Copy into the run folder so the run record stays complete.
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "NEXT.json").write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    (run_dir / "NEXT.md").write_text(next_md, encoding="utf-8")
    run_brief_dir = run_dir / "next"
    run_brief_dir.mkdir(parents=True, exist_ok=True)
    for task in tasks:
        brief = render_brief(exam_code, task, rules)
        (run_brief_dir / ("%s.md" % task["id"])).write_text(brief, encoding="utf-8")

    return data


def main(argv: list | None = None) -> int:
    parser = argparse.ArgumentParser(description="Write the work queue for one exam (P22).")
    parser.add_argument("--run-dir", required=True, help="exams/<code>/runs/<id>")
    parser.add_argument("--exam", required=True, help="exam code, for example ACM-100")
    parser.add_argument("--out-dir", required=True, help="exams/<code>")
    parser.add_argument("--rules-dir", default=None,
                        help="config/worker_rules dir (default: skill root config/worker_rules)")
    parser.add_argument("--generated-at", default=None, help="UTC timestamp for NEXT.json")
    args = parser.parse_args(argv)

    if args.rules_dir:
        rules_dir = Path(args.rules_dir)
    else:
        rules_dir = Path(__file__).resolve().parents[1] / "config" / "worker_rules"
    data = write_queue(args.exam, Path(args.run_dir), Path(args.out_dir), rules_dir, args.generated_at)
    open_tasks = [t for t in data["tasks"] if t["status"] in ("not_started", "blocked", "failed")]
    print("exam %s: %d tasks (%d worker, %d owner), %d open"
          % (args.exam, len(data["tasks"]), len(data["worker_tasks"]),
             len(data["owner_tasks"]), len(open_tasks)))
    return 0


if __name__ == "__main__":
    sys.exit(main())
