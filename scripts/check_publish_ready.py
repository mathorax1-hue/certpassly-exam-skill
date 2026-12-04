#!/usr/bin/env python3
"""Check whether a site v2 import file is truly publish ready.

This is build step 0b (FULL-PLAN section 4) and the simulator readiness
check (section 10). The import gate alone does not prove publish
readiness: it only runs the v2 importer and checks the item is saved as
a draft. This script checks, per exam and per item, whether the file is
truly publish ready on the site.

Input: a site v2 import file (JSON, top level exam and questions) plus
an exam facts file (JSON, workbook or Template v1 data). Runs locally
only. Standard library only. No network. No site code in the repo.
No paid AI.

Per item checks (each item gets a status and a reason list):
  ready: a Lane A choice type (single_choice, multiple_select,
    true_false) with every check passed.
  draft: a publishable non-choice type (Lane B). There is no automated
    path for these: the v2 importer creates no option rows, no topic
    and no explanation or reference rows, so an admin finishes them
    in the editors. The draft_needs list says what the admin must add.
  held: a problem that must be fixed. Reasons:
    unknown_type, long_answer_not_publishable, delivery_mode_held,
    answer_not_found, html_guard, no_option_rows, no_topic,
    no_explanation, short_explanation, no_references, ref_domain,
    no_reviewer, no_rubric.

Per exam checks (the 10 simulator readiness checks, section 10):
  exam_exists, duration_minutes, question_count, domains_match,
  topics, passing_percent, exam_v2, practice_mode, testlet_groups,
  media_alt.

Verdict: publish_ready and practice_ready are never true while
EXAM-001, EXAM-002, EXAM-003 or EXAM-004 is open or exam_v2 is off.
Those are recorded as blocked_by_site. A draft import alone is never
counted as proof of publish readiness.

Optional --db: a sqlite file produced by the import gate (throwaway
sandbox). When given, the script opens it read only and cross-checks
that the imported question rows match the JSON file (count and keys).
When not given, the sqlite cross-check is skipped and reported as such.

Exit codes: 0 the report was written (the verdict may still be not
ready), 1 the input file is missing or invalid, 2 usage error.
The exit code does not say the exam is ready; read the verdict.
"""
from __future__ import annotations

import argparse
import json
import re
import sqlite3
import sys
from pathlib import Path

# Lane A: the 3 choice types Template v1 covers. Lane B: every other
# publishable type, v2 draft only.
LANE_A_TYPES = ("single_choice", "multiple_select", "true_false")
# Choice types that need at least 2 answer option rows.
CHOICE_TYPES = ("single_choice", "multiple_select", "true_false",
                "image_based_choice")
# Types that are never in a publishable file.
HELD_TYPES = ("sectioned_delivery", "unscored_pretest", "adaptive_delivery")
# Reviewer graded publishable types. They need a rubric.
REVIEWER_GRADED_TYPES = ("simulation_ui", "terminal_task", "lab_task",
                         "code_answer", "audio_response")
# A less-than sign followed by a letter, "!", "/" or "?".
HTML_GUARD = re.compile(r"<[A-Za-z!/?]")
# The site pass or fail is a fixed 70 percent (EXAM-010, by design).
FIXED_PASSING_PERCENT = 70
# Site defects that block publish readiness until Ori fixes them.
SITE_DEFECTS = ("EXAM-001", "EXAM-002", "EXAM-003", "EXAM-004")


def _text_of(value):
    """Plain text from a rich text block or a plain string."""
    if isinstance(value, str):
        return value
    if isinstance(value, dict):
        parts = []
        for block in value.get("blocks") or []:
            if isinstance(block, dict):
                parts.append(str(block.get("text", "")))
            else:
                parts.append(str(block))
        if parts:
            return " ".join(parts)
        return str(value.get("text", ""))
    if isinstance(value, list):
        return " ".join(_text_of(v) for v in value)
    return str(value) if value is not None else ""


def _all_strings(obj):
    """Every string found in a nested value, for the html guard check."""
    if isinstance(obj, str):
        yield obj
    elif isinstance(obj, dict):
        for value in obj.values():
            yield from _all_strings(value)
    elif isinstance(obj, list):
        for value in obj:
            yield from _all_strings(value)


