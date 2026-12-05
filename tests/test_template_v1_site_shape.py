#!/usr/bin/env python3
"""Python copy of the site importer rules for Template v1
(ORDER-022 Z1, addendum A1).

Authority: the ORDER-022 addendum A1 field list. The kit files
(TEMPLATE.blank.json, EXAMPLE.complete.json, exam.schema.json)
and the site importer are NOT in this repo, so the key sets
below are literal sets copied from the addendum, as
reconstructed in the Z1 design (order022/z1/z1-design.md).
This file must NOT import the site repo or read kit files.

Readings used (Z1 design section 7; Exam to confirm against
the hand-built file): topic key equals the domain name string;
section number is the official guide section number; sections
in ascending guide number order; section 3 (Planning and
Designing) is omitted; version_code is "2024-01-25" from the
version-date fact (ORDER-023 Exam ruling; the guide revision
stamp "REV. 12/2023" is not used); certification level
"professional" is included; reference titles come from the
saved receipt HTML.

All fixtures are synthetic, except the Run H tests at the end,
which run the builder on the stored Run H inputs. The Run H
shape test uses SYNTHETIC weights (labelled as such in the
test): no official domain weight exists for any domain, so the
real 2V0-21.23 build is BLOCKED (acceptance f) and the shape
with weights can only be proven synthetically (acceptance a
with synthetic weights).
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

# Literal key sets, copied from the ORDER-022 addendum A1 field
# list. A missing key or a wrongly nested key must fail.
TOP_LEVEL_KEYS = {"template_version", "vendor", "certification",
                  "exam", "version", "sections", "questions"}
VENDOR_KEYS = {"slug", "name"}
VENDOR_OPTIONAL_KEYS = {"website_url", "description"}
CERTIFICATION_KEYS = {"name", "code"}
CERTIFICATION_OPTIONAL_KEYS = {"level", "description"}
EXAM_KEYS = {"code", "name", "slug", "facts"}
FACTS_KEYS = {"duration_minutes", "official_question_count",
              "passing_score", "source_url", "verified_at"}
VERSION_KEYS = {"version_code", "effective_date"}
VERSION_OPTIONAL_KEYS = {"source_url", "description"}
SECTION_KEYS = {"number", "name", "weight_percentage", "topics"}
TOPIC_KEYS = {"key", "name"}
QUESTION_KEYS = {"key", "topic", "type", "difficulty", "prompt",
                 "options", "explanation", "references"}
QUESTION_OPTIONAL_KEYS = {"takeaway"}
OPTION_KEYS = {"letter", "text", "is_correct", "rationale"}
REFERENCE_KEYS = {"title", "url", "verified_at"}
TEMPLATE_VERSION = "certpassly.exam.v1"
VALID_TYPES = ("single_choice", "multiple_select", "true_false")
VALID_DIFFICULTIES = ("easy", "medium", "hard")
VALID_LEVELS = ("foundational", "associate", "professional",
                "specialty")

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


def build(questions, explanations, references, weights=None):
    return tool.build_template_v1(
        site_file(questions), explanations, references, METADATA,
        weights=WEIGHTS if weights is None else weights)


def validate_template_shape(template: dict) -> list[str]:
    """Check a Template v1 dict against the literal key sets.

    Returns a list of errors (empty when the shape matches).
    This is the test-side copy of the importer rules; it is
    deliberately independent of the builder code.
    """
    errors: list[str] = []
    if not isinstance(template, dict):
        return ["template is not an object"]
    if set(template) != TOP_LEVEL_KEYS:
        errors.append(
            "top-level keys %s != %s"
            % (sorted(template), sorted(TOP_LEVEL_KEYS)))
        return errors
    if template.get("template_version") != TEMPLATE_VERSION:
        errors.append("template_version is not certpassly.exam.v1")
    vendor = template["vendor"]
    if not isinstance(vendor, dict) \
            or not VENDOR_KEYS <= set(vendor) \
            or not set(vendor) <= VENDOR_KEYS | VENDOR_OPTIONAL_KEYS:
        errors.append("vendor keys wrong: %s" % sorted(vendor))
    cert = template["certification"]
    if not isinstance(cert, dict) \
            or not CERTIFICATION_KEYS <= set(cert) \
            or not set(cert) <= CERTIFICATION_KEYS | \
            CERTIFICATION_OPTIONAL_KEYS:
        errors.append("certification keys wrong: %s" % sorted(cert))
    elif cert.get("level") is not None \
            and cert["level"] not in VALID_LEVELS:
        errors.append("certification level not allowed")
    exam = template["exam"]
    if not isinstance(exam, dict) or set(exam) != EXAM_KEYS:
        errors.append("exam keys wrong: %s" % sorted(exam))
    elif set(exam["facts"]) != FACTS_KEYS:
        errors.append("exam.facts keys wrong: %s"
                      % sorted(exam["facts"]))
    version = template["version"]
    if not isinstance(version, dict) \
            or not VERSION_KEYS <= set(version) \
            or not set(version) <= VERSION_KEYS | \
            VERSION_OPTIONAL_KEYS:
        errors.append("version keys wrong: %s" % sorted(version))
    sections = template["sections"]
    if not isinstance(sections, list):
        errors.append("sections is not a list")
        return errors
    topic_keys: set[str] = set()
    for section in sections:
        if not isinstance(section, dict) \
                or set(section) != SECTION_KEYS:
            errors.append("section keys wrong: %s"
                          % sorted(section))
            continue
        if "questions" in section:
            errors.append("section must not nest questions")
        if not isinstance(section["weight_percentage"], (int, float)):
            errors.append("section weight_percentage is not a number")
        for topic in section["topics"]:
            if not isinstance(topic, dict) \
                    or set(topic) != TOPIC_KEYS:
                errors.append("topic keys wrong: %s" % sorted(topic))
            else:
                topic_keys.add(topic["key"])
    questions = template["questions"]
    if not isinstance(questions, list):
        errors.append("questions is not a top-level list")
        return errors
    for question in questions:
        if not isinstance(question, dict) \
                or not QUESTION_KEYS <= set(question) \
                or not set(question) <= QUESTION_KEYS | \
                QUESTION_OPTIONAL_KEYS:
            errors.append("question keys wrong: %s"
                          % sorted(question))
            continue
        if question["topic"] not in topic_keys:
            errors.append("question topic %r is not a defined topic "
                          "key" % question["topic"])
        if question["type"] not in VALID_TYPES:
            errors.append("question type not allowed")
        if question["difficulty"] not in VALID_DIFFICULTIES:
            errors.append("question difficulty not allowed")
        if len(question["explanation"]) < 50:
            errors.append("explanation shorter than 50 characters")
        for option in question["options"]:
            if not isinstance(option, dict) \
                    or set(option) != OPTION_KEYS:
                errors.append("option keys wrong: %s" % sorted(option))
            elif len(option["rationale"]) < 20:
                errors.append("rationale shorter than 20 characters")
        for ref in question["references"]:
            if not isinstance(ref, dict) \
                    or set(ref) != REFERENCE_KEYS:
                errors.append("reference keys wrong: %s" % sorted(ref))
            elif not ref["url"].startswith("https://"):
                errors.append("reference url is not https")
            elif len(ref["verified_at"]) != 10 \
                    or ref["verified_at"][4] != "-" \
                    or ref["verified_at"][7] != "-":
                errors.append("reference verified_at is not YYYY-MM-DD")
    return errors


# The 0.2.68 builder shape, written out literally for the
# fail-on-old-builder test: header values are plain strings,
# questions are nested inside sections, options have no letter
# and no is_correct, references have no title and a datetime
# verified_at.
OLD_SHAPE = {
    "template_version": "certpassly.exam.v1",
    "vendor": "Synthetic Vendor",
    "certification": "SYN-T1",
    "exam": "SYN-T1",
    "version": "1",
    "sections": [{
        "name": "Synthetic Domain",
        "questions": [{
            "key": "q001",
            "type": "single_choice",
            "topic": "Synthetic Topic",
            "prompt": "Which mode does a new synthetic widget start in?",
            "options": [{"text": "Mode one",
                         "rationale": GOOD_RATIONALE}],
            "explanation": GOOD_EXPLANATION,
            "references": [{"url": REF_URL,
                            "verified_at": "2026-12-01T06:00:00+05:00"}],
            "difficulty": "medium",
        }],
    }],
}


class TemplateV1SiteShapeTests(unittest.TestCase):
    def test_top_level_key_set(self):
        template, report = build(
            [site_question("q001")],
            {"q001": explanation_record("q001")},
            references_for("q001"))
        self.assertEqual(set(template), TOP_LEVEL_KEYS)
        self.assertEqual(validate_template_shape(template), [])

    def test_nested_key_sets(self):
        template, report = build(
            [site_question("q001"),
             site_question("q002", "multiple_select",
                           domain="Synthetic Domain Two")],
            {"q001": explanation_record("q001"),
             "q002": explanation_record("q002")},
            references_for("q001", "q002"))
        self.assertEqual(validate_template_shape(template), [])
        self.assertEqual(set(template["vendor"]), VENDOR_KEYS)
        self.assertEqual(set(template["certification"]),
                         {"name", "code", "level"})
        self.assertEqual(set(template["exam"]), EXAM_KEYS)
        self.assertEqual(set(template["exam"]["facts"]), FACTS_KEYS)
        self.assertEqual(set(template["version"]),
                         {"version_code", "effective_date",
                          "source_url"})
        self.assertEqual(set(template["sections"][0]), SECTION_KEYS)
        self.assertEqual(set(template["sections"][0]["topics"][0]),
                         TOPIC_KEYS)
        self.assertEqual(set(template["questions"][0]), QUESTION_KEYS)
        self.assertEqual(set(template["questions"][0]["options"][0]),
                         OPTION_KEYS)
        self.assertEqual(
            set(template["questions"][0]["references"][0]),
            REFERENCE_KEYS)

    def test_old_shape_is_rejected(self):
        # Acceptance (c), in-repo half: the 0.2.68 shape fails
        # the importer-rules copy. The other half (running this
        # file against a pristine 0.2.68 builder copy) is a
        # procedure recorded in the Z1 implementation report.
        errors = validate_template_shape(OLD_SHAPE)
        self.assertTrue(errors)
        self.assertTrue(any("top-level keys" in e for e in errors))

    def test_header_objects(self):
        template, report = build(
            [site_question("q001"),
             site_question("q002", "multiple_select")],
            {"q001": explanation_record("q001"),
             "q002": explanation_record("q002")},
            references_for("q001", "q002"))
        self.assertIsInstance(template["vendor"], dict)
        self.assertIsInstance(template["certification"], dict)
        self.assertIsInstance(template["exam"], dict)
        self.assertIsInstance(template["version"], dict)
        self.assertEqual(template["template_version"],
                         "certpassly.exam.v1")
        self.assertEqual(template["exam"]["slug"], "syn-t1")
        self.assertIsInstance(
            template["exam"]["facts"]["official_question_count"], int)
        # The official count (50) is not the bank size (2 here).
        self.assertNotEqual(
            template["exam"]["facts"]["official_question_count"],
            len(template["questions"]))

    def test_questions_top_level(self):
        template, report = build(
            [site_question("q001")],
            {"q001": explanation_record("q001")},
            references_for("q001"))
        self.assertIsInstance(template["questions"], list)
        self.assertEqual(len(template["questions"]), 1)
        for section in template["sections"]:
            self.assertNotIn("questions", section)

    def test_option_letter_and_is_correct(self):
        # The explanation record names different correct labels;
        # the builder must follow the v2 answer_key, never it.
        questions = [site_question("q001", "multiple_select",
                                   answer_key=[1, 2])]
        record = explanation_record("q001")
        record["correct_options"] = [{"label": "A"}, {"label": "B"}]
        template, report = build(
            questions, {"q001": record}, references_for("q001"))
        options = template["questions"][0]["options"]
        self.assertEqual([o["letter"] for o in options],
                         ["A", "B", "C"])
        self.assertEqual([o["is_correct"] for o in options],
                         [False, True, True])

    def test_answer_shapes(self):
        cases = [
            ("q001", "single_choice", ("Mode one", "Mode two"), [0, 1]),
            ("q002", "true_false", ("True", "False", "Maybe"), [0]),
            ("q003", "multiple_select", ("Mode one", "Mode two",
                                         "Mode three"), [0]),
            ("q004", "multiple_select", ("Mode one", "Mode two",
                                         "Mode three"), [0, 1, 2]),
        ]
        questions = []
        for key, qtype, choices, key_list in cases:
            questions.append(site_question(
                key, qtype, choices=choices, answer_key=key_list))
        explanations = {key: explanation_record(key)
                        for key, _, _, _ in cases}
        template, report = build(questions, explanations,
                                 references_for(*[c[0] for c in cases]))
        self.assertEqual(
            {e["key"]: e["reason"] for e in report["left_out"]},
            {key: "invalid answer shape" for key, _, _, _ in cases})

    def test_reference_shape(self):
        template, report = build(
            [site_question("q001")],
            {"q001": explanation_record("q001")},
            {"q001": [{"url": REF_URL,
                       "verified_at": "2026-12-01T06:14:51+05:00",
                       "title": REF_TITLE}]})
        ref = template["questions"][0]["references"][0]
        self.assertEqual(set(ref), REFERENCE_KEYS)
        self.assertTrue(ref["title"])
        self.assertTrue(ref["url"].startswith("https://"))
        self.assertEqual(ref["verified_at"], "2026-12-01")

    def test_minimum_lengths(self):
        short_expl = "x" * 49
        exact_expl = "x" * 50
        short_rat = "x" * 19
        exact_rat = "x" * 20
        questions = [site_question("q001"), site_question("q002"),
                     site_question("q003")]
        explanations = {
            "q001": explanation_record("q001", explanation=short_expl),
            "q002": explanation_record(
                "q002", explanation=exact_expl,
                rationales={"A": short_rat, "B": GOOD_RATIONALE,
                            "C": GOOD_RATIONALE}),
            "q003": explanation_record(
                "q003", explanation=exact_expl,
                rationales={"A": exact_rat, "B": GOOD_RATIONALE,
                            "C": GOOD_RATIONALE}),
        }
        template, report = build(questions, explanations,
                                 references_for("q001", "q002", "q003"))
        self.assertEqual(
            {e["key"]: e["reason"] for e in report["left_out"]},
            {"q001": "explanation_too_short",
             "q002": "rationale_too_short"})
        self.assertEqual([q["key"] for q in template["questions"]],
                         ["q003"])

    def test_header_from_config_not_input(self):
        # The vendor name comes from the config map, never from
        # the site file vendor string. The builder never reads
        # the site file exam block for the header at all: a site
        # file whose vendor reads "Vmware" still yields the map
        # value "VMware" when the header is built from facts.
        facts = {"facts": [
            {"id": "fact-code", "text": "2V0-21.23",
             "receipt": {"date_karachi": "2026-12-05T06:01:19+05:00",
                         "url": "https://docs.broadcom.com/doc/"
                         "vmw-vcp-dcv-8-exam-guide"}},
            {"id": "fact-official_name",
             "text": "VMware vSphere 8.x Professional",
             "receipt": {"date_karachi": "2026-12-05T06:01:19+05:00",
                         "url": "https://docs.broadcom.com/doc/"
                         "vmw-vcp-dcv-8-exam-guide"}},
            {"id": "fact-related_certification",
             "text": "VMware Certified Professional - Data Center "
                     "Virtualization 2024",
             "receipt": {"date_karachi": "2026-12-05T06:01:19+05:00",
                         "url": "https://docs.broadcom.com/doc/"
                         "vmw-vcp-dcv-8-exam-guide"}},
            {"id": "fact-skills_measured_or_version_date",
             "text": "Exam Details (Last Updated: 1/25/2024)",
             "receipt": {"date_karachi": "2026-12-05T06:05:52+05:00",
                         "url": "https://docs.broadcom.com/doc/"
                         "vmw-vcp-dcv-8-exam-guide"}},
            {"id": "fact-duration",
             "text": "Candidates are given an exam time of 135 minutes.",
             "receipt": {"date_karachi": "2026-12-05T06:05:51+05:00",
                         "url": "https://docs.broadcom.com/doc/"
                         "vmw-vcp-dcv-8-exam-guide"}},
            {"id": "fact-question_count_or_official_range",
             "text": "70-item exam",
             "receipt": {"date_karachi": "2026-12-05T06:01:19+05:00",
                         "url": "https://docs.broadcom.com/doc/"
                         "vmw-vcp-dcv-8-exam-guide"}},
            {"id": "fact-passing_score",
             "text": "passing score of 300 using a scaled method",
             "receipt": {"date_karachi": "2026-12-05T06:01:19+05:00",
                         "url": "https://docs.broadcom.com/doc/"
                         "vmw-vcp-dcv-8-exam-guide"}},
        ]}
        vendor_map = {"vmware": {
            "display_name": "VMware",
            "source_url": "https://docs.broadcom.com/doc/"
                          "vmw-vcp-dcv-8-exam-guide",
            "source_note": "Official Broadcom exam guide."}}
        header, notes = tool.build_header_from_facts(
            facts, "vmware", vendor_map, "REV. 12/2023")
        self.assertEqual(header["vendor"],
                         {"slug": "vmware", "name": "VMware"})
        self.assertEqual(header["certification"]["name"],
                         "VMware Certified Professional - Data Center "
                         "Virtualization 2024")
        self.assertEqual(header["certification"]["code"], "2V0-21.23")
        self.assertEqual(header["exam"]["name"],
                         "VMware vSphere 8.x Professional")
        self.assertEqual(header["exam"]["slug"], "2v0-21-23")
        self.assertEqual(header["exam"]["facts"], {
            "duration_minutes": 135,
            "official_question_count": 70,
            "passing_score": 300,
            "source_url": "https://docs.broadcom.com/doc/"
                          "vmw-vcp-dcv-8-exam-guide",
            "verified_at": "2026-12-05"})
        self.assertEqual(header["version"], {
            "version_code": "REV. 12/2023",
            "effective_date": "2024-01-25",
            "source_url": "https://docs.broadcom.com/doc/"
                          "vmw-vcp-dcv-8-exam-guide"})
        self.assertTrue(any("exam code" in note for note in notes))
        # A slug with no map entry holds, never guessed.
        with self.assertRaises(ValueError) as caught:
            tool.build_header_from_facts(
                facts, "no-such-vendor", vendor_map, "REV. 12/2023")
        self.assertIn("vendor_display_name_missing",
                      str(caught.exception))

    def test_blocked_without_official_weights(self):
        template, report = build(
            [site_question("q001")],
            {"q001": explanation_record("q001")},
            references_for("q001"),
            weights={})
        self.assertIsNone(template)
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["reason"],
                         "missing_official_domain_weights")
        self.assertEqual(report["included_count"], 1)
        self.assertEqual(report["left_out_count"], 0)
        self.assertEqual(report["blocked_sections"], [
            {"number": 1, "name": "Synthetic Domain", "weight": None}])
        # No weight value (including 0) anywhere in the report:
        # no weight_percentage key, and every blocked section
        # carries weight null, not a number.
        blob = json.dumps(report)
        self.assertNotIn("weight_percentage", blob)
        self.assertTrue(all(s["weight"] is None
                            for s in report["blocked_sections"]))

    def test_blocked_with_partial_weights(self):
        template, report = build(
            [site_question("q001"),
             site_question("q002", domain="Synthetic Domain Two")],
            {"q001": explanation_record("q001"),
             "q002": explanation_record("q002")},
            references_for("q001", "q002"),
            weights={"Synthetic Domain": 60})
        self.assertIsNone(template)
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["included_count"], 2)
        self.assertEqual(
            [s["name"] for s in report["blocked_sections"]],
            ["Synthetic Domain Two"])

    def test_weights_never_defaulted(self):
        for weights in ({}, {"Synthetic Domain": "sixty"}):
            template, report = build(
                [site_question("q001")],
                {"q001": explanation_record("q001")},
                references_for("q001"),
                weights=weights)
            self.assertIsNone(template)
            self.assertEqual(report["status"], "blocked")


# ---- Run H stored inputs (skipped when not present) ----

def _find_projects() -> Path:
    """The certpassly projects dir holding order022 Run H inputs.

    The skill normally lives at
    ~/workspace/projects/certpassly/certpassly-exam-skill, so the
    inputs are two levels up plus order022. A scratch copy
    elsewhere (for example the 0.2.68 fail-proof copy in /tmp)
    falls back to the home workspace path.
    """
    for ancestor in ROOT.parents:
        cand = ancestor / "order022" / "runh"
        if cand.is_dir():
            return ancestor
    return Path.home() / "workspace" / "projects" / "certpassly"


PROJECTS = _find_projects()
RUNH_DIR = PROJECTS / "order022" / "runh"
RAW_EXAM_DIR = (PROJECTS / "order022" / "repro" / "rawdir"
                / "exams" / "2V0-21.23")
DOMAINS_FILE = (PROJECTS / "order021" / "x1" / "rawdir" / "docs"
                / "musi" / "domains" / "2V0-21.23.json")
RUNH_AVAILABLE = (
    (RUNH_DIR / "2V0-21.23.site-format.v2.json").is_file()
    and (RAW_EXAM_DIR / "research" / "references-verified.json").is_file()
    and (RAW_EXAM_DIR / "authoring" / "explanations").is_dir()
    and (RAW_EXAM_DIR / "research" / "facts.json").is_file()
    and (RUNH_DIR / "phase-reports" / "domain-mapping.json").is_file()
    and DOMAINS_FILE.is_file()
)

# SYNTHETIC weights, labelled as such: no official domain weight
# exists for 2V0-21.23 (Z1 design section 9). These numbers exist
# only to prove the shape logic end to end; they are NOT official
# and must never be presented as official.
SYNTHETIC_WEIGHTS = {
    "Architecture and Technologies": 20,
    "VMware Products and Solutions": 10,
    "Installing, Configuring, and Setup": 30,
    "Performance-tuning, Optimization, and Upgrades": 20,
    "Troubleshooting and Repairing": 10,
    "Administrative and Operational Tasks": 10,
}

EXPECTED_LEFT_OUT = {
    "2V0-21.23-q008": "lane_b_image_based_choice",
    "2V0-21.23-q029": "lane_b_image_based_choice",
    "2V0-21.23-q033": "missing explanation",
    "2V0-21.23-q080": "missing explanation",
    "2V0-21.23-q092": "missing explanation",
    "2V0-21.23-q097": "lane_b_image_based_choice",
    "2V0-21.23-q098": "lane_b_image_based_choice",
    "2V0-21.23-q099": "lane_b_image_based_choice",
    "2V0-21.23-q100": "lane_b_image_based_choice",
    "2V0-21.23-q101": "lane_b_image_based_choice",
    "2V0-21.23-q102": "missing explanation",
    "2V0-21.23-q107": "lane_b_image_based_choice",
}


def _load_json(path: Path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _run_h_build(weights):
    """Run the fixed builder on the stored Run H inputs."""
    site_data = _load_json(
        RUNH_DIR / "2V0-21.23.site-format.v2.json")
    facts = _load_json(RAW_EXAM_DIR / "research" / "facts.json")
    vendor_map = {"vmware": {
        "display_name": "VMware",
        "source_url": "https://docs.broadcom.com/doc/"
                      "vmw-vcp-dcv-8-exam-guide",
        "source_note": "Z2 config map entry for vmware."}}
    header, _notes = tool.build_header_from_facts(
        facts, "vmware", vendor_map, "REV. 12/2023")
    explanations = {}
    for path in sorted(
            (RAW_EXAM_DIR / "authoring" / "explanations").glob("*.json")):
        record = _load_json(path)
        explanations[str(record.get("question_key") or path.stem)] = record
    references = _load_json(
        RAW_EXAM_DIR / "research" / "references-verified.json")
    topics = _load_json(
        RAW_EXAM_DIR / "research" / "topics-2V0-21.23.json")
    domain_map = _load_json(
        RUNH_DIR / "phase-reports" / "domain-mapping.json")
    domains_data = _load_json(DOMAINS_FILE)
    receipt_titles = tool._load_receipt_titles(
        RAW_EXAM_DIR / "review" / "receipts")
    return tool.build_template_v1(
        site_data, explanations, references, header, topics,
        {"image_based_choice": "lane_b_image_based_choice"},
        weights, receipt_titles, domain_map,
        tool._domain_numbers_from_domains_file(domains_data))


@unittest.skipUnless(RUNH_AVAILABLE, "Run H stored inputs not present")
class RunHInputsTests(unittest.TestCase):
    def test_run_h_inputs_shape_with_synthetic_weights(self):
        # Acceptance (a) with SYNTHETIC weights only: 95 included,
        # 12 left out, exactly the Run H keys and reasons.
        template, report = _run_h_build(SYNTHETIC_WEIGHTS)
        self.assertEqual(validate_template_shape(template), [])
        self.assertEqual(report["status"], "built")
        self.assertEqual(report["included_count"], 95)
        self.assertEqual(report["left_out_count"], 12)
        self.assertEqual(
            {e["key"]: e["reason"] for e in report["left_out"]},
            EXPECTED_LEFT_OUT)
        types = {}
        for question in template["questions"]:
            types[question["type"]] = types.get(question["type"], 0) + 1
        self.assertEqual(types, {"single_choice": 61,
                                 "multiple_select": 34})
        # Sections in ascending guide number order, D3 omitted.
        self.assertEqual(
            [(s["number"], s["name"]) for s in template["sections"]],
            [(1, "Architecture and Technologies"),
             (2, "VMware Products and Solutions"),
             (4, "Installing, Configuring, and Setup"),
             (5, "Performance-tuning, Optimization, and Upgrades"),
             (6, "Troubleshooting and Repairing"),
             (7, "Administrative and Operational Tasks")])
        # The official count is 70, never the bank size 107.
        self.assertEqual(
            template["exam"]["facts"]["official_question_count"], 70)

    def test_section_names_equal_v2_domains(self):
        # Acceptance (d), checked on all 95.
        template, report = _run_h_build(SYNTHETIC_WEIGHTS)
        site_data = _load_json(
            RUNH_DIR / "2V0-21.23.site-format.v2.json")
        domains = {q["question_key"]: q.get("domain")
                   for q in site_data["questions"]}
        section_names = {s["name"] for s in template["sections"]}
        self.assertEqual(section_names, set(domains.values()))
        for question in template["questions"]:
            self.assertEqual(question["topic"],
                             domains[question["key"]])
        # q110 explicitly: its explanation record topic is stale
        # ("Administrative and Operational Tasks"); the builder
        # must use its mapped domain.
        q110 = [q for q in template["questions"]
                if q["key"] == "2V0-21.23-q110"][0]
        self.assertEqual(
            q110["topic"],
            "Performance-tuning, Optimization, and Upgrades")
        self.assertIn(
            {"key": "2V0-21.23-q110",
             "domain": "Performance-tuning, Optimization, and "
                       "Upgrades",
             "source": "explanation_record",
             "topic": "Administrative and Operational Tasks"},
            report["topic_disagreements"])

    def test_is_correct_matches_answer_key(self):
        # Acceptance (e), checked on all 95.
        template, report = _run_h_build(SYNTHETIC_WEIGHTS)
        site_data = _load_json(
            RUNH_DIR / "2V0-21.23.site-format.v2.json")
        answer_keys = {q["question_key"]: q["answer"]["answer_key"]
                       for q in site_data["questions"]}
        for question in template["questions"]:
            correct = [pos for pos, option
                       in enumerate(question["options"])
                       if option["is_correct"]]
            self.assertEqual(correct, answer_keys[question["key"]],
                             question["key"])

    def test_run_h_inputs_blocked_without_weights(self):
        # Acceptance (f): no official weight exists, so the real
        # Run H build is blocked with the reason and no file that
        # looks valid (template is None).
        template, report = _run_h_build({})
        self.assertIsNone(template)
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["reason"],
                         "missing_official_domain_weights")
        self.assertEqual(report["included_count"], 95)
        self.assertEqual(report["left_out_count"], 12)
        self.assertEqual(
            {e["key"]: e["reason"] for e in report["left_out"]},
            EXPECTED_LEFT_OUT)
        self.assertEqual(len(report["blocked_sections"]), 6)
        self.assertEqual(
            {s["name"] for s in report["blocked_sections"]},
            set(SYNTHETIC_WEIGHTS))
        self.assertTrue(all(s["weight"] is None
                            for s in report["blocked_sections"]))
        blob = json.dumps(report)
        self.assertNotIn("weight_percentage", blob)


if __name__ == "__main__":
    unittest.main()
