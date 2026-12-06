#!/usr/bin/env python3
"""LFS measure tests (P17). All fixtures are synthetic.

The fictional vendor is Acme Cloud and the fictional exam is
ACM-100. Blob oids below are made-up hex strings, not real LFS
objects. No real exam content is used anywhere in this file.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import measure_lfs as M

OID_A = "sha256:" + "a" * 64
OID_B = "sha256:" + "b" * 64

MANIFEST = {
    "files": [
        {"path": "exams/ACM-100/source/guide.pdf",
         "oid": OID_A, "size": 1000},
        {"path": "exams/ACM-100/source/questions.pdf",
         "oid": OID_B, "size": 2500},
    ]
}

LOG_TEXT = (
    "fetch oid=%s size=1000 path=exams/ACM-100/source/guide.pdf\n"
    "fetch oid=%s size=2500 path=exams/ACM-100/source/questions.pdf\n"
    % (OID_A, OID_B)
)


class MeasureLfsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.run_dir = self.dir / "run-1"
        self.run_dir.mkdir()
        self.out = self.dir / "lfs-report.json"

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self):
        code = M.main(["--run-dir", str(self.run_dir),
                       "--out", str(self.out)])
        self.assertEqual(code, 0)
        return json.loads(self.out.read_text(encoding="utf-8"))

    def test_reports_lfs_bytes_from_manifest_fixture(self):
        (self.run_dir / "lfs-manifest.json").write_text(
            json.dumps(MANIFEST), encoding="utf-8")
        report = self._run()
        self.assertEqual(report["total_lfs_bytes"], 3500)
        self.assertEqual(report["file_count"], 2)
        self.assertEqual(report["source"], "lfs-manifest.json")

    def test_reports_lfs_bytes_from_log_fixture(self):
        (self.run_dir / "lfs-fetch.log").write_text(LOG_TEXT,
                                                    encoding="utf-8")
        report = self._run()
        self.assertEqual(report["total_lfs_bytes"], 3500)
        self.assertEqual(report["file_count"], 2)
        self.assertEqual(report["source"], "lfs-fetch.log")

    def test_per_file_bytes_and_blob_oids(self):
        (self.run_dir / "lfs-manifest.json").write_text(
            json.dumps(MANIFEST), encoding="utf-8")
        report = self._run()
        by_path = {row["path"]: row for row in report["files"]}
        self.assertEqual(
            by_path["exams/ACM-100/source/guide.pdf"]["size_bytes"], 1000)
        self.assertEqual(
            by_path["exams/ACM-100/source/questions.pdf"]["size_bytes"],
            2500)
        self.assertEqual(
            by_path["exams/ACM-100/source/guide.pdf"]["oid"], OID_A)
        self.assertEqual(
            by_path["exams/ACM-100/source/questions.pdf"]["oid"], OID_B)
        self.assertEqual(report["oids"], sorted([OID_A, OID_B]))

    def test_manifest_wins_over_log_when_both_present(self):
        (self.run_dir / "lfs-manifest.json").write_text(
            json.dumps(MANIFEST), encoding="utf-8")
        (self.run_dir / "lfs-fetch.log").write_text(LOG_TEXT,
                                                    encoding="utf-8")
        report = self._run()
        self.assertEqual(report["source"], "lfs-manifest.json")
        self.assertEqual(report["total_lfs_bytes"], 3500)

    def test_no_manifest_or_log_fails(self):
        code = M.main(["--run-dir", str(self.run_dir),
                       "--out", str(self.out)])
        self.assertEqual(code, 2)
        self.assertFalse(self.out.exists())

    def test_patch_draft_exists_and_explains_cache_key(self):
        doc = (Path(__file__).resolve().parents[1] / "docs"
               / "PDF-CACHE-WORKFLOW-PATCH.md")
        self.assertTrue(doc.is_file(), "patch draft missing under docs/")
        text = doc.read_text(encoding="utf-8")
        self.assertIn("blob oid", text)
        self.assertIn("cache key", text.lower())
        self.assertIn("sha256:", text)
        # The draft is a draft: it says Exam applies it.
        self.assertIn("Exam applies", text)


if __name__ == "__main__":
    unittest.main()
