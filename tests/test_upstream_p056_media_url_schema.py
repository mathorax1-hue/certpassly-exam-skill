"""Tests for ORDER-019 addendum patch p056: the validator enforces the
site schema media-url pattern and checks that /storage/ exhibit files
exist in the package media folder (skill 0.2.65, second push).

Site ruling from Ori (5 Dec 2026): site 04ff67b84 question.schema.json
line 123 allows ^(https://|/storage/); SiteFormatImporter.php runs
allowedLink() only on answer.references, not learner.media;
image.blade.php line 7 renders a url starting https:// or /storage/.
Ruling: keep relative links. M1 narrows check_media_urls to exactly
the schema pattern, so a /storage/ url passes and a bare relative
path, another prefix, or a url with a space or < > fails. M2 adds the
file-existence check for /storage/<exam>/media/<file> urls against
the exam package media folder (derived from the site file location,
or --media-dir). M3 keeps media_url_form relative; the exporter side
is unchanged and stays covered by test_upstream_p054_media_url_form.

All fixtures here are synthetic; no real exam text is used. Skipped
unless a patched upstream checkout is available (CERTPASSLY_UPSTREAM
or skill/vendor/certpassly-exam-pipeline).
"""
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


VQ = _load("validate_question_v2") if UP is not None else None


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
class MediaUrlSchemaTests(unittest.TestCase):
    # M1: the schema pattern, no media dir (pattern check only).
    def test_storage_url_passes(self):
        self.assertEqual(
            VQ.check_media_urls(
                _question("/storage/SYN-100/media/p-1.jpg"),
                "$.questions[0]"),
            [])

    def test_https_url_passes(self):
        self.assertEqual(
            VQ.check_media_urls(
                _question("https://example.com/media/p-1.png"),
                "$.questions[0]"),
            [])

    def test_bare_relative_path_fails(self):
        errs = VQ.check_media_urls(
            _question("media/p-1.jpg"), "$.questions[0]")
        self.assertEqual(len(errs), 1, errs)
        self.assertIn("SYN-100-q001", errs[0])
        self.assertIn("media/p-1.jpg", errs[0])
        self.assertIn("must start with https:// or /storage/", errs[0])

    def test_other_prefix_fails(self):
        for url in ("ftp://example.com/p-1.jpg",
                    "//cdn.example.com/p-1.jpg",
                    "http://example.com/p-1.jpg"):
            errs = VQ.check_media_urls(_question(url), "$.questions[0]")
            self.assertEqual(len(errs), 1, (url, errs))
            self.assertIn(url, errs[0])
            self.assertIn("must start with https:// or /storage/", errs[0])

    def test_url_with_space_or_angle_fails(self):
        for url in ("/storage/SYN-100/media/p 1.jpg",
                    "/storage/SYN-100/media/p<1>.jpg",
                    "https://example.com/media/p 1.jpg"):
            errs = VQ.check_media_urls(_question(url), "$.questions[0]")
            self.assertEqual(len(errs), 1, (url, errs))
            self.assertIn("must start with https:// or /storage/", errs[0])

    def test_empty_url_fails(self):
        # An empty url matches neither form of the schema pattern
        # (the pattern needs at least one character after the prefix),
        # so it fails like any other non-matching url.
        errs = VQ.check_media_urls(_question(""), "$.questions[0]")
        self.assertEqual(len(errs), 1, errs)
        self.assertIn("must start with https:// or /storage/", errs[0])

    # M2: the file-existence check, with a media dir.
    def test_storage_url_passes_when_file_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "p-1.jpg").write_bytes(b"fake-image-bytes")
            errs = VQ.check_media_urls(
                _question("/storage/SYN-100/media/p-1.jpg"),
                "$.questions[0]", media_dir=tmp)
            self.assertEqual(errs, [])

    def test_storage_url_fails_when_file_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            errs = VQ.check_media_urls(
                _question("/storage/SYN-100/media/p-1.jpg"),
                "$.questions[0]", media_dir=tmp)
            self.assertEqual(len(errs), 1, errs)
            self.assertIn("SYN-100-q001", errs[0])
            self.assertIn("p-1.jpg", errs[0])
            self.assertIn("missing media file", errs[0])
            self.assertIn(tmp, errs[0])

    def test_https_url_skips_file_check(self):
        with tempfile.TemporaryDirectory() as tmp:
            errs = VQ.check_media_urls(
                _question("https://example.com/media/p-1.jpg"),
                "$.questions[0]", media_dir=tmp)
            self.assertEqual(errs, [])

    def test_non_media_storage_shape_skips_file_check(self):
        # A /storage/ url outside <exam>/media/<file> passes the
        # pattern and skips the file check: the builder only ever
        # writes the exam/media shape.
        with tempfile.TemporaryDirectory() as tmp:
            errs = VQ.check_media_urls(
                _question("/storage/other.jpg"),
                "$.questions[0]", media_dir=tmp)
            self.assertEqual(errs, [])

    def test_validate_doc_end_to_end_with_media_dir(self):
        registry = {"types": {"single_choice"}}
        with tempfile.TemporaryDirectory() as tmp:
            Path(tmp, "p-1.jpg").write_bytes(b"fake-image-bytes")
            errs = VQ.validate_doc(
                _doc("/storage/SYN-100/media/p-1.jpg"), None, registry,
                use_jsonschema=False, media_dir=tmp)
            self.assertEqual([e for e in errs if "media" in e], [])
            errs = VQ.validate_doc(
                _doc("/storage/SYN-100/media/p-2.jpg"), None, registry,
                use_jsonschema=False, media_dir=tmp)
            self.assertEqual(len([e for e in errs if "media" in e]), 1)
            self.assertTrue(any("missing media file p-2.jpg" in e
                                for e in errs), errs)

    def test_validate_doc_without_media_dir_skips_file_check(self):
        # Callers without a package folder (per-question acceptance,
        # tests) get the pattern check only, never a false missing-file
        # failure.
        registry = {"types": {"single_choice"}}
        errs = VQ.validate_doc(
            _doc("/storage/SYN-100/media/p-9.jpg"), None, registry,
            use_jsonschema=False)
        self.assertEqual([e for e in errs if "media" in e], [])

    # M2 wiring: main() derives the media dir from the site file.
    def _site_file(self, tmp, url):
        site = Path(tmp) / "SYN-100.site-format.v2.json"
        site.write_text(json.dumps(_doc(url)), encoding="utf-8")
        return site

    def test_main_derives_media_dir_from_site_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "media" / "src"
            media.mkdir(parents=True)
            (media / "p-1.jpg").write_bytes(b"fake-image-bytes")
            site = self._site_file(tmp, "/storage/SYN-100/media/p-1.jpg")
            out = io.StringIO()
            with redirect_stdout(out):
                rc = VQ.main(["--no-jsonschema", str(site)])
            self.assertEqual(rc, 0, out.getvalue())
            self.assertIn("PASS", out.getvalue())
            (media / "p-1.jpg").unlink()
            out = io.StringIO()
            with redirect_stdout(out):
                rc = VQ.main(["--no-jsonschema", str(site)])
            self.assertEqual(rc, 1, out.getvalue())
            # ORDER-029 item 15: stdout carries the public form
            # only (question key, reason code). The media file
            # name stays in the --detail-out file: the leak check
            # counts a media file name as a phrase.
            self.assertIn("SYN-100-q001: media_file_missing",
                          out.getvalue())
            self.assertNotIn("p-1.jpg", out.getvalue())
            self.assertIn("SYN-100-q001", out.getvalue())

    def test_main_media_dir_override(self):
        with tempfile.TemporaryDirectory() as tmp:
            # No media folder next to the site file at all; the file
            # lives in the --media-dir folder instead.
            elsewhere = Path(tmp) / "elsewhere"
            elsewhere.mkdir()
            (elsewhere / "p-1.jpg").write_bytes(b"fake-image-bytes")
            site = self._site_file(tmp, "/storage/SYN-100/media/p-1.jpg")
            out = io.StringIO()
            with redirect_stdout(out):
                rc = VQ.main(["--no-jsonschema", "--media-dir",
                              str(elsewhere), str(site)])
            self.assertEqual(rc, 0, out.getvalue())
            self.assertIn("PASS", out.getvalue())


if __name__ == "__main__":
    unittest.main()
