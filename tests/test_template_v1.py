#!/usr/bin/env python3
"""Tests for scripts/build_template_v1.py (ORDER-014 Phase 0 G4).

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


def site_question(key, qtype="single_choice", domain="Synthetic Domain",
                  difficulty="medium", topic="Synthetic Topic",
                  stem="Which mode does a new synthetic widget start in?",
                  choices=("Mode one", "Mode two", "Mode three")):
    question = {
        "question_key": key,
        "version": 1,
        "type": qtype,
        "domain": domain,
        "difficulty": difficulty,
        "learner": {"stem": rich(stem),
                    "choices": [rich(choice) for choice in choices]},
    }
    if topic is not None:
        question["topic"] = topic
    return question


def site_file(questions):
    return {"exam": {"vendor": VENDOR, "certification": CERTIFICATION,
                     "exam_code": EXAM, "name": "Synthetic Test"},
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
    return {key: [{"url": REF_URL, "verified_at": "2026-12-01"}]
            for key in keys}


def build(questions, explanations, references):
    return tool.build_template_v1(
        site_file(questions), explanations, references,
        {"vendor": VENDOR, "certification": CERTIFICATION,
         "exam": EXAM, "version": VERSION})


def included_keys(template):
    return [q["key"] for section in template["sections"]
            for q in section["questions"]]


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
        self.assertEqual(template["vendor"], VENDOR)
        self.assertEqual(template["certification"], CERTIFICATION)
        self.assertEqual(template["exam"], EXAM)
        self.assertEqual(template["version"], VERSION)
        # Sections group by domain in first-seen order, so q003
        # (same domain as q001) sits before q002 (second domain).
        self.assertEqual(
            [section["name"] for section in template["sections"]],
            ["Synthetic Domain", "Synthetic Domain Two"])
        self.assertEqual(
            [[q["key"] for q in section["questions"]]
             for section in template["sections"]],
            [["q001", "q003"], ["q002"]])
        self.assertEqual(report["left_out"], [])
        self.assertEqual(report["included_count"], 3)
        first = template["sections"][0]["questions"][0]
        self.assertEqual(first["key"], "q001")
        self.assertEqual(first["type"], "single_choice")
        self.assertEqual(first["topic"], "Synthetic Topic")
        self.assertEqual(
            first["prompt"],
            "Which mode does a new synthetic widget start in?")
        self.assertEqual(
            first["options"],
            [{"text": "Mode one", "rationale": GOOD_RATIONALE},
             {"text": "Mode two", "rationale": GOOD_RATIONALE},
             {"text": "Mode three", "rationale": GOOD_RATIONALE}])
        self.assertEqual(first["explanation"], GOOD_EXPLANATION)
        self.assertEqual(first["references"],
                         [{"url": REF_URL, "verified_at": "2026-12-01"}])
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
                         {"q001": "short explanation"})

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
                         {"q001": "short option rationale"})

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
            "q001": [{"url": REF_URL, "verified_at": "2026-12-01"}],
            "q002": [{"url": "http://learn.synthetic.example/guide",
                      "verified_at": "2026-12-01"}],
            "q003": [{"url": REF_URL}],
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
             "verified_at": "2026-12-01"},
            {"url": REF_URL, "verified_at": "2026-12-01"},
        ]}
        template, report = build(questions, explanations, references)
        self.assertEqual(included_keys(template), ["q001"])
        self.assertEqual(report["dropped_invalid_references"], 1)
        question = template["sections"][0]["questions"][0]
        self.assertEqual(question["references"],
                         [{"url": REF_URL, "verified_at": "2026-12-01"}])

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

    def test_each_missing_field_has_its_own_reason(self):
        questions = [
            site_question("q001", topic=None),
            site_question("q002", difficulty="very hard"),
            site_question("q003", stem=""),
            site_question("q004", domain=""),
        ]
        explanations = {key: explanation_record(key)
                        for key in ("q001", "q002", "q003", "q004")}
        template, report = build(
            questions, explanations,
            references_for("q001", "q002", "q003", "q004"))
        self.assertEqual(included_keys(template), [])
        self.assertEqual(left_out_map(report), {
            "q001": "missing topic",
            "q002": "missing or invalid difficulty",
            "q003": "missing prompt",
            "q004": "missing domain",
        })

    def test_topic_may_come_from_the_explanation_record(self):
        questions = [site_question("q001", topic=None)]
        explanations = {"q001": explanation_record(
            "q001", topic="Authored Synthetic Topic")}
        template, report = build(questions, explanations,
                                 references_for("q001"))
        self.assertEqual(included_keys(template), ["q001"])
        question = template["sections"][0]["questions"][0]
        self.assertEqual(question["topic"], "Authored Synthetic Topic")

    def test_never_invents_a_missing_field(self):
        questions = [site_question("q001", topic=None,
                                   difficulty="unknown")]
        template, report = build(questions, {}, references_for("q001"))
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
                "--vendor", VENDOR,
                "--certification", CERTIFICATION,
                "--exam", EXAM,
                "--version", VERSION,
                "--output", str(out_path),
                "--left-out", str(left_out_path),
            ])
            self.assertEqual(rc, 0)
            template = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(included_keys(template), ["q001", "q003"])
            report = json.loads(left_out_path.read_text(encoding="utf-8"))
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
                "--vendor", VENDOR,
                "--certification", CERTIFICATION,
                "--exam", EXAM,
                "--version", VERSION,
                "--output", str(base / "out.json"),
            ])
            self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
