#!/usr/bin/env python3
"""Tests for P21 derived weights in scripts/build_template_v1.py
(ORDER-023 addendum A2).

All fixtures are synthetic; no real exam text and no answer keys.
The question key in a Template v1 file is the question id, not the
correct answer. Derived weights come from
scripts/derive_domain_weights.py: the builder takes them through
--weights (or the weights argument) and records the provenance in
the report weights block. The Template v1 file itself keeps the
exact importer shape: sections carry weight_percentage only, and
the derivation label lives in the weights file metadata and in
the report, never as an extra key in the template file. When no
official guide can be found, Template v1 is held with
no_official_exam_guide and nothing is invented. Mapping tests
show each question is mapped one at a time to official
objectives: the reviewed domain map decides, and a question with
no reviewed mapping is left out, never guessed by keyword overlap.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
BUILDER = ROOT / "scripts" / "build_template_v1.py"
DERIVE = ROOT / "scripts" / "derive_domain_weights.py"
CONFIG = ROOT / "config" / "domain_weights.yaml"

spec = importlib.util.spec_from_file_location("build_template_v1", BUILDER)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

derive_spec = importlib.util.spec_from_file_location(
    "derive_domain_weights", DERIVE)
derive = importlib.util.module_from_spec(derive_spec)
derive_spec.loader.exec_module(derive)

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
GUIDE_URL = "https://learn.synthetic.example/guide"
RECEIPT = "synthetic-guide-20261206"
DERIVED_NOTE = "Derived from official objective counts; not an official weight."
GOOD_EXPLANATION = (
    "The synthetic widget starts in mode one because the guide "
    "says mode one is the default start mode for new widgets."
)
GOOD_RATIONALE = "This choice follows the synthetic guide rule."
REF_URL = "https://learn.synthetic.example/widget-guide"
REF_TITLE = "Synthetic Widget Guide"


def rich(text: str) -> list:
    return [{"type": "paragraph", "content": [{"text": text}]}]


def site_question(key, qtype="single_choice", domain="Alpha Domain",
                  difficulty="medium",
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
    return question


def site_file(questions):
    return {"exam": {"vendor": "Synthetic Vendor",
                     "certification": "Synthetic Certification",
                     "exam_code": "SYN-T1",
                     "name": "Synthetic Test"},
            "questions": questions}


def explanation_record(key, explanation=GOOD_EXPLANATION,
                       rationales=None):
    if rationales is None:
        rationales = {"A": GOOD_RATIONALE, "B": GOOD_RATIONALE,
                      "C": GOOD_RATIONALE, "D": GOOD_RATIONALE}
    return {"question_key": key, "explanation": explanation,
            "rationales": rationales}


def references_for(*keys):
    return {key: [{"url": REF_URL, "verified_at": "2026-12-01",
                   "title": REF_TITLE}]
            for key in keys}


def objective(number, text="Synthetic objective.", testable=True,
              subs=None):
    entry = {"number": number, "text": text}
    if not testable:
        entry["testable"] = False
    if subs:
        entry["sub_objectives"] = subs
    return entry


def research_domains():
    """Synthetic research domains file: Alpha 4, Beta 2, Gamma 0,
    Delta 1 testable leaf objectives, total 7, so the derived
    weights are 57, 29, 0, 14."""
    return {
        "exam": "SYN-T1",
        "guide": {"source_url": GUIDE_URL, "receipt_id": RECEIPT,
                  "version": "REV. 1/2026"},
        "domains": [
            {"domain_key": "D1", "domain_name": "Alpha Domain",
             "weight": None,
             "objectives": [
                 objective("1.1"),
                 objective("1.2", subs=[objective("1.2.1"),
                                        objective("1.2.2")]),
                 objective("1.3")]},
            {"domain_key": "D2", "domain_name": "Beta Domain",
             "weight": None,
             "objectives": [
                 objective("2.1", subs=[objective("2.1.1"),
                                        objective("2.1.2")]),
                 objective("2.2", "Not included in the exam.",
                           testable=False)]},
            {"domain_key": "D3", "domain_name": "Gamma Domain",
             "weight": None,
             "objectives": [
                 objective("3.1", "Not included in the exam.",
                           testable=False)]},
            {"domain_key": "D4", "domain_name": "Delta Domain",
             "weight": None,
             "objectives": [objective("4.1")]},
        ],
    }


def derived_weights():
    """The weights document derive_domain_weights.py writes for
    the synthetic research domains file."""
    config = derive.load_config(CONFIG)
    return derive.derive_weights(research_domains(), config)


def four_domain_questions():
    return [
        site_question("q001", domain="Alpha Domain"),
        site_question("q002", domain="Beta Domain"),
        site_question("q003", domain="Gamma Domain"),
        site_question("q004", domain="Delta Domain"),
    ]


def build_with_derived(questions, domain_map=None):
    doc = derived_weights()
    weights = {name: entry["weight_percentage"]
               for name, entry in doc["weights"].items()}
    provenance = tool._weight_provenance(doc)
    return tool.build_template_v1(
        site_file(questions),
        {q["question_key"]: explanation_record(q["question_key"])
         for q in questions},
        references_for(*(q["question_key"] for q in questions)),
        METADATA, weights=weights, weight_provenance=provenance,
        domain_map=domain_map,
        domain_numbers={"Alpha Domain": 1, "Beta Domain": 2,
                        "Gamma Domain": 3, "Delta Domain": 4})


class TestDerivedWeightsBuild(unittest.TestCase):
    def test_derived_weights_build_with_zero_section(self):
        template, report = build_with_derived(four_domain_questions())
        self.assertIsNotNone(template)
        self.assertEqual(report["status"], "built")
        self.assertIsNone(report["reason"])
        self.assertEqual(report["included_count"], 4)
        self.assertEqual(report["left_out"], [])
        sections = {s["name"]: s["weight_percentage"]
                    for s in template["sections"]}
        self.assertEqual(sections, {"Alpha Domain": 57,
                                    "Beta Domain": 29,
                                    "Gamma Domain": 0,
                                    "Delta Domain": 14})
        self.assertEqual(sum(sections.values()), 100)
        # The zero-weight section is emitted with 0, not blocked.
        gamma = [s for s in template["sections"]
                 if s["name"] == "Gamma Domain"][0]
        self.assertEqual(gamma["number"], 3)
        self.assertEqual(gamma["weight_percentage"], 0)

    def test_derived_label_in_report_not_in_template_file(self):
        template, report = build_with_derived(four_domain_questions())
        # The template file keeps the exact importer shape: no
        # weight_source, note or counts anywhere in it.
        self.assertEqual(set(template.keys()),
                         {"template_version", "vendor", "certification",
                          "exam", "version", "sections", "questions"})
        for section in template["sections"]:
            self.assertEqual(set(section.keys()),
                             {"number", "name", "weight_percentage",
                              "topics"})
            self.assertNotIn("weight_source", section)
        # The report carries the provenance instead.
        weights = report["weights"]
        self.assertEqual(set(weights.keys()),
                         {"Alpha Domain", "Beta Domain", "Gamma Domain",
                          "Delta Domain"})
        for entry in weights.values():
            self.assertEqual(entry["weight_source"],
                             "derived_objective_count")
            self.assertEqual(entry["note"], DERIVED_NOTE)
            self.assertEqual(entry["source_url"], GUIDE_URL)
            self.assertEqual(entry["receipt_id"], RECEIPT)
        self.assertEqual(weights["Alpha Domain"]["objective_count"], 4)
        self.assertEqual(weights["Beta Domain"]["objective_count"], 2)
        self.assertEqual(weights["Gamma Domain"]["objective_count"], 0)
        self.assertEqual(weights["Delta Domain"]["objective_count"], 1)
        self.assertEqual(
            sum(entry["weight_percentage"]
                for entry in weights.values()), 100)

    def test_official_weights_pass_through_with_official_source(self):
        weights = {"Alpha Domain": 60, "Beta Domain": 40}
        template, report = tool.build_template_v1(
            site_file([site_question("q001", domain="Alpha Domain"),
                       site_question("q002", domain="Beta Domain")]),
            {"q001": explanation_record("q001"),
             "q002": explanation_record("q002")},
            references_for("q001", "q002"), METADATA,
            weights=weights,
            weight_provenance=tool._weight_provenance(weights),
            domain_numbers={"Alpha Domain": 1, "Beta Domain": 2})
        self.assertIsNotNone(template)
        self.assertEqual(report["status"], "built")
        self.assertEqual(report["weights"]["Alpha Domain"], {
            "weight_percentage": 60, "weight_source": "official",
            "objective_count": None, "note": None,
            "source_url": None, "receipt_id": None})
        self.assertEqual(report["weights"]["Beta Domain"][
            "weight_source"], "official")

    def test_partial_weights_still_block(self):
        template, report = tool.build_template_v1(
            site_file([site_question("q001", domain="Alpha Domain"),
                       site_question("q002", domain="Beta Domain")]),
            {"q001": explanation_record("q001"),
             "q002": explanation_record("q002")},
            references_for("q001", "q002"), METADATA,
            weights={"Alpha Domain": 57},
            domain_numbers={"Alpha Domain": 1, "Beta Domain": 2})
        self.assertIsNone(template)
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["reason"],
                         "missing_official_domain_weights")
        self.assertEqual(report["blocked_sections"],
                         [{"number": 2, "name": "Beta Domain",
                           "weight": None}])
        # The section that does have a weight is recorded.
        self.assertEqual(report["weights"]["Alpha Domain"][
            "weight_percentage"], 57)
        self.assertEqual(report["weights"]["Alpha Domain"][
            "weight_source"], "official")


class TestNoOfficialGuide(unittest.TestCase):
    def test_cli_no_official_guide_holds(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            questions = [site_question("q001", domain="Alpha Domain")]
            site_path = base / "site.json"
            site_path.write_text(
                json.dumps(site_file(questions)), encoding="utf-8")
            expl_dir = base / "explanations"
            expl_dir.mkdir()
            (expl_dir / "q001.json").write_text(
                json.dumps(explanation_record("q001")),
                encoding="utf-8")
            refs_path = base / "references.json"
            refs_path.write_text(
                json.dumps(references_for("q001")), encoding="utf-8")
            header_path = base / "header.json"
            header_path.write_text(json.dumps(METADATA), encoding="utf-8")
            out_path = base / "template.json"
            left_out_path = base / "template.left-out.json"
            rc = tool.main([
                "--site-file", str(site_path),
                "--explanations-dir", str(expl_dir),
                "--references", str(refs_path),
                "--header", str(header_path),
                "--output", str(out_path),
                "--left-out", str(left_out_path),
                "--no-official-guide"])
            self.assertEqual(rc, 0)
            self.assertFalse(out_path.exists())
            report = json.loads(
                left_out_path.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "held")
            self.assertEqual(report["reason"], "no_official_exam_guide")
            self.assertEqual(report["included_count"], 0)
            self.assertEqual(report["left_out"], [])
            self.assertEqual(report["weights"], {})


class TestMappingOneAtATime(unittest.TestCase):
    def test_reviewed_map_decides_not_keywords(self):
        # The stem and the choices name Alpha, Beta and Gamma
        # words, so any keyword-overlap shortcut would tie or
        # pick Alpha. The reviewed map says Beta, one row for
        # this one question, and that is the topic.
        mapped = site_question(
            "qmap", domain=None,
            stem="Which Alpha widget mode starts the Beta gadget "
            "in the Gamma panel?",
            choices=("Alpha mode one", "Beta mode two",
                     "Gamma mode three"))
        alpha = site_question("q001", domain="Alpha Domain")
        domain_map = {"mapped": [
            {"question_key": "qmap", "domain": "Beta Domain"}]}
        template, report = build_with_derived(
            [alpha, mapped], domain_map=domain_map)
        self.assertIsNotNone(template)
        self.assertEqual(report["status"], "built")
        self.assertEqual(report["left_out"], [])
        topics = {q["key"]: q["topic"]
                  for q in template["questions"]}
        self.assertEqual(topics["qmap"], "Beta Domain")
        self.assertEqual(topics["q001"], "Alpha Domain")

    def test_unmapped_question_is_left_out_not_guessed(self):
        # Same keyword-heavy stem, but no reviewed map row and no
        # v2 domain: the question is left out with missing topic,
        # never assigned by keyword overlap.
        unmapped = site_question(
            "qfree", domain=None,
            stem="Which Alpha widget mode starts the Beta gadget "
            "in the Gamma panel?",
            choices=("Alpha mode one", "Beta mode two",
                     "Gamma mode three"))
        alpha = site_question("q001", domain="Alpha Domain")
        template, report = build_with_derived([alpha, unmapped])
        self.assertIsNotNone(template)
        self.assertEqual(report["status"], "built")
        self.assertEqual(report["included_count"], 1)
        self.assertEqual(
            {entry["key"]: entry["reason"]
             for entry in report["left_out"]},
            {"qfree": "missing topic"})
        self.assertEqual([q["key"] for q in template["questions"]],
                         ["q001"])


if __name__ == "__main__":
    unittest.main()
