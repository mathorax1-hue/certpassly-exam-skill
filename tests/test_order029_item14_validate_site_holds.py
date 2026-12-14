"""ORDER-029 item 14 regression tests: a validate_site failure names
and holds only the failing question (t438u).

The 312-50V13 batch 4 run 47687257921 failed at validate_site with
a bare "validate_question_v2.py exit 1": validate-site.json had
pass false, failures ["validate_question_v2.py exit 1"], held [],
and validate-site-held.json was "[]". The failing question was
neither named nor held, and the whole exam failed for one bad
question.

The fix (vendor patch, provisionally p073): with --held-out, the
validator names each failing question by its question key, holds
only that question with reason held_validate_site, removes it from
the site file, and the rest of the exam still validates and
exports. Without --held-out the validator is unchanged: it still
exits 1 on any error, so standalone checks stay strict. A file
level error (one that names no question) still fails the run
loudly, and the failing questions are still named in the held
file and in validate-site.json.

All fixtures are synthetic; Acme Cloud, exam ACM-100, no real
exam text is used. Skipped unless a patched upstream checkout is
available (CERTPASSLY_UPSTREAM or skill/vendor/certpassly-exam-pipeline).
"""
from __future__ import annotations

import io
import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT
RUN_THREE_PHASE = SKILL / "scripts" / "run_three_phase.py"


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "validate_question_v2.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "validate_question_v2.py").is_file():
        return vend
    return None


UP = _upstream_dir()


def _load(name):
    if UP is None:
        return None
    sys.path.insert(0, str(UP / "scripts"))
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        name, UP / "scripts" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


VQ = _load("validate_question_v2") if UP is not None else None


def _para(text):
    return [{"type": "paragraph", "content": [{"text": text}]}]


def _question(key, stem, url=None):
    learner = {"stem": _para(stem),
               "choices": [_para("First option"), _para("Second option")]}
    if url:
        learner["media"] = [{"url": url, "alt": "exhibit"}]
    return {"question_key": key, "version": 1, "type": "single_choice",
            "domain": "Acme Basics", "learner": learner,
            "answer": {"answer_key": [0], "status": "owner_key"}}


def _doc(questions, exam=None):
    exam = exam or {"vendor": "Acme Cloud",
                    "certification": "Acme Cloud Associate",
                    "exam_code": "ACM-100", "name": "Acme Cloud Associate"}
    return {"exam": exam, "questions": questions}


def _bad_doc():
    # q002 carries angle bracket text in its stem, the shape of
    # the 312-50V13 / DEV-501 failure: the HTML check rejects it.
    return _doc([
        _question("ACM-100-q001",
                  "First synthetic stem about Acme Cloud storage."),
        _question("ACM-100-q002",
                  "Second synthetic stem with <angle> bracket text."),
        _question("ACM-100-q003",
                  "Third synthetic stem about Acme Cloud networking."),
    ])


@unittest.skipUnless(UP is not None, "patched upstream checkout not found")
class QuestionKeyForErrorTests(unittest.TestCase):
    def test_index_form_names_the_key(self):
        qs = [_question("ACM-100-q001", "First stem"),
              _question("ACM-100-q002", "Second stem")]
        self.assertEqual(
            VQ.question_key_for_error(
                "$.questions[1].learner.stem[0].content[0].text: HTML or "
                "script is not allowed", qs),
            ("ACM-100-q002", 1))

    def test_key_prefix_form_names_the_key(self):
        qs = [_question("ACM-100-q001", "First stem"),
              _question("ACM-100-q002", "Second stem")]
        self.assertEqual(
            VQ.question_key_for_error(
                "ACM-100-q002: media url media/p-2.jpg is not an allowed "
                "link", qs),
            ("ACM-100-q002", 1))

    def test_file_level_error_names_no_question(self):
        qs = [_question("ACM-100-q001", "First stem")]
        self.assertEqual(
            VQ.question_key_for_error(
                "$.exam: 'vendor' is a required property", qs),
            (None, None))
        self.assertEqual(
            VQ.question_key_for_error(
                "file is not a site format v2 exam object", qs),
            (None, None))

    def test_keyless_question_is_named_by_position(self):
        qs = [{"version": 1, "type": "single_choice"}]
        self.assertEqual(
            VQ.question_key_for_error("$.questions[0]: missing key", qs),
            ("$.questions[0]", 0))


