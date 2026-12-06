#!/usr/bin/env python3
"""Private backup tests (P29). Synthetic fixtures only, fictional
vendor Acme Cloud, exam ACM-100. No real exam text, no real keys."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import private_backup as B


def _exam(root: Path, with_research: bool = True) -> Path:
    exam = root / "exams" / "ACM-100"
    (exam / "inputs").mkdir(parents=True)
    (exam / "inputs" / "source-notes.txt").write_text(
        "Acme Cloud practice notes for testing only.\n", encoding="utf-8")
    (exam / "inputs" / "sample.pdf").write_bytes(
        b"%PDF-1.4 synthetic test file, not a real exam pdf\n")
    (exam / "review").mkdir(parents=True)
    (exam / "review" / "review-item.json").write_text(
        json.dumps({"item": "ACM-100-q001", "status": "held",
                    "reason": "test hold"}),
        encoding="utf-8")
    if with_research:
        (exam / "research").mkdir(parents=True)
        (exam / "research" / "official-notes.md").write_text(
            "# Acme Cloud official notes (test fixture)\n", encoding="utf-8")
    (exam / "owner-corrections.json").write_text(
        json.dumps({"exam": "ACM-100", "rows": []}), encoding="utf-8")
    (exam / "other").mkdir(parents=True)
    (exam / "other" / "not-listed.txt").write_text(
        "This path is not in the backup list.\n", encoding="utf-8")
    return exam


class PrivateBackupTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_backup_copies_listed_paths_and_nothing_else(self):
        exam = _exam(self.dir)
        store = self.dir / "backups"
        report = B.run_backup(exam, store)
        self.assertEqual(report["exam_code"], "ACM-100")
        self.assertEqual(report["schedule"], "daily")
        self.assertEqual(report["missing"], [])
        self.assertEqual(report["files_copied"], 5)
        self.assertGreater(report["bytes_copied"], 0)
        version = Path(report["backup_path"])
        self.assertTrue(version.is_dir())
        self.assertEqual(
            sorted(str(p.relative_to(version)) for p in version.rglob("*")
                   if p.is_file()),
            ["inputs/sample.pdf", "inputs/source-notes.txt",
             "owner-corrections.json", "research/official-notes.md",
             "review/review-item.json"])
        self.assertFalse((version / "other").exists())

    def test_missing_path_listed_not_dropped(self):
        exam = _exam(self.dir, with_research=False)
        store = self.dir / "backups"
        report = B.run_backup(exam, store)
        self.assertEqual(report["missing"], ["research"])
        self.assertEqual(report["files_copied"], 4)
        version = Path(report["backup_path"])
        self.assertTrue((version / "inputs" / "source-notes.txt").is_file())
        self.assertTrue((version / "review" / "review-item.json").is_file())

    def test_no_backup_file_is_public(self):
        exam = _exam(self.dir)
        store = self.dir / "backups"
        report = B.run_backup(exam, store)
        self.assertFalse(report["public"])
        self.assertIsNone(report["public_link"])
        text = json.dumps(report)
        self.assertNotIn("http", text)
        self.assertIn("ever gets a public link", report["note"])

    def test_old_version_kept(self):
        exam = _exam(self.dir)
        store = self.dir / "backups"
        first = B.run_backup(exam, store)
        second = B.run_backup(exam, store)
        self.assertNotEqual(first["backup_path"], second["backup_path"])
        self.assertTrue(Path(first["backup_path"]).is_dir())
        self.assertTrue(Path(second["backup_path"]).is_dir())
        versions = [p for p in (store / "ACM-100").iterdir() if p.is_dir()]
        self.assertEqual(len(versions), 2)

    def test_cli_writes_report(self):
        exam = _exam(self.dir)
        store = self.dir / "backups"
        out = self.dir / "report.json"
        code = B.main(["--exam-dir", str(exam), "--backup-dir", str(store),
                       "--out", str(out)])
        self.assertEqual(code, 0)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["files_copied"], 5)

    def test_missing_exam_dir_fails(self):
        code = B.main(["--exam-dir", str(self.dir / "nope"),
                       "--backup-dir", str(self.dir / "backups"),
                       "--out", str(self.dir / "report.json")])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
