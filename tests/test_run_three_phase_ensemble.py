#!/usr/bin/env python3
"""Run path tests for --ocr ensemble (FULL-PLAN section 12, step 8, skill 0.2.32).

Covers: with --ocr ensemble, run_three_phase.py calls the pipeline
twice (intake+extract, then dedupe+export+validate_site+package)
with the overlay between them; with the default (tesseract) it
calls the pipeline once with no --stage args. A held ensemble
item is not filled. All fixtures are synthetic; no real exam text.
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

FAKE_PIPELINE = """import json, os, sys
from pathlib import Path
argv = sys.argv[1:]
root = Path(argv[argv.index('--root') + 1])
exam = argv[argv.index('--exam') + 1]
stages = []
i = 0
while i < len(argv):
    if argv[i] == '--stage' and i + 1 < len(argv):
        stages.append(argv[i + 1])
        i += 2
    else:
        i += 1
log = root / 'pipeline_calls.txt'
with open(log, 'a', encoding='utf-8') as fh:
    fh.write(','.join(stages) + '\\n')
out = root / 'out' / exam
(out / 'extracted').mkdir(parents=True, exist_ok=True)
# Only the extract stage (or a full run with no --stage) writes
# split.json and ocr.json. Later stages read them; they do not
# rewrite them. This matches the real pipeline.
if not stages or 'extract' in stages:
    split = {
        'q001': {'question_key': 'q001', 'source_number': 1, 'pages': [100],
                 'stem': '', 'options': {}, 'image_only': True,
                 'question_images': ['p-100_1.jpg'], 'answer_images': []},
        'q002': {'question_key': 'q002', 'source_number': 2, 'pages': [101],
                 'stem': 'What is the capital of the test town?',
                 'options': {'a': 'North', 'b': 'South'},
                 'question_images': ['p-101_1.jpg'], 'answer_images': []},
    }
    (out / 'extracted' / 'split.json').write_text(json.dumps(split, indent=1), encoding='utf-8')
    ocr = {'tesseract': '5.3.4', 'items': {
        'q001': {'question_key': 'q001', 'confidence': None, 'images': []},
        'q002': {'question_key': 'q002', 'confidence': 90.0, 'images': []},
    }}
    (out / 'extracted' / 'ocr.json').write_text(json.dumps(ocr, indent=1), encoding='utf-8')
# Only the export stage (or a full run) writes the site file.
if not stages or 'export' in stages:
    site = {'exam': {'vendor': 'Test', 'certification': exam,
            'exam_code': exam, 'name': exam, 'question_count': 2},
            'questions': [{'question_key': exam + '-q001', 'version': 1,
            'type': 'single_choice', 'domain': 'Unassigned',
            'learner': {'stem': [{'type': 'paragraph',
            'content': [{'text': 'What is the capital?'}]}],
            'choices': [[{'type': 'paragraph', 'content': [{'text': 'North'}]}],
            [{'type': 'paragraph', 'content': [{'text': 'South'}]}]]},
            'answer': {'answer_key': [0], 'status': 'owner_key'}}]}
    (out / (exam + '.site-format.v2.json')).write_text(json.dumps(site, indent=2), encoding='utf-8')
    (out / 'validate-site.json').write_text(json.dumps({
        'exam': exam, 'pass': True, 'questions': len(site['questions']),
        'failures': [], 'held': [], 'import_ready': None}), encoding='utf-8')
