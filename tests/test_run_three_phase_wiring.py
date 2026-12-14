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

import hashlib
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
(out / 'validate-site.json').write_text(json.dumps({
    'exam': exam, 'pass': True, 'questions': len(site['questions']),
    'failures': [], 'held': [], 'import_ready': None}), encoding='utf-8')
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
        self._report({"exam": "TEST", "pass": False, "validate_site_only_failure": True,
                      "failed_stages": ["validate_site"], "import_ready": False,
                      "questions": 1, "held": [], "failures": ["validate_question_v2.py exit 1"]})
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


def _load_run_three_phase():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "run_three_phase", ROOT / "scripts" / "run_three_phase.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_prepare():
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        "prepare_exam_workspace",
        ROOT / "scripts" / "prepare_exam_workspace.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _make_raw_exam(base: Path, exam: str) -> Path:
    """Synthetic raw-exam folder: the raw dir IS the exam folder
    (raw/exams/<CODE>), the shape the public runner passes.
    Returns the exam folder path."""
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


PACK_ITEM = {
    "qid": "q001",
    "question_kind": "which_answer",
    "queue": "owner",
    "hold_reasons": ["answer_not_found"],
    "stem": "Synthetic stem.",
    "options": {"a": "One", "b": "Two"},
    "marked_answer": "A",
    "run": "run9",
}

PACK_ANSWERS = {
    "exam": "TEST-WIR",
    "answers": [{"qid": "q001", "answer": "b"}],
}

QUOTE = "The exam lasts 90 minutes."


def _receipts(folder: Path, good: bool = True) -> Path:
    """One synthetic saved receipt plus its page bytes."""
    folder.mkdir(parents=True)
    page = ("<html><body><p>Official page. " + QUOTE + "</p></body></html>")
    blob = page.encode("utf-8")
    (folder / "syn-100.html").write_bytes(blob)
    digest = hashlib.sha256(blob).hexdigest()
    if not good:
        digest = "0" * 64
    record = {
        "source_url": "https://learn.vendor-official.example/syn-100",
        "saved_content_path": "syn-100.html",
        "sha256": digest,
        "bytes": len(blob),
        "content_type": "text/html",
        "quote": QUOTE,
        "captured_at_utc": "2026-12-01T05:00:00+00:00",
        "capture_mode": "downloaded",
    }
    (folder / "syn-100.source.json").write_text(
        json.dumps(record, indent=2), encoding="utf-8")
    return folder


def _write_hosts(exam_dir: Path, hosts) -> Path:
    path = exam_dir / "research" / "official-hosts.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "exam": "TEST-WIR",
        "official_hosts": hosts,
    }, indent=2), encoding="utf-8")
    return path


