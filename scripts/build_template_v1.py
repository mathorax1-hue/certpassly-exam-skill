#!/usr/bin/env python3
"""Lane A exporter: build a Template v1 JSON from a v2 site file.

ORDER-014 Phase 0 gap G4. FULL-PLAN section 19 is the field list. The
site template-exam-v1 schema file itself is not in this repo, so this
script emits exactly the fields section 19 measures, and nothing else:

- File: template_version "certpassly.exam.v1", vendor, certification,
  exam, version, sections.
- Per question: key, type (single_choice, multiple_select or
  true_false), topic, prompt, options, explanation, references,
  difficulty (easy, medium or hard).
- Each option: text and a rationale of at least 20 characters.
- At least 2 options. Explanation at least 50 characters. At least 1
  reference, each with an https url and a verified_at value.

Input:

- --site-file: a v2 site file (top level exam and questions). The
  prompt comes from learner.stem and the options from
  learner.choices, both rich text flattened to plain text. The topic
  comes from the v2 question "topic" field when present, else from
  the explanation record. The difficulty comes from the v2 question
  "difficulty" field and must be easy, medium or hard.
- --explanations-dir: one JSON file per question key, named
  <question_key>.json, with the authored explanation text and one
  rationale per option:

      {"question_key": "q001",
       "explanation": "<at least 50 characters>",
       "rationales": {"A": "<at least 20 characters>",
                      "B": "<at least 20 characters>"},
       "topic": "<optional topic name>"}

  The explanation may also be {"text": "..."}. Rationales are keyed
  by option letter in choice order (A is the first choice).
- --references: one JSON file mapping a question key to a list of
  references, each {"url": "https://...", "verified_at": "..."}.
  Only the references file supplies references. The v2
  answer.references list is not used: its entries have no
  verified_at, and a verified_at value is never invented.
- --topics: an optional topics sidecar JSON (ORDER-019 V5, ORDER-020
  W4). The shipped shape is the pushed sidecar
  exams/<CODE>/research/topics-<CODE>.json:

      {"exam": "2V0-21.23",
       "topics": {"2V0-21.23-q033": {
           "question_key": "2V0-21.23-q033",
           "topic": "Architecture and Technologies",
           "difficulty": "hard"}}}

  A flat mapping of question key to {"topic": ..., "difficulty": ...}
  (or to a plain topic string) is also accepted, and a sidecar entry
  may be keyed by the bare key ("q033") instead of the full key.
  When --topics is omitted, the builder looks for
  topics-<EXAM>.json next to the --references file (the pushed
  layout keeps both files under exams/<CODE>/research/) and uses
  it when present; no file there means no sidecar, as before.
  Precedence for topic and for difficulty is the same: the v2
  question first, then the explanation record, then the sidecar.
  The sidecar never overrides a topic or difficulty the question
  already has. It supplies topic and difficulty only: it never
  supplies an explanation, rationales, references or a key, so a
  question with a sidecar topic but no explanation record is still
  left out with "missing explanation".
- --vendor, --certification, --exam, --version: exam metadata.
- --lane-b: an optional repeatable TYPE=REASON mapping (ORDER-021
  Lane A ruling). A question whose type is not in Lane A and is
  listed in the mapping is left out with the mapped reason
  instead of "type not in Lane A". The mapping never admits a
  type to Lane A: it only renames the hold reason for a type
  that stays out. The pipeline passes
  image_based_choice=lane_b_image_based_choice, so the 8 image
  exhibit items are held with that reason in the left-out file.
  Without --lane-b the builder behaves exactly as before.

Output: one Template v1 JSON (--output) and one left-out list
(--left-out, default <output stem>.left-out.json next to the output).

A question with any required field missing is left out of the
Template v1 file and listed with the reason. It is never filled by
guessing. Questions of other types are left out with reason "type
not in Lane A". The first failing check decides the reason, in this
order: type, prompt, options, topic, difficulty, explanation,
rationale, references. Sections group the included questions by
their v2 domain, in first-seen order; the site template-exam-v1
schema is the authority for the exact sections shape (Phase 4 gate
V3, run by Exam on his box).

Open point for V3: the measured field list carries no answer key
field, so this file carries no answer key and no correct-option
mark. V3 must confirm against the site template-exam-v1 schema how
the correct option is carried. This script does not guess it.

Standard library only. No network. No AI. Never edits the site
file. Exit codes: 0 the output was written (the left-out list is
the record; some questions left out is not an error), 1 an input
file is missing or invalid, 2 usage error.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

TEMPLATE_VERSION = "certpassly.exam.v1"
LANE_A_TYPES = ("single_choice", "multiple_select", "true_false")
DIFFICULTIES = ("easy", "medium", "hard")
MIN_EXPLANATION_CHARS = 50
MIN_RATIONALE_CHARS = 20

# Keys in rich text that carry no prompt or option text.
_SKIP_KEYS = {"type", "marks", "link", "kind", "url"}


def _load_json(path: Path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _plain_text(value) -> str:
    """Flatten v2 rich text (or a plain string) to plain text."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = [_plain_text(item) for item in value]
        return " ".join(part for part in parts if part)
    if isinstance(value, dict):
        parts = []
        for key, item in value.items():
            if key in _SKIP_KEYS:
                continue
            parts.append(_plain_text(item))
        return " ".join(part for part in parts if part)
    return ""


