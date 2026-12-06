#!/usr/bin/env python3
"""Tests for the package guard scanning JSON members by decoded content.

ORDER-029 item 11: the Agentforce run failed at the package stage
because scan_zip matched a contact-pattern email inside
extracted/split.json that is not there in the real content. The split
record keeps the stem twice: the cleaned stem has a space before a
variable reference ("when @config.isReady"), while source_text keeps
the raw line break ("when\\n@config.isReady"). Written as JSON, that
line break is the two characters backslash-n, so the raw file text
reads "n@config.isReady" and the email pattern matches. The scanner
must judge the decoded JSON content, where the line break is a real
newline and no email exists, not the JSON encoding of it.

All fixtures here are synthetic. The fictional vendor is Acme Cloud
and the fictional exam is ACM-100. No real exam text is used.

Skipped unless a patched upstream checkout is available
(CERTPASSLY_UPSTREAM or skill/vendor/certpassly-exam-pipeline).
"""
import importlib.util
import io
import json
import os
import sys
import tempfile
import unittest
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "package_guard.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "package_guard.py").is_file():
        return vend
    return None


def _load(name):
    up = _upstream_dir()
    if up is None:
        return None
    os.environ["CERTPASSLY_SKILL_ROOT"] = str(up)
    sys.path.insert(0, str(up / "scripts"))
    spec = importlib.util.spec_from_file_location(name, up / "scripts" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


UP = _upstream_dir()
PG = _load("package_guard") if UP is not None else None

# Same email pattern as config/pipeline.example.yaml.
SETTINGS = {
    "brand": "CertPassly",
    "disclaimer": "Synthetic test disclaimer.",
    "brand_denylist": ["acmeseller"],
    "policy": {"contact_patterns": {
        "email": r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"}},
}

# Pipeline config shape (config/pipeline.example.yaml): contact_patterns
# live at the top level; site_settings.load() moves them under
# policy.contact_patterns for the scanner. The stage test writes this
# file, while the scan tests above pass the scanner settings directly.
CONFIG = {
    "brand": "CertPassly",
    "disclaimer": "Synthetic test disclaimer.",
    "brand_denylist": ["acmeseller"],
    "contact_patterns": {
        "email": r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"},
}

STEM = "Acme Cloud runs a guard check when @config.isReady == True."
# Same stem with the raw line break the split keeps in source_text.
SOURCE_TEXT = "Acme Cloud runs a guard check when\n@config.isReady == True."


def _split_record():
    return {"q001": {
        "question_key": "q001",
        "stem": STEM,
        "source_text": SOURCE_TEXT,
        "options": {"a": "Allow the reset.", "b": "Block the reset."},
    }}


def _zip_with(path, members):
    with zipfile.ZipFile(path, "w") as zf:
        for name, text in members:
            zf.writestr(name, text)


@unittest.skipUnless(UP is not None, "no upstream checkout available")
class PackageGuardJsonEscapeTests(unittest.TestCase):
    def test_json_newline_escape_is_not_an_email(self):
        """A \\n escape before @config must not read as an email address."""
        with tempfile.TemporaryDirectory() as tmp:
            zpath = os.path.join(tmp, "p.zip")
            _zip_with(zpath, [
                ("ACM-100/extracted/split.json", json.dumps(_split_record())),
                ("ACM-100/questions.json", json.dumps(
                    {"exam_code": "ACM-100",
                     "questions": [{"question_key": "q001", "stem": STEM}]})),
            ])
            res = PG.scan_zip(zpath, SETTINGS)
            self.assertEqual(res["hits"], [])

    def test_real_email_inside_json_is_still_caught(self):
        """Decoding must not blind the scanner: a real email still hits."""
        with tempfile.TemporaryDirectory() as tmp:
            zpath = os.path.join(tmp, "p.zip")
            _zip_with(zpath, [
                ("ACM-100/extracted/split.json", json.dumps(
                    {"q001": {"question_key": "q001",
                              "stem": "Write to help@acme-support.example for the file.",
                              "options": {}}})),
            ])
            res = PG.scan_zip(zpath, SETTINGS)
            self.assertEqual(
                [(f, label) for f, label, _ in res["hits"]],
                [("ACM-100/extracted/split.json", "contact pattern email")])

    def test_real_brand_term_inside_json_is_still_caught(self):
        """A denylisted brand term inside a JSON string still hits."""
        with tempfile.TemporaryDirectory() as tmp:
            zpath = os.path.join(tmp, "p.zip")
            _zip_with(zpath, [
                ("ACM-100/extracted/notes.json", json.dumps(
                    {"x": "Contact AcmeSeller Tech today"})),
            ])
            res = PG.scan_zip(zpath, SETTINGS)
            self.assertEqual(
                [(f, label) for f, label, _ in res["hits"]],
                [("ACM-100/extracted/notes.json", "denylist term #0")])

    def test_broken_json_falls_back_to_raw_scan(self):
        """A .json member that does not parse is scanned as raw text."""
        with tempfile.TemporaryDirectory() as tmp:
            zpath = os.path.join(tmp, "p.zip")
            _zip_with(zpath, [
                ("ACM-100/extracted/notes.json",
                 "{not json, but AcmeSeller is here"),
            ])
            res = PG.scan_zip(zpath, SETTINGS)
            self.assertEqual(
                [(f, label) for f, label, _ in res["hits"]],
                [("ACM-100/extracted/notes.json", "denylist term #0")])


@unittest.skipUnless(UP is not None, "no upstream checkout available")
class PackageStageJsonEscapeTests(unittest.TestCase):
    def test_package_stage_passes_with_newline_escape_split(self):
        """stage_package zips an exam whose split.json carries the \\n
        escape artifact and finishes without a denylist exit."""
        run_pipeline = _load("run_pipeline")
        import paths
        import site_settings
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exam = "ACM-100"
            out = root / "out" / exam
            (out / "extracted").mkdir(parents=True)
            (out / "extracted" / "split.json").write_text(
                json.dumps(_split_record()), encoding="utf-8")
            (out / "questions.json").write_text(json.dumps(
                {"exam_code": exam,
                 "questions": [{"question_key": "q001", "stem": STEM}]}),
                encoding="utf-8")
            (out / (exam + ".site-format.v2.json")).write_text(json.dumps(
                {"exam": {"exam_code": exam},
                 "questions": [{"question_key": exam + "-q001",
                                "stem": STEM}]}),
                encoding="utf-8")
            cfg_path = root / "config.json"
            cfg_path.write_text(json.dumps(CONFIG), encoding="utf-8")
            old_config = os.environ.get("CERTPASSLY_CONFIG")
            os.environ["CERTPASSLY_CONFIG"] = str(cfg_path)
            old_root = os.environ.get("CERTPASSLY_ROOT")
            old_root_val = paths._ROOT
            try:
                paths.set_root(str(root))
                site_settings.reset()
                opts = type("Opts", (), {"zip": None})()
                log = io.StringIO()
                run_pipeline.stage_package(opts, log, exam)
            finally:
                site_settings.reset()
                if old_config is None:
                    os.environ.pop("CERTPASSLY_CONFIG", None)
                else:
                    os.environ["CERTPASSLY_CONFIG"] = old_config
                if old_root is None:
                    os.environ.pop("CERTPASSLY_ROOT", None)
                else:
                    os.environ["CERTPASSLY_ROOT"] = old_root
                paths._ROOT = old_root_val
            zip_path = root / (exam + "-package.zip")
            self.assertTrue(zip_path.is_file())
            scan = json.loads(
                (Path(str(zip_path) + ".scan.json")).read_text(encoding="utf-8"))
            self.assertEqual(scan["hit_count"], 0)


if __name__ == "__main__":
    unittest.main()
