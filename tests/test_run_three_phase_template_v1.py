#!/usr/bin/env python3
"""ORDER-021 X4: the Template v1 build with the topics sidecar
merge runs inside the pipeline (run_three_phase.py).

Covers: the pipeline step writes the Template v1 file and the
left-out file under the run dir; the sidecar difficulty applies
inside the pipeline (a sidecar difficulty moves an owner-like
item from "missing or invalid difficulty" to "missing
explanation"); image_based_choice items are held with reason
lane_b_image_based_choice; the step is skipped cleanly when the
inputs are absent; a build failure is reported, not fatal.
ORDER-022 Z1: the header comes from the facts file, the manifest
vendor_slug and the vendor display name map, never from the site
file; topic is the mapped domain. Also covers the builder
--lane-b opt-in, which renames the hold reason for a non-Lane-A
type without admitting it to Lane A. The builder default is
unchanged: without --lane-b an image_based_choice item still
reads "type not in Lane A" (see test_template_v1.py).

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
SCRIPT = ROOT / "scripts" / "build_template_v1.py"

spec = importlib.util.spec_from_file_location("build_template_v1", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

R3P_SCRIPT = ROOT / "scripts" / "run_three_phase.py"
r3p_spec = importlib.util.spec_from_file_location(
    "run_three_phase", R3P_SCRIPT)
r3p = importlib.util.module_from_spec(r3p_spec)
r3p_spec.loader.exec_module(r3p)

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


def site_question(key, qtype="single_choice",
                  topic="Synthetic Topic", difficulty="medium"):
    question = {
        "question_key": key,
        "version": 1,
        "type": qtype,
        "domain": "Synthetic Domain",
        "learner": {"stem": rich(
            "Which mode does a new synthetic widget start in?"),
                    "choices": [rich("Mode one"), rich("Mode two"),
                                rich("Mode three")]},
        "answer": {"answer_key": [0, 1] if qtype == "multiple_select"
                   else [0]},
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


def explanation_record(key):
    return {"question_key": key, "explanation": GOOD_EXPLANATION,
            "rationales": {"A": GOOD_RATIONALE, "B": GOOD_RATIONALE,
                           "C": GOOD_RATIONALE}}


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


def build(questions, explanations, references, topics=None,
          lane_b_reasons=None):
    return tool.build_template_v1(
        site_file(questions), explanations, references, METADATA,
        topics, lane_b_reasons, weights=WEIGHTS)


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


class LaneBReasonTests(unittest.TestCase):
    def test_lane_b_reason_for_image_based_choice(self):
        template, report = build(
            [site_question("q001"),
             site_question("q002", "image_based_choice")],
            {"q001": explanation_record("q001"),
             "q002": explanation_record("q002")},
            references_for("q001", "q002"),
            lane_b_reasons={
                "image_based_choice": "lane_b_image_based_choice"})
        self.assertEqual(included_keys(template), ["q001"])
        self.assertEqual(left_out_map(report),
                         {"q002": "lane_b_image_based_choice"})

    def test_default_reason_unchanged_without_lane_b(self):
        template, report = build(
            [site_question("q001", "image_based_choice")],
            {"q001": explanation_record("q001")},
            references_for("q001"))
        self.assertEqual(included_keys(template), [])
        self.assertEqual(left_out_map(report),
                         {"q001": "type not in Lane A"})

    def test_lane_b_mapping_never_admits_a_lane_a_type(self):
        template, report = build(
            [site_question("q001", "single_choice")],
            {"q001": explanation_record("q001")},
            references_for("q001"),
            lane_b_reasons={"single_choice": "lane_b_single_choice"})
        self.assertEqual(included_keys(template), ["q001"])
        self.assertEqual(report["left_out"], [])

    def test_cli_lane_b_flag_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            site_path = base / "SYN-T1.site-format.v2.json"
            site_path.write_text(json.dumps(site_file([
                site_question("q001"),
                site_question("q002", "image_based_choice"),
            ]), indent=2), encoding="utf-8")
            expl_dir = base / "explanations"
            expl_dir.mkdir()
            for key in ("q001", "q002"):
                (expl_dir / f"{key}.json").write_text(
                    json.dumps(explanation_record(key), indent=2),
                    encoding="utf-8")
            refs_path = base / "references.json"
            refs_path.write_text(
                json.dumps(references_for("q001", "q002"), indent=2),
                encoding="utf-8")
            out_path = base / "SYN-T1.template-v1.json"
            left_out_path = base / "SYN-T1.template-v1.left-out.json"
            rc = tool.main([
                "--site-file", str(site_path),
                "--explanations-dir", str(expl_dir),
                "--references", str(refs_path),
                "--header", str(header_file(base)),
                "--weights", str(weights_file(base)),
                "--output", str(out_path),
                "--left-out", str(left_out_path),
                "--lane-b",
                "image_based_choice=lane_b_image_based_choice",
            ])
            self.assertEqual(rc, 0)
            template = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(included_keys(template), ["q001"])
            report = json.loads(left_out_path.read_text(encoding="utf-8"))
            self.assertEqual(left_out_map(report),
                             {"q002": "lane_b_image_based_choice"})

    def test_cli_lane_b_flag_bad_value_exits_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            rc = tool.main([
                "--site-file", str(base / "missing.json"),
                "--explanations-dir", str(base),
                "--references", str(base / "missing.json"),
                "--header", str(header_file(base)),
                "--output", str(base / "out.json"),
                "--lane-b", "image_based_choice",
            ])
            self.assertEqual(rc, 2)


FAKE_PIPELINE = """import json, sys
from pathlib import Path
argv = sys.argv[1:]
root = Path(argv[argv.index('--root') + 1])
exam = argv[argv.index('--exam') + 1]
out = root / 'out' / exam
out.mkdir(parents=True, exist_ok=True)

