"""ORDER-027 t438u regression tests: a hold applies only to that single question.

A held question must never hold or fail the whole exam, the vendor,
the certification, or any other phase: research, domain and catalog
pages, writing, the site file and release checks. Every other
question and every other phase keeps building and shipping. Even
when all questions of an exam are held, the vendor, certification
and exam pages and the research still build and ship, and the run
reports the held questions with reasons.

The end-to-end tests run run_three_phase.py against a fake
pipeline that writes a minimal run tree (the same pattern as
test_run_three_phase_source_holds.py, but the fake writes the
validate report directly instead of calling the real validator).
Test 1 has one held question out of three: the run passes, the
other two questions export, and every later phase writes its
report. Test 2 has all three questions held and an empty site
file that fails validate_site: the run still passes, the status
says nothing exportable yet AND that the pages and the research
built and shipped, and every held question is listed with its
reason code.

The unit tests pin each cascade point separately: the domain
mapper and the content gate still write their reports when the
site file is missing, the release check and the publish-ready
check still run and report on an empty site file, the research
worklist still builds on an empty export, promotion excludes
held items instead of blocking on them, and the batch summary
and batch status never mark a whole exam held for one held
question.

Synthetic fixtures only: Acme Cloud, exam ACM-100, no real exam
text, keys, receipts or secrets. These tests must fail on the
0.2.77 baseline (where a hold cascades) and pass on the fixed
code.
"""

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
RUN_THREE_PHASE = SKILL / "scripts" / "run_three_phase.py"
VENDOR = SKILL / "vendor" / "certpassly-exam-pipeline"

sys.path.insert(0, str(SKILL / "scripts"))

import batch_status as batch_status_mod  # noqa: E402
import batch_summary as batch_summary_mod  # noqa: E402