def _load_json(path):
    try:
        with open(path, encoding="utf-8") as fh:
            return json.load(fh)
    except FileNotFoundError:
        raise ValueError("file not found: " + str(path))
    except json.JSONDecodeError as exc:
        raise ValueError("invalid JSON in " + str(path) + ": " + str(exc))


def check_item(question, facts, registry):
    """Check one question. Returns a dict with status and reasons."""
    key = question.get("question_key", "?")
    typ = question.get("type", "")
    learner = question.get("learner") or {}
    answer = question.get("answer") or {}
    reasons = []
    draft_needs = []
    lane = "A" if typ in LANE_A_TYPES else "B"
    publishable = (registry.get("types", {}).get(typ) or {}).get("publishable")

    # Type must be publishable.
    if typ in HELD_TYPES:
        reasons.append("delivery_mode_held")
    elif typ == "long_answer":
        reasons.append("long_answer_not_publishable")
    elif typ not in registry.get("types", {}):
        reasons.append("unknown_type")
    elif not publishable:
        reasons.append("type_not_publishable")

    # answer_not_found items are never published (EXAM-006).
    if answer.get("status") == "answer_not_found":
        reasons.append("answer_not_found")

    # html_guard: hold the item, never edit the text (EXAM-009).
    for text in _all_strings(question):
        if HTML_GUARD.search(text):
            reasons.append("html_guard")
            break

    # Reviewer graded types need a rubric.
    if typ in REVIEWER_GRADED_TYPES:
        rubrics = facts.get("rubrics") or {}
        if not rubrics.get(typ) and not rubrics.get(key):
            reasons.append("no_rubric")

    # Choice types need at least 2 answer option rows.
    if typ in CHOICE_TYPES:
        choices = learner.get("choices") or []
        if len(choices) < 2:
            reasons.append("no_option_rows")

    # Topic, explanation, references and reviewer.
    topics = facts.get("topics") or {}
    topic = topics.get(key) or question.get("topic")
    explanation = _text_of(answer.get("explanation") or "")
    references = answer.get("references") or []
    reviewer = facts.get("reviewer") or answer.get("reviewer")
    allowed = facts.get("allowed_reference_domains") or []
    if lane == "A":
        if not topic:
            reasons.append("no_topic")
        if not explanation:
            reasons.append("no_explanation")
        elif len(explanation.strip()) < 50:
            reasons.append("short_explanation")
        if not references:
            reasons.append("no_references")
        if not reviewer:
            reasons.append("no_reviewer")
    else:
        if not topic:
            draft_needs.append("topic")
        if not explanation:
            draft_needs.append("explanation")
        if not references:
            draft_needs.append("references")
        if not reviewer:
            draft_needs.append("reviewer")

    # References must be https and on an allowed domain (EXAM-008).
    # One bad link rejects the whole file, so it is a hold, not a draft.
    for ref in references:
        url = ref if isinstance(ref, str) else (ref.get("url") or "")
        if not url.startswith("https://"):
            reasons.append("ref_domain")
            break
        host = url[len("https://"):].split("/")[0].split(":")[0]
        if allowed and host not in allowed:
            reasons.append("ref_domain")
            break

    if reasons:
        status = "held"
    elif lane == "B":
        status = "draft"
    else:
        status = "ready"
    return {"question_key": key, "type": typ, "lane": lane,
            "status": status, "reasons": sorted(set(reasons)),
            "draft_needs": sorted(set(draft_needs))}