def _norm_ws(text: str) -> str:
    return " ".join(str(text).split())


def _explanation_text(record) -> str:
    """Read the explanation text from an explanation record."""
    if not isinstance(record, dict):
        return ""
    value = record.get("explanation")
    if isinstance(value, str):
        return _norm_ws(value)
    if isinstance(value, dict):
        return _norm_ws(value.get("text") or "")
    return ""


def _rationales(record) -> dict:
    """Read the per-option rationales as {letter: text}."""
    if not isinstance(record, dict):
        return {}
    value = record.get("rationales")
    if not isinstance(value, dict):
        return {}
    out = {}
    for letter, text in value.items():
        if isinstance(text, str):
            out[str(letter).strip().upper()] = _norm_ws(text)
    return out


def _valid_references(value) -> tuple[list, int]:
    """Keep the valid references; count the dropped ones.

    A reference is valid only when it has an https url and a
    non-empty verified_at value. Invalid entries are dropped, never
    repaired.
    """
    kept = []
    dropped = 0
    if isinstance(value, list):
        for entry in value:
            if not isinstance(entry, dict):
                dropped += 1
                continue
            url = entry.get("url")
            verified_at = entry.get("verified_at")
            if (isinstance(url, str) and url.startswith("https://")
                    and isinstance(verified_at, str)
                    and verified_at.strip()):
                kept.append({"url": url,
                             "verified_at": verified_at.strip()})
            else:
                dropped += 1
    return kept, dropped


def _bare_key(key: str) -> str:
    """Bare question key ("q033") for a full key ("2V0-21.23-q033").

    A sidecar entry may be keyed either way; the bare form is the
    last dash-separated segment when it looks like a question
    number. Anything else maps to itself.
    """
    tail = str(key).split("-")[-1]
    if len(tail) > 1 and tail[0] == "q" and tail[1:].isdigit():
        return tail
    return str(key)


def _normalize_topics(value) -> dict:
    """Normalize a topics sidecar to {key: {"topic": str|None,
    "difficulty": str|None}}.

    Accepts the shipped sidecar shape (a dict with a "topics"
    mapping), a flat mapping of question key to entry, an entry
    that is a plain topic string, or None (no sidecar). Entries
    are indexed under both their exact key and their bare key, so
    a bare-key entry matches a full-key question and vice versa;
    lookup tries the exact key first. Entries with neither a
    usable topic nor a usable difficulty are dropped.
    """
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("topics sidecar is not a JSON object")
    mapping = value.get("topics")
    if not isinstance(mapping, dict):
        mapping = value
    out: dict[str, dict] = {}
    for key, entry in mapping.items():
        if not isinstance(key, str) or not key.strip():
            continue
        topic = None
        difficulty = None
        if isinstance(entry, str):
            topic = entry
        elif isinstance(entry, dict):
            topic = entry.get("topic")
            difficulty = entry.get("difficulty")
        else:
            continue
        if isinstance(topic, str):
            topic = topic.strip() or None
        else:
            topic = None
        if isinstance(difficulty, str):
            difficulty = difficulty.strip() or None
        else:
            difficulty = None
        if topic is None and difficulty is None:
            continue
        record = {"topic": topic, "difficulty": difficulty}
        key = key.strip()
        out[key] = record
        bare = _bare_key(key)
        if bare != key:
            out.setdefault(bare, record)
    return out


