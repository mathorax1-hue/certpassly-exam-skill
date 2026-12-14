#!/usr/bin/env python3
"""Runner tests for ORDER-025 item 3: P12 automatic import test and
P18 explanation style check (FULL-PLAN 21.2 and 21.8).

P12: every run runs the site template validate (G43) and the V2
dry-run import against a throwaway sandbox copy. A failure holds
that exam with its reasons and never stops other exams. A sandbox
that cannot be reached is recorded as not run, never as passed.
The tests use a fake "php" on PATH and a fake sandbox dir, so they
never touch production, port 8330, or MariaDB 3306/8332.

P18: explanations are style-checked in the runner; a style failure
holds the item with its reasons, never silently dropped and never
auto-fixed.

All fixtures are synthetic; no real exam text, no real answer keys,
no real receipts, no secrets.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FAKE_PIPELINE = """import json, sys
from pathlib import Path
argv = sys.argv[1:]
root = Path(argv[argv.index('--root') + 1])
exam = argv[argv.index('--exam') + 1]
out = root / 'out' / exam
out.mkdir(parents=True, exist_ok=True)

def rich(text):
    return [{'type': 'paragraph', 'content': [{'text': text}]}]

def question(key, qtype):
    return {'question_key': key, 'version': 1, 'type': qtype,
            'domain': 'Synthetic Domain',
            'learner': {'stem': rich('Which mode does a new synthetic widget start in?'),
                        'choices': [rich('Mode one'), rich('Mode two'), rich('Mode three')]},
            'answer': {'answer_key': [0], 'status': 'owner_key'}}

site = {'exam': {'vendor': 'Test Vendor', 'certification': 'Test Certification',
                 'exam_code': exam, 'name': exam, 'question_count': 2},
        'questions': [
            question(exam + '-q001', 'single_choice'),
            question(exam + '-q002', 'single_choice'),
        ]}
(out / (exam + '.site-format.v2.json')).write_text(json.dumps(site, indent=2), encoding='utf-8')
(out / 'validate-site.json').write_text(json.dumps({
    'exam': exam, 'pass': True, 'questions': len(site['questions']),
    'failures': [], 'held': [], 'import_ready': None}), encoding='utf-8')
"""

FAKE_PHP = """#!/usr/bin/env python3
\"\"\"Fake php for the P12 import-gate tests. Records every call,
writes a passing or failing import-gate report for the
site_import_gate.php call, and exits 0 for artisan commands.\"\"\"
import json
import os
import sys
from pathlib import Path

mode = os.environ.get("FAKE_PHP_MODE", "pass")
log = os.environ.get("FAKE_PHP_LOG", "")
argv = sys.argv[1:]
if log:
    with open(log, "a", encoding="utf-8") as fh:
        fh.write(json.dumps(argv) + "\\n")
# argv[0] is the script (site_import_gate.php or artisan); the rest
# are its flags.
if len(argv) >= 1 and argv[0].endswith("site_import_gate.php"):
    report = None
    for a in argv[1:]:
        if a.startswith("--report="):
            report = a.split("=", 1)[1]
    if mode == "pass":
        data = {"status": "passed", "exam_code": "TEST-P12",
                "created_count": 2, "draft_count": 0,
                "rejected_count": 0, "held_count": 0,
                "grading_samples": []}
    else:
        data = {"status": "rejected", "exam_code": "TEST-P12",
                "created_count": 0, "draft_count": 0,
                "rejected_count": 2, "held_count": 0,
                "failed_count": 0, "grading_samples": []}
    if report:
        Path(report).write_text(json.dumps(data), encoding="utf-8")
    sys.exit(0 if mode == "pass" else 2)
