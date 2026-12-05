#!/usr/bin/env python3
"""Tests for scripts/build_template_v1.py (ORDER-014 Phase 0 G4,
ORDER-022 Z1 shape).

All fixtures are synthetic; no real exam text and no answer keys.
The question key in a Template v1 file is the question id, not the
correct answer. ORDER-022 Z1: the header is objects (not strings),
questions are a top-level list, each option carries letter and
is_correct from the v2 answer_key, each reference carries a title
and a date-only verified_at, and topic is the mapped domain.
Weights are supplied synthetically in these tests (the real Run H
inputs have no official weights, so the real build blocks; see
tests/test_template_v1_site_shape.py).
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
WEIGHTS = {"Synthetic Domain": 60, "Synthetic Domain Two": 40}

GOOD_EXPLANATION = (
    "The synthetic widget starts in mode one because the guide "
    "says mode one is the default start mode for new widgets."
)
GOOD_RATIONALE = "This choice follows the synthetic guide rule."
REF_URL = "https://learn.synthetic.example/widget-guide"
REF_TITLE = "Synthetic Widget Guide"


def rich(text: str) -> list:
    return [{"type": "paragraph", "content": [{"text": text}]}]


def site_question(key, qtype="single_choice", domain="Synthetic Domain",
                  difficulty="medium", topic="Synthetic Topic",
                  stem="Which mode does a new synthetic widget start in?",
                  choices=("Mode one", "Mode two", "Mode three"),
                  answer_key=None):
    question = {
        "question_key": key,
        "version": 1,
        "type": qtype,
        "domain": domain,
        "difficulty": difficulty,
        "learner": {"stem": rich(stem),
                    "choices": [rich(choice) for choice in choices]},
        "answer": {"answer_key": [0] if answer_key is None
                   else list(answer_key)},
    }
    if qtype == "multiple_select" and answer_key is None:
        question["answer"]["answer_key"] = [0, 1]
    if topic is not None:
        question["topic"] = topic
    return question


def site_file(questions):
    return {"exam": {"vendor": "Synthetic Vendor",
                     "certification": "Synthetic Certification",
                     "exam_code": "SYN-T1",
                     "name": "Synthetic Test"},
            "questions": questions}


def explanation_record(key, explanation=GOOD_EXPLANATION,
                       rationales=None, topic=None):
    if rationales is None:
        rationales = {"A": GOOD_RATIONALE, "B": GOOD_RATIONALE,
                      "C": GOOD_RATIONALE, "D": GOOD_RATIONALE}
    record = {"question_key": key, "explanation": explanation,
              "rationales": rationales}
    if topic is not None:
        record["topic"] = topic
    return record


def references_for(*keys):
    return {key: [{"url": REF_URL, "verified_at": "2026-12-01",
                   "title": REF_TITLE}]
            for key in keys}


def header_file(base: Path) -> Path:
    path = base / "header.json"
    path.write_text(json.dumps(METADATA, indent=2), encoding="utf-8")
    return path


def weights_file(base: Path) -> Path:
    path = base / "weights.json"
    path.write_text(json.dumps(WEIGHTS, indent=2), encoding="utf-8")
    return path


def build(questions, explanations, references, weights=None):
    return tool.build_template_v1(
        site_file(questions), explanations, references, METADATA,
        weights=WEIGHTS if weights is None else weights)


def included_keys(template):
    if template is None:
        return []
    return [q["key"] for q in template["questions"]]


def left_out_map(report):
    return {entry["key"]: entry["reason"]
            for entry in report["left_out"]}


class BuildTemplateV1Tests(unittest.TestCase):
    def test_builds_all_three_choice_types(self):
        questions = [
            site_question("q001", "single_choice"),
            site_question("q002", "multiple_select",
                          domain="Synthetic Domain Two"),
            site_question("q003", "true_false",
                          stem="A new synthetic widget starts in mode one.",
                          choices=("True", "False")),
        ]
        explanations = {key: explanation_record(key)
                        for key in ("q001", "q002", "q003")}
        template, report = build(questions, explanations,
                                 references_for("q001", "q002", "q003"))
        self.assertEqual(template["template_version"],
                         "certpassly.exam.v1")
        self.assertEqual(template["vendor"], METADATA["vendor"])
        self.assertEqual(template["certification"],
                         METADATA["certification"])
        self.assertEqual(template["exam"], METADATA["exam"])
        self.assertEqual(template["version"], METADATA["version"])
        # Sections are in first-seen domain order here (no guide
        # numbers supplied), with one topic per section.
        self.assertEqual(
            [section["name"] for section in template["sections"]],
            ["Synthetic Domain", "Synthetic Domain Two"])
        self.assertEqual(
            [section["topics"] for section in template["sections"]],
            [[{"key": "Synthetic Domain",
               "name": "Synthetic Domain"}],
             [{"key": "Synthetic Domain Two",
               "name": "Synthetic Domain Two"}]])
        self.assertNotIn("questions", template["sections"][0])
        self.assertEqual(included_keys(template),
                         ["q001", "q002", "q003"])
        self.assertEqual(report["status"], "built")
        self.assertEqual(report["left_out"], [])
        self.assertEqual(report["included_count"], 3)
        first = template["questions"][0]
        self.assertEqual(first["key"], "q001")
        self.assertEqual(first["type"], "single_choice")
        # Topic is the mapped domain, not the v2 topic field.
        self.assertEqual(first["topic"], "Synthetic Domain")
        self.assertEqual(
            first["prompt"],
            "Which mode does a new synthetic widget start in?")
        self.assertEqual(
            first["options"],
            [{"letter": "A", "text": "Mode one",
              "is_correct": True, "rationale": GOOD_RATIONALE},
             {"letter": "B", "text": "Mode two",
              "is_correct": False, "rationale": GOOD_RATIONALE},
             {"letter": "C", "text": "Mode three",
              "is_correct": False, "rationale": GOOD_RATIONALE}])
        self.assertEqual(first["explanation"], GOOD_EXPLANATION)
        self.assertEqual(first["references"],
                         [{"title": REF_TITLE, "url": REF_URL,
                           "verified_at": "2026-12-01"}])
        self.assertEqual(first["difficulty"], "medium")

    def test_missing_explanation_leaves_question_out(self):
        questions = [site_question("q001"), site_question("q002")]
        explanations = {"q001": explanation_record("q001")}
        template, report = build(questions, explanations,
                                 references_for("q001", "q002"))
        self.assertEqual(included_keys(template), ["q001"])
        self.assertEqual(left_out_map(report),
                         {"q002": "missing explanation"})

    def test_short_explanation_leaves_question_out(self):
        questions = [site_question("q001")]
        explanations = {"q001": explanation_record(
            "q001", explanation="Too short to explain the choice.")}
        template, report = build(questions, explanations,
                                 references_for("q001"))
        self.assertEqual(included_keys(template), [])
        self.assertEqual(left_out_map(report),
                         {"q001": "explanation_too_short"})

    def test_missing_option_rationale_leaves_question_out(self):
        questions = [site_question("q001")]
        explanations = {"q001": explanation_record(
            "q001", rationales={"A": GOOD_RATIONALE})}
        template, report = build(questions, explanations,
                                 references_for("q001"))
        self.assertEqual(included_keys(template), [])
        self.assertEqual(left_out_map(report),
                         {"q001": "missing option rationale"})

    def test_short_option_rationale_leaves_question_out(self):
        questions = [site_question("q001")]
        explanations = {"q001": explanation_record(
            "q001", rationales={"A": GOOD_RATIONALE,
                                "B": "Too short here.",
                                "C": GOOD_RATIONALE})}
        template, report = build(questions, explanations,
                                 references_for("q001"))
        self.assertEqual(included_keys(template), [])
        self.assertEqual(left_out_map(report),
                         {"q001": "rationale_too_short"})

    def test_fewer_than_two_options_leaves_question_out(self):
        questions = [site_question("q001", choices=("Mode one",))]
        explanations = {"q001": explanation_record("q001")}
        template, report = build(questions, explanations,
                                 references_for("q001"))
        self.assertEqual(included_keys(template), [])
        self.assertEqual(left_out_map(report),
                         {"q001": "fewer than 2 options"})

    def test_no_valid_reference_leaves_question_out(self):
        questions = [site_question("q001"), site_question("q002"),
                     site_question("q003")]
        explanations = {key: explanation_record(key)
                        for key in ("q001", "q002", "q003")}
        references = {
            "q001": [{"url": REF_URL, "verified_at": "2026-12-01",
                      "title": REF_TITLE}],
            "q002": [{"url": "http://learn.synthetic.example/guide",
                      "verified_at": "2026-12-01",
                      "title": REF_TITLE}],
            "q003": [{"url": REF_URL, "title": REF_TITLE}],
        }
        template, report = build(questions, explanations, references)
        self.assertEqual(included_keys(template), ["q001"])
        self.assertEqual(left_out_map(report), {
            "q002": "no valid reference",
            "q003": "no valid reference",
        })

    def test_invalid_reference_dropped_when_one_valid_remains(self):
        questions = [site_question("q001")]
        explanations = {"q001": explanation_record("q001")}
        references = {"q001": [
            {"url": "http://learn.synthetic.example/guide",
             "verified_at": "2026-12-01", "title": REF_TITLE},
            {"url": REF_URL, "verified_at": "2026-12-01",
             "title": REF_TITLE},
        ]}
        template, report = build(questions, explanations, references)
        self.assertEqual(included_keys(template), ["q001"])
        self.assertEqual(report["dropped_invalid_references"], 1)
        question = template["questions"][0]
        self.assertEqual(question["references"],
                         [{"title": REF_TITLE, "url": REF_URL,
                           "verified_at": "2026-12-01"}])

    def test_verified_at_datetime_is_truncated_to_date(self):
        questions = [site_question("q001")]
        explanations = {"q001": explanation_record("q001")}
        references = {"q001": [{"url": REF_URL,
                                "verified_at":
                                "2026-12-01T06:14:51+05:00",
                                "title": REF_TITLE}]}
        template, report = build(questions, explanations, references)
        self.assertEqual(included_keys(template), ["q001"])
        self.assertEqual(template["questions"][0]["references"],
                         [{"title": REF_TITLE, "url": REF_URL,
                           "verified_at": "2026-12-01"}])

    def test_reference_without_title_is_left_out(self):
        questions = [site_question("q001")]
        explanations = {"q001": explanation_record("q001")}
        references = {"q001": [{"url": REF_URL,
                                "verified_at": "2026-12-01"}]}
        template, report = build(questions, explanations, references)
        self.assertEqual(included_keys(template), [])
        self.assertEqual(left_out_map(report),
                         {"q001": "missing reference title"})

    def test_other_types_left_out_as_not_in_lane_a(self):
        questions = [site_question("q001"),
                     site_question("q002", "drag_drop"),
                     site_question("q003", "hotspot"),
                     site_question("q004", "image_based_choice")]
        explanations = {key: explanation_record(key)
                        for key in ("q001", "q002", "q003", "q004")}
        template, report = build(
            questions, explanations,
            references_for("q001", "q002", "q003", "q004"))
        self.assertEqual(included_keys(template), ["q001"])
        self.assertEqual(left_out_map(report), {
            "q002": "type not in Lane A",
            "q003": "type not in Lane A",
            "q004": "type not in Lane A",
        })

    def test_missing_answer_key_leaves_question_out(self):
        question = site_question("q001")
        del question["answer"]
        template, report = build(
            [question], {"q001": explanation_record("q001")},
            references_for("q001"))
        self.assertEqual(included_keys(template), [])
        self.assertEqual(left_out_map(report),
                         {"q001": "missing answer key"})

    def test_answer_key_out_of_range_leaves_question_out(self):
        question = site_question("q001", answer_key=[9])
        template, report = build(
            [question], {"q001": explanation_record("q001")},
            references_for("q001"))
        self.assertEqual(included_keys(template), [])
        self.assertEqual(left_out_map(report),
                         {"q001": "missing answer key"})

    def test_invalid_answer_shape_leaves_question_out(self):
        questions = [
            site_question("q001", "single_choice", answer_key=[0, 1]),
            site_question("q002", "multiple_select", answer_key=[0]),
            site_question("q003", "true_false",
                          stem="A new synthetic widget starts in mode one.",
                          choices=("True", "False", "Maybe"),
                          answer_key=[0]),
        ]
        explanations = {key: explanation_record(key)
                        for key in ("q001", "q002", "q003")}
        template, report = build(questions, explanations,
                                 references_for("q001", "q002", "q003"))
        self.assertEqual(included_keys(template), [])
        self.assertEqual(left_out_map(report), {
            "q001": "invalid answer shape",
            "q002": "invalid answer shape",
            "q003": "invalid answer shape",
        })

    def test_each_missing_field_has_its_own_reason(self):
        questions = [
            site_question("q001", domain=""),
            site_question("q002", difficulty="very hard"),
            site_question("q003", stem=""),
        ]
        explanations = {key: explanation_record(key)
                        for key in ("q001", "q002", "q003")}
        template, report = build(
            questions, explanations,
            references_for("q001", "q002", "q003"))
        self.assertEqual(included_keys(template), [])
        self.assertEqual(left_out_map(report), {
            "q001": "missing topic",
            "q002": "missing or invalid difficulty",
            "q003": "missing prompt",
        })

    def test_explanation_topic_disagreement_uses_the_domain(self):
        # ORDER-022 Z1, q110 regression: the explanation record
        # topic is stale. Topic is the mapped domain; the record
        # topic is cross-checked and reported, never used.
        questions = [site_question("q001")]
        explanations = {"q001": explanation_record(
            "q001", topic="Stale Other Domain")}
        template, report = build(questions, explanations,
                                 references_for("q001"))
        self.assertEqual(included_keys(template), ["q001"])
        question = template["questions"][0]
        self.assertEqual(question["topic"], "Synthetic Domain")
        self.assertEqual(report["topic_disagreements"], [{
            "key": "q001", "domain": "Synthetic Domain",
            "source": "explanation_record",
            "topic": "Stale Other Domain"}])

    def test_string_header_is_rejected(self):
        # The 0.2.68 shape (vendor, certification, exam and
        # version as plain strings) must fail loudly, never be
        # silently wrapped into objects.
        with self.assertRaises(ValueError):
            tool.build_template_v1(
                site_file([site_question("q001")]),
                {"q001": explanation_record("q001")},
                references_for("q001"),
                {"vendor": "Synthetic Vendor",
                 "certification": "Synthetic Certification",
                 "exam": "SYN-T1", "version": "1"},
                weights=WEIGHTS)

    def test_never_invents_a_missing_field(self):
        questions = [site_question("q001", domain="",
                                   difficulty="unknown")]
        template, report = build(questions, {}, references_for("q001"))
        # No question is included, so no section would be emitted
        # and nothing blocks: the template is built empty, with
        # the question left out and no field invented.
        self.assertEqual(report["status"], "built")
        self.assertEqual(template["questions"], [])
        self.assertEqual(template["sections"], [])
        self.assertEqual(report["included_count"], 0)
        self.assertEqual(len(report["left_out"]), 1)
        blob = json.dumps(template)
        self.assertNotIn("easy", blob)
        self.assertNotIn("Synthetic Topic", blob)
        self.assertNotIn(GOOD_EXPLANATION, blob)

    def test_cli_end_to_end_writes_template_and_left_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            site_path = base / "SYN-T1.site-format.v2.json"
            site_path.write_text(json.dumps(site_file([
                site_question("q001"),
                site_question("q002", "drag_drop"),
                site_question("q003"),
            ]), indent=2), encoding="utf-8")
            expl_dir = base / "explanations"
            expl_dir.mkdir()
            for key in ("q001", "q003"):
                (expl_dir / f"{key}.json").write_text(
                    json.dumps(explanation_record(key), indent=2),
                    encoding="utf-8")
            refs_path = base / "references.json"
            refs_path.write_text(
                json.dumps(references_for("q001", "q003"), indent=2),
                encoding="utf-8")
            out_path = base / "SYN-T1.template-exam-v1.json"
            left_out_path = base / "SYN-T1.left-out.json"
            rc = tool.main([
                "--site-file", str(site_path),
                "--explanations-dir", str(expl_dir),
                "--references", str(refs_path),
                "--header", str(header_file(base)),
                "--weights", str(weights_file(base)),
                "--output", str(out_path),
                "--left-out", str(left_out_path),
            ])
            self.assertEqual(rc, 0)
            template = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(included_keys(template), ["q001", "q003"])
            report = json.loads(left_out_path.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "built")
            self.assertEqual(report["included_count"], 2)
            self.assertEqual(left_out_map(report),
                             {"q002": "type not in Lane A"})

    def test_cli_missing_site_file_exits_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            rc = tool.main([
                "--site-file", str(base / "missing.json"),
                "--explanations-dir", str(base),
                "--references", str(base / "missing.json"),
                "--header", str(header_file(base)),
                "--output", str(base / "out.json"),
            ])
            self.assertEqual(rc, 1)

    def test_cli_blocked_without_weights_writes_no_output(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            site_path = base / "SYN-T1.site-format.v2.json"
            site_path.write_text(json.dumps(site_file([
                site_question("q001"),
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
            out_path = base / "SYN-T1.template-v1.json"
            out_path.write_text("stale output", encoding="utf-8")
            rc = tool.main([
                "--site-file", str(site_path),
                "--explanations-dir", str(expl_dir),
                "--references", str(refs_path),
                "--header", str(header_file(base)),
                "--output", str(out_path),
            ])
            self.assertEqual(rc, 0)
            self.assertFalse(out_path.is_file())
            report = json.loads(
                (base / "SYN-T1.template-v1.left-out.json")
                .read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "blocked")
            self.assertEqual(report["reason"],
                             "missing_official_domain_weights")
            self.assertEqual(report["included_count"], 1)


if __name__ == "__main__":
    unittest.main()
