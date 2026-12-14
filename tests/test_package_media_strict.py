"""Strict media packing tests (t84u MM-16, P20).

Default mode keeps the old contract: a missing file is listed
under "missing" and the run still exits 0. Strict mode fails on a
missing, corrupt or misbound asset, so a broken package can never
pass as complete.

All fixtures are synthetic: a fictional vendor (Acme Cloud) and a
fictional exam (ACM-100). The media files are tiny fake images,
not real exam media.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import package_media as P


def _bytes(name: str) -> bytes:
    return ("fake image bytes for %s" % name).encode("utf-8")


class PackageMediaStrictTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.exam_dir = self.dir / "ACM-100"
        self.media = self.exam_dir / "media"
        self.media.mkdir(parents=True)
        self.out_dir = self.dir / "package"

    def tearDown(self):
        self.tmp.cleanup()

    def _add_media(self, rel: str):
        path = self.media / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(_bytes(rel))
        return path

    def _site_file(self, urls):
        doc = {"questions": [
            {"question_key": "q001",
             "learner": {"media": [{"url": url, "alt": "diagram"}
                                   for url in urls]}}]}
        path = self.dir / "site.json"
        path.write_text(json.dumps(doc), encoding="utf-8")
        return path

    def test_strict_missing_file_fails(self):
        self._add_media("q001-diagram.png")
        (self.exam_dir / "media-list.json").write_text(
            json.dumps({"media": ["q001-diagram.png",
                                  "q009-missing.png"]}),
            encoding="utf-8")
        with self.assertRaises(ValueError):
            P.package(self.exam_dir, "ACM-100", self.out_dir, strict=True)
        code = P.main(["--exam-dir", str(self.exam_dir),
                       "--code", "ACM-100",
                       "--out-dir", str(self.out_dir), "--strict"])
        self.assertEqual(code, 1)

    def test_default_mode_still_lists_missing_and_exits_zero(self):
        self._add_media("q001-diagram.png")
        (self.exam_dir / "media-list.json").write_text(
            json.dumps({"media": ["q001-diagram.png",
                                  "q009-missing.png"]}),
            encoding="utf-8")
        code = P.main(["--exam-dir", str(self.exam_dir),
                       "--code", "ACM-100",
                       "--out-dir", str(self.out_dir)])
        self.assertEqual(code, 0)
        manifest = json.loads(
            (self.out_dir / "manifest.json").read_text(encoding="utf-8"))
        self.assertEqual(manifest["missing_count"], 1)

    def test_misbound_url_fails_strict(self):
        self._add_media("q001-diagram.png")
        site = self._site_file(
            ["/storage/ACM-100/media/q001-diagram.png",
             "/storage/ACM-100/media/q009-missing.png"])
        code = P.main(["--exam-dir", str(self.exam_dir),
                       "--code", "ACM-100",
                       "--out-dir", str(self.out_dir),
                       "--strict", "--site-file", str(site)])
        self.assertEqual(code, 1)

    def test_bound_url_passes_strict(self):
        self._add_media("q001-diagram.png")
        site = self._site_file(["/storage/ACM-100/media/q001-diagram.png"])
        code = P.main(["--exam-dir", str(self.exam_dir),
                       "--code", "ACM-100",
                       "--out-dir", str(self.out_dir),
                       "--strict", "--site-file", str(site)])
        self.assertEqual(code, 0)

    def test_corrupt_copy_fails_strict(self):
        self._add_media("q001-diagram.png")
        real_copy = shutil.copyfile

        def bad_copy(src, dst):
            real_copy(src, dst)
            Path(dst).write_bytes(b"corrupted bytes")

        P.shutil.copyfile = bad_copy
        try:
            with self.assertRaises(ValueError):
                P.package(self.exam_dir, "ACM-100", self.out_dir,
                          strict=True)
        finally:
            P.shutil.copyfile = real_copy

    def test_check_bindings(self):
        manifest = {"files": [
            {"storage_url": "/storage/ACM-100/media/q001-diagram.png"}]}
        result = P.check_bindings(
            ["/storage/ACM-100/media/q001-diagram.png",
             "/storage/ACM-100/media/q009-missing.png"], manifest)
        self.assertEqual(result["bound_count"], 1)
        self.assertEqual(result["misbound"],
                         ["/storage/ACM-100/media/q009-missing.png"])

    def test_site_file_without_strict_is_refused(self):
        # A binding check that exits 0 while listing misbound assets
        # is not a check: a site file requires --strict.
        self._add_media("q001-diagram.png")
        site = self._site_file(["/storage/ACM-100/media/q001-diagram.png"])
        code = P.main(["--exam-dir", str(self.exam_dir),
                       "--code", "ACM-100",
                       "--out-dir", str(self.out_dir),
                       "--site-file", str(site)])
        self.assertEqual(code, 2)

    def test_unbound_packaged_file_fails_strict(self):
        # Strict mode requires source-bound media in both directions:
        # a packaged file no question references is not bound.
        self._add_media("q001-diagram.png")
        self._add_media("q002-orphan.png")
        site = self._site_file(["/storage/ACM-100/media/q001-diagram.png"])
        code = P.main(["--exam-dir", str(self.exam_dir),
                       "--code", "ACM-100",
                       "--out-dir", str(self.out_dir),
                       "--strict", "--site-file", str(site)])
        self.assertEqual(code, 1)

    def test_check_source_bound(self):
        manifest = {"files": [
            {"storage_url": "/storage/ACM-100/media/q001-diagram.png"},
            {"storage_url": "/storage/ACM-100/media/q002-orphan.png"}]}
        result = P.check_source_bound(
            manifest, ["/storage/ACM-100/media/q001-diagram.png"])
        self.assertEqual(result["unbound"],
                         ["/storage/ACM-100/media/q002-orphan.png"])
        self.assertEqual(result["unbound_count"], 1)

    def test_question_storage_urls(self):
        doc = {"questions": [
            {"question_key": "q001",
             "learner": {"media": [
                 {"url": "/storage/ACM-100/media/q001-diagram.png",
                  "alt": "diagram"},
                 {"url": "https://cdn.example.com/other.png",
                  "alt": "other"}]}},
            {"question_key": "q002", "learner": {}},
            {"question_key": "q003"},
        ]}
        self.assertEqual(P.question_storage_urls(doc),
                         ["/storage/ACM-100/media/q001-diagram.png"])


if __name__ == "__main__":
    unittest.main()