_FAKE_PIPELINE = textwrap.dedent('''
    import json, os, sys
    from pathlib import Path

    argv = sys.argv[1:]
    root = Path(argv[argv.index("--root") + 1])
    exam = argv[argv.index("--exam") + 1]
    mode = os.environ.get("T438U_MODE", "single")
    out = root / "out" / exam
    (out / "export").mkdir(parents=True, exist_ok=True)
    (out / "extracted").mkdir(parents=True, exist_ok=True)
    (out / "pages").mkdir(parents=True, exist_ok=True)
    (root / "out" / "vendors" / "acme-cloud").mkdir(parents=True, exist_ok=True)
    (root / "out" / "certifications" / "acme-cloud-associate").mkdir(parents=True, exist_ok=True)

    def question(qid, stem):
        return {
            "question_key": qid, "version": 1, "type": "single_choice",
            "domain": "Acme Basics",
            "learner": {
                "stem": [{"type": "paragraph", "content": [{"text": stem}]}],
                "choices": [
                    [{"type": "paragraph", "content": [{"text": "First option"}]}],
                    [{"type": "paragraph", "content": [{"text": "Second option"}]}],
                ],
            },
            "answer": {"answer_key": [0], "status": "owner_key",
                       "scoring_excluded": False, "reviewer_needed": False},
            "difficulty": "easy",
        }

    # The pages stage builds from the research JSON, not from the
    # questions, so the pages exist in both modes.
    (out / "pages" / "exam-hub.json").write_text(
        json.dumps({"page": "exam-hub", "exam_code": exam}), encoding="utf-8")
    (root / "out" / "vendors" / "acme-cloud" / "vendor.json").write_text(
        json.dumps({"page": "vendor", "vendor_slug": "acme-cloud"}), encoding="utf-8")
    (root / "out" / "certifications" / "acme-cloud-associate" / "certification.json").write_text(
        json.dumps({"page": "certification",
                    "certification_slug": "acme-cloud-associate"}), encoding="utf-8")

    if mode == "all":
        exported = []
        cannot = [
            {"question_key": "ACM-100-q001", "reason": "duplicate_of ACM-100-q002"},
            {"question_key": "ACM-100-q002", "reason": "held_source_pdf_page; page 2 could not be read from the source PDF"},
            {"question_key": "ACM-100-q003", "reason": "held_source_image; exhibit image is missing"},
        ]
        validate = {"exam": exam, "pass": False,
                    "validate_site_only_failure": True, "import_ready": False,
                    "failed_stages": ["validate_site"],
                    "failures": ["validate_question_v2.py exit 1"],
                    "held": [], "questions": 0}
        (out / "validate-site-errors.json").write_text(json.dumps({"files": [{
            "file": str(out / (exam + ".site-format.v2.json")), "questions": 0,
            "errors": ["[main schema] $.exam.question_count: 0 is less than the minimum of 1",
                       "[main schema] $.questions: [] should be non-empty"]}]}))
        index_questions = []
        split = {}
        exit_code = 1
    else:
        exported = [
            question("ACM-100-q001", "A good Acme text question one."),
            question("ACM-100-q003", "A good Acme text question two."),
        ]
        cannot = [
            {"question_key": "ACM-100-q002", "reason": "duplicate_of ACM-100-q001"},
        ]
        validate = {"exam": exam, "pass": True,
                    "validate_site_only_failure": False,
                    "import_ready": None, "failures": [], "held": [], "questions": 2}
        index_questions = [{"id": "ACM-100-q001"}, {"id": "ACM-100-q003"}]
        split = {
            "q001": {"pages": [1], "question_images": [], "answer_images": []},
            "q003": {"pages": [3], "question_images": [], "answer_images": []},
        }
        exit_code = 0

    site = {"exam": {"vendor": "Acme Cloud",
                     "certification": "Acme Cloud Associate",
                     "exam_code": exam, "name": "Acme Cloud Associate",
                     "question_count": len(exported)},
            "questions": exported}
    (out / (exam + ".site-format.v2.json")).write_text(json.dumps(site), encoding="utf-8")
    (out / "export" / "cannot-convert.json").write_text(json.dumps(cannot), encoding="utf-8")
    (out / "export" / "technical_report.json").write_text(json.dumps({
        "exam": exam, "detected": 3, "held": len(cannot), "total": 3,
        "by_type": {}, "site_file": str(out / (exam + ".site-format.v2.json")),
    }), encoding="utf-8")
    (out / "questions-index.json").write_text(
        json.dumps({"questions": index_questions}), encoding="utf-8")
    (out / "extracted" / "split.json").write_text(json.dumps(split), encoding="utf-8")
    (out / "validate-site.json").write_text(json.dumps(validate), encoding="utf-8")
    sys.exit(exit_code)
''')


def _acme_v2(count):
    questions = []
    for i in range(1, count + 1):
        questions.append({
            "question_key": "ACM-100-q%03d" % i,
            "type": "single_choice", "topic": "Acme Basics",
            "domain": "Acme Basics",
            "learner": {"choices": [{"id": "A", "text": "Alpha"},
                                    {"id": "B", "text": "Beta"}]},
            "answer": {"status": "verified", "key": ["A"],
                       "reviewer_needed": False,
                       "scoring_excluded": False}})
    return {"exam": {"exam_code": "ACM-100",
                     "name": "Acme Cloud Associate",
                     "vendor": "Acme Cloud",
                     "certification": "Acme Cloud Associate"},
            "questions": questions}


