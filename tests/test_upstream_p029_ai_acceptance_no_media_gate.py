"""Tests for ORDER-008 Phase B patch p029 (skill 0.2.52).

p029: schema_errors_for_question must not fail a question on its relative
media URL. The media rule is a file-level import-readiness verdict: the
relative URL says nothing about whether one AI read or one owner
correction is trustworthy, and validate_site still runs the media check
on the whole file. validate_doc gains skip_media_urls (default False);
schema_errors_for_question passes True.

All fixtures here are synthetic; no real exam text is used. Skipped
unless a patched upstream checkout is available (CERTPASSLY_UPSTREAM
or skill/vendor/certpassly-exam-pipeline).
"""
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "build_technical_export.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "build_technical_export.py").is_file():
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


BTE = _load("build_technical_export") if UP is not None else None
VAL = _load("validate_question_v2") if UP is not None else None
EX = _load("export_question_v2") if UP is not None else None


@unittest.skipUnless(BTE is not None and VAL is not None and EX is not None,
                     "no upstream checkout")
class AiAcceptanceNoMediaGateTests(unittest.TestCase):
    """4A0-AI1: all 5 AI-vision items were rejected at AI acceptance on
    their relative /storage/ media URLs, so a fresh 0.2.48 re-emit
    exported 75 of 80 instead of the stored 80. The media URL is a
    deployment fact, not evidence about the AI read."""

    def _q(self, url=None):
        stem = [{"type": "paragraph", "content": [{"text": "TEST fixture stem."}]}]
        choices = [[{"type": "paragraph", "content": [{"text": "a"}]}],
                   [{"type": "paragraph", "content": [{"text": "b"}]}]]
        learner = {"stem": stem, "choices": choices}
        if url is not None:
            learner["media"] = [{"url": url, "kind": "image", "alt": "TEST fixture image"}]
        return {"question_key": "q1", "version": 1, "type": "single_choice",
                "domain": "Test Domain", "learner": learner,
                "answer": {"answer_key": [0], "status": "owner_key"}}

    def _doc(self, q):
        exam = {"vendor": "Vendor", "certification": "TEST",
                "exam_code": "TEST", "name": "TEST", "question_count": 1}
        return EX.wrap_exam(exam, [q])

    def test_acceptance_ignores_relative_media_url(self):
        q = self._q("/storage/TEST/media/p-1.png")
        self.assertEqual(BTE.schema_errors_for_question(q), [])

    def test_acceptance_still_catches_real_schema_errors(self):
        # A missing answer is still a schema error even with the media
        # check scoped out of acceptance.
        q = self._q("/storage/TEST/media/p-1.png")
        q["answer"] = {}
        errs = BTE.schema_errors_for_question(q)
        self.assertTrue(any("answer_key" in e for e in errs), errs)
        self.assertFalse(any("media url" in e for e in errs), errs)

    def test_validate_doc_still_reports_bad_media_url(self):
        # Guard: the media rule still runs at validate_site, so a file
        # with a media url that matches neither schema form is still
        # not import-ready. ORDER-019 addendum (p056): the site ruling
        # keeps relative links, so a /storage/ url passes now; the
        # still-failing case is a bare relative path.
        q = self._q("media/p-1.png")
        doc = self._doc(q)
        schema = VAL.load_schema()
        registry = VAL.load_registry()
        allow = VAL.load_allowlist()
        errs = VAL.validate_doc(doc, schema, registry, allow)
        media_errs = [e for e in errs if "media url" in e]
        self.assertEqual(len(media_errs), 1, errs)
        self.assertIn("media/p-1.png", media_errs[0])
        # The main schema itself enforces the same pattern on the url.
        self.assertTrue(any("does not match" in e for e in errs), errs)
        # The flag only scopes the media-url check out when a caller
        # asks for that (the main schema still enforces its own
        # pattern on the url, so the jsonschema errors remain).
        errs = VAL.validate_doc(doc, schema, registry, allow,
                                skip_media_urls=True)
        self.assertEqual([e for e in errs if "media url" in e], [])
        # An absolute media url passes either way.
        q2 = self._q("https://example.com/media/p-1.png")
        doc2 = self._doc(q2)
        self.assertEqual(VAL.validate_doc(doc2, schema, registry, allow), [])
        # A /storage/ url passes too, under the ruling.
        q3 = self._q("/storage/TEST/media/p-1.png")
        doc3 = self._doc(q3)
        self.assertEqual(VAL.validate_doc(doc3, schema, registry, allow), [])


if __name__ == "__main__":
    unittest.main()
