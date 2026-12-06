#!/usr/bin/env python3
"""Media packaging tests (P20). All fixtures are synthetic.

The fictional vendor is Acme Cloud and the fictional exam is
ACM-100. The media files below are tiny fake images, not real exam
media. No real exam content is used anywhere in this file.
"""
from __future__ import annotations

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import package_media as P


def _bytes(name: str) -> bytes:
    return ("fake image bytes for %s" % name).encode("utf-8")


class PackageMediaTests(unittest.TestCase):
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

    def _run(self):
        code = P.main(["--exam-dir", str(self.exam_dir),
                       "--code", "ACM-100",
                       "--out-dir", str(self.out_dir)])
        self.assertEqual(code, 0)
        return json.loads(
            (self.out_dir / "manifest.json").read_text(encoding="utf-8"))

    def test_manifest_paths_match_storage_links(self):
        self._add_media("q001-diagram.png")
        self._add_media("sub/q002-chart.png")
        manifest = self._run()
        by_path = {row["path"]: row for row in manifest["files"]}
        self.assertEqual(
            by_path["media/q001-diagram.png"]["storage_url"],
            "/storage/ACM-100/media/q001-diagram.png")
        self.assertEqual(
            by_path["media/sub/q002-chart.png"]["storage_url"],
            "/storage/ACM-100/media/sub/q002-chart.png")
        self.assertEqual(manifest["file_count"], 2)
        self.assertEqual(manifest["missing"], [])
        # Copied files match the source bytes.
        for rel in ("q001-diagram.png", "sub/q002-chart.png"):
            copied = (self.out_dir / "media" / rel).read_bytes()
            self.assertEqual(copied, _bytes(rel))
            row = by_path["media/" + rel]
            self.assertEqual(row["sha256"],
                             hashlib.sha256(_bytes(rel)).hexdigest())
            self.assertEqual(row["size_bytes"], len(_bytes(rel)))

    def test_missing_file_listed_not_silently_dropped(self):
        self._add_media("q001-diagram.png")
        (self.exam_dir / "media-list.json").write_text(
            json.dumps({"media": ["q001-diagram.png",
                                  "q009-missing.png"]}),
            encoding="utf-8")
        manifest = self._run()
        self.assertEqual(manifest["file_count"], 1)
        self.assertEqual(manifest["missing_count"], 1)
        missing = manifest["missing"][0]
        self.assertEqual(missing["path"], "media/q009-missing.png")
        self.assertEqual(missing["storage_url"],
                         "/storage/ACM-100/media/q009-missing.png")
        self.assertIn("reason", missing)
        paths = [row["path"] for row in manifest["files"]]
        self.assertNotIn("media/q009-missing.png", paths)

    def test_no_exam_pdf_in_package_or_link(self):
        self._add_media("q001-diagram.png")
        # A PDF sitting in the media folder.
        (self.media / "q001-exhibit.pdf").write_bytes(b"%PDF-1.4 fake")
        # Exam source PDFs outside the media folder.
        source = self.exam_dir / "source"
        source.mkdir()
        (source / "guide.pdf").write_bytes(b"%PDF-1.4 fake")
        (source / "questions.pdf").write_bytes(b"%PDF-1.4 fake")
        manifest = self._run()
        self.assertEqual(manifest["file_count"], 1)
        self.assertEqual(manifest["files"][0]["path"],
                         "media/q001-diagram.png")
        self.assertEqual(manifest["excluded_pdf_count"], 3)
        self.assertIn("media/q001-exhibit.pdf",
                      manifest["excluded_pdfs"])
        self.assertIn("source/guide.pdf", manifest["excluded_pdfs"])
        self.assertIn("source/questions.pdf", manifest["excluded_pdfs"])
        # No PDF anywhere in the package, and no PDF gets a link.
        for row in manifest["files"]:
            self.assertFalse(row["path"].endswith(".pdf"))
            self.assertFalse(row["storage_url"].endswith(".pdf"))
        packaged = [p for p in self.out_dir.rglob("*") if p.is_file()]
        self.assertFalse(any(p.suffix.lower() == ".pdf"
                             for p in packaged))
        self.assertFalse((self.out_dir / "media"
                          / "q001-exhibit.pdf").exists())
        self.assertFalse((self.out_dir / "source").exists())

    def test_missing_media_directory_fails(self):
        empty = self.dir / "EMPTY-100"
        empty.mkdir()
        code = P.main(["--exam-dir", str(empty), "--code", "EMPTY-100",
                       "--out-dir", str(self.dir / "out2")])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