class HoldScopeEndToEndTests(unittest.TestCase):
    """Run run_three_phase.py against the fake pipeline."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="t438u-"))
        self.ws = self.tmp / "ws"
        self.ws.mkdir()
        self.upstream = self.tmp / "upstream"
        (self.upstream / "scripts").mkdir(parents=True)
        (self.upstream / "scripts" / "run_pipeline.py").write_text(
            _FAKE_PIPELINE, encoding="utf-8")
        cfg = self.upstream / "config"
        cfg.mkdir()
        shutil.copy2(VENDOR / "config" / "pipeline.example.yaml",
                     cfg / "pipeline.example.yaml")
        (self.ws / "domains.json").write_text(
            json.dumps({"domains": [{"name": "Acme Basics"}]}),
            encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, mode):
        env = dict(os.environ)
        env["T438U_MODE"] = mode
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        return subprocess.run(
            [sys.executable, str(RUN_THREE_PHASE), "--exam", "ACM-100",
             "--workspace", str(self.ws), "--upstream", str(self.upstream)],
            capture_output=True, text=True, env=env, cwd=str(SKILL),
            timeout=300)

    def _summary(self):
        out = self.ws / "out" / "ACM-100"
        return json.loads(
            (out / "phase-reports" / "public-summary.json").read_text())

    def _reports(self):
        return self.ws / "out" / "ACM-100" / "phase-reports"

    def test_single_held_question_does_not_stop_the_run(self):
        """One held question: the run passes, the rest export, every phase reports."""
        result = self._run("single")
        self.assertEqual(result.returncode, 0,
                         result.stdout + result.stderr)
        summary = self._summary()
        self.assertEqual(summary["run_status"], "ok")
        self.assertEqual(summary["hold_scope"], "question_only")
        self.assertFalse(summary["nothing_exportable_yet"])
        self.assertEqual(summary["held_count"], 1)
        self.assertEqual(summary["held_items"], [
            # ORDER-027 item 2: the public summary carries the
            # reason code only; the duplicate target stays private.
            {"id": "ACM-100-q002", "reason": "duplicate_of",
             "stage": "export",
             "fix_hint": "Duplicate; kept held, no fix needed"},
        ])
        self.assertEqual(summary["held_reason_counts"],
                         {"duplicate_of": 1})
        site = json.loads(
            (self.ws / "out" / "ACM-100" / "ACM-100.site-format.v2.json")
            .read_text())
        self.assertEqual([q["question_key"] for q in site["questions"]],
                         ["ACM-100-q001", "ACM-100-q003"])
        # Every later phase still built and reported.
        reports = self._reports()
        self.assertTrue((reports / "research-worklist.json").is_file())
        self.assertTrue((reports / "domain-mapping.json").is_file())
        self.assertTrue((reports / "content-gate.json").is_file())
        self.assertTrue((reports / "publish-ready.json").is_file())
        self.assertTrue((reports / "spot-check.json").is_file())
        self.assertTrue((reports / "promotion.json").is_file())
        phases = summary["phases_built"]
        self.assertTrue(phases["research"])
        self.assertTrue(phases["domain_mapping"])
        self.assertTrue(phases["content_gate"])
        self.assertTrue(phases["publish_ready"])
        self.assertTrue(phases["promotion"])
        self.assertTrue(phases["exam_pages"])
        self.assertTrue(phases["vendor_pages"])
        self.assertTrue(phases["certification_pages"])
        publish = json.loads((reports / "publish-ready.json").read_text())
        self.assertEqual(publish["counts"]["items"], 2)
        promotion = json.loads((reports / "promotion.json").read_text())
        self.assertEqual(promotion["held_excluded"],
                         [{"id": "ACM-100-q002",
                           "reasons": ["duplicate_of ACM-100-q001"]}])
        self.assertFalse(any("held items remain" in b
                             for b in promotion["blockers"]))

    def test_all_held_exam_still_builds_and_ships_pages_and_research(self):
        """All held: run passes, status says nothing exportable yet AND pages and research built."""
        result = self._run("all")
        self.assertEqual(result.returncode, 0,
                         result.stdout + result.stderr)
        summary = self._summary()
        # ORDER-027 item 4: an all-held run ends with the
        # nothing-exportable-yet status, not ok.
        self.assertEqual(summary["run_status"], "nothing_exportable_yet")
        self.assertEqual(summary["hold_scope"], "question_only")
        self.assertTrue(summary["nothing_exportable_yet"])
        self.assertEqual(summary["held_count"], 3)
        self.assertEqual(
            [item["id"] for item in summary["held_items"]],
            ["ACM-100-q001", "ACM-100-q002", "ACM-100-q003"])
        self.assertEqual(summary["held_reason_counts"], {
            # ORDER-027 item 2: reason codes only.
            "duplicate_of": 1,
            "held_source_pdf_page": 1,
            "held_source_image": 1,
        })
        site = json.loads(
            (self.ws / "out" / "ACM-100" / "ACM-100.site-format.v2.json")
            .read_text())
        self.assertEqual(site["questions"], [])
        # The pages and the research still built and shipped.
        reports = self._reports()
        self.assertTrue((reports / "research-worklist.json").is_file())
        self.assertTrue((reports / "domain-mapping.json").is_file())
        self.assertTrue((reports / "content-gate.json").is_file())
        self.assertTrue((reports / "publish-ready.json").is_file())
        self.assertTrue((reports / "spot-check.json").is_file())
        self.assertTrue((reports / "promotion.json").is_file())
        phases = summary["phases_built"]
        self.assertTrue(phases["research"])
        self.assertTrue(phases["domain_mapping"])
        self.assertTrue(phases["content_gate"])
        self.assertTrue(phases["publish_ready"])
        self.assertTrue(phases["exam_pages"])
        self.assertTrue(phases["vendor_pages"])
        self.assertTrue(phases["certification_pages"])
        publish = json.loads((reports / "publish-ready.json").read_text())
        self.assertEqual(publish["counts"]["items"], 0)
        self.assertFalse(publish["verdict"]["publish_ready"])


class CascadePointUnitTests(unittest.TestCase):
    """Each cascade point on its own, with synthetic Acme fixtures."""

    def test_domain_mapper_writes_a_report_when_the_site_file_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            domains = root / "domains.json"
            domains.write_text(
                json.dumps({"domains": [{"name": "Acme Basics"}]}),
                encoding="utf-8")
            out = root / "domain-mapping.json"
            proc = subprocess.run(
                [sys.executable, str(SKILL / "scripts" / "map_exam_domains.py"),
                 "--questions", str(root / "no-such-site-file.json"),
                 "--domains", str(domains), "--out", str(out)],
                capture_output=True, text=True)
            # 0.2.81 (p079): a 0-question run must not report
            # "mapped" (vacuous with nothing to map). The status
            # is "error" and the reason names the missing input:
            # 0 questions, nothing mapped.
            self.assertEqual(proc.returncode, 2, proc.stderr)
            report = json.loads(out.read_text())
            self.assertEqual(report["status"], "error")
            self.assertEqual(report["question_count"], 0)
            self.assertEqual(report["unmapped_count"], 0)
            self.assertTrue(report["promotion_blocker"])
            self.assertIn("0 questions", report["reason"])
            self.assertIn("nothing mapped", report["reason"])
            self.assertIn("no-such-site-file.json", report["note"])

    def test_domain_mapper_maps_nothing_on_an_empty_site_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            domains = root / "domains.json"
            domains.write_text(
                json.dumps({"domains": [{"name": "Acme Basics"}]}),
                encoding="utf-8")
            site = root / "ACM-100.site-format.v2.json"
            site.write_text(json.dumps(_acme_v2(0)), encoding="utf-8")
            out = root / "domain-mapping.json"
            proc = subprocess.run(
                [sys.executable, str(SKILL / "scripts" / "map_exam_domains.py"),
                 "--questions", str(site),
                 "--domains", str(domains), "--out", str(out)],
                capture_output=True, text=True)
            # 0.2.81 (p079): a 0-question run must not report
            # "mapped" (vacuous with nothing to map).
            self.assertEqual(proc.returncode, 2, proc.stderr)
            report = json.loads(out.read_text())
            self.assertEqual(report["status"], "error")
            self.assertEqual(report["question_count"], 0)
            self.assertIn("nothing was mapped", report["reason"])
            self.assertTrue(report["promotion_blocker"])

    def test_content_gate_writes_a_report_when_the_site_file_is_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            out = root / "content-gate.json"
            proc = subprocess.run(
                [sys.executable, str(SKILL / "scripts" / "check_content_gate.py"),
                 "--site-file", str(root / "no-such-site-file.json"),
                 "--output", str(out)],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 2, proc.stderr)
            report = json.loads(out.read_text())
            self.assertEqual(report["status"], "blocked_needs_content")
            self.assertEqual(report["question_count"], 0)
            self.assertIn("no-such-site-file.json", report["note"])

    def test_release_check_runs_and_reports_on_an_empty_site_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = root / "run"
            run_dir.mkdir()
            (run_dir / "ACM-100.site-format.v2.json").write_text(
                json.dumps(_acme_v2(0)), encoding="utf-8")
            out_dir = root / "release"
            proc = subprocess.run(
                [sys.executable, str(SKILL / "scripts" / "check_release.py"),
                 "--exam", "ACM-100", "--run-dir", str(run_dir),
                 "--output-dir", str(out_dir)],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(
                (out_dir / "release-report.json").read_text())
            self.assertFalse(report["publish_ready"])
            self.assertEqual(
                [g for g in report["gates"] if g["status"] == "fail"], [])

    def test_publish_ready_runs_on_an_empty_site_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site = root / "ACM-100.site-format.v2.json"
            site.write_text(json.dumps(_acme_v2(0)), encoding="utf-8")
            facts = root / "facts.json"
            facts.write_text(json.dumps({"exam_code": "ACM-100"}),
                             encoding="utf-8")
            out = root / "publish-ready.json"
            proc = subprocess.run(
                [sys.executable, str(SKILL / "scripts" / "check_publish_ready.py"),
                 str(site), "--facts", str(facts), "--report", str(out)],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(out.read_text())
            self.assertEqual(report["counts"]["items"], 0)
            self.assertFalse(report["verdict"]["publish_ready"])

    def test_research_worklist_builds_on_an_empty_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            export_dir = root / "export"
            export_dir.mkdir()
            (export_dir / "cannot-convert.json").write_text(
                json.dumps([{"question_key": "ACM-100-q001",
                             "reason": "duplicate_of ACM-100-q002"}]),
                encoding="utf-8")
            out = root / "research-worklist.json"
            proc = subprocess.run(
                [sys.executable,
                 str(SKILL / "scripts" / "build_research_worklist.py"),
                 "--exam", "ACM-100", "--export-dir", str(export_dir),
                 "--output", str(out)],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            report = json.loads(out.read_text())
            self.assertEqual(len(report["held"]), 1)
            self.assertEqual(report["held"][0]["question_key"],
                             "ACM-100-q001")

    def test_promotion_excludes_held_items_instead_of_blocking(self):
        import importlib.util
        script = SKILL / "scripts" / "promote_ready_exam.py"
        spec = importlib.util.spec_from_file_location(
            "promote_ready_exam", script)
        tool = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(tool)
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            site = root / "ACM-100.site-format.v2.json"
            doc = _acme_v2(2)
            for question in doc["questions"]:
                question["version"] = 1
            site.write_text(json.dumps(doc), encoding="utf-8")
            work = {"held": [{"question_key": "ACM-100-q003",
                              "reasons": ["duplicate_of ACM-100-q001"]}],
                    "answer_not_found": [], "missing_exam_facts": []}
            (root / "worklist.json").write_text(
                json.dumps(work), encoding="utf-8")
            (root / "content.json").write_text(
                json.dumps({"status": "passed"}), encoding="utf-8")
            import hashlib
            sha = hashlib.sha256(site.read_bytes()).hexdigest()
            (root / "import.json").write_text(json.dumps({
                "status": "passed", "rejected": [],
                "site_file_sha256": sha}), encoding="utf-8")
            (root / "domains.json").write_text(json.dumps({
                "status": "mapped", "unmapped_count": 0,
                "promotion_blocker": False}), encoding="utf-8")
            (root / "publish-ready.json").write_text(json.dumps({
                "verdict": {"publish_ready": True,
                            "practice_ready": False,
                            "blocked_by_site": [],
                            "exam_checks_failed": []}}),
                encoding="utf-8")
            (root / "package-integrity.json").write_text(json.dumps({
                "status": "pass", "failures": [], "site_sha256": sha}),
                encoding="utf-8")
            ready = root / "ready"
            ready.mkdir()
            out = root / "promotion.json"
            rc = tool.main([
                "--exam", "ACM-100", "--site-file", str(site),
                "--ready-root", str(ready), "--raw-commit", "a" * 40,
                "--worklist", str(root / "worklist.json"),
                "--content-gate", str(root / "content.json"),
                "--import-gate", str(root / "import.json"),
                "--domain-gate", str(root / "domains.json"),
                "--publish-ready", str(root / "publish-ready.json"),
                "--package-integrity",
                str(root / "package-integrity.json"),
                "--output", str(out), "--promote"])
            self.assertEqual(rc, 0)
            decision = json.loads(out.read_text())
            self.assertEqual(decision["status"], "promoted")
            self.assertEqual(decision["held_excluded"],
                             [{"id": "ACM-100-q003",
                               "reasons": ["duplicate_of ACM-100-q001"]}])
            self.assertFalse(any("held items remain" in b
                                 for b in decision["blockers"]))

    def test_batch_summary_names_nothing_exportable_yet(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = root / "ACM-100" / "runs" / "run-001"
            (run_dir / "export").mkdir(parents=True)
            (run_dir / "summary.json").write_text(json.dumps({
                "exam_code": "ACM-100", "run_id": "run-001",
                "exported": 0, "source": "runner",
                "status": "complete", "validate_site": "fail",
                "gate_results": {"pass": 0, "hold": 0,
                                 "uncertain": 0, "fail": 0}}),
                encoding="utf-8")
            (run_dir / "export" / "cannot-convert.json").write_text(
                json.dumps([{"question_key": "ACM-100-q001",
                             "reason": "duplicate_of ACM-100-q002"}]),
                encoding="utf-8")
            entry = batch_summary_mod.summarise_run(run_dir)
            # ORDER-027 item 4: a 0-exported run carries the
            # nothing-exportable-yet status, not complete.
            self.assertEqual(entry["status"], "nothing_exportable_yet")
            self.assertTrue(entry["nothing_exportable_yet"])
            self.assertEqual(entry["hold_scope"], "question_only")
            self.assertEqual(entry["held"],
                             [{"id": "ACM-100-q001",
                               # ORDER-027 item 2: the reason code
                               # only; the duplicate target is private.
                               "reason": "duplicate_of"}])

    def test_batch_summary_single_held_keeps_the_run_complete(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = root / "ACM-100" / "runs" / "run-001"
            (run_dir / "export").mkdir(parents=True)
            (run_dir / "summary.json").write_text(json.dumps({
                "exam_code": "ACM-100", "run_id": "run-001",
                "exported": 2, "source": "runner",
                "status": "complete", "validate_site": "pass",
                "gate_results": {"pass": 1, "hold": 0,
                                 "uncertain": 0, "fail": 0}}),
                encoding="utf-8")
            (run_dir / "export" / "cannot-convert.json").write_text(
                json.dumps([{"question_key": "ACM-100-q003",
                             "reason": "duplicate_of ACM-100-q001"}]),
                encoding="utf-8")
            entry = batch_summary_mod.summarise_run(run_dir)
            self.assertEqual(entry["status"], "complete")
            self.assertFalse(entry["nothing_exportable_yet"])
            self.assertEqual(entry["hold_scope"], "question_only")

    def test_batch_status_all_held_is_held_with_nothing_exportable_yet(self):
        summary = {
            "batch_id": "batch-001",
            "generated_at": "2026-12-06T13:00:00Z",
            "exams": [{"exam_code": "ACM-100", "exported": 0,
                       "held": [{"id": "q001",
                                 "reason": "duplicate_of q002"}],
                       "validate_site": "fail",
                       "gate_results": {"pass": 0, "hold": 0,
                                        "uncertain": 0, "fail": 0},
                       "source": "runner"}],
            "combined_queue": [],
            "cross_exam_duplicates": [],
        }
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = root / "run-001"
            run_dir.mkdir()
            (run_dir / "run.json").write_text(json.dumps({
                "exam": "ACM-100", "vendor": "Acme Cloud",
                "cert": "Acme Cloud Associate",
                "run_id": "run-001"}), encoding="utf-8")
            _per_run, combined = batch_status_mod.build_statuses(
                [run_dir], summary)
            entry = combined["exams"][0]
            self.assertEqual(entry["state"], "held")
            self.assertTrue(entry["nothing_exportable_yet"])
            self.assertEqual(entry["hold_scope"], "question_only")


if __name__ == "__main__":
    unittest.main()