def check_exam(v2file, facts, items):
    """The 10 simulator readiness checks (FULL-PLAN section 10)."""
    exam = v2file.get("exam") or {}
    checks = []

    def add(name, passed, detail=""):
        checks.append({"check": name, "pass": passed, "detail": detail})

    # 1. The exam must already exist, with a current version.
    exists = bool(facts.get("exam_exists")) and bool(
        facts.get("exam_version_current", True))
    add("exam_exists", exists,
        "exam exists with a current version" if exists
        else "exam does not exist or has no current version")

    # 2. duration_minutes must be set, from the official source only.
    duration = facts.get("duration_minutes")
    duration_ok = isinstance(duration, (int, float)) and duration > 0 \
        and facts.get("duration_source") == "official"
    add("duration_minutes", duration_ok,
        "duration_minutes %s from official source" % duration
        if duration_ok else "duration_minutes missing or not from official source")

    # 3. question_count must be set (official count).
    count = facts.get("question_count_official")
    count_ok = isinstance(count, (int, float)) and count > 0
    add("question_count", count_ok,
        "official question_count %s" % count
        if count_ok else "official question_count missing")

    # 4. Domain text must match the exam domain name exactly.
    # A question with no domain key counts as a bad domain, reported
    # as <missing>; the old code joined the raw values and crashed
    # with TypeError when one was None (new mapper output carries no
    # domain key at all for unmapped questions).
    domains = facts.get("domains") or []
    bad_domains = sorted({q.get("domain") or "<missing>" for q in items
                          if q.get("domain") not in domains})
    add("domains_match", not bad_domains,
        "all question domains match an exam domain"
        if not bad_domains else "domains not in the exam: " + ", ".join(bad_domains))

    # 5. Topic: the v2 importer never sets topic_id (EXAM-002).
    topics = facts.get("topics") or {}
    missing_topics = sum(1 for q in items
                         if q.get("question_key") not in topics)
    add("topics", missing_topics == 0,
        "every question has a topic"
        if missing_topics == 0
        else "%d questions have no topic" % missing_topics)

    # 6. Passing note: the site pass or fail is a fixed 70 percent.
    passing = facts.get("passing_percent", FIXED_PASSING_PERCENT)
    add("passing_percent", passing == FIXED_PASSING_PERCENT,
        "fixed 70 percent pass (EXAM-010)"
        if passing == FIXED_PASSING_PERCENT
        else "passing percent is %s, the site uses a fixed 70" % passing)

    # 7. exam_v2 switch status.
    exam_v2 = bool(facts.get("exam_v2"))
    add("exam_v2", exam_v2,
        "exam_v2 is on" if exam_v2 else "exam_v2 is off (default)")

    # 8. Practice mode note (EXAM-004).
    practice = bool(facts.get("practice_mode_v2"))
    add("practice_mode", practice,
        "practice mode serves v2 items"
        if practice else "practice mode has no v2 path (EXAM-004)")

    # 9. Testlet groups must be valid: rows sharing one testlet_group
    # repeat identical content_blocks, each with its own child_type.
    testlet_bad = []
    groups = {}
    for q in items:
        if q.get("type") != "testlet":
            continue
        interaction = (q.get("learner") or {}).get("interaction") or {}
        group = interaction.get("testlet_group")
        if not group:
            testlet_bad.append(q.get("question_key"))
            continue
        blocks = json.dumps((q.get("learner") or {}).get("content_blocks"),
                            sort_keys=True)
        groups.setdefault(group, set()).add(blocks)
    for group, blocks in groups.items():
        if len(blocks) != 1:
            testlet_bad.append("group " + group)
    add("testlet_groups", not testlet_bad,
        "testlet groups valid"
        if not testlet_bad else "invalid testlet rows: " + ", ".join(testlet_bad))

    # 10. Media alt text: every media item needs alt text of 1 or more chars.
    no_alt = []
    for q in items:
        media = (q.get("learner") or {}).get("media") or []
        if isinstance(media, dict):
            media = [media]
        for m in media:
            if not (m.get("alt") or "").strip():
                no_alt.append(q.get("question_key"))
                break
    add("media_alt", not no_alt,
        "every media item has alt text"
        if not no_alt else "media without alt text: " + ", ".join(no_alt))

    return checks


def check_sqlite(db_path, questions):
    """Cross-check a throwaway sqlite sandbox against the JSON file."""
    if not db_path:
        return {"checked": False, "detail": "no sqlite file given"}
    try:
        conn = sqlite3.connect("file:%s?mode=ro" % db_path, uri=True)
    except sqlite3.Error as exc:
        return {"checked": False, "detail": "cannot open sqlite file: " + str(exc)}
    try:
        cur = conn.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")
        tables = {row[0] for row in cur.fetchall()}
        # The import gate stores questions in a table named questions
        # or site_questions. Accept either.
        table = None
        for name in ("questions", "site_questions", "imported_questions"):
            if name in tables:
                table = name
                break
        if table is None:
            return {"checked": False,
                    "detail": "no questions table in the sqlite file"}
        cur = conn.execute("SELECT question_key FROM \"%s\"" % table)
        db_keys = {row[0] for row in cur.fetchall()}
        json_keys = {q.get("question_key") for q in questions}
        missing = sorted(json_keys - db_keys)
        extra = sorted(db_keys - json_keys)
        ok = not missing and not extra
        return {"checked": True, "pass": ok,
                "detail": "sqlite rows match the JSON file"
                if ok else "missing in sqlite: %s; extra in sqlite: %s"
                % (", ".join(missing) or "none", ", ".join(extra) or "none")}
    except sqlite3.Error as exc:
        return {"checked": False, "detail": "sqlite error: " + str(exc)}
    finally:
        conn.close()