def _load_topics(path: Path) -> dict:
    """Load and normalize a topics sidecar JSON file."""
    return _normalize_topics(_load_json(path))


def _topics_entry(topics: dict, key: str) -> dict | None:
    """Sidecar entry for a question key, exact key first, then bare."""
    if not topics:
        return None
    entry = topics.get(key)
    if entry is not None:
        return entry
    return topics.get(_bare_key(key))


def _check_question(question: dict, index: int, explanations: dict,
                    references: dict, topics: dict | None = None,
                    lane_b_reasons: dict | None = None
                    ) -> tuple[dict | None, dict | None, int]:
    """Build one Template v1 question, or return its left-out reason.

    Returns (built question, None, dropped refs) on success, or
    (None, left-out entry, dropped refs) when the question cannot
    be built. Dropped refs counts the invalid reference entries
    seen for this question, whether it is built or left out.
    """
    key = question.get("question_key")
    if not isinstance(key, str) or not key.strip():
        key = f"questions[{index}]"
        return None, {"key": key, "reason": "missing question_key"}, 0
    key = key.strip()

    def left_out(reason: str) -> tuple[None, dict, int]:
        return None, {"key": key, "reason": reason}, dropped

    refs, dropped = _valid_references(references.get(key))

    qtype = question.get("type")
    if qtype not in LANE_A_TYPES:
        # ORDER-021 Lane A ruling: a non-Lane-A type listed in the
        # lane-b mapping is held with its mapped reason (for
        # example image_based_choice is held
        # lane_b_image_based_choice). The mapping never admits a
        # type to Lane A.
        if lane_b_reasons and qtype in lane_b_reasons:
            return left_out(lane_b_reasons[qtype])
        return left_out("type not in Lane A")

    learner = question.get("learner") or {}
    if not isinstance(learner, dict):
        learner = {}
    prompt = _norm_ws(_plain_text(learner.get("stem")))
    if not prompt:
        return left_out("missing prompt")

    raw_choices = learner.get("choices") or []
    if not isinstance(raw_choices, list):
        raw_choices = []
    options_text = [_norm_ws(_plain_text(choice))
                    for choice in raw_choices]
    if len(options_text) < 2:
        return left_out("fewer than 2 options")
    if any(not text for text in options_text):
        return left_out("missing option text")

    record = explanations.get(key)
    sidecar = _topics_entry(topics, key)
    topic = question.get("topic")
    if not (isinstance(topic, str) and topic.strip()):
        topic = record.get("topic") if isinstance(record, dict) else None
    if not (isinstance(topic, str) and topic.strip()):
        # Topics sidecar is the last fallback only: it never
        # overrides a topic the question or its explanation
        # record already has.
        topic = sidecar.get("topic") if sidecar else None
    if not (isinstance(topic, str) and topic.strip()):
        return left_out("missing topic")
    topic = topic.strip()

    difficulty = question.get("difficulty")
    if not (isinstance(difficulty, str)
            and difficulty.strip() in DIFFICULTIES):
        # ORDER-017 T6: difficulty is not in the 04ff schema, so it
        # lives in the explanation record (difficulty_source
        # musi_review), the same place topic comes from. Read it from
        # there when the question carries no valid difficulty.
        difficulty = record.get("difficulty") if isinstance(record, dict) else None
    if not (isinstance(difficulty, str)
            and difficulty.strip() in DIFFICULTIES):
        # Topics sidecar is the last fallback only, same as topic.
        difficulty = sidecar.get("difficulty") if sidecar else None
    if not (isinstance(difficulty, str)
            and difficulty.strip() in DIFFICULTIES):
        return left_out("missing or invalid difficulty")
    difficulty = difficulty.strip()

    if record is None:
        return left_out("missing explanation")
    explanation = _explanation_text(record)
    if not explanation:
        return left_out("missing explanation")
    if len(explanation) < MIN_EXPLANATION_CHARS:
        return left_out("short explanation")

    rationales = _rationales(record)
    options = []
    for pos, text in enumerate(options_text):
        letter = chr(ord("A") + pos)
        rationale = rationales.get(letter)
        if rationale is None:
            return left_out("missing option rationale")
        if len(rationale) < MIN_RATIONALE_CHARS:
            return left_out("short option rationale")
        options.append({"text": text, "rationale": rationale})

    if not refs:
        return left_out("no valid reference")

    return {
        "key": key,
        "type": qtype,
        "topic": topic,
        "prompt": prompt,
        "options": options,
        "explanation": explanation,
        "references": refs,
        "difficulty": difficulty,
    }, None, dropped