"""


class RunPathEnsembleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.ws = self.base / "ws"
        self.ws.mkdir(parents=True)
        # Fake upstream: the fake pipeline plus the real upstream
        # scripts (so the overlay can import the stem/option parsers
        # from ocr_extract.py, which needs its sibling modules).
        self.upstream = self.base / "upstream"
        (self.upstream / "scripts").mkdir(parents=True)
        if (UPSTREAM_REAL / "scripts").is_dir():
            shutil.copytree(UPSTREAM_REAL / "scripts", self.upstream / "scripts",
                            dirs_exist_ok=True)
        (self.upstream / "scripts" / "run_pipeline.py").write_text(FAKE_PIPELINE, encoding="utf-8")
        # Ensemble report: q001 read, q002 read (text layer kept).
        self.ensemble_path = self.base / "ensemble.json"
        self.ensemble_path.write_text(json.dumps({
            "images": 2, "held": 0,
            "results": [
                {"image": "p-100_1.jpg", "image_sha256": "sha100",
                 "text": "What is the capital of the test town?\nA. North\nB. South",
                 "tier": 1, "tier1_agreement": 0.99, "tier2_margin": 1.0,
                 "model_confidence": 95.0, "held": False, "hold_reason": "",
                 "votes": [], "timings": {}},
                {"image": "p-101_1.jpg", "image_sha256": "sha101",
                 "text": "What is the capital of the test town?",
                 "tier": 1, "tier1_agreement": 0.99, "tier2_margin": 1.0,
                 "model_confidence": 94.0, "held": False, "hold_reason": "",
                 "votes": [], "timings": {}},
            ],
        }, indent=2), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def run_three_phase(self, *extra):
        env = dict(os.environ)
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "run_three_phase.py"),
             "--exam", "TEST-ENS", "--workspace", str(self.ws),
             "--upstream", str(self.upstream), *extra],
            capture_output=True, text=True, env=env)

    def test_ensemble_runs_two_pipeline_calls_with_overlay_between(self):
        r = self.run_three_phase("--ocr", "ensemble",
                                 "--ensemble-report", str(self.ensemble_path))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = (self.ws / "pipeline_calls.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(calls), 2)
        self.assertEqual(calls[0], "intake,extract")
        self.assertEqual(calls[1], "dedupe,export,validate_site,package")
        # The overlay filled q001 from the ensemble text.
        split = json.loads((self.ws / "out" / "TEST-ENS" / "extracted" / "split.json").read_text(encoding="utf-8"))
        self.assertIn("test town", split["q001"]["stem"])
        self.assertTrue(split["q001"]["options"])
        # The original Tesseract ocr.json is kept as a backup.
        self.assertTrue((self.ws / "out" / "TEST-ENS" / "extracted" / "ocr-tesseract.json").is_file())
        ocr = json.loads((self.ws / "out" / "TEST-ENS" / "extracted" / "ocr.json").read_text(encoding="utf-8"))
        self.assertEqual(ocr.get("ensemble_source"), "ensemble")
        self.assertEqual(ocr["items"]["q001"].get("source"), "ensemble")

    def test_default_tesseract_runs_one_pipeline_call(self):
        r = self.run_three_phase()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = (self.ws / "pipeline_calls.txt").read_text(encoding="utf-8").splitlines()
        self.assertEqual(len(calls), 1)
        self.assertEqual(calls[0], "")
        # No overlay: no ocr-tesseract backup, no ensemble source.
        self.assertFalse((self.ws / "out" / "TEST-ENS" / "extracted" / "ocr-tesseract.json").is_file())
        ocr = json.loads((self.ws / "out" / "TEST-ENS" / "extracted" / "ocr.json").read_text(encoding="utf-8"))
        self.assertNotEqual(ocr.get("ensemble_source"), "ensemble")

    def test_ensemble_without_report_is_an_error(self):
        r = self.run_three_phase("--ocr", "ensemble")
        self.assertEqual(r.returncode, 2)
        self.assertIn("ensemble-report", r.stderr)

    def test_summary_written_when_validate_site_fails(self):
        # 0.2.36 item 2: run 46200368944 exited 1 because
        # validate_site failed (a duplicate question in the site
        # file), and public-summary.json was never written, so the
        # Public-safe summary step failed too. The summary must be
        # written even when a step fails; the run still exits 1.
        failing = FAKE_PIPELINE.replace(
            "if not stages or 'export' in stages:",
            "if 'validate_site' in stages or not stages:\n    sys.exit(1)\nif not stages or 'export' in stages:")
        (self.upstream / "scripts" / "run_pipeline.py").write_text(
            failing, encoding="utf-8")
        r = self.run_three_phase()
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        self.assertIn("run_three_phase_failed exit=1", r.stdout + r.stderr)
        summary_path = (self.ws / "out" / "TEST-ENS" / "phase-reports"
                        / "public-summary.json")
        self.assertTrue(summary_path.is_file(),
                        "public-summary.json must be written even on failure")
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        self.assertEqual(summary["run_status"], "failed")
        self.assertEqual(summary["run_exit_code"], 1)
        self.assertIn("run_pipeline.py", summary["run_failed_step"])
        self.assertEqual(summary["exam_code"], "TEST-ENS")


if __name__ == "__main__":
    unittest.main()
