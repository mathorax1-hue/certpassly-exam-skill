#!/usr/bin/env python3
"""All-held exam status (ORDER-027 item 4).

An exam where every item is held exports 0 questions. The run
must end with a clear "nothing exportable yet" status, with the
hold reason counts, and exit 0. Validation must not fail on the
empty site file. The status is visible in the run summary, in a
status file, and in the batch summary. The release check must
handle a 0-exported exam as a valid nothing-to-release state,
not an error.

All fixtures are synthetic (Acme Cloud / ACM-100). No real exam
text, keys, receipts or secrets.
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

NOTHING = "nothing_exportable_yet"

HELD = [
    {"question_key": "q001", "reason": "duplicate_of q002"},
    {"question_key": "q002", "reason": "held_source_pdf_page"},
    {"question_key": "q003", "reason": "held_source_pdf_page"},
]

# Hold reason counts, by the reason head (the code before ";").
# ORDER-027 item 2: the public summary carries reason codes only,
# so "duplicate_of q002" counts as "duplicate_of".
COUNTS = {"duplicate_of": 1, "held_source_pdf_page": 2}

FAKE_ALL_HELD_PIPELINE = """import json, sys
from pathlib import Path
argv = sys.argv[1:]
root = Path(argv[argv.index('--root') + 1])
exam = argv[argv.index('--exam') + 1]
out = root / 'out' / exam
(out / 'export').mkdir(parents=True, exist_ok=True)
site = {'exam': {'vendor': 'Acme Cloud', 'certification': exam,
        'exam_code': exam, 'name': exam, 'question_count': 0},
        'questions': []}
(out / (exam + '.site-format.v2.json')).write_text(
    json.dumps(site, indent=2), encoding='utf-8')
held = [{"question_key": "q001", "reason": "duplicate_of q002"},
        {"question_key": "q002", "reason": "held_source_pdf_page"},
        {"question_key": "q003", "reason": "held_source_pdf_page"}]
(out / 'cannot-convert.json').write_text(
    json.dumps(held, indent=2), encoding='utf-8')
(out / 'export' / 'cannot-convert.json').write_text(
    json.dumps(held, indent=2), encoding='utf-8')
# The upstream validate_site stage fails an empty site file
# ("questions must contain at least one question") and exits 1,
# with validate_site as the only failed stage.
(out / 'validate-site-errors.json').write_text(json.dumps({"files": [{
    "file": str(out / (exam + ".site-format.v2.json")), "questions": 0,
    "errors": ["[main schema] $.exam.question_count: 0 is less than the minimum of 1",
               "[main schema] $.questions: [] should be non-empty"]}]}))
(out / 'validate-site.json').write_text(json.dumps({
    "exam": exam, "pass": False, "validate_site_only_failure": True,
    "failed_stages": ["validate_site"], "questions": 0,
    "failures": ["validate_question_v2.py exit 1"], "held": [],
    "import_ready": False}, indent=2), encoding='utf-8')
sys.exit(1)
"""

FAKE_ONE_EXPORTED_PIPELINE = """import json, sys
from pathlib import Path
argv = sys.argv[1:]
root = Path(argv[argv.index('--root') + 1])
exam = argv[argv.index('--exam') + 1]
out = root / 'out' / exam
(out / 'export').mkdir(parents=True, exist_ok=True)
site = {'exam': {'vendor': 'Acme Cloud', 'certification': exam,
        'exam_code': exam, 'name': exam, 'question_count': 1},
        'questions': [{'question_key': exam + '-q001', 'version': 1,
        'type': 'single_choice', 'domain': 'Unassigned',
        'learner': {'stem': [{'type': 'paragraph',
        'content': [{'text': 'What is the capital?'}]}],
        'choices': [[{'type': 'paragraph', 'content': [{'text': 'North'}]}],
        [{'type': 'paragraph', 'content': [{'text': 'South'}]}]]},
        'answer': {'answer_key': [0], 'status': 'owner_key'}}]}
