"""ORDER-020 W0 regression tests: source-material holds must never stop a run.

A failure caused only by the source material (a bad PDF page, a
question image) holds that item with a machine-readable reason and
builds everything else. Only a builder/script fault may fail a run.

The fake pipeline writes a minimal run tree, then calls the REAL
vendor stage_validate_site from the vendor tree under test
(W0_VENDOR_DIR, default the skill vendor tree). Test 1 has one
unreadable PDF page (q002, held at export by the real export_one
reason) and one broken question image (q003, held at validate by
the real validator): the run passes, both items are held with
held_source_pdf_page / held_source_image, and q001/q004 export.
Test 2 injects a script fault (the validator exits 0 but writes
no held-items file, which the fixed stage must catch): the run
fails loudly. Both tests must fail on the unpatched tree: test 1
because the old stage fails the run on the missing media file,
test 2 because the old stage never asks for the held file and the
run passes silently.

Synthetic fixtures only: no real exam text, keys or images.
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


_FAKE_PIPELINE = textwrap.dedent('''
    import json, os, sys
    from pathlib import Path

    argv = sys.argv[1:]
    root = Path(argv[argv.index("--root") + 1])
    exam = argv[argv.index("--exam") + 1]
    out = root / "out" / exam
    (out / "export").mkdir(parents=True, exist_ok=True)
    (out / "media" / "src").mkdir(parents=True, exist_ok=True)
    (out / "extracted").mkdir(parents=True, exist_ok=True)

    from PIL import Image
    Image.new("RGB", (10, 10)).save(out / "media" / "src" / "p-1.jpg", "JPEG")

    def question(qid, stem, with_image=False):
        # Real site shape (see the Run F site file): question_key,
        # version, type, domain, learner stem/choices, answer with
        # answer_key + status. Synthetic text only.
        q = {
            "question_key": qid, "version": 1, "type": "single_choice",
            "domain": "One Domain",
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
        if with_image:
            q["learner"]["media"] = [
                {"url": "/storage/%s/media/p-3.jpg" % exam,
                 "alt": "A test exhibit image."}]
        return q

    site = {"exam": {"vendor": "Test", "certification": exam,
                     "exam_code": exam, "name": exam, "question_count": 3},
            "questions": [
                question("TEST-W0-q001", "A good text question one."),
                question("TEST-W0-q003", "A question whose exhibit image is missing.", True),
                question("TEST-W0-q004", "A good text question two."),
            ]}
    (out / (exam + ".site-format.v2.json")).write_text(json.dumps(site), encoding="utf-8")

    cannot = [{"question_key": "TEST-W0-q002",
               "reason": "held_source_pdf_page; page 2 could not be read from the source PDF",
               "ocr_confidence": None}]
    (out / "export" / "cannot-convert.json").write_text(json.dumps(cannot), encoding="utf-8")

    index = {"questions": [{"id": "TEST-W0-q001"}, {"id": "TEST-W0-q004"}]}
    (out / "questions-index.json").write_text(json.dumps(index), encoding="utf-8")

    split = {
        "q001": {"pages": [1], "question_images": ["p-1.jpg"], "answer_images": []},
        "q004": {"pages": [3], "question_images": [], "answer_images": []},
    }
    (out / "extracted" / "split.json").write_text(json.dumps(split), encoding="utf-8")

    vendor = Path(os.environ["W0_VENDOR_DIR"])
    sys.path.insert(0, str(vendor / "scripts"))
    import run_pipeline as rp
    import paths as P

    P.set_root(str(root))
    if os.environ.get("W0_FAULT") == "missing-held-file":
        rp._run_check = lambda *a, **k: 0
    logf = open(root / "validate-stage.log", "w", encoding="utf-8")
    opts = type("Opts", (), {})()
    rp.stage_validate_site(opts, logf, exam)
    logf.close()
    if getattr(opts, "validate_site_failures", None):
        # The real run_pipeline.main marks a validate_site-only
        # failure on the report, which lets run_three_phase tell a
        # validate_site failure apart from any other pipeline failure.
        # The fake pipeline runs the single stage, so it is the only
        # failed stage by construction.
        report = out / "validate-site.json"
        if report.is_file():
            data = json.loads(report.read_text(encoding="utf-8"))
            data["validate_site_only_failure"] = True
            data["failed_stages"] = ["validate_site"]
            report.write_text(json.dumps(data), encoding="utf-8")
        sys.exit(1)
''')


class SourceHoldsEndToEndTests(unittest.TestCase):
    """Run run_three_phase.py against the fake pipeline."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="w0-"))
        self.ws = self.tmp / "ws"
        self.ws.mkdir()
        self.upstream = self.tmp / "upstream"
        (self.upstream / "scripts").mkdir(parents=True)
        (self.upstream / "scripts" / "run_pipeline.py").write_text(
            _FAKE_PIPELINE, encoding="utf-8")
        # The real upstream ships config/pipeline.example.yaml, which
        # the validate stage loads through config_load; the fake
        # upstream needs the same file or the stage exits before it
        # starts.
        cfg = self.upstream / "config"
        cfg.mkdir()
        shutil.copy2(VENDOR / "config" / "pipeline.example.yaml",
                     cfg / "pipeline.example.yaml")
        (self.ws / "domains.json").write_text(
            json.dumps({"domains": [{"name": "One Domain"}]}), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _run(self, fault=None):
        env = dict(os.environ)
        env["W0_VENDOR_DIR"] = os.environ.get("W0_VENDOR_DIR", str(VENDOR))
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        if fault:
            env["W0_FAULT"] = fault
        return subprocess.run(
            [sys.executable, str(RUN_THREE_PHASE), "--exam", "TEST-W0",
             "--workspace", str(self.ws), "--upstream", str(self.upstream)],
            capture_output=True, text=True, env=env, cwd=str(SKILL),
            timeout=300)

    def test_source_holds_pass_and_everything_else_exports(self):
        """One unreadable page + one broken image: run passes, both held."""
        result = self._run()
        out = self.ws / "out" / "TEST-W0"
        summary = json.loads((out / "phase-reports" / "public-summary.json").read_text())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(summary["run_status"], "ok")
        self.assertEqual(summary["held_count"], 2)
        self.assertEqual(summary["held_items"], [
            {"id": "TEST-W0-q002",
             # ORDER-027 item 2: the public summary carries the
             # reason code and a generic hint only; the page detail
             # and the media file name stay private.
             "reason": "held_source_pdf_page",
             "stage": "export",
             "fix_hint": "Repair or re-extract the source PDF page, then rebuild"},
            {"id": "TEST-W0-q003",
             "reason": "held_source_image",
             "stage": "validate_site",
             "fix_hint": "Restore the exhibit image in the run media, then rebuild"},
        ])
        self.assertEqual(summary["held_out_of_scope_count"], 0)
        site = json.loads((out / "TEST-W0.site-format.v2.json").read_text())
        self.assertEqual([q["question_key"] for q in site["questions"]],
                         ["TEST-W0-q001", "TEST-W0-q004"])
        validate = json.loads((out / "validate-site.json").read_text())
        self.assertTrue(validate["pass"])
        self.assertEqual(len(validate["held"]), 1)
        self.assertEqual(validate["held"][0]["id"], "TEST-W0-q003")
        spot = json.loads((out / "phase-reports" / "spot-check.json").read_text())
        by_id = {item["id"]: item for item in spot["items"]}
        self.assertEqual(by_id["TEST-W0-q001"]["page"], 1)
        self.assertEqual(by_id["TEST-W0-q001"]["image_status"], "available")
        self.assertEqual(by_id["TEST-W0-q001"]["image_files"], ["p-1.jpg"])
        self.assertEqual(by_id["TEST-W0-q004"]["page"], 3)
        self.assertEqual(by_id["TEST-W0-q004"]["image_status"], "not_available")

    def test_missing_held_file_fails_the_run_loudly(self):
        """A script fault (validator exits 0, no held file): run fails."""
        result = self._run(fault="missing-held-file")
        out = self.ws / "out" / "TEST-W0"
        summary = json.loads((out / "phase-reports" / "public-summary.json").read_text())
        self.assertNotEqual(result.returncode, 0)
        self.assertEqual(summary["run_status"], "failed")
        self.assertIn("validate_site", summary["run_failed_step"])


if __name__ == "__main__":
    unittest.main()
