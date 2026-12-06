#!/usr/bin/env python3
"""P45 difficulty tuning (ORDER-026 item 13, FULL-PLAN 22.20).

After launch, student results are used to flag questions that are
too easy, too hard or confusing, and send them back to review.
Student result data is grouped per question (correct rate, time,
and confusion reports). A question far above or below the expected
correct rate, or with many confusion reports, is flagged and sent
back to review as a P22 queue task (type difficulty_review) with
its numbers.

A flag never changes a key or an explanation by itself; review
decides. This script only writes the report and, when asked, the
P22 queue tasks.

Input: --results <json> holds a list of records, each with
"question_id", "exam_code", "attempts", "correct" and optional
"avg_time_seconds" and "confusion_reports". The expected correct
rate defaults to 0.70. A question is flagged too easy when its
correct rate is at or above --easy-threshold (default 0.95), too
hard when it is at or below --hard-threshold (default 0.30), and
confusing when its confusion reports reach --confusion-threshold
(default 5). One question can carry more than one flag.

Output: a JSON report with the checked count and the flagged
questions with their numbers. With --queue-dir, one P22 queue
task file per flagged question is also written, named
<exam>-task-<n>.json, following the queue task schema.

No real exam text, no real answer keys and no secrets in this
script or its tests. Standard library only. No network. No AI.
Synthetic fixtures only.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

DEFAULT_EXPECTED_RATE = 0.70
DEFAULT_EASY_THRESHOLD = 0.95
DEFAULT_HARD_THRESHOLD = 0.30
DEFAULT_CONFUSION_THRESHOLD = 5


def flag_question(record: dict, easy: float, hard: float,
                  confusion: int) -> list[dict]:
    """Return the flags for one question, with its numbers."""
    attempts = record.get("attempts", 0)
    correct = record.get("correct", 0)
    reports = record.get("confusion_reports", 0)
    if attempts <= 0:
        return []
    rate = correct / attempts
    flags = []
    if rate >= easy:
        flags.append({
            "flag": "too_easy",
            "reason": (
                f"Correct rate {rate:.2f} is at or above the easy "
                f"threshold {easy:.2f} (expected {DEFAULT_EXPECTED_RATE:.2f})."
            ),
        })
    if rate <= hard:
        flags.append({
            "flag": "too_hard",
            "reason": (
                f"Correct rate {rate:.2f} is at or below the hard "
                f"threshold {hard:.2f} (expected {DEFAULT_EXPECTED_RATE:.2f})."
            ),
        })
    if reports >= confusion:
        flags.append({
            "flag": "confusing",
            "reason": (
                f"{reports} confusion reports reach the threshold "
                f"of {confusion}."
            ),
        })
    for flag in flags:
        flag["question_id"] = record["question_id"]
        flag["exam_code"] = record["exam_code"]
        flag["attempts"] = attempts
        flag["correct"] = correct
        flag["correct_rate"] = round(rate, 4)
        flag["avg_time_seconds"] = record.get("avg_time_seconds")
        flag["confusion_reports"] = reports
    return flags


def queue_task(exam_code: str, number: int, flag: dict) -> dict:
    """Build one P22 queue task (type difficulty_review) for a flag."""
    task_id = f"{exam_code}-task-{number:03d}"
    return {
        "id": task_id,
        "type": "difficulty_review",
        "question_id": flag["question_id"],
        "reason": flag["reason"],
        "priority": 3,
        "dependencies": [],
        "status": "not_started",
        "input_files": [],
        "output_file": f"exams/{exam_code}/next/{task_id}.md",
        "output_schema": "difficulty_review",
        "guideline_section": "FULL-PLAN 22.20 (P45 difficulty tuning)",
        "self_check": (
            "Review the question against its cited official source "
            "and record whether the key, the explanation, or the "
            "wording needs a change, with the numbers from this flag."
        ),
        "done_criteria": (
            "Review decision recorded; no key or explanation changed "
            "without review."
        ),
        "owner": False,
    }


def tune(results: list[dict], easy: float, hard: float,
         confusion: int) -> dict:
    """Flag every question that is too easy, too hard or confusing."""
    flagged: list[dict] = []
    for record in results:
        flagged.extend(flag_question(record, easy, hard, confusion))
    return {
        "checked": len(results),
        "flagged": len(flagged),
        "flags": flagged,
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Flag too easy, too hard or confusing questions."
    )
    parser.add_argument("--results", required=True,
                        help="JSON file with per-question student results.")
    parser.add_argument("--out", required=True,
                        help="Path to write the JSON report.")
    parser.add_argument("--queue-dir", default=None,
                        help="Directory to write P22 queue task files.")
    parser.add_argument("--easy-threshold", type=float,
                        default=DEFAULT_EASY_THRESHOLD,
                        help="Correct rate at or above which a question is too easy.")
    parser.add_argument("--hard-threshold", type=float,
                        default=DEFAULT_HARD_THRESHOLD,
                        help="Correct rate at or below which a question is too hard.")
    parser.add_argument("--confusion-threshold", type=int,
                        default=DEFAULT_CONFUSION_THRESHOLD,
                        help="Confusion reports at or above which a question is confusing.")
    args = parser.parse_args(argv)

    results_path = Path(args.results)
    out_path = Path(args.out)
    if not results_path.is_file():
        print(f"Results file not found: {results_path}", file=sys.stderr)
        return 2
    try:
        results = json.loads(results_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        print(f"Bad results JSON: {exc}", file=sys.stderr)
        return 2
    if not isinstance(results, list):
        print("Results file must hold a list of records.", file=sys.stderr)
        return 2

    report = tune(results, args.easy_threshold, args.hard_threshold,
                  args.confusion_threshold)
    out_path.parent.mkdir(parents=True, exist_ok=True)
    out_path.write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8"
    )

    tasks_written = 0
    if args.queue_dir:
        queue_dir = Path(args.queue_dir)
        queue_dir.mkdir(parents=True, exist_ok=True)
        counters: dict[str, int] = {}
        for flag in report["flags"]:
            exam_code = flag["exam_code"]
            counters[exam_code] = counters.get(exam_code, 0) + 1
            task = queue_task(exam_code, counters[exam_code], flag)
            task_path = queue_dir / f"{task['id']}.json"
            task_path.write_text(
                json.dumps(task, indent=2) + "\n", encoding="utf-8"
            )
            tasks_written += 1
    print(
        f"Checked {report['checked']}, flagged {report['flagged']}, "
        f"queue tasks written {tasks_written}."
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
