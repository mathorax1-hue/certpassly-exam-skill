"""Regression test for ORDER-017 T6: Template v1 reads difficulty from
the explanation record.

Difficulty is not in the 04ff schema, so it cannot go in the site
file. It lives in the explanation record (difficulty_source
musi_review), the same place topic comes from. build_template_v1.py
read difficulty only from the v2 question's "difficulty" field, so
every question without one was left out of Template v1 with
"missing or invalid difficulty".

The fix adds the same fallback topic already has: when the question
carries no valid difficulty, read it from the explanation record.
A question with no difficulty in either place is still left out.

ORDER-022 Z1: topic is the mapped domain and is_correct comes from
the v2 answer_key; weights are supplied synthetically here (the
real Run H inputs have no official weights, so the real build
blocks; see tests/test_template_v1_site_shape.py).

All fixtures are synthetic; no real exam text and no answer keys.
The question key in a Template v1 file is the question id, not the
correct answer.
"""
from __future__ import annotations

import importlib.util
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
                      "code": "SYN-T6", "level": "professional"},
    "exam": {"code": "SYN-T6", "name": "Synthetic Test Exam",
             "slug": "syn-t6",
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


def site_question(key, difficulty=None):
    question = {
        "question_key": key,
        "version": 1,
        "type": "single_choice",
        "domain": "Synthetic Domain",
        "topic": "Synthetic Topic",
        "learner": {"stem": rich("Which mode does a new synthetic widget start in?"),
                    "choices": [rich("Mode one"), rich("Mode two"), rich("Mode three")]},
        "answer": {"answer_key": [0]},
    }
    if difficulty is not None:
        question["difficulty"] = difficulty
    return question


def site_file(questions):
    return {"exam": {"vendor": "Synthetic Vendor",
                     "certification": "Synthetic Certification",
                     "exam_code": "SYN-T6", "name": "Synthetic Test"},
            "questions": questions}


def explanation_record(key, difficulty=None):
    record = {"question_key": key, "explanation": GOOD_EXPLANATION,
              "rationales": {"A": GOOD_RATIONALE, "B": GOOD_RATIONALE,
                             "C": GOOD_RATIONALE, "D": GOOD_RATIONALE}}
    if difficulty is not None:
        record["difficulty"] = difficulty
    return record


def references_for(*keys):
    return {key: [{"url": REF_URL, "verified_at": "2026-12-01",
                   "title": "Synthetic Widget Guide"}]
            for key in keys}


def build(questions, explanations, references):
    template, report = tool.build_template_v1(
        site_file(questions), explanations, references, METADATA,
        weights=WEIGHTS)
    return template, report


def included_keys(template):
    if template is None:
        return []
    return [q["key"] for q in template["questions"]]


def difficulty_of(template, key):
    if template is None:
        return None
    for question in template["questions"]:
        if question["key"] == key:
            return question["difficulty"]
    return None


def left_out_map(report):
    return {entry["key"]: entry["reason"] for entry in report["left_out"]}


class TemplateV1DifficultyTests(unittest.TestCase):
    def test_difficulty_from_explanation_record_is_used(self):
        template, report = build(
            [site_question("SYN-T6-q001")],
            {"SYN-T6-q001": explanation_record("SYN-T6-q001", difficulty="hard")},
            references_for("SYN-T6-q001"))
        self.assertIn("SYN-T6-q001", included_keys(template))
        self.assertEqual(difficulty_of(template, "SYN-T6-q001"), "hard")

    def test_question_difficulty_still_wins_over_record(self):
        template, report = build(
            [site_question("SYN-T6-q001", difficulty="easy")],
            {"SYN-T6-q001": explanation_record("SYN-T6-q001", difficulty="hard")},
            references_for("SYN-T6-q001"))
        self.assertIn("SYN-T6-q001", included_keys(template))
        self.assertEqual(difficulty_of(template, "SYN-T6-q001"), "easy")

    def test_no_difficulty_anywhere_is_left_out(self):
        template, report = build(
            [site_question("SYN-T6-q001")],
            {"SYN-T6-q001": explanation_record("SYN-T6-q001")},
            references_for("SYN-T6-q001"))
        self.assertNotIn("SYN-T6-q001", included_keys(template))
        self.assertEqual(
            left_out_map(report).get("SYN-T6-q001"), "missing or invalid difficulty")

    def test_invalid_record_difficulty_is_left_out(self):
        template, report = build(
            [site_question("SYN-T6-q001")],
            {"SYN-T6-q001": explanation_record("SYN-T6-q001", difficulty="very hard")},
            references_for("SYN-T6-q001"))
        self.assertNotIn("SYN-T6-q001", included_keys(template))
        self.assertEqual(
            left_out_map(report).get("SYN-T6-q001"), "missing or invalid difficulty")


if __name__ == "__main__":
    unittest.main()
