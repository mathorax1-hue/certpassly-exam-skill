#!/usr/bin/env python3
"""P43 lessons log (ORDER-026 item 13, FULL-PLAN 22.18).

Every failure or owner correction becomes a written rule in the
plan, so no worker repeats it. This script takes a failure or
correction record and writes a short rule file into
config/worker_rules/ stating what went wrong and what to do
instead, naming the source order or run.

The rules live once in config/worker_rules/ so briefs and the
playbook pick them up. The rule file format is defined in
config/worker_rules/lessons-log.md.

Input record (JSON): "id" (rule id, for example "LESSON-001"),
"title" (short name), "cause" (what went wrong), "new_behavior"
(what to do instead), "source" (the order or run it came from,
for example "ORDER-026" or "Run N 47621981229"), and optional
"date". The "slug" field sets the file name; when it is missing
the slug is derived from the id.

Output: the rule file, written to --out (default
<rules-dir>/lessons-<slug>.md). Writing the same record twice
rewrites the same file, so a second run of the same failure is
caught by the rule instead of adding a duplicate.

This script never changes a stored key, an explanation, or a
review decision. It only writes the rule file.

No real exam text, no real answer keys, no real receipts and no
secrets in this script or its tests. Standard library only.
No network. No AI. Synthetic fixtures only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

REQUIRED_FIELDS = ("id", "title", "cause", "new_behavior", "source")


def slugify(value: str) -> str:
    """Make a file-safe slug from an id or title."""
    slug = re.sub(r"[^a-z0-9]+", "-", value.lower()).strip("-")
    return slug or "lesson"


def rule_text(record: dict) -> str:
    """Render one rule file from a failure or correction record."""
    lines = [
        f"# {record['id']}: {record['title']}",
        "",
        f"Id: {record['id']}",
        f"Source: {record['source']}",
    ]
    if record.get("date"):
        lines.append(f"Date: {record['date']}")
    lines += [
        "",
        "## Cause",
        "",
        record["cause"],
        "",
        "## New behavior",
        "",
        record["new_behavior"],
        "",
        "## Rule",
        "",
        (
            "Do not repeat the cause above. Follow the new behavior "
            "instead. Briefs and the worker playbook pick up this rule "
            "from config/worker_rules/."
        ),
        "",
    ]
    return "\n".join(lines)


def write_rule(record: dict, rules_dir: Path, out: Path | None) -> Path:
    """Validate a record and write its rule file. Returns the path."""
    missing = [f for f in REQUIRED_FIELDS if not record.get(f)]
    if missing:
        raise ValueError(
            "Record is missing required fields: " + ", ".join(missing)
        )
    slug = record.get("slug") or slugify(record["id"])
    target = out or (rules_dir / f"lessons-{slug}.md")
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_text(rule_text(record), encoding="utf-8")
    return target


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(
        description="Write a failure or correction as a worker rule."
    )
    parser.add_argument("--record", required=True,
                        help="JSON file with the failure record.")
    parser.add_argument("--rules-dir", required=True,
                        help="Directory holding the worker rule files.")
    parser.add_argument("--out", default=None,
                        help="Path to write the rule file.")
    args = parser.parse_args(argv)

    record_path = Path(args.record)
    if not record_path.is_file():
        print(f"Record file not found: {record_path}", file=sys.stderr)
        return 2
    try:
        record = json.loads(record_path.read_text(encoding="utf-8"))
    except ValueError as exc:
        print(f"Bad record JSON: {exc}", file=sys.stderr)
        return 2
    if not isinstance(record, dict):
        print("Record must be a JSON object.", file=sys.stderr)
        return 2
    try:
        target = write_rule(
            record,
            Path(args.rules_dir),
            Path(args.out) if args.out else None,
        )
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 2
    print(f"Wrote rule {record['id']} to {target}.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
