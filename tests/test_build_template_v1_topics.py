#!/usr/bin/env python3
"""Tests for the topics sidecar consumer in build_template_v1.py
(ORDER-020 W4).

The topics sidecar (exams/<CODE>/research/topics-<CODE>.json) maps
a question key to a topic and a difficulty, for questions that
carry neither in the v2 question nor in an explanation record. It
is the last fallback only: it never overrides a topic or difficulty
the question already has, and it never supplies an explanation,
rationales, references or a key.

All fixtures are synthetic; no real exam text and no answer keys.
The question key in a Template v1 file is the question id, not the
correct answer: the measured field list carries no answer key field.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "build_template_v1.py"

spec = importlib.util.spec_from_file_location("build_template_v1", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

VENDOR = "Synthetic Vendor"
CERTIFICATION = "Synthetic Certification"
EXAM = "SYN-T1"
VERSION = "1"

GOOD_EXPLANATION = (
    "The synthetic widget starts in mode one because the guide "
    "says mode one is the default start mode for new widgets."
)
GOOD_RATIONALE = "This choice follows the synthetic guide rule."
REF_URL = "https://learn.synthetic.example/widget-guide"


def rich(text: str) -> list:
    return [{"type": "paragraph", "content": [{"text": text}]}]


def site_question(key, topic="Synthetic Topic", difficulty="medium"):
    question = {
        "question_key": key,
        "version": 1,
        "type": "single_choice",
        "domain": "Synthetic Domain",
        "learner": {"stem": rich("Which mode does a new synthetic widget start in?"),
                    "choices": [rich("Mode one"), rich("Mode two"),
                                rich("Mode three")]},
    }
    if topic is not None:
        question["topic"] = topic
    if difficulty is not None:
        question["difficulty"] = difficulty
    return question


def site_file(questions):
    return {"exam": {"vendor": VENDOR, "certification": CERTIFICATION,
                     "exam_code": EXAM, "name": "Synthetic Test"},
            "questions": questions}


def explanation_record(key, topic=None, difficulty=None):
    record = {"question_key": key, "explanation": GOOD_EXPLANATION,
              "rationales": {"A": GOOD_RATIONALE, "B": GOOD_RATIONALE,
                             "C": GOOD_RATIONALE, "D": GOOD_RATIONALE}}
    if topic is not None:
        record["topic"] = topic
    if difficulty is not None:
        record["difficulty"] = difficulty
    return record


def references_for(*keys):
    return {key: [{"url": REF_URL, "verified_at": "2026-12-01"}]
            for key in keys}


def build(questions, explanations, references, topics=None):
    return tool.build_template_v1(
        site_file(questions), explanations, references,
        {"vendor": VENDOR, "certification": CERTIFICATION,
         "exam": EXAM, "version": VERSION}, topics)


def included_keys(template):
    return [q["key"] for section in template["sections"]
            for q in section["questions"]]


def included_question(template, key):
    for section in template["sections"]:
        for question in section["questions"]:
            if question["key"] == key:
                return question
    return None


def left_out_map(report):
    return {entry["key"]: entry["reason"]
            for entry in report["left_out"]}


class TemplateV1TopicsTests(unittest.TestCase):
    def test_sidecar_topic_used_for_topic_less_question(self):
        template, report = build(
            [site_question("q001", topic=None)],
            {"q001": explanation_record("q001")},
            references_for("q001"),
            {"q001": {"topic": "Sidecar Topic"}})
        self.assertEqual(included_keys(template), ["q001"])
        self.assertEqual(
            included_question(template, "q001")["topic"],
            "Sidecar Topic")

    def test_sidecar_topic_does_not_override_question_topic(self):
        template, report = build(
            [site_question("q001", topic="Own Topic")],
            {"q001": explanation_record("q001")},
            references_for("q001"),
            {"q001": {"topic": "Sidecar Topic"}})
        self.assertEqual(included_keys(template), ["q001"])
        self.assertEqual(
            included_question(template, "q001")["topic"], "Own Topic")

    def test_sidecar_topic_does_not_override_record_topic(self):
        template, report = build(
            [site_question("q001", topic=None)],
            {"q001": explanation_record("q001", topic="Record Topic")},
            references_for("q001"),
            {"q001": {"topic": "Sidecar Topic"}})
        self.assertEqual(included_keys(template), ["q001"])
        self.assertEqual(
            included_question(template, "q001")["topic"], "Record Topic")

    def test_sidecar_difficulty_used_when_nothing_else_has_it(self):
        template, report = build(
            [site_question("q001", topic=None, difficulty=None)],
            {"q001": explanation_record("q001")},
            references_for("q001"),
            {"q001": {"topic": "Sidecar Topic",
                      "difficulty": "hard"}})
        self.assertEqual(included_keys(template), ["q001"])
        question = included_question(template, "q001")
        self.assertEqual(question["difficulty"], "hard")
        self.assertEqual(question["topic"], "Sidecar Topic")

    def test_sidecar_difficulty_does_not_override_question_difficulty(self):
        template, report = build(
            [site_question("q001", difficulty="easy")],
            {"q001": explanation_record("q001")},
            references_for("q001"),
            {"q001": {"topic": "Sidecar Topic",
                      "difficulty": "hard"}})
        self.assertEqual(included_keys(template), ["q001"])
        self.assertEqual(
            included_question(template, "q001")["difficulty"], "easy")

    def test_sidecar_moves_missing_topic_to_missing_explanation(self):
        # The ORDER-019 owner items have a sidecar topic and
        # difficulty but no explanation record: the topic is fixed
        # and the honest remaining blocker is the missing
        # explanation, not a guessed one.
        template, report = build(
            [site_question("q001", topic=None, difficulty=None)],
            {},
            references_for("q001"),
            {"q001": {"topic": "Sidecar Topic",
                      "difficulty": "hard"}})
        self.assertEqual(included_keys(template), [])
        self.assertEqual(left_out_map(report),
                         {"q001": "missing explanation"})

    def test_sidecar_entry_may_use_the_bare_key(self):
        template, report = build(
            [site_question("SYN-T1-q001", topic=None)],
            {"SYN-T1-q001": explanation_record("SYN-T1-q001")},
            references_for("SYN-T1-q001"),
            {"q001": {"topic": "Sidecar Topic"}})
        self.assertEqual(included_keys(template), ["SYN-T1-q001"])
        self.assertEqual(
            included_question(template, "SYN-T1-q001")["topic"],
            "Sidecar Topic")

    def test_shipped_sidecar_shape_is_accepted(self):
        template, report = build(
            [site_question("q001", topic=None)],
            {"q001": explanation_record("q001")},
            references_for("q001"),
            {"exam": EXAM,
             "topics": {"q001": {"question_key": "q001",
                                 "topic": "Sidecar Topic"}}})
        self.assertEqual(included_keys(template), ["q001"])
        self.assertEqual(
            included_question(template, "q001")["topic"],
            "Sidecar Topic")

    def test_no_sidecar_still_leaves_topic_less_question_out(self):
        template, report = build(
            [site_question("q001", topic=None)],
            {"q001": explanation_record("q001")},
            references_for("q001"))
        self.assertEqual(included_keys(template), [])
        self.assertEqual(left_out_map(report),
                         {"q001": "missing topic"})

    def test_cli_topics_flag_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            site_path = base / "SYN-T1.site-format.v2.json"
            site_path.write_text(json.dumps(site_file([
                site_question("q001", topic=None),
            ]), indent=2), encoding="utf-8")
            expl_dir = base / "explanations"
            expl_dir.mkdir()
            (expl_dir / "q001.json").write_text(
                json.dumps(explanation_record("q001"), indent=2),
                encoding="utf-8")
            refs_path = base / "references.json"
            refs_path.write_text(
                json.dumps(references_for("q001"), indent=2),
                encoding="utf-8")
            topics_path = base / "topics.json"
            topics_path.write_text(
                json.dumps({"exam": EXAM,
                            "topics": {"q001": {"topic": "Sidecar Topic"}}}),
                encoding="utf-8")
            out_path = base / "SYN-T1.template-v1.json"
            rc = tool.main([
                "--site-file", str(site_path),
                "--explanations-dir", str(expl_dir),
                "--references", str(refs_path),
                "--topics", str(topics_path),
                "--vendor", VENDOR,
                "--certification", CERTIFICATION,
                "--exam", EXAM,
                "--version", VERSION,
                "--output", str(out_path),
            ])
            self.assertEqual(rc, 0)
            template = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(included_keys(template), ["q001"])
            self.assertEqual(
                included_question(template, "q001")["topic"],
                "Sidecar Topic")

    def test_cli_topics_flag_missing_file_exits_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            rc = tool.main([
                "--site-file", str(base / "missing.json"),
                "--explanations-dir", str(base),
                "--references", str(base / "missing.json"),
                "--topics", str(base / "missing-topics.json"),
                "--vendor", VENDOR,
                "--certification", CERTIFICATION,
                "--exam", EXAM,
                "--version", VERSION,
                "--output", str(base / "out.json"),
            ])
            self.assertEqual(rc, 1)

    def test_cli_discovers_topics_next_to_references(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            site_path = base / "SYN-T1.site-format.v2.json"
            site_path.write_text(json.dumps(site_file([
                site_question("q001", topic=None),
            ]), indent=2), encoding="utf-8")
            expl_dir = base / "explanations"
            expl_dir.mkdir()
            (expl_dir / "q001.json").write_text(
                json.dumps(explanation_record("q001"), indent=2),
                encoding="utf-8")
            refs_path = base / "references.json"
            refs_path.write_text(
                json.dumps(references_for("q001"), indent=2),
                encoding="utf-8")
            (base / f"topics-{EXAM}.json").write_text(
                json.dumps({"exam": EXAM,
                            "topics": {"q001": {"topic": "Sidecar Topic"}}}),
                encoding="utf-8")
            out_path = base / "SYN-T1.template-v1.json"
            rc = tool.main([
                "--site-file", str(site_path),
                "--explanations-dir", str(expl_dir),
                "--references", str(refs_path),
                "--vendor", VENDOR,
                "--certification", CERTIFICATION,
                "--exam", EXAM,
                "--version", VERSION,
                "--output", str(out_path),
            ])
            self.assertEqual(rc, 0)
            template = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(included_keys(template), ["q001"])
            self.assertEqual(
                included_question(template, "q001")["topic"],
                "Sidecar Topic")


if __name__ == "__main__":
    unittest.main()
