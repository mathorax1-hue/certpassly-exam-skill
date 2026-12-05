"""Regression test for ORDER-014B item 1 (p045): run_three_phase.py
must not point CERTPASSLY_SKILL_ROOT at the skill folder.

Run A (public runner mathorax1-hue/exam run 47458279926) failed in
step 13 at run_pipeline.py preflight, exit 1, about 0.1 s after
run_pipeline.py starts: "site-format v1 not found at <skill
checkout>/reference/site-format/v1". Cause: run_three_phase.py set
CERTPASSLY_SKILL_ROOT to the skill folder for the receipt gate, and
the upstream paths.skill_root() reads that variable first, so
preflight looked for reference/site-format/v1 in the skill checkout,
which never holds it. The fix points CERTPASSLY_SKILL_ROOT at the
upstream checkout and gives the receipt gate its own variable,
CERTPASSLY_RECEIPT_SKILL_ROOT.

The test copies the real runner layout (skill and upstream as sibling
dirs), a one-page synthetic text PDF as the fixture exam, and a
minimal pipeline.yaml copied from the vendor example with a synthetic
owner_rights_statement, then runs the copied run_three_phase.py. It
asserts "preflight ok" appears in the workspace run.log, the string
"site-format" with "not found" appears nowhere in stdout, stderr or
run.log, and the copied upstream's researched_keys and answer_research
loaders return the verify_saved_receipts module only when
CERTPASSLY_RECEIPT_SKILL_ROOT points at the copied skill (never
through CERTPASSLY_SKILL_ROOT alone: in the copied layout the
structural fallbacks point at the temp parent, not at the skill).

The test asserts on log content, not on exit 0: the fixture exam is
synthetic, so later stages may hold or fail, and run_three_phase
tolerates a pipeline exit of 1 only when validate-site.json says
validate_site alone failed. All fixtures here are synthetic; no real
exam text or key is used.
"""
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAM = "TEST-SKILL-ROOT"

try:
    import fitz
except ImportError:  # pragma: no cover - PyMuPDF is a pdf-extra dep
    fitz = None


def _copy_tree(src, dst, ignore_names=(".git", "__pycache__", ".venv")):
    def _ignore(_dir, names):
        return [n for n in names
                if n in ignore_names or n.endswith(".pyc")]
    shutil.copytree(src, dst, ignore=_ignore)


def _make_pdf(path):
    doc = fitz.open()
    page = doc.new_page()
    page.insert_text(
        (72, 72),
        "Question 1. Which color is the sky on a clear day in the test town?\n"
        "A. Blue\nB. Green\nC. Red\nD. Yellow\nAnswer: A\n",
        fontsize=12)
    doc.save(str(path))
    doc.close()


_LOADER_CHECK = """\
import importlib.util
import os
import sys

def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod

up = sys.argv[1]
rk = _load("researched_keys_copy", os.path.join(up, "scripts", "researched_keys.py"))
ar = _load("answer_research_copy", os.path.join(up, "scripts", "answer_research.py"))
print("researched_keys: %s" % ("found" if rk._load_verify_saved_receipts() is not None else "none"))
print("answer_research: %s" % ("found" if ar._load_verify_saved_receipts() is not None else "none"))
"""


@unittest.skipUnless(fitz is not None, "PyMuPDF not installed")
@unittest.skipUnless(shutil.which("pdftotext") and shutil.which("tesseract"),
                     "pdftotext or tesseract not installed")
class SkillRootRegressionTests(unittest.TestCase):
    def _build_layout(self, base):
        skill = base / "skill"
        upstream = base / "upstream"
        _copy_tree(ROOT, skill)
        _copy_tree(ROOT / "vendor" / "certpassly-exam-pipeline", upstream)
        ws = base / "ws"
        (ws / "config").mkdir(parents=True)
        example = (upstream / "config" / "pipeline.example.yaml").read_text(
            encoding="utf-8")
        # The example carries an empty owner_rights_statement; fill it
        # with a synthetic statement so intake accepts the fixture.
        assert 'owner_rights_statement: ""' in example
        example = example.replace(
            'owner_rights_statement: ""',
            'owner_rights_statement: "Synthetic fixture exam created '
            'for the regression test. No real exam content."', 1)
        (ws / "config" / "pipeline.yaml").write_text(example,
                                                     encoding="utf-8")
        owner = ws / "owner-files" / EXAM
        owner.mkdir(parents=True)
        _make_pdf(owner / ("%s.pdf" % EXAM))
        return skill, upstream, ws

    def _run_runner(self, skill, upstream, ws):
        env = dict(os.environ)
        for key in ("CERTPASSLY_SKILL_ROOT", "CERTPASSLY_RECEIPT_SKILL_ROOT",
                    "CERTPASSLY_DEDUPE_SKILL_ROOT", "CERTPASSLY_CONFIG",
                    "CERTPASSLY_ROOT"):
            env.pop(key, None)
        r = subprocess.run(
            [sys.executable, str(skill / "scripts" / "run_three_phase.py"),
             "--exam", EXAM, "--workspace", str(ws),
             "--upstream", str(upstream)],
            capture_output=True, text=True, env=env, cwd=str(ws))
        return r

    def _loader_results(self, base, skill, upstream, receipt_root, skill_root):
        check = base / "check_loaders.py"
        check.write_text(_LOADER_CHECK, encoding="utf-8")
        env = dict(os.environ)
        for key in ("CERTPASSLY_SKILL_ROOT", "CERTPASSLY_RECEIPT_SKILL_ROOT",
                    "CERTPASSLY_CONFIG", "CERTPASSLY_ROOT", "PYTHONPATH"):
            env.pop(key, None)
        if receipt_root is not None:
            env["CERTPASSLY_RECEIPT_SKILL_ROOT"] = str(receipt_root)
        if skill_root is not None:
            env["CERTPASSLY_SKILL_ROOT"] = str(skill_root)
        r = subprocess.run([sys.executable, str(check), str(upstream)],
                           capture_output=True, text=True, env=env,
                           cwd=str(base))
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return r.stdout

    def test_preflight_passes_and_receipt_loaders_use_receipt_var(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            skill, upstream, ws = self._build_layout(base)
            r = self._run_runner(skill, upstream, ws)
            run_log = ws / "run.log"
            self.assertTrue(run_log.is_file(), r.stdout + r.stderr)
            log_text = run_log.read_text(encoding="utf-8")
            combined = r.stdout + r.stderr + log_text
            # The Run A failure string must appear nowhere.
            self.assertNotIn("site-format v1 not found", combined)
            self.assertNotIn("site-format v1 not found", log_text)
            self.assertIn("preflight ok", log_text)
            # The receipt loaders find verify_saved_receipts.py only
            # through CERTPASSLY_RECEIPT_SKILL_ROOT.
            out = self._loader_results(base, skill, upstream,
                                       receipt_root=skill,
                                       skill_root=upstream)
            self.assertIn("researched_keys: found", out)
            self.assertIn("answer_research: found", out)
            out = self._loader_results(base, skill, upstream,
                                       receipt_root=None,
                                       skill_root=skill)
            self.assertIn("researched_keys: none", out)
            self.assertIn("answer_research: none", out)


if __name__ == "__main__":
    unittest.main()
