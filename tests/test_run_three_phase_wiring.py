#!/usr/bin/env python3
"""Run path tests for the ORDER-009 verification wiring in
run_three_phase.py.

Covers: check_publish_ready.py is called after the import gate and
its verdict is recorded in the public summary; apply_review_answers.py
runs only when answers.json exists (skipped otherwise, with no owner
answer invented); spot_check_sample.py writes the sample with empty
result fields only (skipped when there is no questions index).
All fixtures are synthetic; no real exam text.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM_REAL = ROOT / "vendor" / "certpassly-exam-pipeline"

FAKE_PIPELINE = """import json, sys
from pathlib import Path
argv = sys.argv[1:]
root = Path(argv[argv.index('--root') + 1])
exam = argv[argv.index('--exam') + 1]
out = root / 'out' / exam
(out / 'extracted').mkdir(parents=True, exist_ok=True)
split = {
    'q001': {'question_key': 'q001', 'source_number': 1, 'pages': [100],
             'stem': '', 'options': {}, 'image_only': True,
             'question_images': ['p-100_1.jpg'], 'answer_images': []},
}
(out / 'extracted' / 'split.json').write_text(json.dumps(split, indent=1), encoding='utf-8')
ocr = {'tesseract': '5.3.4', 'items': {
    'q001': {'question_key': 'q001', 'confidence': None, 'images': []},
}}
(out / 'extracted' / 'ocr.json').write_text(json.dumps(ocr, indent=1), encoding='utf-8')
site = {'exam': {'vendor': 'Test', 'certification': exam,
        'exam_code': exam, 'name': exam, 'question_count': 1},
        'questions': [{'question_key': exam + '-q001', 'version': 1,
        'type': 'single_choice', 'domain': 'Unassigned',
        'learner': {'stem': [{'type': 'paragraph',
        'content': [{'text': 'What is the capital?'}]}],
        'choices': [[{'type': 'paragraph', 'content': [{'text': 'North'}]}],
        [{'type': 'paragraph', 'content': [{'text': 'South'}]}]]},
        'answer': {'answer_key': [0], 'status': 'owner_key'}}]}