class CorrectionsPathTests(unittest.TestCase):
    """ORDER-014 G1: owner-corrections path when --raw-dir already
    is the exam folder."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.mod = _load_run_three_phase()
        self.ws = self.base / "ws"

    def tearDown(self):
        self.tmp.cleanup()

    def _exam_folder(self, name="TEST-WIR"):
        raw = self.base / "raw" / "exams" / name
        raw.mkdir(parents=True)
        return raw

    def test_exam_folder_raw_dir_uses_exam_form(self):
        raw = self._exam_folder()
        (raw / "review").mkdir()
        target = raw / "review" / "owner-corrections.json"
        target.write_text(json.dumps({"corrections": []}), encoding="utf-8")
        got = self.mod._resolve_corrections_path(raw, "TEST-WIR", self.ws)
        self.assertEqual(got, target)

    def test_repo_root_raw_dir_uses_old_form(self):
        repo = self.base / "repo"
        old = repo / "exams" / "TEST-WIR" / "review"
        old.mkdir(parents=True)
        target = old / "owner-corrections.json"
        target.write_text(json.dumps({"corrections": []}), encoding="utf-8")
        got = self.mod._resolve_corrections_path(repo, "TEST-WIR", self.ws)
        self.assertEqual(got, target)

    def test_existing_file_wins_over_name_guess(self):
        # The raw dir is named for the exam, but only the old form
        # exists on disk: the path that exists wins.
        raw = self._exam_folder()
        old = raw / "exams" / "TEST-WIR" / "review"
        old.mkdir(parents=True)
        target = old / "owner-corrections.json"
        target.write_text(json.dumps({"corrections": []}), encoding="utf-8")
        got = self.mod._resolve_corrections_path(raw, "TEST-WIR", self.ws)
        self.assertEqual(got, target)

    def test_missing_file_exam_folder_creates_exam_form(self):
        raw = self._exam_folder()
        got = self.mod._resolve_corrections_path(raw, "TEST-WIR", self.ws)
        self.assertEqual(
            got, raw / "review" / "owner-corrections.json")

    def test_missing_file_parent_keeps_old_form(self):
        repo = self.base / "repo"
        repo.mkdir(parents=True)
        got = self.mod._resolve_corrections_path(repo, "TEST-WIR", self.ws)
        self.assertEqual(
            got, repo / "exams" / "TEST-WIR" / "review"
            / "owner-corrections.json")

    def test_no_raw_dir_uses_workspace_review(self):
        got = self.mod._resolve_corrections_path(None, "TEST-WIR", self.ws)
        self.assertEqual(
            got, self.ws / "out" / "TEST-WIR" / "review"
            / "owner-corrections.json")


class PrepareReviewPackTests(unittest.TestCase):
    """ORDER-014 G2: prepare copies a committed review pack
    (review/<run>/answers.json plus its items) into the workspace."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.tool = _load_prepare()

    def tearDown(self):
        self.tmp.cleanup()

    def _raw_with_pack(self, with_answers=True, with_items=True,
                       extra_run_file=False):
        raw = _make_raw_exam(self.base, "TEST-WIR")
        pack = raw / "review" / "run9"
        (pack / "items").mkdir(parents=True)
        if with_answers:
            (pack / "answers.json").write_text(
                json.dumps(PACK_ANSWERS), encoding="utf-8")
        if with_items:
            (pack / "items" / "q001.json").write_text(
                json.dumps(PACK_ITEM), encoding="utf-8")
        if extra_run_file:
            (pack / "manifest.json").write_text(
                json.dumps({"run": "run9"}), encoding="utf-8")
        (raw / "review" / "owner-corrections.json").write_text(
            json.dumps({"corrections": []}), encoding="utf-8")
        return raw

    def test_copies_run_subdir_answers_and_items(self):
        raw = self._raw_with_pack(extra_run_file=True)
        ws = self.base / "ws"
        report = self.tool.prepare(raw, ws, "TEST-WIR", None)
        self.assertIn("run9/answers.json", report["review_files"])
        self.assertIn("run9/items/q001.json", report["review_files"])
        self.assertTrue((ws / "review" / "run9" / "answers.json").is_file())
        self.assertTrue(
            (ws / "review" / "run9" / "items" / "q001.json").is_file())
        # The top-level corrections file still copies as before.
        self.assertIn("owner-corrections.json", report["review_files"])
        # Other files under the run subdir are not copied.
        self.assertFalse((ws / "review" / "run9" / "manifest.json").exists())
        self.assertNotIn("run9/manifest.json", report["review_files"])

    def test_run_subdir_without_answers_copies_items_only(self):
        raw = self._raw_with_pack(with_answers=False)
        ws = self.base / "ws"
        report = self.tool.prepare(raw, ws, "TEST-WIR", None)
        self.assertNotIn("run9/answers.json", report["review_files"])
        self.assertIn("run9/items/q001.json", report["review_files"])
        self.assertTrue(
            (ws / "review" / "run9" / "items" / "q001.json").is_file())

    def test_answers_without_items_copies_answers_only(self):
        raw = self._raw_with_pack(with_items=False)
        ws = self.base / "ws"
        report = self.tool.prepare(raw, ws, "TEST-WIR", None)
        self.assertIn("run9/answers.json", report["review_files"])
        self.assertTrue((ws / "review" / "run9" / "answers.json").is_file())
        self.assertFalse((ws / "review" / "run9" / "items").exists())


