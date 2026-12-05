#!/usr/bin/env python3
"""Tests for the topics sidecar consumer in build_template_v1.py
(ORDER-020 W4).

The topics sidecar (exams/<CODE>/research/topics-<CODE>.json) maps
a question key to a topic and a difficulty.

ORDER-022 Z1 changed the topic rule: topic is the mapped domain
by definition (the v2 question "domain" field, falling back to
the reviewed domain map). The sidecar supplies DIFFICULTY only
now; its topic is cross-checked and reported as a disagreement,
never used as the topic. The sidecar never supplies an
explanation, rationales, references or a key.

All fixtures are synthetic; no real exam text and no answer keys.
The question key in a Template v1 file is the question id, not the
correct answer.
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

EXAM = "SYN-T1"
METADATA = {
    "vendor": {"slug": "synthetic-vendor", "name": "Synthetic Vendor"},
    "certification": {"name": "Synthetic Certification",
                      "code": "SYN-T1", "level": "professional"},
    "exam": {"code": "SYN-T1", "name": "Synthetic Test Exam",
             "slug": "syn-t1",
             "facts": {"duration_minutes": 90,
                       "official_question_count": 50,
                       "passing_score": 300,
                       "source_url": "https://learn.synthetic.example/guide",
                       "verified_at": "2026-12-01"}},
    "version": {"version_code": "REV. 1/2026",
                "effective_date": "2026-01-15",
                "source_url": "https://learn.synthetic.example/guide"},
}
WEIGHTS = {"Synthetic Domain": 100}

GOOD_EXPLANATION = (
    "The synthetic widget starts in mode one because the guide "
    "says mode one is the default start mode for new widgets."
)
GOOD_RATIONALE = "This choice follows the synthetic guide rule."
REF_URL = "https://learn.synthetic.example/widget-guide"


def rich(text: str) -> list:
    return [{"type": "paragraph", "content": [{"text": text}]}]


def site_question(key, topic="Synthetic Topic", difficulty="medium",
                  domain="Synthetic Domain"):
    question = {
        "question_key": key,
        "version": 1,
        "type": "single_choice",
        "domain": domain,
        "learner": {"stem": rich("Which mode does a new synthetic widget start in?"),
                    "choices": [rich("Mode one"), rich("Mode two"),
                                rich("Mode three")]},
        "answer": {"answer_key": [0]},
    }
    if topic is not None:
        question["topic"] = topic
    if difficulty is not None:
        question["difficulty"] = difficulty
    return question


def site_file(questions):
    return {"exam": {"vendor": "Synthetic Vendor",
                     "certification": "Synthetic Certification",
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
    return {key: [{"url": REF_URL, "verified_at": "2026-12-01",
                   "title": "Synthetic Widget Guide"}]
            for key in keys}


def header_file(base: Path) -> Path:
    path = base / "header.json"
    path.write_text(json.dumps(METADATA, indent=2), encoding="utf-8")
    return path


def weights_file(base: Path) -> Path:
    path = base / "weights.json"
    path.write_text(json.dumps(WEIGHTS, indent=2), encoding="utf-8")
    return path


def build(questions, explanations, references, topics=None):
    return tool.build_template_v1(
        site_file(questions), explanations, references, METADATA,
        topics, weights=WEIGHTS)


def included_keys(template):
    if template is None:
        return []
    return [q["key"] for q in template["questions"]]


def included_question(template, key):
    if template is None:
        return None
    for question in template["questions"]:
        if question["key"] == key:
            return question
    return None


def left_out_map(report):
    return {entry["key"]: entry["reason"]
            for entry in report["left_out"]}


class TemplateV1TopicsTests(unittest.TestCase):
    def test_sidecar_topic_is_cross_checked_not_used(self):
        # ORDER-022 Z1: the sidecar topic never becomes the
        # question topic. Topic is the mapped domain; the
        # sidecar value is reported as a disagreement.
        template, report = build(
            [site_question("q001", topic=None)],
            {"q001": explanation_record("q001")},
            references_for("q001"),
            {"q001": {"topic": "Sidecar Topic"}})
        self.assertEqual(included_keys(template), ["q001"])
        self.assertEqual(
            included_question(template, "q001")["topic"],
            "Synthetic Domain")
        self.assertEqual(report["topic_disagreements"], [{
            "key": "q001", "domain": "Synthetic Domain",
            "source": "topics_sidecar", "topic": "Sidecar Topic"}])

    def test_sidecar_topic_does_not_override_domain_topic(self):
        template, report = build(
            [site_question("q001", topic="Own Topic")],
            {"q001": explanation_record("q001")},
            references_for("q001"),
            {"q001": {"topic": "Sidecar Topic"}})
        self.assertEqual(included_keys(template), ["q001"])
        self.assertEqual(
            included_question(template, "q001")["topic"],
            "Synthetic Domain")

    def test_sidecar_topic_does_not_override_domain_topic_either(self):
        template, report = build(
            [site_question("q001", topic=None)],
            {"q001": explanation_record("q001", topic="Record Topic")},
            references_for("q001"),
            {"q001": {"topic": "Sidecar Topic"}})
        self.assertEqual(included_keys(template), ["q001"])
        self.assertEqual(
            included_question(template, "q001")["topic"],
            "Synthetic Domain")
        self.assertEqual(
            [d["source"] for d in report["topic_disagreements"]],
            ["explanation_record", "topics_sidecar"])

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
        self.assertEqual(question["topic"], "Synthetic Domain")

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

    def test_sidecar_topic_does_not_fix_a_missing_domain(self):
        # ORDER-022 Z1: a question with no domain in the v2 file
        # and none in the domain map has no topic, even when the
        # sidecar names one. The sidecar topic is not a source.
        template, report = build(
            [site_question("q001", topic=None, difficulty=None,
                           domain="")],
            {"q001": explanation_record("q001")},
            references_for("q001"),
            {"q001": {"topic": "Sidecar Topic",
                      "difficulty": "hard"}})
        self.assertEqual(included_keys(template), [])
        self.assertEqual(left_out_map(report),
                         {"q001": "missing topic"})

    def test_sidecar_difficulty_without_explanation_is_missing_explanation(self):
        # The ORDER-019 owner items have a sidecar topic and
        # difficulty but no explanation record: the honest
        # remaining blocker is the missing explanation, not a
        # guessed one. (The sidecar difficulty is read, the
        # sidecar topic is not used as the topic.)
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
            "Synthetic Domain")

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
            "Synthetic Domain")

    def test_no_sidecar_still_leaves_domain_less_question_out(self):
        # ORDER-022 Z1: without a domain in the v2 file and none
        # in the domain map, there is no topic to use at all.
        template, report = build(
            [site_question("q001", topic=None, domain="")],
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
                "--header", str(header_file(base)),
                "--weights", str(weights_file(base)),
                "--output", str(out_path),
            ])
            self.assertEqual(rc, 0)
            template = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(included_keys(template), ["q001"])
            self.assertEqual(
                included_question(template, "q001")["topic"],
                "Synthetic Domain")

    def test_cli_topics_flag_missing_file_exits_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            rc = tool.main([
                "--site-file", str(base / "missing.json"),
                "--explanations-dir", str(base),
                "--references", str(base / "missing.json"),
                "--topics", str(base / "missing-topics.json"),
                "--header", str(header_file(base)),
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
                "--header", str(header_file(base)),
                "--weights", str(weights_file(base)),
                "--output", str(out_path),
            ])
            self.assertEqual(rc, 0)
            template = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(included_keys(template), ["q001"])
            self.assertEqual(
                included_question(template, "q001")["topic"],
                "Synthetic Domain")


if __name__ == "__main__":
    unittest.main()