def build_report(v2file, facts, registry, db_path=None):
    """Run every check and build the report dict."""
    questions = v2file.get("questions") or []
    exam_code = (v2file.get("exam") or {}).get("exam_code") \
        or facts.get("exam_code") or "?"
    item_results = [check_item(q, facts, registry) for q in questions]
    exam_checks = check_exam(v2file, facts, questions)
    sqlite_check = check_sqlite(db_path, questions)

    counts = {"items": len(questions),
              "ready": sum(1 for i in item_results if i["status"] == "ready"),
              "draft": sum(1 for i in item_results if i["status"] == "draft"),
              "held": sum(1 for i in item_results if i["status"] == "held")}
    held_by_reason = {}
    for item in item_results:
        for reason in item["reasons"]:
            held_by_reason[reason] = held_by_reason.get(reason, 0) + 1
    counts["held_by_reason"] = dict(sorted(held_by_reason.items()))

    # Verdict: never practice_ready or publish_ready while a site
    # defect is open or exam_v2 is off.
    blocked = []
    open_defects = facts.get("blocked_by_site")
    if open_defects is None:
        open_defects = list(SITE_DEFECTS)
    for defect in open_defects:
        if defect in SITE_DEFECTS:
            blocked.append(defect)
    if not facts.get("exam_v2"):
        blocked.append("exam_v2_off")
    exam_failed = [c["check"] for c in exam_checks if not c["pass"]]
    publish_ready = (not blocked and not exam_failed
                     and counts["held"] == 0 and counts["ready"] > 0)
    practice_ready = False
    if "EXAM-004" in open_defects or not facts.get("exam_v2"):
        practice_ready = False
    verdict = {"publish_ready": publish_ready,
               "practice_ready": practice_ready,
               "blocked_by_site": sorted(set(blocked)),
               "exam_checks_failed": exam_failed}

    return {"exam_code": exam_code,
            "generated_by": "check_publish_ready.py (build step 0b)",
            "counts": counts,
            "verdict": verdict,
            "exam_checks": exam_checks,
            "sqlite": sqlite_check,
            "items": item_results}


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Check whether a site v2 import file is publish ready.")
    parser.add_argument("v2file", help="site v2 import file (JSON)")
    parser.add_argument("--facts", required=True,
                        help="exam facts file (JSON, workbook or Template v1 data)")
    parser.add_argument("--registry",
                        help="question_types.json to read publishable flags from "
                             "(default: vendor copy in this repo)")
    parser.add_argument("--db",
                        help="throwaway sqlite sandbox from the import gate (optional)")
    parser.add_argument("--report",
                        help="write the JSON report to this path")
    args = parser.parse_args(argv)

    try:
        v2file = _load_json(args.v2file)
        facts = _load_json(args.facts)
    except ValueError as exc:
        print(str(exc), file=sys.stderr)
        return 1
    if not isinstance(v2file, dict) or "questions" not in v2file:
        print("v2 file must be a JSON object with exam and questions",
              file=sys.stderr)
        return 1
    if not isinstance(facts, dict):
        print("facts file must be a JSON object", file=sys.stderr)
        return 1

    registry = {}
    if args.registry:
        try:
            registry = _load_json(args.registry)
        except ValueError as exc:
            print(str(exc), file=sys.stderr)
            return 1
    else:
        here = Path(__file__).resolve().parent.parent
        vendor = here / "vendor" / "certpassly-exam-pipeline" / "reference" \
            / "site-format" / "v2" / "question_types.json"
        if vendor.exists():
            registry = _load_json(vendor)

    report = build_report(v2file, facts, registry, args.db)
    text = json.dumps(report, indent=2, ensure_ascii=False) + "\n"
    if args.report:
        Path(args.report).write_text(text, encoding="utf-8")
    print(text, end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
