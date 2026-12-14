#!/usr/bin/env python3
"""P21 runner wiring tests for run_three_phase.py (ORDER-023 addendum A2).

Covers: the Template v1 step derives weights from the research
domains file when no --template-weights file is given, writes the
derived weights file into the run folder, and records the weight
sources in the run summary; when no research domains file exists
either, the step is held with no_official_exam_guide and nothing
is invented. Also covers the domains-file default resolving from
the repo root (docs/musi/domains/<CODE>.json lives under docs/,
never under exams/) in both --raw-dir shapes.

All fixtures are synthetic; no real exam text.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

R3P_SCRIPT = ROOT / "scripts" / "run_three_phase.py"
r3p_spec = importlib.util.spec_from_file_location(
    "run_three_phase", R3P_SCRIPT)
r3p = importlib.util.module_from_spec(r3p_spec)
r3p_spec.loader.exec_module(r3p)

EXAM = "TEST-T1"
GUIDE_URL = "https://learn.synthetic.example/guide"
RECEIPT = "synthetic-guide-20261206"
GOOD_EXPLANATION = (
    "The synthetic widget starts in mode one because the guide "
    "says mode one is the default start mode for new widgets."
)
GOOD_RATIONALE = "This choice follows the synthetic guide rule."
REF_URL = "https://learn.synthetic.example/widget-guide"

FAKE_PIPELINE = """import json, sys
from pathlib import Path
argv = sys.argv[1:]
root = Path(argv[argv.index('--root') + 1])
exam = argv[argv.index('--exam') + 1]
out = root / 'out' / exam
out.mkdir(parents=True, exist_ok=True)

def rich(text):
    return [{'type': 'paragraph', 'content': [{'text': text}]}]

def question(key, domain):
    return {'question_key': key, 'version': 1, 'type': 'single_choice',
            'domain': domain, 'difficulty': 'medium',
            'learner': {'stem': rich('Which mode does a new synthetic widget start in?'),
                        'choices': [rich('Mode one'), rich('Mode two'), rich('Mode three')]},
            'answer': {'answer_key': [0], 'status': 'owner_key'}}

site = {'exam': {'vendor': 'Test Vendor', 'certification': 'Test Certification',
                 'exam_code': exam, 'name': exam, 'question_count': 3},
        'questions': [
            question(exam + '-q001', 'Alpha Domain'),
            question(exam + '-q002', 'Beta Domain'),
            question(exam + '-q003', 'Gamma Domain'),
        ]}
(out / (exam + '.site-format.v2.json')).write_text(json.dumps(site, indent=2), encoding='utf-8')
(out / 'validate-site.json').write_text(json.dumps({
    'exam': exam, 'pass': True, 'questions': len(site['questions']),
    'failures': [], 'held': [], 'import_ready': None}), encoding='utf-8')
