"""t44u P2-6 (p078): the site file header count matches the file.

When stage_validate_site holds questions, it removes them from
doc['questions'] and rewrites the site file, but it left
doc['exam']['question_count'] at the pre-removal count: AP-214
said 84 while the file held 81 questions, Marketing Email said
276 while the file held 274. The patch resets the header count
to the kept count in the same removal block.

All fixtures are synthetic; Acme Cloud, exam ACM-100, no real
exam text is used. Skipped unless a patched upstream checkout is
available (CERTPASSLY_UPSTREAM or skill/vendor/certpassly-exam-pipeline).
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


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


# Loading the validator puts the upstream scripts dir on sys.path,
# which is also how the stage test below imports run_pipeline.
VQ = _load("validate_question_v2") if UP is not None else None


def _para(text):
    return [{"type": "paragraph", "content": [{"text": text}]}]


def _question(key, stem):
    return {"question_key": key, "version": 1, "type": "single_choice",
            "domain": "Acme Basics",
            "learner": {"stem": _para(stem),
                        "choices": [_para("First option"),
                                    _para("Second option")]},
            "answer": {"answer_key": [0], "status": "owner_key"}}


def _doc():
    # A real site file carries question_count in the exam block.
    return {"exam": {"vendor": "Acme Cloud",
                     "certification": "Acme Cloud Associate",
                     "exam_code": "ACM-100", "name": "Acme Cloud Associate",
                     "question_count": 3},
            "questions": [
                _question("ACM-100-q001",
                          "First synthetic stem about Acme Cloud storage."),
                _question("ACM-100-q002",
                          "Second synthetic stem with <angle> bracket text."),
                _question("ACM-100-q003",
                          "Third synthetic stem about Acme Cloud networking."),
            ]}


@unittest.skipUnless(UP is not None, "patched upstream checkout not found")
class ValidateSiteHeaderCountTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root = self.base / "ws"
        (self.root / "out" / "ACM-100" / "media" / "src").mkdir(parents=True)
        site = self.root / "out" / "ACM-100" / "ACM-100.site-format.v2.json"
        site.write_text(json.dumps(_doc()), encoding="utf-8")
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

    def test_held_question_resets_the_header_count(self):
        logf = open(self.base / "stage.log", "w", encoding="utf-8")
        try:
            self.rp.stage_validate_site(type("Opts", (), {})(), logf,
                                        "ACM-100")
        finally:
            logf.close()
        report = json.loads(
            (self.root / "out" / "ACM-100" / "validate-site.json")
            .read_text(encoding="utf-8"))
        self.assertTrue(report["pass"], report)
        self.assertEqual(report["questions"], 2)
        doc = json.loads(self.site.read_text(encoding="utf-8"))
        self.assertEqual([q["question_key"] for q in doc["questions"]],
                         ["ACM-100-q001", "ACM-100-q003"])
        # p078: the header count is the kept count, not the
        # pre-removal count. Before the fix it stays 3.
        self.assertEqual(doc["exam"]["question_count"], 2)


if __name__ == "__main__":
    unittest.main()