class CommittedAnswersRunnerTests(unittest.TestCase):
    """ORDER-014 G1 and G2 end to end: the next build finds and
    applies committed answers, and writes the corrections file to
    the exam-folder form of the path."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.ws = self.base / "ws"
        self.ws.mkdir(parents=True)
        self.upstream = self.base / "upstream"
        (self.upstream / "scripts").mkdir(parents=True)
        (self.upstream / "scripts" / "run_pipeline.py").write_text(
            FAKE_PIPELINE, encoding="utf-8")
        self.raw = _make_raw_exam(self.base, "TEST-WIR")

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, *extra):
        env = dict(os.environ)
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "run_three_phase.py"),
             "--exam", "TEST-WIR", "--workspace", str(self.ws),
             "--upstream", str(self.upstream),
             "--raw-dir", str(self.raw), *extra],
            capture_output=True, text=True, env=env)

    def _summary(self):
        return json.loads(
            (self.ws / "out" / "TEST-WIR" / "phase-reports"
             / "public-summary.json").read_text(encoding="utf-8"))

    def _commit_pack(self, with_items=True):
        pack = self.raw / "review" / "run9"
        (pack / "items").mkdir(parents=True)
        (pack / "answers.json").write_text(
            json.dumps(PACK_ANSWERS), encoding="utf-8")
        if with_items:
            (pack / "items" / "q001.json").write_text(
                json.dumps(PACK_ITEM), encoding="utf-8")

    def test_committed_answers_applied_on_next_build(self):
        self._commit_pack(with_items=True)
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        # prepare copied the pack into the workspace review dir.
        self.assertTrue(
            (self.ws / "review" / "run9" / "answers.json").is_file())
        applied = self._summary()["review_answers"]
        self.assertEqual(applied["status"], "applied")
        self.assertEqual(applied["accepted"], ["q001"])
        self.assertEqual(applied["rejected_count"], 0)
        # G1: the corrections file lands at the exam-folder form,
        # <raw-dir>/review/owner-corrections.json, not the old form.
        # ORDER-027 item 2: the public summary carries no paths,
        # so the file is checked directly, not through the summary.
        self.assertTrue(
            (self.raw / "review" / "owner-corrections.json").is_file())
        corrections = json.loads(
            (self.raw / "review" / "owner-corrections.json").read_text(
                encoding="utf-8"))
        self.assertEqual(len(corrections["corrections"]), 1)
        self.assertEqual(corrections["corrections"][0]["question_key"],
                         "q001")
        self.assertFalse(
            (self.raw / "exams" / "TEST-WIR" / "review"
             / "owner-corrections.json").exists())

    def test_committed_answers_without_items_are_rejected(self):
        self._commit_pack(with_items=False)
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        applied = self._summary()["review_answers"]
        self.assertEqual(applied["status"], "applied_with_rejections")
        self.assertEqual(applied["accepted_count"], 0)
        self.assertTrue(any("no item for qid q001" in msg
                            for msg in applied["rejected"]))
        # Nothing accepted: no corrections file is created.
        self.assertFalse(
            (self.raw / "review" / "owner-corrections.json").is_file())

    def test_explicit_corrections_flag_wins(self):
        self._commit_pack(with_items=True)
        custom = self.base / "custom-corrections.json"
        r = self._run("--corrections", str(custom))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        applied = self._summary()["review_answers"]
        self.assertEqual(applied["status"], "applied")
        # ORDER-027 item 2: the public summary carries no paths.
        self.assertTrue(custom.is_file())
        self.assertFalse(
            (self.raw / "review" / "owner-corrections.json").is_file())


class DefaultReceiptsTests(unittest.TestCase):
    """ORDER-014 G3: receipts and hosts default from the committed
    files under --raw-dir when the flags are absent.

    official-hosts.json shape: {"exam": "<CODE>",
    "official_hosts": ["host", ...]}. The "official_hosts" key
    matches the dossier schema in docs/TOOL-HUB.md."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.mod = _load_run_three_phase()
        self.ws = self.base / "ws"
        self.ws.mkdir(parents=True)
        self.upstream = self.base / "upstream"
        (self.upstream / "scripts").mkdir(parents=True)
        (self.upstream / "scripts" / "run_pipeline.py").write_text(
            FAKE_PIPELINE, encoding="utf-8")
        self.raw = _make_raw_exam(self.base, "TEST-WIR")

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, *extra):
        env = dict(os.environ)
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "run_three_phase.py"),
             "--exam", "TEST-WIR", "--workspace", str(self.ws),
             "--upstream", str(self.upstream),
             "--raw-dir", str(self.raw), *extra],
            capture_output=True, text=True, env=env)

    def _reports(self):
        return self.ws / "out" / "TEST-WIR" / "phase-reports"

    def _summary(self):
        return json.loads(
            (self._reports() / "public-summary.json").read_text(
                encoding="utf-8"))

    def test_hosts_file_shape_read(self):
        _write_hosts(self.raw, ["learn.vendor-official.example"])
        hosts = self.mod._read_official_hosts(
            self.raw / "research" / "official-hosts.json")
        self.assertEqual(hosts, ["learn.vendor-official.example"])

    def test_hosts_file_malformed_reads_empty(self):
        path = self.raw / "research" / "official-hosts.json"
        path.parent.mkdir(parents=True)
        for bad in ('["learn.vendor-official.example"]',
                    '{"exam": "TEST-WIR"}',
                    '{"official_hosts": "learn.vendor-official.example"}',
                    '{"official_hosts": ["", 7, null]}',
                    'not json at all'):
            path.write_text(bad, encoding="utf-8")
            self.assertEqual(self.mod._read_official_hosts(path), [])

    def test_exam_root_both_shapes(self):
        # Exam-folder shape: the raw dir itself is the exam folder.
        self.assertEqual(
            self.mod._exam_root_from_raw_dir(self.raw, "TEST-WIR"),
            self.raw)
        # Repo-root shape: exams/<CODE> sits under the raw dir.
        repo = self.base / "repo"
        (repo / "exams" / "TEST-WIR").mkdir(parents=True)
        self.assertEqual(
            self.mod._exam_root_from_raw_dir(repo, "TEST-WIR"),
            repo / "exams" / "TEST-WIR")
        # Neither shape: no default root.
        other = self.base / "other"
        other.mkdir(parents=True)
        self.assertIsNone(
            self.mod._exam_root_from_raw_dir(other, "TEST-WIR"))
        self.assertIsNone(
            self.mod._exam_root_from_raw_dir(None, "TEST-WIR"))

    def test_default_receipts_resolve_from_repo_root(self):
        repo = self.base / "repo"
        exam_dir = repo / "exams" / "TEST-WIR"
        _receipts(exam_dir / "review" / "receipts")
        _write_hosts(exam_dir, ["learn.vendor-official.example"])
        receipts_dir, hosts = self.mod._default_receipts(
            repo, "TEST-WIR", None, [])
        self.assertEqual(receipts_dir, exam_dir / "review" / "receipts")
        self.assertEqual(hosts, ["learn.vendor-official.example"])

    def test_default_receipts_verified_when_files_exist(self):
        _receipts(self.raw / "review" / "receipts")
        _write_hosts(self.raw, ["learn.vendor-official.example"])
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        report = json.loads(
            (self._reports() / "receipt-verification.json").read_text(
                encoding="utf-8"))
        self.assertEqual(report["error_count"], 0)
        self.assertNotEqual(report["status"], "blocked")
        summary = self._summary()
        self.assertEqual(summary["receipt_verification"],
                         report["status"])
        self.assertEqual(summary["receipt_error_count"], 0)

    def test_receipts_without_hosts_file_are_not_verified(self):
        # Receipts exist but no hosts file: behavior stays exactly
        # as today, no verification runs and the run passes.
        _receipts(self.raw / "review" / "receipts")
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertFalse(
            (self._reports() / "receipt-verification.json").is_file())
        self.assertIsNone(self._summary()["receipt_verification"])

    def test_bad_default_receipt_does_not_fail_run(self):
        # ORDER-025 t377u: a single bad receipt never fails the
        # whole run. The run exits 0 with run_status ok; the bad
        # receipt is still reported as blocked with one error, and
        # only items that depend on it are held (this fixture has
        # no review record citing it, so nothing is held).
        _receipts(self.raw / "review" / "receipts", good=False)
        _write_hosts(self.raw, ["learn.vendor-official.example"])
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        report = json.loads(
            (self._reports() / "receipt-verification.json").read_text(
                encoding="utf-8"))
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["error_count"], 1)
        self.assertEqual(self._summary()["run_status"], "ok")
        holds = json.loads(
            (self._reports() / "receipt-holds.json").read_text(
                encoding="utf-8"))
        self.assertEqual(holds["failed_receipt_ids"], ["syn-100"])
        self.assertEqual(holds["held_item_count"], 0)
        self.assertEqual(holds["held_fact_count"], 0)

    def test_explicit_receipts_dir_wins_over_default(self):
        # The committed default receipts are bad, but an explicit
        # good receipts dir is given: the explicit dir is used.
        _receipts(self.raw / "review" / "receipts", good=False)
        _write_hosts(self.raw, ["learn.vendor-official.example"])
        good_dir = _receipts(self.base / "elsewhere")
        r = self._run("--receipts-dir", str(good_dir),
                      "--allow-host", "learn.vendor-official.example")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        report = json.loads(
            (self._reports() / "receipt-verification.json").read_text(
                encoding="utf-8"))
        self.assertEqual(report["error_count"], 0)
        self.assertEqual(report["entries"][0]["receipt"],
                         "syn-100.source.json")


if __name__ == "__main__":
    unittest.main()
