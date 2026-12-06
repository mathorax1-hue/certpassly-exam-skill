#!/usr/bin/env python3
"""Restore drill tests (P42). Synthetic fixtures only, fictional
vendor Acme Cloud, exam ACM-100. No real exam text, no real keys."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import restore_drill as R


def _good_backup(root: Path) -> Path:
    version = root / "ACM-100" / "20261206T000000Z"
    (version / "inputs").mkdir(parents=True)
    (version / "inputs" / "source-notes.txt").write_text(
        "Acme Cloud practice notes for testing only.\n", encoding="utf-8")
    (version / "review").mkdir(parents=True)
    (version / "review" / "review-item.json").write_text(
        json.dumps({"item": "ACM-100-q001", "status": "held"}),
        encoding="utf-8")
    (version / "owner-corrections.json").write_text(
        json.dumps({"exam": "ACM-100", "rows": []}), encoding="utf-8")
    (version / "exam-facts.json").write_text(
        json.dumps({"exam": "ACM-100",
                    "facts": [{"id": "f1", "text": "test fact"}]}),
        encoding="utf-8")
    return version


class RestoreDrillTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, backup_dir: Path) -> tuple[int, dict]:
        out = self.dir / "report.json"
        code = R.main(["--backup-dir", str(backup_dir), "--out", str(out)])
        report = json.loads(out.read_text(encoding="utf-8"))
        return code, report

    def test_good_backup_passes(self):
        version = _good_backup(self.dir / "backups")
        code, report = self._run(version)
        self.assertEqual(code, 0)
        self.assertEqual(report["status"], "pass")
        self.assertEqual(report["files_checked"], 4)
        self.assertEqual(report["broken"], [])
        self.assertEqual(report["counts"]["inputs"], 1)
        self.assertEqual(report["counts"]["review"], 1)
        self.assertEqual(report["counts"]["corrections"], 1)
        self.assertEqual(report["counts"]["facts"], 1)
        self.assertFalse(report["live_repo_touched"])
        self.assertNotIn("task", report)

    def test_broken_file_fails_with_reason(self):
        version = _good_backup(self.dir / "backups")
        (version / "review" / "review-item.json").write_text(
            "{not valid json", encoding="utf-8")
        code, report = self._run(version)
        self.assertEqual(code, 1)
        self.assertEqual(report["status"], "fail")
        self.assertEqual(len(report["broken"]), 1)
        self.assertEqual(report["broken"][0]["file"],
                         "review/review-item.json")
        self.assertIn("broken json", report["broken"][0]["reason"])
        self.assertIn("task", report)
        self.assertEqual(report["task"]["action"], "fix the backup")
        self.assertEqual(report["task"]["status"], "open")

    def test_empty_file_fails(self):
        version = _good_backup(self.dir / "backups")
        (version / "inputs" / "source-notes.txt").write_bytes(b"")
        code, report = self._run(version)
        self.assertEqual(code, 1)
        self.assertEqual(report["broken"][0]["reason"], "empty file")

    def test_drill_writes_nothing_to_live_repo(self):
        version = _good_backup(self.dir / "backups")
        live = self.dir / "live-repo" / "exams" / "ACM-100"
        (live / "inputs").mkdir(parents=True)
        sentinel = live / "inputs" / "source-notes.txt"
        sentinel.write_text("live content, must not change\n",
                            encoding="utf-8")
        before = {str(p.relative_to(self.dir / "live-repo")):
                  p.read_bytes() for p in
                  sorted((self.dir / "live-repo").rglob("*")) if p.is_file()}
        code, report = self._run(version)
        self.assertEqual(code, 0)
        after = {str(p.relative_to(self.dir / "live-repo")):
                 p.read_bytes() for p in
                 sorted((self.dir / "live-repo").rglob("*")) if p.is_file()}
        self.assertEqual(before, after)
        self.assertEqual(sentinel.read_text(encoding="utf-8"),
                         "live content, must not change\n")

    def test_store_root_picks_latest_version(self):
        first = _good_backup(self.dir / "backups")
        second = self.dir / "backups" / "ACM-100" / "20261207T000000Z"
        (second / "inputs").mkdir(parents=True)
        (second / "inputs" / "source-notes.txt").write_text(
            "newer version\n", encoding="utf-8")
        code, report = self._run(self.dir / "backups")
        self.assertEqual(code, 0)
        self.assertEqual(report["backup_version"], str(second))
        self.assertEqual(report["files_checked"], 1)

    def test_no_backup_found(self):
        out = self.dir / "report.json"
        code = R.main(["--backup-dir", str(self.dir / "empty"),
                       "--out", str(out)])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
