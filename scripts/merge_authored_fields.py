#!/usr/bin/env python3
"""Merge authored fields (explanations, difficulty, references) into the
built outputs.

The explanation records live as sidecars in
exams/<CODE>/authoring/explanations/ (one JSON file per question, with a
"body" field holding the explanation prose plus its official quote, a
"difficulty" field of easy, medium or hard, and the official source url).
This script writes the authored fields into both files the run builds:

- the site-format v2 file: each body as the question's
  answer.explanation, a single rich-text paragraph, and each valid
  difficulty as the question's top-level difficulty;
- questions.json, the vendor technical bank: each body as the row's
  plain-text explanation, each valid difficulty as the row's
  difficulty, and each official source url as the row's references.

Where each field belongs is fixed by the v2 schema
(reference/site-format/v2/question.schema.json in the vendor tree)
and by the vendor validator:

- explanation belongs under answer, never under learner. The schema
  gives learner only stem, choices, content_blocks, media and
  interaction, with additionalProperties false, and
  validate_question_v2.py lists explanation in FORBIDDEN_LEARNER_KEYS.
  A learner.explanation would fail validation, so it is never written.
- difficulty belongs at the top level of the question. The schema
  question def lists difficulty as plain_text, and the vendor exporter
  (export_question_v2.py) writes doc["difficulty"] from the item. The
  per-type files do not list it, but they do not forbid it either.
- topic is not in the schema and is never written anywhere.
- references are never written into the site file. The vendor exporter
  keeps only certpassly.com hosts in answer.references
  (SITE_REFERENCE_HOSTS), so an official vendor url would be dropped
  there. Vendor urls go to questions.json and to the references
  sidecar instead.

Usage:
    python scripts/merge_authored_fields.py --site-file <site v2 json>
        --explanations-dir <dir> --output <merged site json>
        [--questions-file <questions.json> [--questions-output <file>]]
    --output may be the same path as --site-file (merge in place), and
    --questions-output defaults to --questions-file (merge in place).

Exit 0 when the merge ran, even when some questions have no
explanation record; those are listed in the report on stdout.
Exit 1 on a real error (missing site file, bad JSON, missing
explanations dir, or a missing questions file when --questions-file
is given).
"""

import argparse
import json
import sys
from pathlib import Path

VALID_DIFFICULTIES = ("easy", "medium", "hard")


def _load_json(path: Path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _bare_key(key: str) -> str:
    """The bare question key (qNNN) from a full or bare key."""
    return str(key).rsplit("-", 1)[-1]


def _references_for(data: dict) -> list[str]:
    """Official source urls for one explanation record, deduped."""
    refs: list[str] = []
    expl = data.get("explanation") or {}
    if isinstance(expl, dict):
        url = expl.get("source_url")
        if isinstance(url, str) and url.startswith("https://"):
            refs.append(url)
    for page in data.get("other_pages") or []:
        if isinstance(page, str) and page.startswith("https://"):
            url = page
        elif isinstance(page, dict):
            url = page.get("url") or ""
        else:
            url = ""
        if isinstance(url, str) and url.startswith("https://") and url not in refs:
            refs.append(url)
    return refs


def _records_by_key(explanations_dir: Path) -> dict:
    """Authored record by question key, from one JSON file per question.

    Each value holds body, difficulty (only when it is easy, medium or
    hard) and references. A record with no usable body is skipped, and
    a record with an invalid difficulty keeps the body but loses the
    difficulty, which is reported, never invented.
    """
    out: dict = {}
    invalid_difficulty: list[str] = []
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
        difficulty = data.get("difficulty")
        if isinstance(difficulty, str):
            difficulty = difficulty.strip().lower()
        if difficulty not in VALID_DIFFICULTIES:
            if difficulty:
                invalid_difficulty.append(str(key))
            difficulty = None
        out[str(key)] = {
            "body": body,
            "difficulty": difficulty,
            "references": _references_for(data),
        }
    return out, invalid_difficulty


def _rich_explanation(body: str) -> list[dict]:
    return [{"type": "paragraph", "content": [{"text": body}]}]


def _has_rich_text(blocks: object) -> bool:
    """True when a rich-text value holds at least one non-blank text."""
    if not isinstance(blocks, list) or not blocks:
        return False
    for block in blocks:
        if not isinstance(block, dict):
            continue
        for item in block.get("content") or []:
            if isinstance(item, dict) and str(item.get("text") or "").strip():
                return True
    return False


def merge(site_file: Path, explanations_dir: Path, output: Path) -> dict:
    """Merge explanations and difficulty into the site file.

    Returns a report with merged and missing question keys, the count
    of questions given a difficulty, and any invalid difficulties.
    """
    site = _load_json(site_file)
    if not isinstance(site, dict):
        raise ValueError("site file is not a JSON object: %s" % site_file)
    questions = site.get("questions")
    if not isinstance(questions, list):
        raise ValueError("site file has no questions list: %s" % site_file)
    records, invalid_difficulty = _records_by_key(explanations_dir)
    merged = []
    missing = []
    difficulty_written = 0
    for question in questions:
        if not isinstance(question, dict):
            continue
        key = str(question.get("question_key") or "")
        record = records.get(key) or records.get(_bare_key(key))
        if not record:
            missing.append(key)
            continue
        answer = question.get("answer") or {}
        answer["explanation"] = _rich_explanation(record["body"])
        question["answer"] = answer
        if record["difficulty"]:
            question["difficulty"] = record["difficulty"]
            difficulty_written += 1
        merged.append(key)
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
        "merged_keys": merged,
        "missing": missing,
        "difficulty_written": difficulty_written,
        "invalid_difficulty": invalid_difficulty,
        "unmatched_explanations": sorted(
            set(records) - {q.get("question_key") for q in questions if isinstance(q, dict)}
        ),
    }


