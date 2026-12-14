"""Regression test for ORDER-015 S1: public-summary.json must report
the real domain holds.

Run A (public run 47476101967) exported 0 questions and held 101 items
domain_unmapped in cannot-convert.json, but public-summary.json said
domain_mapping "mapped" and domain_unmapped_count 0. Cause: the domain
mapper only sees questions that reached the site file, so on an empty
site file it reports "mapped" with 0 unmapped, and the summary copied
those two fields verbatim. The fix adds the held domain_unmapped items
from the research worklist to the summary count and flips the status
when any are held.

All fixtures are synthetic; no real exam text, no real holds.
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
EXAM = "TEST-DOMHOLD"

DOMAINS = {
    "domains": [
        {"domain_key": "D1", "domain_name": "Architecture and Technologies"},
    ],
}

FAKE_PIPELINE = """import json, sys
from pathlib import Path
argv = sys.argv[1:]
root = Path(argv[argv.index('--root') + 1])
exam = argv[argv.index('--exam') + 1]
out = root / 'out' / exam
out.mkdir(parents=True, exist_ok=True)
site = {'exam': {'vendor': 'Test', 'certification': exam,
        'exam_code': exam, 'name': exam, 'question_count': 0},
        'questions': []}
(out / (exam + '.site-format.v2.json')).write_text(
    json.dumps(site, indent=2), encoding='utf-8')
(out / 'validate-site.json').write_text(json.dumps({
    'exam': exam, 'pass': False, 'questions': 0,
    'failed_stages': ['validate_site'], 'validate_site_only_failure': True,
    'failures': ['validate_question_v2.py exit 1'], 'held': [], 'import_ready': False}),
    encoding='utf-8')
(out / 'validate-site-errors.json').write_text(json.dumps({"files": [{
    "file": str(out / (exam + ".site-format.v2.json")), "questions": 0,
    "errors": ["[main schema] $.exam.question_count: 0 is less than the minimum of 1",
               "[main schema] $.questions: [] should be non-empty"]}]}), encoding='utf-8')
cannot = [
    {'question_key': exam + '-q001', 'reason': 'domain_unmapped'},
    {'question_key': exam + '-q002', 'reason': 'domain_unmapped'},
    {'question_key': exam + '-q003', 'reason': 'domain_unmapped'},
    {'question_key': exam + '-q004', 'reason': 'ocr_words_below_threshold'},
]
(out / 'export').mkdir()
(out / 'export' / 'cannot-convert.json').write_text(
    json.dumps(cannot, indent=2), encoding='utf-8')
sys.exit(1)
"""


class PublicSummaryDomainHoldsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.ws = self.base / "ws"
        self.ws.mkdir(parents=True)
        self.upstream = self.base / "upstream"
        (self.upstream / "scripts").mkdir(parents=True)
        (self.upstream / "scripts" / "run_pipeline.py").write_text(
            FAKE_PIPELINE, encoding="utf-8")
        (self.ws / "domains.json").write_text(
            json.dumps(DOMAINS), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_empty_export_with_domain_holds_reports_unmapped(self):
        env = dict(os.environ)
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        result = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "run_three_phase.py"),
             "--exam", EXAM, "--workspace", str(self.ws),
             "--upstream", str(self.upstream)],
            capture_output=True, text=True, env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        reports = self.ws / "out" / EXAM / "phase-reports"
        domain = json.loads(
            (reports / "domain-mapping.json").read_text(encoding="utf-8"))
        # The mapper still sees only the empty site file. 0.2.81
        # (p079): a 0-question run must not report "mapped"
        # (vacuous with nothing to map); it reports "error" and
        # names the missing input explicitly.
        self.assertEqual(domain["status"], "error")
        self.assertEqual(domain["question_count"], 0)
        self.assertEqual(domain["unmapped_count"], 0)
        worklist = json.loads(
            (reports / "research-worklist.json").read_text(encoding="utf-8"))
        self.assertEqual(len(worklist["held"]), 4)
        summary = json.loads(
            (reports / "public-summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["exported_question_count"], 0)
        self.assertEqual(summary["held_count"], 4)
        # The summary must count the held domain_unmapped items, not
        # the mapper's empty-site-file view.
        self.assertEqual(summary["domain_mapping"], "domain_unmapped")
        self.assertEqual(summary["domain_unmapped_count"], 3)


if __name__ == "__main__":
    unittest.main()