def build_template_v1(site_data: dict, explanations: dict,
                      references: dict, metadata: dict,
                      topics: dict | None = None,
                      lane_b_reasons: dict | None = None
                      ) -> tuple[dict, dict]:
    """Build the Template v1 file and the left-out list from inputs.

    site_data is the parsed v2 site file. explanations maps a
    question key to its explanation record. references maps a
    question key to its reference list. metadata holds vendor,
    certification, exam and version. topics is an optional topics
    sidecar (raw sidecar dict or the normalized mapping from
    _load_topics); it is only a fallback for topic and difficulty,
    never an override and never a source of explanations.
    lane_b_reasons is an optional mapping of non-Lane-A type to
    hold reason (see --lane-b); it never admits a type to Lane A.
    Nothing is invented: a question with any required field
    missing is left out.
    """
    questions = site_data.get("questions")
    if not isinstance(questions, list):
        raise ValueError("site file has no questions list")
    topics = _normalize_topics(topics)
    lane_b_reasons = {str(k): str(v) for k, v in
                      dict(lane_b_reasons or {}).items()
                      if str(k).strip() and str(v).strip()}

    sections: list[dict] = []
    by_domain: dict[str, list] = {}
    left_out: list[dict] = []
    dropped_refs = 0
    for index, question in enumerate(questions):
        if not isinstance(question, dict):
            left_out.append({"key": f"questions[{index}]",
                             "reason": "question is not an object"})
            continue
        built, entry, dropped = _check_question(
            question, index, explanations, references, topics,
            lane_b_reasons)
        dropped_refs += dropped
        if entry is not None:
            left_out.append(entry)
            continue
        domain = question.get("domain")
        if not (isinstance(domain, str) and domain.strip()):
            left_out.append({"key": built["key"],
                             "reason": "missing domain"})
            continue
        domain = domain.strip()
        if domain not in by_domain:
            by_domain[domain] = []
            sections.append({"name": domain,
                             "questions": by_domain[domain]})
        by_domain[domain].append(built)

    template = {
        "template_version": TEMPLATE_VERSION,
        "vendor": metadata["vendor"],
        "certification": metadata["certification"],
        "exam": metadata["exam"],
        "version": metadata["version"],
        "sections": sections,
    }
    included = sum(len(section["questions"]) for section in sections)
    report = {
        "exam": metadata["exam"],
        "included_count": included,
        "left_out_count": len(left_out),
        "dropped_invalid_references": dropped_refs,
        "left_out": left_out,
    }
    return template, report


