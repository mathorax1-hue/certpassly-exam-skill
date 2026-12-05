"""Tests for ORDER-018 U5 patch p054: one config value switches the
media URL form (skill 0.2.64).

`media_url_form` in the pipeline config selects the form the exporter
writes: "relative" (default) writes /storage/... urls; "absolute"
writes <base_url>/storage/... urls. The default keeps today's
behaviour: the export writes relative urls. ORDER-019 addendum (p056):
the site ruling from Ori keeps relative links, so the validator no
longer fails /storage/ urls under either form; it enforces exactly
the site schema pattern instead (see
tests/test_upstream_p056_media_url_schema.py). The export-side tests
below are unchanged; the validator tests were updated to the ruling.

All fixtures here are synthetic; no real exam text is used. Skipped
unless a patched upstream checkout is available (CERTPASSLY_UPSTREAM
or skill/vendor/certpassly-exam-pipeline).
"""
import os
import tempfile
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
    import importlib.util
    import sys
    sys.path.insert(0, str(UP / "scripts"))
    spec = importlib.util.spec_from_file_location(
        name, UP / "scripts" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


EQ = _load("export_question_v2") if UP is not None else None
VQ = _load("validate_question_v2") if UP is not None else None
CL = _load("config_load") if UP is not None else None

BASE = "https://certpassly.com"


def _question(url):
    return {"question_key": "SYN-100-q001", "version": 1,
            "type": "single_choice", "domain": "Synthetic",
            "learner": {"stem": [{"type": "paragraph",
                                  "content": [{"text": "Synthetic stem"}]}],
                      "media": [{"url": url, "alt": "Synthetic image"}]},
            "answer": {"answer_key": [0], "status": "owner_key"}}


def _doc(url):
    return {"exam": {"vendor": "Example Vendor",
                     "certification": "Example Certification",
                     "exam_code": "SYN-100", "name": "Synthetic exam"},
            "questions": [_question(url)]}


@unittest.skipUnless(UP is not None, "patched upstream checkout not found")
class MediaUrlFormTests(unittest.TestCase):
    def _clear_cache(self):
        # Defensive: the cache attribute itself is part of p054, so
        # on unpatched code this is a no-op and the tests fail on the
        # missing behaviour instead of in setUp.
        if CL is not None and hasattr(CL, "_MEDIA_URL_CACHE"):
            CL._MEDIA_URL_CACHE.clear()

    def setUp(self):
        self._old_config = os.environ.get("CERTPASSLY_CONFIG")
        self._clear_cache()

    def tearDown(self):
        if self._old_config is None:
            os.environ.pop("CERTPASSLY_CONFIG", None)
        else:
            os.environ["CERTPASSLY_CONFIG"] = self._old_config
        self._clear_cache()

    def _write_config(self, tmp, form):
        path = Path(tmp) / "pipeline.yaml"
        path.write_text(
            "site_format_version: v1\n"
            "brand: CertPassly\n"
            "disclaimer: \"Synthetic disclaimer.\"\n"
            "base_url: \"%s\"\n"
            "media_url_form: %s\n" % (BASE, form),
            encoding="utf-8")
        os.environ["CERTPASSLY_CONFIG"] = str(path)
        return path

    def test_default_form_writes_relative(self):
        self.assertEqual(
            EQ.site_media_url("SYN-100/media/p-1.jpg"),
            "/storage/SYN-100/media/p-1.jpg")
        self.assertEqual(
            EQ.site_media_url("/storage/SYN-100/media/p-1.jpg"),
            "/storage/SYN-100/media/p-1.jpg")
        self.assertEqual(
            EQ.site_media_url("https://example.com/x.jpg"),
            "https://example.com/x.jpg")
        self.assertIsNone(EQ.site_media_url("http://example.com/x.jpg"))
        self.assertIsNone(EQ.site_media_url(""))

    def test_absolute_form_writes_certpassly_url(self):
        self.assertEqual(
            EQ.site_media_url("SYN-100/media/p-1.jpg",
                              media_url_form="absolute"),
            BASE + "/storage/SYN-100/media/p-1.jpg")
        self.assertEqual(
            EQ.site_media_url("/storage/SYN-100/media/p-1.jpg",
                              media_url_form="absolute"),
            BASE + "/storage/SYN-100/media/p-1.jpg")

    def test_absolute_form_honours_base_url(self):
        self.assertEqual(
            EQ.site_media_url("SYN-100/media/p-1.jpg",
                              media_url_form="absolute",
                              base_url="https://example.com"),
            "https://example.com/storage/SYN-100/media/p-1.jpg")

    def test_config_file_drives_export(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_config(tmp, "absolute")
            self.assertEqual(
                EQ.site_media_url("SYN-100/media/p-1.jpg"),
                BASE + "/storage/SYN-100/media/p-1.jpg")
            self._write_config(tmp, "relative")
            self._clear_cache()
            self.assertEqual(
                EQ.site_media_url("SYN-100/media/p-1.jpg"),
                "/storage/SYN-100/media/p-1.jpg")

    def test_unknown_form_value_defaults_to_relative(self):
        with tempfile.TemporaryDirectory() as tmp:
            self._write_config(tmp, "bogus")
            self.assertEqual(
                EQ.site_media_url("SYN-100/media/p-1.jpg"),
                "/storage/SYN-100/media/p-1.jpg")
            form, base = CL.media_url_form()
            self.assertEqual(form, "relative")
            self.assertEqual(base, BASE)

    def test_validator_accepts_relative_under_both_forms(self):
        # ORDER-019 addendum (p056): the site ruling from Ori keeps
        # relative links, so a /storage/ url passes under both forms.
        # The form still decides what the exporter writes; the
        # validator no longer re-checks it, because the schema allows
        # both forms.
        rel = "/storage/SYN-100/media/p-1.jpg"
        self.assertEqual(
            VQ.check_media_urls(_question(rel), "$.questions[0]"), [])
        self.assertEqual(
            VQ.check_media_urls(_question(rel), "$.questions[0]",
                                media_url_form="absolute"),
            [])

    def test_validator_accepts_absolute_form(self):
        absolute = BASE + "/storage/SYN-100/media/p-1.jpg"
        self.assertEqual(
            VQ.check_media_urls(_question(absolute), "$.questions[0]",
                                media_url_form="absolute"),
            [])

    def test_validate_doc_end_to_end(self):
        registry = {"types": {"single_choice"}}
        rel = "/storage/SYN-100/media/p-1.jpg"
        # ORDER-019 addendum (p056): the ruling keeps relative links,
        # so a /storage/ url passes validate_doc under either form.
        errs = VQ.validate_doc(_doc(rel), None, registry,
                               use_jsonschema=False)
        self.assertEqual(
            [e for e in errs if "media url" in e], [])
        absolute = BASE + "/storage/SYN-100/media/p-1.jpg"
        errs = VQ.validate_doc(_doc(absolute), None, registry,
                               use_jsonschema=False,
                               media_url_form="absolute")
        self.assertEqual(
            [e for e in errs if "media url" in e], [])
        errs = VQ.validate_doc(_doc(rel), None, registry,
                               use_jsonschema=False,
                               media_url_form="absolute")
        self.assertEqual(
            [e for e in errs if "media url" in e], [])
        # What still fails is a url that matches neither schema form.
        errs = VQ.validate_doc(_doc("media/p-1.jpg"), None, registry,
                               use_jsonschema=False)
        self.assertTrue(any("media url" in e for e in errs))


if __name__ == "__main__":
    unittest.main()
