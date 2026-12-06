"""Public log leak tests (ORDER-027 item 2, skill 0.2.78).

Every public output path must carry only codes (exam codes,
question ids, hold reason codes, gate ids) and counts. No exam
words, stems, options, keys or missing-word text may appear in
a public log or a step summary. Full reasons stay on the
private side only (raw-exam reports, never public output).

All fixtures are synthetic Acme Cloud / ACM-100 text with
invented distinctive words (quarkonium, zephyrgate). No real
exam text, keys, receipts or secrets appear here.
"""
from __future__ import annotations

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import batch_status  # noqa: E402
import batch_summary  # noqa: E402
import check_explanation_style as style  # noqa: E402
import check_public_safety as safety  # noqa: E402
import run_three_phase as rtp  # noqa: E402

EXAM = "ACM-100"
# Invented distinctive words. They appear only in the synthetic
# exam text below, so any occurrence in public output is a leak.
STEM = "Which Acme Cloud service publishes only quarkonium facts for zephyrgate workloads?"
CHOICE = "Quarkonium relay for zephyrgate traffic"
MISSING = "quarkonium"
MEDIA = "acme-exhibit-9.jpg"
EXAM_WORDS = ("quarkonium", "zephyrgate", "publishes only quarkonium facts")


def assert_no_exam_words(test, blob: str, where: str) -> None:
    lowered = blob.lower()
    for word in EXAM_WORDS:
        test.assertNotIn(word, lowered, "%s leaked exam text: %s" % (where, word))
    test.assertNotIn(MEDIA, blob, "%s leaked a media file name" % where)


def _site_doc() -> dict:
    return {
        "questions": [
            {
                "question_key": "q001",
                "type": "single_choice",
                "learner": {
                    "stem": [{"type": "paragraph", "content": [{"text": STEM}]}],
                    "choices": [[{"type": "paragraph", "content": [{"text": CHOICE}]}]],
                    "media": [{"url": "/storage/ACM/media/" + MEDIA,
                               "alt": "a long enough alt string here"}],
                },
            }
        ]
    }


class PublicSummaryLeakTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.reports = self.base / "out" / EXAM / "phase-reports"
        self.reports.mkdir(parents=True)
        self.export = self.base / "out" / EXAM / "export"
        self.export.mkdir(parents=True)
        (self.reports / "research-worklist.json").write_text(
            json.dumps({"exported_question_count": 0, "held": []}), encoding="utf-8")
        (self.reports / "domain-mapping.json").write_text(
            json.dumps({"status": "mapped", "unmapped_count": 0}), encoding="utf-8")
        (self.export / "cannot-convert.json").write_text(json.dumps([
            {"question_key": EXAM + "-q001",
             "reason": "ocr_low; OCR words below 90; missing word '%s'; stem: %s" % (MISSING, STEM)},
            {"question_key": EXAM + "-q002",
             "reason": "held_out_of_scope; task statement mentions %s" % STEM},
            {"question_key": EXAM + "-q003",
             "reason": "answer_not_found; options include %s" % CHOICE},
            {"question_key": EXAM + "-q004",
             "reason": "held_source_image; exhibit %s is unreadable" % MEDIA},
        ]), encoding="utf-8")
        (self.base / "out" / EXAM / "validate-site.json").write_text(
            json.dumps({"held": [
                {"id": EXAM + "-q005",
                 "reason": "held_source_image; restore %s" % MEDIA,
                 "stage": "validate_site",
                 "fix_hint": "Restore the exhibit image %s in the run media" % MEDIA},
            ]}), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_public_summary_carries_codes_only(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rtp._write_public_summary(
                self.reports, EXAM, {}, "failed", 1, "validate_site",
                publish_ready={"verdict": {"publish_ready": False,
                                           "practice_ready": False,
                                           "blocked_by_site": ["EXAM-001"],
                                           "exam_checks_failed": []}},
                review_answers={"status": "applied_with_rejections",
                                "accepted_count": 0,
                                "accepted": [{"qid": EXAM + "-q001",
                                              "clears": ["ocr_low"]}],
                                "rejected_count": 1,
                                "rejected": ["answer entry is not an object: "
                                             "{'qid': 'q001', 'text': '%s'}" % STEM]},
                template_v1={"status": "held",
                             "reason": "missing_official_exam_facts; %s" % STEM,
                             "included_count": 0, "left_out_count": 0,
                             "output": None, "left_out": "left-out.json",
                             "weights_file": None,
                             "weight_sources": ["official"]},
                extra_held=[{"id": EXAM,
                             "reason": "import_gate_failed: status rejected; "
                                       "2 rejected; stem %s" % STEM,
                             "stage": "import_gate",
                             "fix_hint": "fix the import failure, then rerun"}])
        text = (self.reports / "public-summary.json").read_text(encoding="utf-8")
        assert_no_exam_words(self, text, "public-summary.json")
        assert_no_exam_words(self, buf.getvalue(), "printed public summary")
        summary = json.loads(text)
        reasons = [e["reason"] for e in summary["held_items"]]
        # Sorted by id; the exam-level import-gate hold (id ACM-100)
        # sorts first.
        self.assertEqual(reasons, ["import_gate_failed", "ocr_low",
                                   "held_out_of_scope", "answer_not_found",
                                   "held_source_image", "held_source_image"])
        for entry in summary["held_items"]:
            self.assertNotIn(MEDIA, entry["fix_hint"])
        self.assertEqual(summary["review_answers"]["accepted"], [EXAM + "-q001"])
        self.assertEqual(summary["review_answers"]["rejected"],
                         ["answer entry is not an object"])
        self.assertEqual(summary["template_v1"]["reason"],
                         "missing_official_exam_facts")
        self.assertEqual(summary["run_failed_step"], "validate_site")

    def test_public_step_name_drops_full_command(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rtp._write_public_summary(
                self.reports, EXAM, {}, "failed", 1,
                "python scripts/check_content_gate.py --site-file /tmp/ws/out/ACM-100/ACM-100.site-format.v2.json --output x")
        summary = json.loads(
            (self.reports / "public-summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["run_failed_step"], "check_content_gate.py")
        self.assertNotIn("site-format", buf.getvalue())


class BatchSummaryLeakTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.run_dir = self.root / "exams" / EXAM / "runs" / "run1"
        self.run_dir.mkdir(parents=True)
        (self.run_dir / "summary.json").write_text(json.dumps({
            "exam_code": EXAM, "run_id": "run1", "exported": 0,
            "source": "runner", "status": "failed",
            "validate_site": "fail",
            "gate_results": {"pass": 0, "hold": 5, "uncertain": 0, "fail": 0}}),
            encoding="utf-8")
        (self.run_dir / "export").mkdir()
        (self.run_dir / "export" / "cannot-convert.json").write_text(json.dumps([
            {"question_key": "q001",
             "reason": "ocr_low; missing word '%s'; stem: %s" % (MISSING, STEM)},
        ]), encoding="utf-8")
        (self.root / "exams" / EXAM / "NEXT.json").write_text(json.dumps({
            "exam_code": EXAM, "generated_at": "2026-12-06T00:00:00Z",
            "run_id": "run1",
            "tasks": [{"id": "t1", "type": "research_key", "question_id": "q001",
                       "reason": "research the %s answer" % MISSING,
                       "priority": 1, "dependencies": [], "status": "not_started",
                       "input_files": ["review/q001.json"],
                       "output_file": "review/out.json",
                       "output_schema": "research", "guideline_section": "1",
                       "self_check": "check the %s stem" % MISSING,
                       "done_criteria": "file written", "owner": False}]}),
            encoding="utf-8")
        (self.run_dir / "cross_exam_duplicates.json").write_text(json.dumps({
            "cert": "Acme Cloud Associate",
            "pairs": [{"cert": "Acme Cloud Associate", "exam_a": EXAM,
                       "exam_b": "ACM-200", "question_a": "q001",
                       "question_b": "q007", "match_type": "exact",
                       "score": 1.0, "fingerprint": "f" * 64,
                       "stem": STEM}]}), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_batch_summary_carries_codes_only(self):
        out = self.root / "summary.json"
        table = self.root / "summary.md"
        code = batch_summary.main(["--run-dirs", str(self.run_dir),
                                   "--out", str(out),
                                   "--table-out", str(table)])
        self.assertEqual(code, 0)
        assert_no_exam_words(self, out.read_text(encoding="utf-8"), "batch summary json")
        assert_no_exam_words(self, table.read_text(encoding="utf-8"), "batch summary table")
        payload = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(payload["exams"][0]["held"],
                         [{"id": "q001", "reason": "ocr_low"}])
        self.assertEqual(payload["combined_queue"],
                         [{"id": "t1", "exam_code": EXAM, "type": "research_key",
                           "priority": 1, "status": "not_started", "owner": False,
                           "question_id": "q001"}])
        self.assertEqual(payload["cross_exam_duplicates"],
                         [{"cert": "Acme Cloud Associate", "exam_a": EXAM,
                           "exam_b": "ACM-200", "question_a": "q001",
                           "question_b": "q007", "match_type": "exact",
                           "score": 1.0, "fingerprint": "f" * 64}])

    def test_batch_status_carries_codes_only(self):
        summary_path = self.root / "batch.json"
        batch_summary.main(["--run-dirs", str(self.run_dir),
                            "--out", str(summary_path)])
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        per_run, combined = batch_status.build_statuses([self.run_dir], summary)
        blob = json.dumps(per_run) + json.dumps(combined)
        assert_no_exam_words(self, blob, "batch status json")
        self.assertEqual(combined["exams"][0]["held_items"],
                         [{"id": "q001", "reason": "ocr_low"}])


class ChildPrintLeakTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_style_check_prints_rule_codes_only(self):
        # A long sentence carrying exam words, plus a wrong option
        # whose text is never named: on the baseline both leak into
        # the printed reasons (sentence fragment, option text).
        long_sentence = (
            "The zephyrgate workload question asks which Acme Cloud service "
            "publishes only quarkonium facts for zephyrgate workloads today.")
        record = {"question_key": EXAM + "-q001",
                  "body": long_sentence + " \"An official quote here.\"",
                  "receipt_id": "r1",
                  "explanation": {
                      "correct_options": [{"label": "A", "text": "First option"}],
                      "wrong_options": [{"text": CHOICE}]}}
        report = style.check([record], EXAM)
        self.assertEqual(report["failed_count"], 1)
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            style.main(["--input", str(self._write_record(record)),
                        "--output", str(self.dir / "style.json"),
                        "--exam", EXAM])
        assert_no_exam_words(self, buf.getvalue(), "style check stdout")
        self.assertIn(EXAM + "-q001", buf.getvalue())
        self.assertNotIn("P18-SENTENCE: sentence of", buf.getvalue())

    def _write_record(self, record):
        path = self.dir / "record.json"
        path.write_text(json.dumps(record), encoding="utf-8")
        return path


class LeakCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.site = self.dir / "ACM-100.site-format.v2.json"
        self.site.write_text(json.dumps(_site_doc()), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_safety_scan_fails_on_dirty_public_output(self):
        dirty = self.dir / "dirty-public-summary.json"
        dirty.write_text(json.dumps({
            "exam_code": EXAM, "held_count": 1,
            "held_items": [{"id": "q001",
                            "reason": "ocr_low; missing word '%s'" % MISSING}]}),
            encoding="utf-8")
        out = self.dir / "report.json"
        code = safety.main(["--log", str(dirty), "--site-file", str(self.site),
                            "--output", str(out)])
        self.assertEqual(code, 1)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "fail")
        self.assertGreater(report["phrase_hits"] + report["word_hits"], 0)
        assert_no_exam_words(self, out.read_text(encoding="utf-8"),
                             "leak check report")

    def test_safety_scan_passes_on_clean_public_output(self):
        clean = self.dir / "clean-public-summary.json"
        clean.write_text(json.dumps({
            "exam_code": EXAM, "held_count": 1,
            "held_items": [{"id": "q001", "reason": "ocr_low"}]}),
            encoding="utf-8")
        code = safety.main(["--log", str(clean), "--site-file", str(self.site)])
        self.assertEqual(code, 0)

    def test_safety_path_check_still_runs(self):
        import os
        import subprocess
        repo = self.dir / "repo"
        repo.mkdir()
        subprocess.run(["git", "init", "-q", str(repo)], check=True)
        (repo / "README.md").write_text("public\n", encoding="utf-8")
        old = os.getcwd()
        try:
            os.chdir(repo)
            code = safety.main([])
        finally:
            os.chdir(old)
        self.assertEqual(code, 0)


if __name__ == "__main__":
    unittest.main()
