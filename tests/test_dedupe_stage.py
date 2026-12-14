"""Tests for rollout step 5b (skill 0.2.25): the dedupe stage on the
run path between extract and export.

The stage order is intake, extract, dedupe, export, validate_site,
package. A fixture exam with one exact and one near duplicate flows
through dedupe, then export, then validate_site, and passes. The held
copy is absent from the site file. The check-only pass finds zero.
The dedupe report holds ids, hashes and scores only, no question text.

All fixtures here are synthetic; no real exam text is used.

Skipped unless a patched upstream checkout is available
(CERTPASSLY_UPSTREAM or skill/vendor/certpassly-exam-pipeline).
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SKILL_ROOT = ROOT


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "run_pipeline.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "run_pipeline.py").is_file():
        return vend
    return None


UP = _upstream_dir()


def _load_upstream(name):
    if UP is None:
        return None
    # ORDER-014B item 1 (p045): CERTPASSLY_SKILL_ROOT is the upstream
    # checkout (it holds reference/site-format), not the skill folder.
    # The dedupe stage finds the skill through
    # CERTPASSLY_DEDUPE_SKILL_ROOT; the upstream checkout is UP.
    os.environ["CERTPASSLY_DEDUPE_SKILL_ROOT"] = str(SKILL_ROOT)
    os.environ["CERTPASSLY_SKILL_ROOT"] = str(UP)
    sys.path.insert(0, str(UP / "scripts"))
    spec = importlib.util.spec_from_file_location(
        name, UP / "scripts" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


RUN_PIPELINE = _load_upstream("run_pipeline") if UP is not None else None
BUILD_EXPORT = _load_upstream("build_technical_export") if UP is not None else None
VALIDATE = _load_upstream("validate_question_v2") if UP is not None else None

# Synthetic fixture: one original, one exact duplicate, one near
# duplicate. No real exam text.
STEM = "Which color is the sky on a clear day in the test town?"
NEAR_STEM = "Which color is the sky on a clear day in the test town near the river?"
OPTIONS = {"a": "Blue", "b": "Green", "c": "Red", "d": "Yellow"}


def _split_fixture():
    return {
        "q001": {"question_key": "q001", "source_number": 1, "stem": STEM,
                 "options": dict(OPTIONS), "answer_raw": "a",
                 "question_images": [], "answer_images": []},
        "q002": {"question_key": "q002", "source_number": 2, "stem": STEM,
                 "options": dict(OPTIONS), "answer_raw": "a",
                 "question_images": [], "answer_images": []},
        "q003": {"question_key": "q003", "source_number": 3, "stem": NEAR_STEM,
                 "options": dict(OPTIONS), "answer_raw": "a",
                 "question_images": [], "answer_images": []},
    }


def _site_file(exam, kept):
    """Minimal v2 site file from the kept split items."""
    questions = []
    for key in sorted(kept):
        item = kept[key]
        questions.append({
            "question_key": "%s-%s" % (exam, key),
            "version": 1,
            "type": "single_choice",
            "domain": "Unassigned",
            "learner": {
                "stem": [{"type": "paragraph",
                          "content": [{"text": item["stem"]}]}],
                "choices": [[{"type": "paragraph",
                              "content": [{"text": text}]}]
                            for text in item["options"].values()],
            },
            "answer": {"answer_key": [0], "status": "owner_key"},
        })
    return {
        "exam": {"vendor": "Test", "certification": exam,
                 "exam_code": exam, "name": exam,
                 "question_count": len(questions)},
        "questions": questions,
    }


@unittest.skipUnless(UP is not None, "no patched upstream checkout")
class DedupeStageTests(unittest.TestCase):
    def test_stage_order(self):
        self.assertEqual(
            RUN_PIPELINE.TECHNICAL_STAGES,
            ["intake", "extract", "dedupe", "export", "validate_site",
             "package"])
        names = [s[0] for s in RUN_PIPELINE.STAGES]
        self.assertEqual(names.index("dedupe"),
                         names.index("extract") + 1)
        self.assertEqual(names.index("export"),
                         names.index("dedupe") + 1)
        self.assertIn("dedupe", RUN_PIPELINE.HANDLERS)

    def test_fixture_flow(self):
        exam = "TEST-5B"
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out" / exam
            (out / "extracted").mkdir(parents=True)
            split = _split_fixture()
            (out / "extracted" / "split.json").write_text(
                json.dumps(split, indent=2), encoding="utf-8")
            env = dict(os.environ)
            env["CERTPASSLY_DEDUPE_SKILL_ROOT"] = str(SKILL_ROOT)
            env["CERTPASSLY_SKILL_ROOT"] = str(UP)
            env["PYTHONPATH"] = str(UP / "scripts")
            stage = UP / "scripts" / "dedupe_stage.py"
            # Dedupe stage: Pass 0a and Pass 0b on split.json.
            r = subprocess.run(
                [sys.executable, str(stage), "--exam", exam,
                 "--out-dir", str(out), "--mode", "dedupe"],
                capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            report_path = out / "phase-reports" / "dedupe-report.json"
            self.assertTrue(report_path.is_file())
            report = json.loads(report_path.read_text(encoding="utf-8"))
            counts = report["counts"]
            self.assertEqual(counts["questions_in"], 3)
            self.assertEqual(counts["questions_kept"], 1)
            self.assertEqual(counts["duplicates_held"], 2)
            self.assertEqual(counts["exact_text"], 1)
            self.assertEqual(counts["near_duplicate"], 1)
            self.assertEqual(report["held_keys"], ["q002", "q003"])
            self.assertEqual(report["kept_keys"], ["q001"])
            # The report holds ids, hashes and scores only.
            blob = json.dumps(report)
            self.assertNotIn("Which color", blob)
            self.assertNotIn("Blue", blob)
            # Export: the held keys are skipped, so only q001 is kept.
            held = BUILD_EXPORT.load_dedupe_held(out)
            self.assertEqual(held, {"q002": "q001", "q003": "q001"})
            kept = {k: v for k, v in split.items() if k not in held}
            self.assertEqual(sorted(kept), ["q001"])
            # The site file holds only the kept question.
            site = _site_file(exam, kept)
            site_path = out / ("%s.site-format.v2.json" % exam)
            site_path.write_text(json.dumps(site, indent=2),
                                 encoding="utf-8")
            keys = [q["question_key"] for q in site["questions"]]
            self.assertEqual(keys, ["%s-q001" % exam])
            # validate_site: the site file passes.
            rc = VALIDATE.main([str(site_path)])
            self.assertEqual(rc, 0)
            # Check-only: zero duplicates on the site file.
            r = subprocess.run(
                [sys.executable, str(stage), "--exam", exam,
                 "--out-dir", str(out), "--mode", "check"],
                capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            self.assertIn("0 duplicates", r.stdout)

    def test_check_only_fails_on_duplicates(self):
        exam = "TEST-5B"
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out" / exam
            out.mkdir(parents=True)
            # A site file with the same question twice.
            kept = {"q001": _split_fixture()["q001"]}
            site = _site_file(exam, kept)
            site["questions"].append(dict(site["questions"][0]))
            site["questions"][1]["question_key"] = "%s-q002" % exam
            site_path = out / ("%s.site-format.v2.json" % exam)
            site_path.write_text(json.dumps(site, indent=2),
                                 encoding="utf-8")
            env = dict(os.environ)
            env["CERTPASSLY_DEDUPE_SKILL_ROOT"] = str(SKILL_ROOT)
            env["CERTPASSLY_SKILL_ROOT"] = str(UP)
            env["PYTHONPATH"] = str(UP / "scripts")
            stage = UP / "scripts" / "dedupe_stage.py"
            r = subprocess.run(
                [sys.executable, str(stage), "--exam", exam,
                 "--out-dir", str(out), "--mode", "check"],
                capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 1)
            self.assertIn("duplicates found", r.stdout)
            self.assertNotIn("Which color", r.stdout)

    def test_run_three_phase_sets_dedupe_skill_root(self):
        """run_three_phase.py passes CERTPASSLY_DEDUPE_SKILL_ROOT
        to the child pipeline. The fake upstream records the env var
        it sees and writes a minimal site file so the downstream
        steps run for real."""
        exam = "TEST-5B"
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ws = base / "ws"
            ws.mkdir(parents=True)
            upstream = base / "upstream"
            (upstream / "scripts").mkdir(parents=True)
            fake = upstream / "scripts" / "run_pipeline.py"
            fake.write_text(
                "import json, os, sys\n"
                "from pathlib import Path\n"
                "argv = sys.argv[1:]\n"
                "root = Path(argv[argv.index('--root') + 1])\n"
                "exam = argv[argv.index('--exam') + 1]\n"
                "(root / 'env_seen.txt').write_text(\n"
                "    os.environ.get('CERTPASSLY_DEDUPE_SKILL_ROOT', '')\n"
                "    or 'UNSET', encoding='utf-8')\n"
                "out = root / 'out' / exam\n"
                "out.mkdir(parents=True, exist_ok=True)\n"
                "site = {'exam': {'vendor': 'Test', 'certification': exam,\n"
                "        'exam_code': exam, 'name': exam,\n"
                "        'question_count': 1},\n"
                "        'questions': [{'question_key': exam + '-q001',\n"
                "        'version': 1, 'type': 'single_choice',\n"
                "        'domain': 'Unassigned',\n"
                "        'learner': {'stem': [{'type': 'paragraph',\n"
                "        'content': [{'text': 'Which color is the sky?'}]}],\n"
                "        'choices': [[{'type': 'paragraph',\n"
                "        'content': [{'text': 'Blue'}]}],\n"
                "        [{'type': 'paragraph',\n"
                "        'content': [{'text': 'Green'}]}]]},\n"
                "        'answer': {'answer_key': [0],\n"
                "        'status': 'owner_key'}}]}\n"
                "(out / (exam + '.site-format.v2.json')).write_text(\n"
                "    json.dumps(site, indent=2), encoding='utf-8')\n"
                "(out / 'validate-site.json').write_text(json.dumps({\n"
                "    'exam': exam, 'pass': True, 'questions': len(site['questions']),\n"
                "    'failures': [], 'held': [], 'import_ready': None}), encoding='utf-8')\n",
                encoding="utf-8")
            env = dict(os.environ)
            env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
            r = subprocess.run(
                [sys.executable, str(ROOT / "scripts" / "run_three_phase.py"),
                 "--exam", exam, "--workspace", str(ws),
                 "--upstream", str(upstream)],
                capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            seen = (ws / "env_seen.txt").read_text(encoding="utf-8")
            self.assertEqual(seen, str(SKILL_ROOT))
            self.assertTrue((ws / "out" / exam / "phase-reports"
                             / "public-summary.json").is_file())

    def test_split_folders_env_var(self):
        """The runner keeps the skill and the upstream in separate
        folders. paths.skill_root() then points at the upstream
        folder (it has reference/site-format), not at the skill, so
        the dedupe stage must read CERTPASSLY_DEDUPE_SKILL_ROOT.
        Without the env var it fails cleanly; with it, it works."""
        exam = "TEST-5B"
        import shutil
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            # Fake skill: only the dedupe script and thresholds.
            skill = base / "skill"
            (skill / "scripts").mkdir(parents=True)
            (skill / "config").mkdir(parents=True)
            shutil.copy(ROOT / "scripts" / "dedupe.py",
                        skill / "scripts" / "dedupe.py")
            shutil.copy(ROOT / "config" / "dedupe_thresholds.json",
                        skill / "config" / "dedupe_thresholds.json")
            # Fake upstream: the dedupe stage, paths.py, and
            # reference/site-format, so paths.skill_root() returns
            # this folder (the bug: no scripts/dedupe.py here).
            upstream = base / "upstream"
            (upstream / "scripts").mkdir(parents=True)
            (upstream / "reference" / "site-format").mkdir(parents=True)
            shutil.copy(UP / "scripts" / "dedupe_stage.py",
                        upstream / "scripts" / "dedupe_stage.py")
            shutil.copy(UP / "scripts" / "paths.py",
                        upstream / "scripts" / "paths.py")
            out = base / "out" / exam
            (out / "extracted").mkdir(parents=True)
            (out / "extracted" / "split.json").write_text(
                json.dumps(_split_fixture(), indent=2), encoding="utf-8")
            stage = upstream / "scripts" / "dedupe_stage.py"
            env = dict(os.environ)
            env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
            # The test module points CERTPASSLY_SKILL_ROOT at the
            # vendored upstream at import time; drop it here so
            # paths.skill_root() walks up from the fake upstream and
            # finds the upstream folder.
            env.pop("CERTPASSLY_SKILL_ROOT", None)
            env["PYTHONPATH"] = str(upstream / "scripts")
            # Without the env var, the stage cannot find the skill
            # dedupe script and fails cleanly.
            r = subprocess.run(
                [sys.executable, str(stage), "--exam", exam,
                 "--out-dir", str(out), "--mode", "dedupe"],
                capture_output=True, text=True, env=env)
            self.assertNotEqual(r.returncode, 0)
            self.assertIn("skill dedupe script not found",
                          r.stdout + r.stderr)
            # With the env var, the stage finds the skill and works.
            env["CERTPASSLY_DEDUPE_SKILL_ROOT"] = str(skill)
            r = subprocess.run(
                [sys.executable, str(stage), "--exam", exam,
                 "--out-dir", str(out), "--mode", "dedupe"],
                capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            report = json.loads(
                (out / "phase-reports" / "dedupe-report.json")
                .read_text(encoding="utf-8"))
            self.assertEqual(report["counts"]["questions_in"], 3)
            self.assertEqual(report["counts"]["duplicates_held"], 2)
            self.assertEqual(report["held_keys"], ["q002", "q003"])


@unittest.skipUnless(UP is not None, "no patched upstream checkout")
class DedupeSplitInputTests(unittest.TestCase):
    def test_load_questions_accepts_split_json(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import dedupe
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "split.json"
            path.write_text(json.dumps(_split_fixture(), indent=2),
                            encoding="utf-8")
            questions = dedupe.load_questions(path)
            self.assertEqual(len(questions), 3)
            keys = sorted(q["question_key"] for q in questions)
            self.assertEqual(keys, ["q001", "q002", "q003"])


if __name__ == "__main__":
    unittest.main()