def _load_explanations(directory: Path) -> dict:
    """Load one explanation JSON per question key from a directory."""
    records = {}
    if not directory.is_dir():
        raise ValueError(f"explanations dir not found: {directory}")
    for path in sorted(directory.glob("*.json")):
        record = _load_json(path)
        if not isinstance(record, dict):
            raise ValueError(
                f"explanation file is not a JSON object: {path}")
        key = record.get("question_key") or path.stem
        records[str(key)] = record
    return records


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--site-file", required=True, type=Path,
                    help="v2 site file (JSON)")
    ap.add_argument("--explanations-dir", required=True, type=Path,
                    help="dir with one <question_key>.json per question")
    ap.add_argument("--references", required=True, type=Path,
                    help="JSON mapping question key to reference list")
    ap.add_argument("--topics", type=Path, default=None,
                    help="topics sidecar JSON (default: "
                    "topics-<exam>.json next to the --references file "
                    "when present; no file there means no sidecar)")
    ap.add_argument("--lane-b", action="append", default=[],
                    help="TYPE=REASON hold reason for a non-Lane-A "
                    "type (repeatable). A listed type stays out of "
                    "Lane A and is left out with the mapped reason "
                    "instead of 'type not in Lane A'. The pipeline "
                    "passes image_based_choice="
                    "lane_b_image_based_choice (ORDER-021).")
    ap.add_argument("--vendor", required=True)
    ap.add_argument("--certification", required=True)
    ap.add_argument("--exam", required=True)
    ap.add_argument("--version", required=True)
    ap.add_argument("--output", required=True, type=Path,
                    help="Template v1 JSON to write")
    ap.add_argument("--left-out", type=Path, default=None,
                    help="left-out list JSON (default: <output stem>"
                    ".left-out.json next to the output)")
    args = ap.parse_args(argv)

    lane_b_reasons: dict[str, str] = {}
    for item in args.lane_b:
        if "=" not in item:
            print(f"ERROR: --lane-b needs TYPE=REASON, got: {item}",
                  file=sys.stderr)
            return 2
        qtype, reason = item.split("=", 1)
        qtype = qtype.strip()
        reason = reason.strip()
        if not qtype or not reason:
            print(f"ERROR: --lane-b needs TYPE=REASON, got: {item}",
                  file=sys.stderr)
            return 2
        lane_b_reasons[qtype] = reason

    for name, value in (("vendor", args.vendor),
                        ("certification", args.certification),
                        ("exam", args.exam),
                        ("version", args.version)):
        if not value.strip():
            print(f"ERROR: --{name} must not be empty", file=sys.stderr)
            return 2
    if not args.site_file.is_file():
        print(f"ERROR: site file not found: {args.site_file}",
              file=sys.stderr)
        return 1
    if not args.references.is_file():
        print(f"ERROR: references file not found: {args.references}",
              file=sys.stderr)
        return 1
    if args.topics is not None and not args.topics.is_file():
        print(f"ERROR: topics sidecar not found: {args.topics}",
              file=sys.stderr)
        return 1

    try:
        site_data = _load_json(args.site_file)
        references = _load_json(args.references)
        explanations = _load_explanations(args.explanations_dir)
        topics_path = args.topics
        if topics_path is None:
            # Default discovery: the pushed layout keeps the topics
            # sidecar next to the references file under
            # exams/<CODE>/research/topics-<CODE>.json.
            candidate = args.references.parent / (
                f"topics-{args.exam.strip()}.json")
            if candidate.is_file():
                topics_path = candidate
        topics = (_load_topics(topics_path)
                  if topics_path is not None else {})
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    if not isinstance(site_data, dict):
        print("ERROR: site file is not a JSON object", file=sys.stderr)
        return 1
    if not isinstance(references, dict):
        print("ERROR: references file is not a JSON object",
              file=sys.stderr)
        return 1

    metadata = {"vendor": args.vendor.strip(),
                "certification": args.certification.strip(),
                "exam": args.exam.strip(),
                "version": args.version.strip()}
    try:
        template, report = build_template_v1(
            site_data, explanations, references, metadata, topics,
            lane_b_reasons)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    left_out_path = args.left_out or args.output.with_name(
        args.output.stem + ".left-out.json")
    try:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(template, indent=2) + "\n",
                               encoding="utf-8")
        left_out_path.write_text(json.dumps(report, indent=2) + "\n",
                                 encoding="utf-8")
    except OSError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(json.dumps({
        "output": str(args.output),
        "left_out": str(left_out_path),
        "included_count": report["included_count"],
        "left_out_count": report["left_out_count"],
        "dropped_invalid_references":
            report["dropped_invalid_references"],
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