sys.exit(0)
"""

REF_URL = "https://learn.synthetic.example/widget-guide"

GOOD_BODY = (
    "Option A is right because mode one is the default start mode for "
    "new widgets. "
    "Option B is wrong because mode two is the saved mode, not the start mode. "
    "Option C is wrong because mode three is the test mode, not the start mode. "
    "\"A new widget starts in mode one.\""
)

BAD_BODY = (
    "Option A is the best answer and it is right because mode one is the "
    "default start mode for new widgets in a three-zone deployment and it "
    "manages every cluster in each zone without creating a separate widget "
    "for any single zone at all. "
    "Option B is wrong because mode two is the saved mode. "
    "Option C is wrong because mode three is the test mode."
)


def good_explanation(key: str) -> dict:
    return {
        "question_key": key,
        "body": GOOD_BODY,
        "receipt_id": "syn-p12-good-8-0",
        "difficulty": "medium",
        "official_quotes": ["A new widget starts in mode one."],
        "explanation": {
            "text": GOOD_BODY,
            "source_url": REF_URL,
            "correct_options": [
                {"label": "A", "text": "Mode one"}],
            "wrong_options": [
                {"label": "B", "text": "Mode two"},
                {"label": "C", "text": "Mode three"}],
        },
    }


def bad_explanation(key: str) -> dict:
    # No receipt, no quote, a banned template phrase, and a sentence
    # over 25 words.
    return {
        "question_key": key,
        "body": BAD_BODY,
        "difficulty": "medium",
        "explanation": {
            "text": BAD_BODY,
            "correct_options": [
                {"label": "A", "text": "Mode one"}],
            "wrong_options": [
                {"label": "B", "text": "Mode two"},
                {"label": "C", "text": "Mode three"}],
        },
    }


def _make_raw_exam(base: Path, exam: str) -> Path:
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


def _add_template_inputs(base: Path, raw: Path, exam: str,
                         explanations: dict[str, dict]) -> None:
    """Template v1 inputs so the runner builds Template v1: reviewed
    domain rows, authoring explanations, references, facts, the
    vendor map and synthetic weights."""
    review_dir = base / "ws" / "review"
    review_dir.mkdir(parents=True, exist_ok=True)
    (review_dir / "domain-mapping.json").write_text(json.dumps([
        {"question_key": exam + "-q001", "domain": "Synthetic Domain"},
        {"question_key": exam + "-q002", "domain": "Synthetic Domain"},
    ], indent=2), encoding="utf-8")
    expl_dir = raw / "authoring" / "explanations"
    expl_dir.mkdir(parents=True)
    for key, record in explanations.items():
        (expl_dir / (key + ".json")).write_text(
            json.dumps(record, indent=2), encoding="utf-8")
    research = raw / "research"
    research.mkdir(parents=True)
    (research / "references-verified.json").write_text(json.dumps({
        exam + "-q001": [{"url": REF_URL, "verified_at": "2026-12-01",
                          "title": "Synthetic Widget Guide"}],
        exam + "-q002": [{"url": REF_URL, "verified_at": "2026-12-01",
                          "title": "Synthetic Widget Guide"}],
    }, indent=2), encoding="utf-8")
    receipt = {"date_karachi": "2026-12-01T06:00:00+05:00",
               "quote": "The Test Exam (TEST-P12) is a 50-item exam.",
               "sha256": "0" * 64,
               "url": "https://learn.synthetic.example/guide"}
    facts = {"facts": [
        {"id": "fact-code", "text": "TEST-P12", "receipt": receipt},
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
    vendor_map = base / "vendor-map.json"
    vendor_map.write_text(json.dumps({
        "schema_version": 1,
        "vendors": {
            "example": {
                "display_name": "Test Vendor",
                "source_url": "https://learn.synthetic.example/",
                "source_note": "Synthetic fixture."},
        }}), encoding="utf-8")
    weights = base / "weights.json"
    weights.write_text(
        json.dumps({"Synthetic Domain": 100}), encoding="utf-8")


class ImportGateRunnerTests(unittest.TestCase):
    """P12: the import test runs in the runner, holds on failure,
    and records not run when the sandbox cannot be reached."""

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
        self.raw = _make_raw_exam(self.base, "TEST-P12")
        # Fake php on PATH and a fake sandbox dir with an artisan file.
        self.bin_dir = self.base / "bin"
        self.bin_dir.mkdir()
        php = self.bin_dir / "php"
        php.write_text(FAKE_PHP, encoding="utf-8")
        php.chmod(0o755)
        self.sandbox = self.base / "sandbox"
        self.sandbox.mkdir()
        (self.sandbox / "artisan").write_text("", encoding="utf-8")
        self.php_log = self.base / "php-calls.log"

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, *extra, exam="TEST-P12", php_mode=None):
        env = dict(os.environ)
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        env["PATH"] = str(self.bin_dir) + os.pathsep + env.get("PATH", "")
        env["FAKE_PHP_LOG"] = str(self.php_log)
        if php_mode is not None:
            env["FAKE_PHP_MODE"] = php_mode
        args = [sys.executable, str(ROOT / "scripts" / "run_three_phase.py"),
                "--exam", exam, "--workspace", str(self.ws),
                "--upstream", str(self.upstream),
                "--raw-dir", str(self.raw),
                "--template-vendor-map", str(self.base / "vendor-map.json"),
                "--template-weights", str(self.base / "weights.json"),
                "--template-version-code", "REV. 1/2026"]
        args += list(extra)
        return subprocess.run(args, capture_output=True, text=True, env=env)

    def _out(self, exam="TEST-P12"):
        return self.ws / "out" / exam

    def _reports(self, exam="TEST-P12"):
        return self._out(exam) / "phase-reports"

    def _summary(self, exam="TEST-P12"):
        return json.loads(
            (self._reports(exam) / "public-summary.json").read_text(
                encoding="utf-8"))

    def _import_gate(self, exam="TEST-P12"):
        return json.loads(
            (self._reports(exam) / "import-gate.json").read_text(
                encoding="utf-8"))

    def _good_explanations(self):
        return {
            "TEST-P12-q001": good_explanation("TEST-P12-q001"),
            "TEST-P12-q002": good_explanation("TEST-P12-q002"),
        }

    def test_no_sandbox_records_not_run(self):
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        gate = self._import_gate()
        self.assertEqual(gate["status"], "not_run")
        self.assertEqual(gate["reason"], "no_sandbox_configured")
        summary = self._summary()
        self.assertEqual(summary["import_gate"], "not_run")
        # Not run is not a failure: no import hold on the exam.
        self.assertFalse(any(
            h["stage"] == "import_gate" for h in summary["held_items"]))

    def test_missing_sandbox_records_not_run(self):
        r = self._run("--sandbox", str(self.base / "no-such-sandbox"))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        gate = self._import_gate()
        self.assertEqual(gate["status"], "not_run")
        self.assertIn("sandbox missing", gate["reason"])
        summary = self._summary()
        self.assertEqual(summary["import_gate"], "not_run")

    def test_passing_gate_is_accepted_and_runs_template_validate(self):
        _add_template_inputs(self.base, self.raw, "TEST-P12",
                             self._good_explanations())
        r = self._run("--sandbox", str(self.sandbox), php_mode="pass")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        gate = self._import_gate()
        self.assertEqual(gate["status"], "passed")
        self.assertEqual(gate["created_count"], 2)
        summary = self._summary()
        self.assertEqual(summary["import_gate"], "passed")
        self.assertEqual(summary["import_created"], 2)
        self.assertFalse(any(
            h["stage"] == "import_gate" for h in summary["held_items"]))
        # Template v1 was built, so the gate ran exam:template
        # validate (G43) alongside the V2 import.
        calls = [json.loads(line) for line in
                 self.php_log.read_text(encoding="utf-8").splitlines()]
        template_calls = [c for c in calls
                          if len(c) >= 4 and c[1] == "exam:template"
                          and c[2] == "validate"]
        self.assertEqual(len(template_calls), 1)
        self.assertTrue(any(
            a.startswith("--file=") and a.endswith(".template-v1.json")
            for a in template_calls[0]))
        # The Template v1 file the gate validated is the built one.
        self.assertTrue(
            (self._out() / "TEST-P12.template-v1.json").is_file())

    def test_failing_gate_holds_the_exam_and_the_run_continues(self):
        _add_template_inputs(self.base, self.raw, "TEST-P12",
                             self._good_explanations())
        r = self._run("--sandbox", str(self.sandbox), php_mode="fail")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        gate = self._import_gate()
        self.assertEqual(gate["status"], "rejected")
        summary = self._summary()
        holds = [h for h in summary["held_items"]
                 if h["stage"] == "import_gate"]
        self.assertEqual(len(holds), 1)
        self.assertEqual(holds[0]["id"], "TEST-P12")
        # ORDER-027 item 2: the public reason is the code only;
        # the rejected count lives in the import-gate report.
        self.assertEqual(holds[0]["reason"], "import_gate_failed")

    def test_failing_gate_leaves_a_second_exam_unaffected(self):
        _add_template_inputs(self.base, self.raw, "TEST-P12",
                             self._good_explanations())
        r_fail = self._run("--sandbox", str(self.sandbox), php_mode="fail")
        self.assertEqual(r_fail.returncode, 0, r_fail.stdout + r_fail.stderr)
        self.assertEqual(len([h for h in self._summary()["held_items"]
                              if h["stage"] == "import_gate"]), 1)
        # A second exam with a passing gate is clean.
        raw2 = _make_raw_exam(self.base, "TEST-P13")
        _add_template_inputs(self.base, raw2, "TEST-P13",
                             {"TEST-P13-q001": good_explanation("TEST-P13-q001"),
                              "TEST-P13-q002": good_explanation("TEST-P13-q002")})
        env = dict(os.environ)
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        env["PATH"] = str(self.bin_dir) + os.pathsep + env.get("PATH", "")
        env["FAKE_PHP_LOG"] = str(self.php_log)
        env["FAKE_PHP_MODE"] = "pass"
        r_pass = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "run_three_phase.py"),
             "--exam", "TEST-P13", "--workspace", str(self.ws),
             "--upstream", str(self.upstream),
             "--raw-dir", str(raw2),
             "--template-vendor-map", str(self.base / "vendor-map.json"),
             "--template-weights", str(self.base / "weights.json"),
             "--template-version-code", "REV. 1/2026",
             "--sandbox", str(self.sandbox)],
            capture_output=True, text=True, env=env)
        self.assertEqual(r_pass.returncode, 0, r_pass.stdout + r_pass.stderr)
        summary2 = self._summary("TEST-P13")
        self.assertEqual(summary2["import_gate"], "passed")
        self.assertFalse(any(
            h["stage"] == "import_gate" for h in summary2["held_items"]))


class ExplanationStyleRunnerTests(unittest.TestCase):
    """P18: a style failure holds the item in the runner."""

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
        self.raw = _make_raw_exam(self.base, "TEST-P12")
        expl_dir = self.raw / "authoring" / "explanations"
        expl_dir.mkdir(parents=True)
        (expl_dir / "TEST-P12-q001.json").write_text(
            json.dumps(good_explanation("TEST-P12-q001"), indent=2),
            encoding="utf-8")
        (expl_dir / "TEST-P12-q002.json").write_text(
            json.dumps(bad_explanation("TEST-P12-q002"), indent=2),
            encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_style_failure_holds_only_the_bad_item(self):
        env = dict(os.environ)
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        r = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "run_three_phase.py"),
             "--exam", "TEST-P12", "--workspace", str(self.ws),
             "--upstream", str(self.upstream),
             "--raw-dir", str(self.raw)],
            capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        reports = self.ws / "out" / "TEST-P12" / "phase-reports"
        style = json.loads(
            (reports / "explanation-style.json").read_text(encoding="utf-8"))
        self.assertEqual(style["checked_count"], 2)
        self.assertEqual(style["passed_count"], 1)
        self.assertEqual(style["failed_count"], 1)
        self.assertEqual(style["failed"][0]["question_key"], "TEST-P12-q002")
        summary = json.loads(
            (reports / "public-summary.json").read_text(encoding="utf-8"))
        # ORDER-027 t436u: a style failure is verified (the question
        # is built), so the bad item goes to ready with a flag
        # (explanation_style_failed), not held. The held list has no
        # style entry; the flag lives in flagged_items.
        holds = [h for h in summary["held_items"]
                 if h["stage"] == "explanation_style"]
        self.assertEqual(len(holds), 0)
        flagged = [f for f in summary["flagged_items"]
                   if f["stage"] == "explanation_style"]
        self.assertEqual(len(flagged), 1)
        self.assertEqual(flagged[0]["id"], "TEST-P12-q002")
        # ORDER-027 item 2: the public reason is the code only;
        # the failed rule codes live in explanation-style.json.
        self.assertEqual(flagged[0]["reason"], "explanation_style_failed")
        self.assertEqual(flagged[0]["flag"], "explanation_style_failed")
        # The good item is not flagged or held for style.
        self.assertFalse(any(
            h["id"] == "TEST-P12-q001" and h["stage"] == "explanation_style"
            for h in summary["held_items"]))
        self.assertFalse(any(
            f["id"] == "TEST-P12-q001" and f["stage"] == "explanation_style"
            for f in summary["flagged_items"]))


if __name__ == "__main__":
    unittest.main()