@unittest.skipUnless(UP is not None, "patched upstream checkout not found")
class SplitValidationHoldsTests(unittest.TestCase):
    def test_one_bad_question_becomes_one_hold(self):
        errs = [
            "$.questions[1].learner.stem[0].content[0].text: HTML or "
            "script is not allowed",
            "$.questions[1].learner.stem.0: not valid under any schema",
        ]
        holds, remaining = VQ.split_validation_holds(
            errs, _bad_doc()["questions"])
        self.assertEqual(remaining, [])
        self.assertEqual(holds, [{
            "id": "ACM-100-q002", "reason": "held_validate_site",
            "stage": "validate_site",
            "fix_hint": "Fix the validation failure for that question, "
                        "then rebuild",
            # p077: the hold carries the public-safe form of each
            # error for the question, so the stored files say why
            # it was held. Without a doc the form is "<path>:
            # <reason_code>"; with a doc it is "<key>: <code> at
            # <path>".
            "detail": [
                "$.questions[1].learner.stem[0].content[0].text: "
                "html_not_allowed",
                "$.questions[1].learner.stem.0: schema_error",
            ]}])

    def test_each_failing_question_gets_its_own_hold(self):
        errs = [
            "$.questions[0]: duplicate question text of ACM-100-q002",
            "$.questions[1].learner.stem[0].content[0].text: HTML or "
            "script is not allowed",
        ]
        qs = [_question("ACM-100-q001", "Same synthetic stem"),
              _question("ACM-100-q002", "Same synthetic stem")]
        holds, remaining = VQ.split_validation_holds(errs, qs)
        self.assertEqual(remaining, [])
        self.assertEqual([h["id"] for h in holds],
                         ["ACM-100-q001", "ACM-100-q002"])
        self.assertTrue(all(h["reason"] == "held_validate_site"
                            for h in holds))

    def test_file_level_error_holds_nothing_for_itself(self):
        errs = ["$.exam: 'vendor' is a required property"]
        holds, remaining = VQ.split_validation_holds(
            errs, _bad_doc()["questions"])
        self.assertEqual(holds, [])
        self.assertEqual(remaining, errs)

    def test_file_level_error_still_fails_but_the_question_hold_is_kept(self):
        errs = ["$.exam: 'vendor' is a required property",
                "$.questions[1].learner.stem[0].content[0].text: HTML or "
                "script is not allowed"]
        holds, remaining = VQ.split_validation_holds(
            errs, _bad_doc()["questions"])
        self.assertEqual([h["id"] for h in holds], ["ACM-100-q002"])
        self.assertEqual(remaining,
                         ["$.exam: 'vendor' is a required property"])

    def test_no_errors_give_no_holds(self):
        self.assertEqual(VQ.split_validation_holds([], []), ([], []))