(out / (exam + '.site-format.v2.json')).write_text(json.dumps(site, indent=2), encoding='utf-8')
"""


class RunPathWiringTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.ws = self.base / "ws"
        self.ws.mkdir(parents=True)
        self.upstream = self.base / "upstream"
        (self.upstream / "scripts").mkdir(parents=True)
        if (UPSTREAM_REAL / "scripts").is_dir():
            shutil.copytree(UPSTREAM_REAL / "scripts", self.upstream / "scripts",
                            dirs_exist_ok=True)
        (self.upstream / "scripts" / "run_pipeline.py").write_text(
            FAKE_PIPELINE, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_three_phase(self, *extra):
        env = dict(os.environ)
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "run_three_phase.py"),
             "--exam", "TEST-WIR", "--workspace", str(self.ws),
             "--upstream", str(self.upstream), *extra],
            capture_output=True, text=True, env=env)

    def reports(self):
        return self.ws / "out" / "TEST-WIR" / "phase-reports"

    def summary(self):
        return json.loads(
            (self.reports() / "public-summary.json").read_text(
                encoding="utf-8"))

    def test_publish_ready_called_and_recorded(self):
        r = self.run_three_phase()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        publish = json.loads(
            (self.reports() / "publish-ready.json").read_text(
                encoding="utf-8"))
        # A draft import is not publish readiness: the verdict is
        # not ready, blocked by the open site defects.
        self.assertFalse(publish["verdict"]["publish_ready"])
        self.assertFalse(publish["verdict"]["practice_ready"])
        self.assertIn("EXAM-001", publish["verdict"]["blocked_by_site"])
        self.assertIn("exam_v2_off", publish["verdict"]["blocked_by_site"])
        self.assertEqual(publish["counts"]["items"], 1)
        summary = self.summary()
        self.assertFalse(summary["publish_ready"])
        self.assertFalse(summary["practice_ready"])
        self.assertIn("EXAM-001", summary["publish_blocked_by"])
        # No answers file: the review step is skipped, not a failure.
        self.assertEqual(summary["review_answers"]["status"], "skipped")
        self.assertIn("review_answers skipped", r.stdout)
        # No questions index: the spot check is skipped, not a failure.
        self.assertEqual(summary["spot_check"]["status"], "skipped")
        self.assertIn("spot_check skipped", r.stdout)
        # No owner-corrections file is created when nothing was answered.
        self.assertFalse(
            (self.ws / "out" / "TEST-WIR" / "review"
             / "owner-corrections.json").is_file())

    def test_review_answers_applied_when_answers_exist(self):
        pack = self.ws / "out" / "TEST-WIR" / "review" / "run1"
        (pack / "items").mkdir(parents=True)
        (pack / "items" / "q001.json").write_text(json.dumps({
            "qid": "q001",
            "question_kind": "which_answer",
            "queue": "owner",
            "hold_reasons": ["answer_not_found"],
            "stem": "Synthetic stem.",
            "options": {"a": "One", "b": "Two"},
            "marked_answer": "A",
            "run": "run1",
        }, indent=2), encoding="utf-8")
        (pack / "answers.json").write_text(json.dumps({
            "exam": "TEST-WIR",
            "answers": [{"qid": "q001", "answer": "b"}],
        }, indent=2), encoding="utf-8")
        r = self.run_three_phase()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        summary = self.summary()
        applied = summary["review_answers"]
        self.assertEqual(applied["status"], "applied")
        self.assertEqual(applied["accepted_count"], 1)
        self.assertEqual(applied["accepted"], ["q001"])
        self.assertEqual(applied["rejected_count"], 0)
        corrections = json.loads(
            (self.ws / "out" / "TEST-WIR" / "review"
             / "owner-corrections.json").read_text(encoding="utf-8"))
        self.assertEqual(len(corrections["corrections"]), 1)
        self.assertEqual(corrections["corrections"][0]["question_key"],
                         "q001")

    def test_spot_check_sample_written_with_empty_results(self):
        index = self.ws / "out" / "TEST-WIR" / "questions-index.json"
        index.parent.mkdir(parents=True, exist_ok=True)
        index.write_text(json.dumps({
            "questions": [{"id": "q%03d" % i, "page": 1}
                          for i in range(25)],
        }, indent=2), encoding="utf-8")
        r = self.run_three_phase("--run-id", "RUN9")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        spot = json.loads(
            (self.reports() / "spot-check.json").read_text(encoding="utf-8"))
        self.assertEqual(spot["exam"], "TEST-WIR")
        self.assertEqual(spot["run_id"], "RUN9")
        self.assertEqual(spot["exported"], 25)
        # max(20, ceil(2 percent of 25)) is 20.
        self.assertEqual(spot["sample_size"], 20)
        self.assertEqual(len(spot["items"]), 20)
        # The result fields are empty only: nothing fills them.
        for item in spot["items"]:
            self.assertIsNone(item["result"]["key_ok"])
            self.assertIsNone(item["result"]["answer_area_ok"])
            self.assertIsNone(item["result"]["words_ok"])
            self.assertEqual(item["result"]["note"], "")
        summary = self.summary()
        self.assertEqual(summary["spot_check"]["status"], "sampled")
        self.assertEqual(summary["spot_check"]["sample_size"], 20)
        self.assertEqual(summary["spot_check"]["run_id"], "RUN9")


class PipelineValidateFailedTests(unittest.TestCase):
    """ORDER-009 Phase A item 6: exit 1 is non-fatal only when the
    validate_site stage is the only failed stage in THIS run."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ws = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _report(self, data):
        out = self.ws / "out" / "TEST"
        out.mkdir(parents=True)
        (out / "validate-site.json").write_text(
            json.dumps(data), encoding="utf-8")

    def _load_runner(self):
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "run_three_phase", ROOT / "scripts" / "run_three_phase.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_validate_only_failure_is_nonfatal(self):
        mod = self._load_runner()
        self._report({"pass": False, "validate_site_only_failure": True,
                      "failed_stages": ["validate_site"]})
        self.assertTrue(mod._pipeline_validate_failed(self.ws, "TEST"))

    def test_other_stage_failure_is_fatal(self):
        mod = self._load_runner()
        self._report({"pass": False, "validate_site_only_failure": False,
                      "failed_stages": ["export", "validate_site"]})
        self.assertFalse(mod._pipeline_validate_failed(self.ws, "TEST"))

    def test_report_without_flag_is_fatal(self):
        # A report from before the p022 flag cannot prove validate_site
        # was the only failed stage, so it is not treated as non-fatal.
        mod = self._load_runner()
        self._report({"pass": False})
        self.assertFalse(mod._pipeline_validate_failed(self.ws, "TEST"))

    def test_passing_report_is_not_a_failure(self):
        mod = self._load_runner()
        self._report({"pass": True, "validate_site_only_failure": False,
                      "failed_stages": []})
        self.assertFalse(mod._pipeline_validate_failed(self.ws, "TEST"))

    def test_missing_report_is_not_a_failure(self):
        mod = self._load_runner()
        self.assertFalse(mod._pipeline_validate_failed(self.ws, "TEST"))


if __name__ == "__main__":
    unittest.main()