(out / (exam + '.site-format.v2.json')).write_text(
    json.dumps(site, indent=2), encoding='utf-8')
(out / 'validate-site.json').write_text(json.dumps({
    "exam": exam, "pass": False, "validate_site_only_failure": True,
    "failed_stages": ["validate_site"], "questions": 1,
    "failures": ["validate_question_v2.py exit 1"], "held": [],
    "import_ready": False}, indent=2), encoding='utf-8')
sys.exit(1)
"""


def _load_script(name):
    spec = importlib.util.spec_from_file_location(
        name, ROOT / "scripts" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class AllHeldRunnerTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.ws = self.base / "ws"
        self.ws.mkdir(parents=True)
        self.upstream = self.base / "upstream"
        (self.upstream / "scripts").mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, exam, pipeline):
        (self.upstream / "scripts" / "run_pipeline.py").write_text(
            pipeline, encoding="utf-8")
        env = dict(os.environ)
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "run_three_phase.py"),
             "--exam", exam, "--workspace", str(self.ws),
             "--upstream", str(self.upstream)],
            capture_output=True, text=True, env=env)

    def _summary(self, exam):
        return json.loads(
            (self.ws / "out" / exam / "phase-reports"
             / "public-summary.json").read_text(encoding="utf-8"))

    def test_all_held_run_exits_zero_with_nothing_yet_status(self):
        r = self._run("ACM-100", FAKE_ALL_HELD_PIPELINE)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        summary = self._summary("ACM-100")
        self.assertEqual(summary["run_status"], NOTHING)
        self.assertEqual(summary["export_status"], NOTHING)
        self.assertEqual(summary["exported_question_count"], 0)
        self.assertEqual(summary["held_count"], 3)
        self.assertEqual(summary["hold_reason_counts"], COUNTS)
        self.assertEqual(summary["run_exit_code"], 0)
        self.assertEqual(summary["run_failed_step"], "")
        self.assertIn("nothing_exportable_yet", r.stdout)

    def test_all_held_run_writes_status_file(self):
        r = self._run("ACM-100", FAKE_ALL_HELD_PIPELINE)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        status = json.loads(
            (self.ws / "out" / "ACM-100" / "status.json").read_text(
                encoding="utf-8"))
        self.assertEqual(status["exam_code"], "ACM-100")
        self.assertEqual(status["status"], NOTHING)
        self.assertEqual(status["exported"], 0)
        self.assertEqual(status["held_count"], 3)
        self.assertEqual(status["hold_reason_counts"], COUNTS)
        self.assertEqual(status["message"], "nothing exportable yet")

    def test_validate_failure_with_items_exported_still_fails(self):
        # The validation skip is only for the empty site file. A
        # validate_site failure with 1 question exported is still
        # a failed run.
        r = self._run("ACM-100", FAKE_ONE_EXPORTED_PIPELINE)
        self.assertEqual(r.returncode, 1, r.stdout + r.stderr)
        summary = self._summary("ACM-100")
        self.assertEqual(summary["run_status"], "failed")
        self.assertEqual(summary["export_status"], "exported")
        self.assertEqual(summary["exported_question_count"], 1)
        self.assertFalse(
            (self.ws / "out" / "ACM-100" / "status.json").is_file())


def _write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


class AllHeldBatchSummaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.mod = _load_script("batch_summary")

    def tearDown(self):
        self.tmp.cleanup()

    def _make_run(self, code, run_id, exported, status="complete",
                  with_status_file=True):
        run_dir = self.root / "exams" / code / "runs" / run_id
        _write_json(run_dir / "summary.json", {
            "exam_code": code, "run_id": run_id, "exported": exported,
            "source": "runner", "status": status,
            "validate_site": "fail",
            "gate_results": {"pass": 0, "hold": 0, "uncertain": 0,
                             "fail": 0}})
        _write_json(run_dir / ("%s.site-format.v2.json" % code),
                    {"exam_code": code, "questions": []})
        _write_json(run_dir / "export" / "cannot-convert.json", HELD)
        if with_status_file:
            _write_json(run_dir / "status.json", {
                "exam_code": code, "status": NOTHING,
                "state": NOTHING, "exported": 0, "held_count": 3,
                "hold_reason_counts": COUNTS,
                "message": "nothing exportable yet"})
        return run_dir

    def test_batch_summary_reports_nothing_yet(self):
        run = self._make_run("ACM-100", "run1", 0)
        out = self.root / "summary.json"
        table = self.root / "summary.md"
        code = self.mod.main(["--run-dirs", str(run), "--out", str(out),
                              "--table-out", str(table)])
        self.assertEqual(code, 0)
        payload = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(payload["nothing_exportable_yet"], ["ACM-100"])
        exam = payload["exams"][0]
        self.assertEqual(exam["status"], NOTHING)
        self.assertEqual(exam["export_status"], NOTHING)
        self.assertEqual(exam["exported"], 0)
        self.assertEqual(exam["hold_reason_counts"], COUNTS)
        text = table.read_text(encoding="utf-8")
        self.assertIn("nothing_exportable_yet", text)
        self.assertIn("Nothing exportable yet", text)
        self.assertIn("held_source_pdf_page: 2", text)

    def test_batch_summary_derives_nothing_yet_without_status_file(self):
        run = self._make_run("ACM-100", "run1", 0, with_status_file=False)
        out = self.root / "summary.json"
        code = self.mod.main(["--run-dirs", str(run), "--out", str(out)])
        self.assertEqual(code, 0)
        payload = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(payload["exams"][0]["status"], NOTHING)
        self.assertEqual(payload["nothing_exportable_yet"], ["ACM-100"])

    def test_batch_summary_failed_exam_stays_failed(self):
        run = self._make_run("ACM-100", "run1", 0, status="failed",
                             with_status_file=False)
        out = self.root / "summary.json"
        code = self.mod.main(["--run-dirs", str(run), "--out", str(out)])
        self.assertEqual(code, 0)
        payload = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(payload["exams"][0]["status"], "failed")
        self.assertEqual(payload["nothing_exportable_yet"], [])


class AllHeldReleaseCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.mod = _load_script("check_release")

    def tearDown(self):
        self.tmp.cleanup()

    def _inputs(self):
        return {
            "exam_code": "ACM-100",
            "v2": {"exam": {"exam_code": "ACM-100"}, "questions": []},
            "counts": {"published_questions": 0},
            "site_flags": {"exam_v2": False,
                           "defects_open": ["EXAM-001"]},
            "scan_paths": [],
        }

    def test_release_check_reports_nothing_yet_not_error(self):
        report = self.mod.run_release_check(
            "ACM-100", self._inputs(), self.root / "release",
            run_id="run1")
        self.assertTrue(report["nothing_exportable_yet"])
        self.assertEqual(report["export_status"], NOTHING)
        self.assertFalse(report["publish_ready"])
        self.assertEqual(report["blockers"], [
            "nothing_exportable_yet: 0 questions exported, "
            "nothing to release"])
        markdown = (self.root / "release"
                    / "release-report.md").read_text(encoding="utf-8")
        self.assertIn("nothing exportable yet", markdown)

    def test_release_check_cli_exits_zero_on_nothing_yet(self):
        # The fixture also carries a hard gate failure (a bulk
        # import command in the scanned files), so on the baseline
        # the CLI exits 2 and only the nothing-yet handling makes
        # it exit 0.
        bad = self.root / "run.sh"
        bad.write_text("php artisan catalog:import-json --file=x\n",
                       encoding="utf-8")
        inputs = self._inputs()
        inputs["scan_paths"] = [str(self.root)]
        inputs_path = self.root / "inputs.json"
        inputs_path.write_text(json.dumps(inputs), encoding="utf-8")
        code = self.mod.main([
            "--exam", "ACM-100", "--inputs", str(inputs_path),
            "--output-dir", str(self.root / "release")])
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