"""


def _make_raw_exam(base: Path, exam: str) -> Path:
    """Synthetic raw-exam folder: the raw dir IS the exam folder
    (raw/exams/<CODE>), the shape the public runner passes."""
    exam_dir = base / "raw" / "exams" / exam
    (exam_dir / "source").mkdir(parents=True)
    blob = b"%PDF-1.4 synthetic fixture " + (b"x" * 500)
    (exam_dir / "source" / (exam + ".pdf")).write_bytes(blob)
    (exam_dir / "manifest.json").write_text(json.dumps({
        "exam_code": exam,
        "vendor_slug": "example",
        "owner_rights_statement": "The owner affirmed permission.",
    }), encoding="utf-8")
    return exam_dir


def _objective(number, testable=True, subs=None):
    entry = {"number": number, "text": "Synthetic objective."}
    if not testable:
        entry["testable"] = False
    if subs:
        entry["sub_objectives"] = subs
    return entry


class DefaultsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.exam_dir = _make_raw_exam(self.base, EXAM)

    def tearDown(self):
        self.tmp.cleanup()

    def test_domains_default_resolves_from_repo_root(self):
        # The domains file lives under docs/ at the repo root.
        dom = self.base / "raw" / "docs" / "musi" / "domains"
        dom.mkdir(parents=True)
        (dom / (EXAM + ".json")).write_text(json.dumps({
            "domains": [{"domain_key": "D1",
                         "domain_name": "Alpha Domain",
                         "weight": None}]}), encoding="utf-8")
        # Exam-folder shape, the shape the public runner passes.
        self.assertEqual(
            r3p._default_template_v1_domains(self.exam_dir, EXAM),
            dom / (EXAM + ".json"))
        # Repo-root shape.
        self.assertEqual(
            r3p._default_template_v1_domains(self.base / "raw", EXAM),
            dom / (EXAM + ".json"))
        # Absent: no default.
        (dom / (EXAM + ".json")).unlink()
        self.assertIsNone(
            r3p._default_template_v1_domains(self.exam_dir, EXAM))

    def test_research_domains_default_resolves(self):
        research = self.exam_dir / "research"
        research.mkdir(parents=True)
        (research / "domains.json").write_text(json.dumps({
            "exam": EXAM,
            "guide": {"source_url": GUIDE_URL, "receipt_id": RECEIPT},
            "domains": []}), encoding="utf-8")
        self.assertEqual(
            r3p._default_template_v1_research_domains(
                self.exam_dir, EXAM),
            research / "domains.json")
        self.assertEqual(
            r3p._default_template_v1_research_domains(
                self.base / "raw", EXAM),
            research / "domains.json")
        (research / "domains.json").unlink()
        self.assertIsNone(
            r3p._default_template_v1_research_domains(
                self.exam_dir, EXAM))


class DerivedWeightsPipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.ws = self.base / "ws"
        self.ws.mkdir(parents=True)
        self.upstream = self.base / "upstream"
        (self.upstream / "scripts").mkdir(parents=True)
        (self.upstream / "scripts" / "run_pipeline.py").write_text(
            FAKE_PIPELINE, encoding="utf-8")
        self.raw = _make_raw_exam(self.base, EXAM)

    def tearDown(self):
        self.tmp.cleanup()

    def _add_inputs(self, with_research_domains=True):
        # Reviewed domain rows, so the domain mapper writes the
        # domain back into the site file.
        review_dir = self.ws / "review"
        review_dir.mkdir(parents=True, exist_ok=True)
        (review_dir / "domain-mapping.json").write_text(json.dumps([
            {"question_key": EXAM + "-q001", "domain": "Alpha Domain"},
            {"question_key": EXAM + "-q002", "domain": "Beta Domain"},
            {"question_key": EXAM + "-q003", "domain": "Gamma Domain"},
        ], indent=2), encoding="utf-8")
        expl_dir = self.raw / "authoring" / "explanations"
        expl_dir.mkdir(parents=True)
        for key in (EXAM + "-q001", EXAM + "-q002", EXAM + "-q003"):
            (expl_dir / (key + ".json")).write_text(json.dumps({
                "question_key": key,
                "explanation": GOOD_EXPLANATION,
                "rationales": {"A": GOOD_RATIONALE,
                               "B": GOOD_RATIONALE,
                               "C": GOOD_RATIONALE},
            }, indent=2), encoding="utf-8")
        research = self.raw / "research"
        research.mkdir(parents=True)
        (research / "references-verified.json").write_text(json.dumps({
            key: [{"url": REF_URL, "verified_at": "2026-12-01",
                   "title": "Synthetic Widget Guide"}]
            for key in (EXAM + "-q001", EXAM + "-q002",
                        EXAM + "-q003")}, indent=2), encoding="utf-8")
        # The committed domains file at the repo root, so
        # prepare_exam_workspace copies it to <workspace>/domains.json.
        dom = self.base / "raw" / "docs" / "musi" / "domains"
        dom.mkdir(parents=True)
        (dom / (EXAM + ".json")).write_text(json.dumps({
            "domains": [
                {"domain_key": "D1", "domain_name": "Alpha Domain",
                 "weight": None},
                {"domain_key": "D2", "domain_name": "Beta Domain",
                 "weight": None},
                {"domain_key": "D3", "domain_name": "Gamma Domain",
                 "weight": None},
            ]}), encoding="utf-8")
        if with_research_domains:
            # Alpha 2, Beta 1, Gamma 0 testable leaves, total 3,
            # so the derived weights are 67, 33, 0.
            (research / "domains.json").write_text(json.dumps({
                "exam": EXAM,
                "guide": {"source_url": GUIDE_URL,
                          "receipt_id": RECEIPT,
                          "version": "REV. 1/2026"},
                "domains": [
                    {"domain_key": "D1", "domain_name": "Alpha Domain",
                     "weight": None,
                     "objectives": [
                         _objective("1.1"),
                         _objective("1.2")]},
                    {"domain_key": "D2", "domain_name": "Beta Domain",
                     "weight": None,
                     "objectives": [_objective("2.1")]},
                    {"domain_key": "D3", "domain_name": "Gamma Domain",
                     "weight": None,
                     "objectives": [
                         _objective("3.1", testable=False)]},
                ]}), encoding="utf-8")
        receipt = {"date_karachi": "2026-12-01T06:00:00+05:00",
                   "quote": "The Test Exam (TEST-T1) is a 50-item exam.",
                   "sha256": "0" * 64,
                   "url": "https://learn.synthetic.example/guide"}
        facts = {"facts": [
            {"id": "fact-code", "text": "TEST-T1",
             "receipt": receipt},
            {"id": "fact-official_name", "text": "Test Exam",
             "receipt": receipt},
            {"id": "fact-related_certification",
             "text": "Test Certification", "receipt": receipt},
            {"id": "fact-skills_measured_or_version_date",
             "text": "Exam Details (Last Updated: 1/15/2026)",
             "receipt": receipt},
            {"id": "fact-duration",
             "text": "Candidates are given an exam time of 90 minutes.",
             "receipt": receipt},
            {"id": "fact-question_count_or_official_range",
             "text": "50-item exam", "receipt": receipt},
            {"id": "fact-passing_score",
             "text": "passing score of 300 using a scaled method",
             "receipt": receipt},
        ]}
        (research / "facts.json").write_text(
            json.dumps(facts, indent=2), encoding="utf-8")
        self.vendor_map = self.base / "vendor-map.json"
        self.vendor_map.write_text(json.dumps({
            "schema_version": 1,
            "vendors": {
                "example": {
                    "display_name": "Test Vendor",
                    "source_url": "https://learn.synthetic.example/",
                    "source_note": "Synthetic fixture."},
            }}), encoding="utf-8")

    def _run(self):
        env = dict(os.environ)
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "run_three_phase.py"),
             "--exam", EXAM, "--workspace", str(self.ws),
             "--upstream", str(self.upstream),
             "--raw-dir", str(self.raw),
             "--template-vendor-map", str(self.vendor_map),
             "--template-version-code", "REV. 1/2026"],
            capture_output=True, text=True, env=env)

    def _out(self):
        return self.ws / "out" / EXAM

    def _summary(self):
        return json.loads(
            (self._out() / "phase-reports" / "public-summary.json")
            .read_text(encoding="utf-8"))

    def test_pipeline_derives_weights_and_builds(self):
        self._add_inputs(with_research_domains=True)
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        template_path = self._out() / (EXAM + ".template-v1.json")
        self.assertTrue(template_path.is_file(), r.stdout + r.stderr)
        template = json.loads(
            template_path.read_text(encoding="utf-8"))
        sections = {s["name"]: s["weight_percentage"]
                    for s in template["sections"]}
        self.assertEqual(sections, {"Alpha Domain": 67,
                                    "Beta Domain": 33,
                                    "Gamma Domain": 0})
        self.assertEqual(sum(sections.values()), 100)
        numbers = {s["name"]: s["number"]
                   for s in template["sections"]}
        self.assertEqual(numbers, {"Alpha Domain": 1,
                                   "Beta Domain": 2,
                                   "Gamma Domain": 3})
        derived_path = self._out() / (EXAM + ".derived-weights.json")
        self.assertTrue(derived_path.is_file())
        derived = json.loads(derived_path.read_text(encoding="utf-8"))
        self.assertEqual(
            {name: entry["weight_percentage"]
             for name, entry in derived["weights"].items()},
            {"Alpha Domain": 67, "Beta Domain": 33,
             "Gamma Domain": 0})
        self.assertEqual(derived["total_testable_objectives"], 3)
        summary = self._summary()
        result = summary["template_v1"]
        self.assertEqual(result["status"], "built")
        self.assertEqual(result["included_count"], 3)
        self.assertEqual(result["weight_sources"],
                         ["derived_objective_count"])
        # ORDER-027 item 2: the public summary carries no paths;
        # the derived weights file itself is checked above.
        self.assertIsNone(result["weights_file"])

    def test_pipeline_without_guide_holds_no_official_exam_guide(self):
        self._add_inputs(with_research_domains=False)
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        template_path = self._out() / (EXAM + ".template-v1.json")
        self.assertFalse(template_path.is_file())
        self.assertFalse(
            (self._out() / (EXAM + ".derived-weights.json")).is_file())
        summary = self._summary()
        result = summary["template_v1"]
        self.assertEqual(result["status"], "held")
        self.assertEqual(result["reason"], "no_official_exam_guide")
        self.assertIsNone(result["output"])
        self.assertEqual(result["weight_sources"], [])


if __name__ == "__main__":
    unittest.main()
