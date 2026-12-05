#!/usr/bin/env python3
"""Merge authored fields (explanations) into a site-format v2 file.

The explanation records live as sidecars in
exams/<CODE>/authoring/explanations/ (one JSON file per question,
with a "body" field holding the explanation prose plus its official
quote). This script writes each body as the question's
answer.explanation, a single rich-text paragraph, in the site file,
so the content gate and the site import gate see the authored fields
instead of a bare site file.

Topic and difficulty are NOT in the 04ff schema and are never written
into the site file; they stay in the explanation records (sidecars)
and are read from there by build_template_v1.py.

Usage:
    python scripts/merge_authored_fields.py --site-file <site v2 json>
        --explanations-dir <dir> --output <merged site json>
    --output may be the same path as --site-file (merge in place).

Exit 0 when the merge ran, even when some questions have no
explanation record; those are listed in the report on stdout.
Exit 1 on a real error (missing site file, bad JSON, missing
explanations dir).
"""

import argparse
import json
import sys
from pathlib import Path


def _load_json(path: Path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _explanations_by_key(explanations_dir: Path) -> dict:
    """Explanation body by question key, from one JSON file per question."""
    out = {}
    for path in sorted(explanations_dir.glob("*.json")):
        try:
            data = _load_json(path)
        except Exception as exc:
            print("merge_authored_fields: skip unreadable %s: %s" % (path.name, exc))
            continue
        if not isinstance(data, dict):
            continue
        key = data.get("question_key") or path.stem
        body = data.get("body") or ""
        if not isinstance(body, str) or not body.strip():
            continue
        out[str(key)] = body
    return out


def merge(site_file: Path, explanations_dir: Path, output: Path) -> dict:
    site = _load_json(site_file)
    if not isinstance(site, dict):
        raise ValueError("site file is not a JSON object: %s" % site_file)
    questions = site.get("questions")
    if not isinstance(questions, list):
        raise ValueError("site file has no questions list: %s" % site_file)
    explanations = _explanations_by_key(explanations_dir)
    merged = []
    missing = []
    for question in questions:
        if not isinstance(question, dict):
            continue
        key = question.get("question_key") or ""
        body = explanations.get(str(key))
        if not body:
            missing.append(str(key))
            continue
        answer = question.get("answer") or {}
        answer["explanation"] = [
            {"type": "paragraph", "content": [{"text": body}]}
        ]
        question["answer"] = answer
        merged.append(str(key))
    output.parent.mkdir(parents=True, exist_ok=True)
    with open(output, "w", encoding="utf-8") as fh:
        json.dump(site, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    return {
        "site_file": str(site_file),
        "explanations_dir": str(explanations_dir),
        "output": str(output),
        "questions": len(questions),
        "merged": len(merged),
        "missing": missing,
        "unmatched_explanations": sorted(
            set(explanations) - {q.get("question_key") for q in questions if isinstance(q, dict)}
        ),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--site-file", required=True, type=Path)
    ap.add_argument("--explanations-dir", required=True, type=Path)
    ap.add_argument("--output", required=True, type=Path)
    args = ap.parse_args(argv)
    if not args.site_file.is_file():
        print("merge_authored_fields: site file not found: %s" % args.site_file, file=sys.stderr)
        return 1
    if not args.explanations_dir.is_dir():
        print("merge_authored_fields: explanations dir not found: %s" % args.explanations_dir,
              file=sys.stderr)
        return 1
    try:
        report = merge(args.site_file, args.explanations_dir, args.output)
    except (OSError, ValueError) as exc:
        print("merge_authored_fields: %s" % exc, file=sys.stderr)
        return 1
    print("merge_authored_fields: merged %d of %d questions; %d without an explanation record"
          % (report["merged"], report["questions"], len(report["missing"])))
    if report["missing"]:
        print("merge_authored_fields: without explanation: %s" % ", ".join(report["missing"]))
    if report["unmatched_explanations"]:
        print("merge_authored_fields: explanations with no site question: %s"
              % ", ".join(report["unmatched_explanations"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