def rich(text):
    return [{'type': 'paragraph', 'content': [{'text': text}]}]

def question(key, qtype, topic=None, difficulty=None):
    q = {'question_key': key, 'version': 1, 'type': qtype,
         'domain': 'Synthetic Domain',
         'learner': {'stem': rich('Which mode does a new synthetic widget start in?'),
                     'choices': [rich('Mode one'), rich('Mode two'), rich('Mode three')]},
         'answer': {'answer_key': [0, 1] if qtype == 'multiple_select' else [0],
                    'status': 'owner_key'}}
    if topic is not None:
        q['topic'] = topic
    if difficulty is not None:
        q['difficulty'] = difficulty
    return q

site = {'exam': {'vendor': 'Test Vendor', 'certification': 'Test Certification',
                 'exam_code': exam, 'name': exam, 'question_count': 4},
        'questions': [
            question(exam + '-q001', 'single_choice'),
            question(exam + '-q002', 'single_choice'),
            question(exam + '-q003', 'image_based_choice'),
            question(exam + '-q004', 'multiple_select', 'Own Topic', 'easy'),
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


class TemplateV1PipelineTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.ws = self.base / "ws"
        self.ws.mkdir(parents=True)
        (self.ws / "domains.json").write_text(json.dumps({
            "domains": [{"name": "Synthetic Domain"}]}),
            encoding="utf-8")
        self.upstream = self.base / "upstream"
        (self.upstream / "scripts").mkdir(parents=True)
        (self.upstream / "scripts" / "run_pipeline.py").write_text(
            FAKE_PIPELINE, encoding="utf-8")
        self.raw = _make_raw_exam(self.base, "TEST-T1")

    def tearDown(self):
        self.tmp.cleanup()

    def _add_template_inputs(self, references_ok=True):
        # Reviewed domain rows, so the domain mapper writes the
        # domain back into the site file instead of leaving it
        # unmapped (the mapper only assigns domains from reviewed
        # rows; without rows every question loses its domain and
        # the Template v1 build leaves it out "missing domain").
        review_dir = self.ws / "review"
        review_dir.mkdir(parents=True, exist_ok=True)
        (review_dir / "domain-mapping.json").write_text(json.dumps([
            {"question_key": "TEST-T1-q001",
             "domain": "Synthetic Domain"},
            {"question_key": "TEST-T1-q002",
             "domain": "Synthetic Domain"},
            {"question_key": "TEST-T1-q003",
             "domain": "Synthetic Domain"},
            {"question_key": "TEST-T1-q004",
             "domain": "Synthetic Domain"},
        ], indent=2), encoding="utf-8")
        expl_dir = self.raw / "authoring" / "explanations"
        expl_dir.mkdir(parents=True)
        for key in ("TEST-T1-q001", "TEST-T1-q004"):
            (expl_dir / (key + ".json")).write_text(json.dumps({
                "question_key": key,
                "explanation": GOOD_EXPLANATION,
                "rationales": {"A": GOOD_RATIONALE,
                               "B": GOOD_RATIONALE,
                               "C": GOOD_RATIONALE},
            }, indent=2), encoding="utf-8")
        research = self.raw / "research"
        research.mkdir(parents=True)
        refs = research / "references-verified.json"
        if references_ok:
            refs.write_text(json.dumps({
                key: [{"url": REF_URL, "verified_at": "2026-12-01",
                       "title": "Synthetic Widget Guide"}]
                for key in ("TEST-T1-q001", "TEST-T1-q002",
                            "TEST-T1-q003", "TEST-T1-q004")},
                indent=2), encoding="utf-8")
        else:
            refs.write_text("not json at all", encoding="utf-8")
        (research / "topics-TEST-T1.json").write_text(json.dumps({
            "exam": "TEST-T1",
            "topics": {
                "TEST-T1-q001": {
                    "question_key": "TEST-T1-q001",
                    "topic": "Sidecar Topic", "difficulty": "hard"},
                "TEST-T1-q002": {
                    "question_key": "TEST-T1-q002",
                    "topic": "Sidecar Topic", "difficulty": "hard"},
            }}, indent=2), encoding="utf-8")
        # ORDER-022 Z1 header inputs: official facts, the vendor
        # map (manifest slug "example" maps to "Test Vendor"),
        # and synthetic weights for the one synthetic domain.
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
        self.weights = self.base / "weights.json"
        self.weights.write_text(
            json.dumps({"Synthetic Domain": 100}), encoding="utf-8")

    def _run(self, *extra):
        env = dict(os.environ)
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        args = [sys.executable, str(ROOT / "scripts" / "run_three_phase.py"),
                "--exam", "TEST-T1", "--workspace", str(self.ws),
                "--upstream", str(self.upstream),
                "--raw-dir", str(self.raw)]
        if hasattr(self, "vendor_map"):
            args += ["--template-vendor-map", str(self.vendor_map),
                     "--template-weights", str(self.weights),
                     "--template-version-code", "REV. 1/2026"]
        args += list(extra)
        return subprocess.run(args, capture_output=True, text=True,
                              env=env)

    def _run_no_raw_dir(self):
        env = dict(os.environ)
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "run_three_phase.py"),
             "--exam", "TEST-T1", "--workspace", str(self.ws),
             "--upstream", str(self.upstream)],
            capture_output=True, text=True, env=env)

    def _out(self):
        return self.ws / "out" / "TEST-T1"

    def _summary(self):
        return json.loads(
            (self._out() / "phase-reports" / "public-summary.json")
            .read_text(encoding="utf-8"))

    def test_template_v1_runs_inside_pipeline(self):
        self._add_template_inputs()
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        template_path = self._out() / "TEST-T1.template-v1.json"
        left_out_path = self._out() / "TEST-T1.template-v1.left-out.json"
        self.assertTrue(template_path.is_file())
        self.assertTrue(left_out_path.is_file())
        template = json.loads(template_path.read_text(encoding="utf-8"))
        # ORDER-022 Z1: the header comes from the facts file, the
        # manifest slug and the vendor map, never from the site
        # file (which reads vendor "Test Vendor" by luck here,
        # but certification and name as the bare exam code).
        self.assertEqual(template["vendor"],
                         {"slug": "example", "name": "Test Vendor"})
        self.assertEqual(template["certification"],
                         {"name": "Test Certification",
                          "code": "TEST-T1", "level": "professional"})
        self.assertEqual(template["exam"]["code"], "TEST-T1")
        self.assertEqual(template["exam"]["name"], "Test Exam")
        self.assertEqual(template["exam"]["slug"], "test-t1")
        self.assertEqual(template["version"]["version_code"],
                         "REV. 1/2026")
        self.assertEqual(template["version"]["effective_date"],
                         "2026-01-15")
        self.assertEqual(included_keys(template),
                         ["TEST-T1-q001", "TEST-T1-q004"])
        # The sidecar difficulty applies inside the pipeline:
        # q001 has no difficulty anywhere except the sidecar, and
        # it is included carrying it. Its topic is the mapped
        # domain, not the sidecar topic.
        q001 = included_question(template, "TEST-T1-q001")
        self.assertEqual(q001["topic"], "Synthetic Domain")
        self.assertEqual(q001["difficulty"], "hard")
        report = json.loads(left_out_path.read_text(encoding="utf-8"))
        self.assertEqual(
            report.get("topic_disagreements"),
            [{"key": "TEST-T1-q001",
              "domain": "Synthetic Domain",
              "source": "topics_sidecar", "topic": "Sidecar Topic"},
             {"key": "TEST-T1-q002",
              "domain": "Synthetic Domain",
              "source": "topics_sidecar", "topic": "Sidecar Topic"}])
        self.assertEqual(report["included_count"], 2)
        self.assertEqual(report["left_out_count"], 2)
        # q002 has a sidecar topic but no explanation record, so
        # it reads "missing explanation", not "missing topic".
        # q003 is image_based_choice, held with the ruled reason.
        self.assertEqual(left_out_map(report), {
            "TEST-T1-q002": "missing explanation",
            "TEST-T1-q003": "lane_b_image_based_choice",
        })
        summary = self._summary()
        self.assertEqual(summary["template_v1"]["status"], "built")
        self.assertEqual(summary["template_v1"]["included_count"], 2)
        self.assertEqual(summary["template_v1"]["left_out_count"], 2)
        self.assertIn("template_v1 built: 2 included, 2 left out",
                      r.stdout)

    def test_template_v1_skipped_without_inputs(self):
        r = self._run_no_raw_dir()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(
            (self._out() / "TEST-T1.template-v1.json").is_file())
        self.assertFalse(
            (self._out() / "TEST-T1.template-v1.left-out.json")
            .is_file())
        summary = self._summary()
        self.assertEqual(summary["template_v1"]["status"], "skipped")

    def test_template_v1_failure_does_not_fail_run(self):
        self._add_template_inputs(references_ok=False)
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        summary = self._summary()
        self.assertEqual(summary["template_v1"]["status"], "failed")
        self.assertIn("template_v1", summary)