@unittest.skipUnless(UP is not None, "patched upstream checkout not found")
class ValidatorHeldOutTests(unittest.TestCase):
    def _site(self, tmp, doc):
        site = Path(tmp) / "ACM-100.site-format.v2.json"
        site.write_text(json.dumps(doc), encoding="utf-8")
        return site

    def _media(self, tmp):
        media = Path(tmp) / "media" / "src"
        media.mkdir(parents=True)
        return media

    def test_one_bad_question_is_named_and_held_and_the_run_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = self._media(tmp)
            site = self._site(tmp, _bad_doc())
            held = Path(tmp) / "held.json"
            out = io.StringIO()
            with redirect_stdout(out):
                rc = VQ.main(["--media-dir", str(media),
                              "--held-out", str(held), str(site)])
            self.assertEqual(rc, 0, out.getvalue())
            self.assertIn("HOLD", out.getvalue())
            self.assertIn("ACM-100-q002", out.getvalue())
            self.assertIn("held_validate_site", out.getvalue())
            self.assertIn("holds=1", out.getvalue())
            self.assertIn("PASS", out.getvalue())
            data = json.loads(held.read_text(encoding="utf-8"))
            self.assertEqual(data, [{
                "id": "ACM-100-q002", "reason": "held_validate_site",
                "stage": "validate_site",
                "fix_hint": "Fix the validation failure for that "
                            "question, then rebuild",
                # p077: the hold carries the public-safe form of
                # each error, so the stored files say why it was
                # held. No question text appears in the detail.
                "detail": [
                    "ACM-100-q002: schema_choice at "
                    "$.questions[1].learner.stem[0]",
                    "ACM-100-q002: html_not_allowed at "
                    "$.questions[1].learner.stem[0].content[0].text",
                    "ACM-100-q002: schema_choice at "
                    "$.questions[1].learner.stem.0",
                ]}])

    def test_without_held_out_the_same_file_still_fails_but_names_it(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = self._media(tmp)
            site = self._site(tmp, _bad_doc())
            out = io.StringIO()
            with redirect_stdout(out):
                rc = VQ.main(["--media-dir", str(media), str(site)])
            self.assertEqual(rc, 1, out.getvalue())
            self.assertIn("ACM-100-q002", out.getvalue())
            self.assertIn("FAIL", out.getvalue())

    def test_duplicate_stem_holds_only_the_second_question(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = self._media(tmp)
            site = self._site(tmp, _doc([
                _question("ACM-100-q001", "Same synthetic stem"),
                _question("ACM-100-q002", "Same synthetic stem"),
                _question("ACM-100-q003",
                          "Third synthetic stem about networking")]))
            held = Path(tmp) / "held.json"
            out = io.StringIO()
            with redirect_stdout(out):
                rc = VQ.main(["--media-dir", str(media),
                              "--held-out", str(held), str(site)])
            self.assertEqual(rc, 0, out.getvalue())
            data = json.loads(held.read_text(encoding="utf-8"))
            self.assertEqual([h["id"] for h in data], ["ACM-100-q002"])
            self.assertEqual(data[0]["reason"], "held_validate_site")

    def test_file_level_error_still_fails_and_holds_nothing(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = self._media(tmp)
            bad_exam = {"certification": "Acme Cloud Associate",
                        "exam_code": "ACM-100",
                        "name": "Acme Cloud Associate"}
            site = self._site(tmp, _doc(
                [_question("ACM-100-q001", "First synthetic stem")],
                exam=bad_exam))
            held = Path(tmp) / "held.json"
            out = io.StringIO()
            with redirect_stdout(out):
                rc = VQ.main(["--media-dir", str(media),
                              "--held-out", str(held), str(site)])
            self.assertEqual(rc, 1, out.getvalue())
            self.assertIn("FAIL", out.getvalue())
            self.assertEqual(json.loads(held.read_text(encoding="utf-8")),
                             [])

    def test_mixed_file_and_question_errors_fail_but_name_the_hold(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = self._media(tmp)
            bad_exam = {"certification": "Acme Cloud Associate",
                        "exam_code": "ACM-100",
                        "name": "Acme Cloud Associate"}
            site = self._site(tmp, _doc(
                [_question("ACM-100-q001",
                           "First synthetic stem about storage."),
                 _question("ACM-100-q002",
                           "Second synthetic stem with <angle> text.")],
                exam=bad_exam))
            held = Path(tmp) / "held.json"
            out = io.StringIO()
            with redirect_stdout(out):
                rc = VQ.main(["--media-dir", str(media),
                              "--held-out", str(held), str(site)])
            self.assertEqual(rc, 1, out.getvalue())
            data = json.loads(held.read_text(encoding="utf-8"))
            self.assertEqual([h["id"] for h in data], ["ACM-100-q002"])
            self.assertEqual(data[0]["reason"], "held_validate_site")


@unittest.skipUnless(UP is not None, "patched upstream checkout not found")
class StageValidateSiteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root = self.base / "ws"
        (self.root / "out" / "ACM-100" / "media" / "src").mkdir(parents=True)
        site = self.root / "out" / "ACM-100" / "ACM-100.site-format.v2.json"
        site.write_text(json.dumps(_bad_doc()), encoding="utf-8")
        self.site = site
        self.old_env = {k: os.environ.get(k) for k in (
            "CERTPASSLY_DEDUPE_SKILL_ROOT", "CERTPASSLY_RECEIPT_SKILL_ROOT",
            "CERTPASSLY_ROOT")}
        os.environ["CERTPASSLY_DEDUPE_SKILL_ROOT"] = str(ROOT)
        os.environ["CERTPASSLY_RECEIPT_SKILL_ROOT"] = str(ROOT)
        import run_pipeline as rp_mod
        import paths as paths_mod
        self.rp = rp_mod
        self.paths = paths_mod
        self.old_root = paths_mod.root() if hasattr(paths_mod, "root") else None
        paths_mod.set_root(str(self.root))

    def tearDown(self):
        self.paths.set_root(self.old_root) if self.old_root else None
        for key, val in self.old_env.items():
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val
        self.tmp.cleanup()

    def _stage(self):
        logf = open(self.base / "stage.log", "w", encoding="utf-8")
        try:
            self.rp.stage_validate_site(type("Opts", (), {})(), logf,
                                        "ACM-100")
        finally:
            logf.close()

    def test_one_bad_question_is_held_and_the_stage_passes(self):
        self._stage()
        report = json.loads(
            (self.root / "out" / "ACM-100" / "validate-site.json")
            .read_text(encoding="utf-8"))
        self.assertTrue(report["pass"], report)
        self.assertEqual(report["failures"], [])
        self.assertEqual(report["questions"], 2)
        self.assertEqual(report["held"], [{
            "id": "ACM-100-q002", "reason": "held_validate_site",
            "stage": "validate_site",
            "fix_hint": "Fix the validation failure for that question, "
                        "then rebuild",
            # p077: the hold carries the public-safe form of each
            # error, so the stored files say why it was held.
            "detail": [
                "ACM-100-q002: schema_choice at "
                "$.questions[1].learner.stem[0]",
                "ACM-100-q002: html_not_allowed at "
                "$.questions[1].learner.stem[0].content[0].text",
                "ACM-100-q002: schema_choice at "
                "$.questions[1].learner.stem.0",
            ]}])
        self.assertTrue(
            (self.root / "out" / "ACM-100" / "validate-site-held.json")
            .is_file())
        kept = [q["question_key"] for q in
                json.loads(self.site.read_text(encoding="utf-8"))["questions"]]
        self.assertEqual(kept, ["ACM-100-q001", "ACM-100-q003"])

    def test_file_level_error_fails_but_still_names_the_hold(self):
        bad_exam = {"certification": "Acme Cloud Associate",
                    "exam_code": "ACM-100", "name": "Acme Cloud Associate"}
        self.site.write_text(json.dumps(_doc(
            [_question("ACM-100-q001",
                       "First synthetic stem about storage."),
             _question("ACM-100-q002",
                       "Second synthetic stem with <angle> text.")],
            exam=bad_exam)), encoding="utf-8")
        self._stage()
        report = json.loads(
            (self.root / "out" / "ACM-100" / "validate-site.json")
            .read_text(encoding="utf-8"))
        self.assertFalse(report["pass"], report)
        self.assertTrue(report["failures"], report)
        self.assertEqual([h["id"] for h in report["held"]],
                         ["ACM-100-q002"])
        self.assertEqual(report["held"][0]["reason"], "held_validate_site")


_FAKE_PIPELINE = textwrap.dedent('''\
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

    def para(text):
        return [{"type": "paragraph", "content": [{"text": text}]}]

    def question(qid, stem):
        return {
            "question_key": qid, "version": 1, "type": "single_choice",
            "domain": "One Domain",
            "learner": {
                "stem": para(stem),
                "choices": [
                    para("First option"),
                    para("Second option"),
                ],
            },
            "answer": {"answer_key": [0], "status": "owner_key",
                       "scoring_excluded": False, "reviewer_needed": False},
            "difficulty": "easy",
        }

    site = {"exam": {"vendor": "Test", "certification": exam,
                     "exam_code": exam, "name": exam, "question_count": 3},
            "questions": [
                question("ACM-100-q001", "A good text question one."),
                question("ACM-100-q002",
                         "A question with <angle> bracket text."),
                question("ACM-100-q003", "A good text question two."),
            ]}
    (out / (exam + ".site-format.v2.json")).write_text(json.dumps(site), encoding="utf-8")

    index = {"questions": [{"id": "ACM-100-q001"}, {"id": "ACM-100-q003"}]}
    (out / "questions-index.json").write_text(json.dumps(index), encoding="utf-8")

    split = {
        "q001": {"pages": [1], "question_images": ["p-1.jpg"], "answer_images": []},
        "q003": {"pages": [3], "question_images": [], "answer_images": []},
    }
    (out / "extracted" / "split.json").write_text(json.dumps(split), encoding="utf-8")

    vendor = Path(os.environ["ITEM14_VENDOR_DIR"])
    sys.path.insert(0, str(vendor / "scripts"))
    import run_pipeline as rp
    import paths as P

    P.set_root(str(root))
    logf = open(root / "validate-stage.log", "w", encoding="utf-8")
    opts = type("Opts", (), {})()
    rp.stage_validate_site(opts, logf, exam)
    logf.close()
    if getattr(opts, "validate_site_failures", None):
        report = out / "validate-site.json"
        if report.is_file():
            data = json.loads(report.read_text(encoding="utf-8"))
            data["validate_site_only_failure"] = True
            data["failed_stages"] = ["validate_site"]
            report.write_text(json.dumps(data), encoding="utf-8")
        sys.exit(1)
''')


@unittest.skipUnless(UP is not None, "patched upstream checkout not found")
class ValidateSiteHoldEndToEndTests(unittest.TestCase):
    """Run run_three_phase.py against the fake pipeline.

    One bad question must not fail the run: it is held with
    held_validate_site, the other two questions export, and the
    public summary names the held question with its reason code.
    """

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="item14-"))
        self.ws = self.tmp / "ws"
        self.ws.mkdir()
        self.upstream = self.tmp / "upstream"
        (self.upstream / "scripts").mkdir(parents=True)
        (self.upstream / "scripts" / "run_pipeline.py").write_text(
            _FAKE_PIPELINE, encoding="utf-8")
        cfg = self.upstream / "config"
        cfg.mkdir()
        shutil.copy2(UP / "config" / "pipeline.example.yaml",
                     cfg / "pipeline.example.yaml")
        (self.ws / "domains.json").write_text(
            json.dumps({"domains": [{"name": "One Domain"}]}), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_one_bad_question_does_not_fail_the_run(self):
        env = dict(os.environ)
        env["ITEM14_VENDOR_DIR"] = os.environ.get("ITEM14_VENDOR_DIR", str(UP))
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        result = subprocess.run(
            [sys.executable, str(RUN_THREE_PHASE), "--exam", "ACM-100",
             "--workspace", str(self.ws), "--upstream", str(self.upstream)],
            capture_output=True, text=True, env=env, cwd=str(SKILL),
            timeout=300)
        out = self.ws / "out" / "ACM-100"
        summary = json.loads(
            (out / "phase-reports" / "public-summary.json")
            .read_text(encoding="utf-8"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(summary["run_status"], "ok")
        self.assertEqual(summary["held_count"], 1)
        # Step 6: the held entry now carries the p077 detail list
        # (public-safe reason codes, no question text) into the
        # summary, because 0.2.81 p077 writes it and the branch
        # _collect_held_items carries it through. The detail is
        # the reason the item is held; without it the summary
        # entry would be as reasonless as the old held file.
        self.assertEqual(summary["held_items"], [{
            "id": "ACM-100-q002", "reason": "held_validate_site",
            "stage": "validate_site",
            "fix_hint": "Fix the validation failure for that question, "
                        "then rebuild",
            "detail": [
                "ACM-100-q002: schema_choice at "
                "$.questions[1].learner.stem[0]",
                "ACM-100-q002: html_not_allowed at "
                "$.questions[1].learner.stem[0].content[0].text",
                "ACM-100-q002: schema_choice at "
                "$.questions[1].learner.stem.0"]}])
        site = json.loads(
            (out / "ACM-100.site-format.v2.json").read_text(encoding="utf-8"))
        self.assertEqual([q["question_key"] for q in site["questions"]],
                         ["ACM-100-q001", "ACM-100-q003"])
        # p078: the exam-block question_count matches the site
        # file. The fake pipeline wrote question_count 3; one
        # question was held at validate_site and removed, so the
        # block must read 2, not 3.
        self.assertEqual(site["exam"]["question_count"],
                         len(site["questions"]))
        self.assertEqual(site["exam"]["question_count"], 2)
        validate = json.loads((out / "validate-site.json").read_text())
        self.assertTrue(validate["pass"])
        self.assertEqual(len(validate["held"]), 1)
        self.assertEqual(validate["held"][0]["id"], "ACM-100-q002")


if __name__ == "__main__":
    unittest.main()
