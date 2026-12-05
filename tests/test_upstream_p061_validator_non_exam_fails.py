"""Tests for ORDER-021 X5, patch p061: a non-exam document fails the
validator instead of passing vacuously.

The bug: main() in validate_question_v2.py printed SKIP for any JSON
file that is not a site format v2 exam document (and not a bare
question) and kept going, so a run given the wrong input file exited
0 with summary pass=0 fail=0. With --held-out it also wrote an empty
held-items file, so the validate_site stage passed too.

The fix: a non-exam document is a FAIL with the named reason
"not a site format v2 exam document", counts as a failure, and the
run exits non-zero. A non-exam document is not a source-material
problem for one item: it means the wrong input was given to the
stage, so it fails loudly instead of holding.

The owner rule (5 Dec 2026) is unchanged: a bad source page or a
missing question image still holds that item (held_source_pdf_page /
held_source_image) and does not fail the run. Only the wrong input
to the stage fails.

All fixtures are synthetic; no real exam text is used. Skipped
unless a patched upstream checkout is available (CERTPASSLY_UPSTREAM
or skill/vendor/certpassly-exam-pipeline).
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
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


VQ = _load("validate_question_v2") if UP is not None else None

NON_EXAM_REASON = "not a site format v2 exam document"


def _para(text):
    return [{"type": "paragraph", "content": [{"text": text}]}]


def _question(key, stem, url=None):
    learner = {"stem": _para(stem),
               "choices": [_para("Option A"), _para("Option B")]}
    if url:
        learner["media"] = [{"url": url, "alt": "exhibit"}]
    return {"question_key": key, "version": 1, "type": "single_choice",
            "domain": "Synthetic", "learner": learner,
            "answer": {"answer_key": [0], "status": "owner_key"}}


def _doc(questions):
    return {"exam": {"vendor": "Example Vendor",
                     "certification": "Example Certification",
                     "exam_code": "SYN-100", "name": "Synthetic exam"},
            "questions": questions}


def _run(argv):
    out = io.StringIO()
    with redirect_stdout(out):
        rc = VQ.main(argv)
    return rc, out.getvalue()


@unittest.skipUnless(UP is not None, "patched upstream checkout not found")
class NonExamDocumentTests(unittest.TestCase):
    def _write(self, tmp, name, text):
        p = Path(tmp) / name
        p.write_text(text, encoding="utf-8")
        return p

    def test_empty_object_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = self._write(tmp, "nonexam.json", "{}")
            rc, out = _run(["--no-jsonschema", str(f)])
            self.assertEqual(rc, 1, out)
            self.assertIn("FAIL", out)
            self.assertIn(NON_EXAM_REASON, out)
            self.assertNotIn("SKIP", out)
            self.assertIn("fail=1", out)

    def test_random_object_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = self._write(
                tmp, "nonexam.json",
                '{"hello": "world", "notes": ["a", "b"]}')
            rc, out = _run(["--no-jsonschema", str(f)])
            self.assertEqual(rc, 1, out)
            self.assertIn("FAIL", out)
            self.assertIn(NON_EXAM_REASON, out)
            self.assertNotIn("SKIP", out)

    def test_json_list_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = self._write(tmp, "nonexam.json", "[1, 2, 3]")
            rc, out = _run(["--no-jsonschema", str(f)])
            self.assertEqual(rc, 1, out)
            self.assertIn("FAIL", out)
            self.assertIn(NON_EXAM_REASON, out)
            self.assertNotIn("SKIP", out)

    def test_json_string_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            f = self._write(tmp, "nonexam.json", '"just a string document"')
            rc, out = _run(["--no-jsonschema", str(f)])
            self.assertEqual(rc, 1, out)
            self.assertIn("FAIL", out)
            self.assertIn(NON_EXAM_REASON, out)
            self.assertNotIn("SKIP", out)

    def test_non_exam_in_directory_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp) / "inputs"
            d.mkdir()
            self._write(d, "nonexam.json", '{"hello": "world"}')
            rc, out = _run(["--no-jsonschema", str(d)])
            self.assertEqual(rc, 1, out)
            self.assertIn("FAIL", out)
            self.assertIn(NON_EXAM_REASON, out)
            self.assertNotIn("SKIP", out)

    def test_mixed_run_fails_but_valid_files_still_pass(self):
        with tempfile.TemporaryDirectory() as tmp:
            valid = Path(tmp) / "valid.json"
            valid.write_text(
                json.dumps(_doc([
                    _question("SYN-100-q001", "First synthetic stem")])),
                encoding="utf-8")
            bare = Path(tmp) / "bare.json"
            bare.write_text(
                json.dumps(_question("SYN-100-q002",
                                     "Second synthetic stem")),
                encoding="utf-8")
            bad = self._write(tmp, "nonexam.json", '{"hello": "world"}')
            rc, out = _run(["--no-jsonschema", str(valid), str(bare),
                            str(bad)])
            self.assertEqual(rc, 1, out)
            self.assertIn("PASS %s" % valid, out)
            self.assertIn("PASS %s" % bare, out)
            self.assertIn("FAIL %s" % bad, out)
            self.assertIn(NON_EXAM_REASON, out)
            self.assertIn("pass=2 fail=1", out)

    def test_non_exam_fails_with_held_out(self):
        # The pipeline stage path: a non-exam document must fail even
        # when --held-out is given, not exit 0 with an empty held file.
        with tempfile.TemporaryDirectory() as tmp:
            f = self._write(tmp, "nonexam.json", '{"hello": "world"}')
            held = Path(tmp) / "held.json"
            rc, out = _run(["--no-jsonschema", "--held-out", str(held),
                            str(f)])
            self.assertEqual(rc, 1, out)
            self.assertIn("FAIL", out)
            self.assertIn(NON_EXAM_REASON, out)
            self.assertEqual(
                json.loads(held.read_text(encoding="utf-8")), [])


@unittest.skipUnless(UP is not None, "patched upstream checkout not found")
class ValidExamStillPassesTests(unittest.TestCase):
    def test_valid_exam_passes_with_held_out(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "SYN-100.site-format.v2.json"
            site.write_text(json.dumps(_doc([
                _question("SYN-100-q001", "First synthetic stem")])),
                encoding="utf-8")
            held = Path(tmp) / "held.json"
            rc, out = _run(["--no-jsonschema", "--held-out", str(held),
                            str(site)])
            self.assertEqual(rc, 0, out)
            self.assertIn("PASS", out)
            self.assertEqual(
                json.loads(held.read_text(encoding="utf-8")), [])


@unittest.skipUnless(UP is not None, "patched upstream checkout not found")
class SourceHoldStillHoldsTests(unittest.TestCase):
    def test_missing_media_still_holds_and_does_not_fail(self):
        # Owner rule: a missing exhibit image holds the item with
        # held_source_image and the run still exits 0.
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "media" / "src"
            media.mkdir(parents=True)
            site = Path(tmp) / "SYN-100.site-format.v2.json"
            site.write_text(json.dumps(_doc([
                _question("SYN-100-q001", "First synthetic stem"),
                _question("SYN-100-q002", "Second synthetic stem",
                          "/storage/SYN-100/media/p-2.jpg")]))
                , encoding="utf-8")
            held = Path(tmp) / "held.json"
            rc, out = _run(["--no-jsonschema", "--media-dir", str(media),
                            "--held-out", str(held), str(site)])
            self.assertEqual(rc, 0, out)
            self.assertIn("HOLD", out)
            self.assertIn("held_source_image", out)
            self.assertIn("SYN-100-q002", out)
            self.assertIn("holds=1", out)
            data = json.loads(held.read_text(encoding="utf-8"))
            self.assertEqual([h["id"] for h in data], ["SYN-100-q002"])
            self.assertEqual(data[0]["reason"], "held_source_image")


if __name__ == "__main__":
    unittest.main()