class PublishReadySidecarsFoldTests(unittest.TestCase):
    """ORDER-021 fold: a corrupt sidecar must not fail the run.

    _publish_ready_sidecars passes a sidecar to
    check_publish_ready.py only when it parses as JSON. The
    checker treats an explicitly passed sidecar as required and
    exits 1 on invalid JSON, so passing a corrupt file would
    fail the whole run at the publish-ready step, while the same
    corrupt file only fails the Template v1 build (reported, not
    fatal). A corrupt committed sidecar is a data problem, not a
    builder fault, so it must not stop the build.
    """

    def test_invalid_references_sidecar_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            exam_dir = base / "exams" / "TEST-T1"
            research = exam_dir / "research"
            research.mkdir(parents=True)
            (research / "references-verified.json").write_text(
                "not json at all", encoding="utf-8")
            flags = r3p._publish_ready_sidecars(str(base), "TEST-T1")
            self.assertEqual(flags, [])

    def test_invalid_topics_sidecar_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            exam_dir = base / "exams" / "TEST-T1"
            research = exam_dir / "research"
            research.mkdir(parents=True)
            (research / "references-verified.json").write_text(
                json.dumps({"TEST-T1-q001": [{"url": "https://example.com/x",
                                              "verified_at": "2026-12-01"}]}),
                encoding="utf-8")
            (research / "topics-TEST-T1.json").write_text(
                "not json at all", encoding="utf-8")
            flags = r3p._publish_ready_sidecars(str(base), "TEST-T1")
            self.assertEqual(
                flags, ["--references",
                        str(research / "references-verified.json")])

    def test_valid_sidecars_are_passed(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            exam_dir = base / "exams" / "TEST-T1"
            research = exam_dir / "research"
            research.mkdir(parents=True)
            (research / "references-verified.json").write_text(
                json.dumps({"TEST-T1-q001": [{"url": "https://example.com/x",
                                              "verified_at": "2026-12-01"}]}),
                encoding="utf-8")
            (research / "topics-TEST-T1.json").write_text(
                json.dumps({"exam": "TEST-T1", "topics": {}}),
                encoding="utf-8")
            flags = r3p._publish_ready_sidecars(str(base), "TEST-T1")
            self.assertEqual(
                flags, ["--references",
                        str(research / "references-verified.json"),
                        "--topics",
                        str(research / "topics-TEST-T1.json")])


if __name__ == "__main__":
    unittest.main()