def merge_questions(questions_file: Path, explanations_dir: Path, output: Path) -> dict:
    """Merge explanations, difficulty and references into questions.json.

    Each bank row gains a plain-text explanation, a difficulty and a
    references list from its explanation record. Rows are matched by
    the row key as written, then by the bare key, so a prefixed row
    matches a prefixed record and a bare row matches either form.
    Returns a report with merged and missing row keys.
    """
    bank = _load_json(questions_file)
    if not isinstance(bank, dict):
        raise ValueError("questions file is not a JSON object: %s" % questions_file)
    rows = bank.get("questions")
    if not isinstance(rows, list):
        raise ValueError("questions file has no questions list: %s" % questions_file)
    records, invalid_difficulty = _records_by_key(explanations_dir)
    by_bare = {}
    for key, record in records.items():
        by_bare.setdefault(_bare_key(key), record)
    exam_code = str(bank.get("exam_code") or "")
    merged = []
    missing = []
    difficulty_written = 0
    references_written = 0
    for row in rows:
        if not isinstance(row, dict):
            continue
        key = str(row.get("question_key") or "")
        record = records.get(key) or by_bare.get(_bare_key(key))
        if record is None and exam_code:
            record = records.get(exam_code + "-" + key)
        if not record:
            missing.append(key)
            continue
        row["explanation"] = record["body"]
        if record["difficulty"]:
            row["difficulty"] = record["difficulty"]
            difficulty_written += 1
        if record["references"]:
            row["references"] = list(record["references"])
            references_written += 1
        merged.append(key)
    output.parent.mkdir(parents=True, exist_ok=True)
    with open(output, "w", encoding="utf-8") as fh:
        json.dump(bank, fh, indent=2, ensure_ascii=False)
        fh.write("\n")
    return {
        "questions_file": str(questions_file),
        "explanations_dir": str(explanations_dir),
        "output": str(output),
        "questions": len(rows),
        "merged": len(merged),
        "merged_keys": merged,
        "missing": missing,
        "difficulty_written": difficulty_written,
        "references_written": references_written,
        "invalid_difficulty": invalid_difficulty,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--site-file", required=True, type=Path)
    ap.add_argument("--explanations-dir", required=True, type=Path)
    ap.add_argument("--output", required=True, type=Path)
    ap.add_argument("--questions-file", type=Path,
                    help="optional questions.json to merge into as well")
    ap.add_argument("--questions-output", type=Path,
                    help="output for the merged questions.json; defaults to --questions-file")
    args = ap.parse_args(argv)
    if not args.site_file.is_file():
        print("merge_authored_fields: site file not found: %s" % args.site_file, file=sys.stderr)
        return 1
    if not args.explanations_dir.is_dir():
        print("merge_authored_fields: explanations dir not found: %s" % args.explanations_dir,
              file=sys.stderr)
        return 1
    if args.questions_file is not None and not args.questions_file.is_file():
        print("merge_authored_fields: questions file not found: %s" % args.questions_file,
              file=sys.stderr)
        return 1
    try:
        report = merge(args.site_file, args.explanations_dir, args.output)
    except (OSError, ValueError) as exc:
        print("merge_authored_fields: %s" % exc, file=sys.stderr)
        return 1
    print("merge_authored_fields: merged %d of %d questions; %d without an explanation record"
          % (report["merged"], report["questions"], len(report["missing"])))
    print("merge_authored_fields: difficulty written on %d site questions"
          % report["difficulty_written"])
    if report["missing"]:
        print("merge_authored_fields: without explanation: %s" % ", ".join(report["missing"]))
    if report["unmatched_explanations"]:
        print("merge_authored_fields: explanations with no site question: %s"
              % ", ".join(report["unmatched_explanations"]))
    if report["invalid_difficulty"]:
        print("merge_authored_fields: invalid difficulty, not written: %s"
              % ", ".join(report["invalid_difficulty"]))
    if args.questions_file is not None:
        out = args.questions_output or args.questions_file
        try:
            qreport = merge_questions(args.questions_file, args.explanations_dir, out)
        except (OSError, ValueError) as exc:
            print("merge_authored_fields: %s" % exc, file=sys.stderr)
            return 1
        print("merge_authored_fields: questions.json merged %d of %d rows; "
              "%d without an explanation record"
              % (qreport["merged"], qreport["questions"], len(qreport["missing"])))
        print("merge_authored_fields: questions.json difficulty on %d rows, "
              "references on %d rows"
              % (qreport["difficulty_written"], qreport["references_written"]))
        if qreport["missing"]:
            print("merge_authored_fields: questions.json without explanation: %s"
                  % ", ".join(qreport["missing"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
