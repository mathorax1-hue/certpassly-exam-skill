#!/usr/bin/env python3
"""Tests for the P13 frozen reference check (FULL-PLAN 21.3).

All fixtures are synthetic, except the committed golden files
themselves, which are checked for shape and for the absence of
question text. No real exam text, no real answer keys, no real
receipts, no secrets.
"""
from __future__ import annotations

import json
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
SCRIPTS = ROOT / "scripts"
GOLDEN = ROOT / "tests" / "golden" / "2V0-21.23"
sys.path.insert(0, str(SCRIPTS))

from check_golden import (  # noqa: E402
    compare,
    derive_counts,
    derive_fingerprints,
    derive_validator,
)


def synthetic_run(tmp: Path) -> Path:
    """A synthetic run dir with three questions. Returns the dir."""
    run = tmp / "run"
    (run / "phase-reports").mkdir(parents=True)
    index = {
        "exam_code": "SYN-GOLD",
        "source_version": "2024-01-25",
        "counts": {"same": 0, "changed": 0, "new": 3, "retired": 0,
                   "duplicate": 0, "export_status_changed": 0,
                   "held": 0, "exported": 3, "incoming": 3},
        "questions": [
            {"question_id": "SYN-GOLD-q001",
             "fingerprint": "a" * 64, "stem_fingerprint": "b" * 64,
             "image_fingerprint": "", "status": "active",
             "export_status": "exported"},
            {"question_id": "SYN-GOLD-q002",
             "fingerprint": "c" * 64, "stem_fingerprint": "d" * 64,
             "image_fingerprint": "e" * 64, "status": "active",
             "export_status": "exported"},
            {"question_id": "SYN-GOLD-q003",
             "fingerprint": "f" * 64, "stem_fingerprint": "0" * 64,
             "image_fingerprint": "", "status": "active",
             "export_status": "exported"},
        ],
    }
    change = {
        "exam_code": "SYN-GOLD",
        "counts": {"same": 0, "changed": 0, "new": 3, "retired": 0,
                   "duplicate": 0, "export_status_changed": 0,
                   "held": 0, "exported": 3, "incoming": 3},
        "held": [],
        "duplicates": [],
    }
    site = {
        "exam": {"exam_code": "SYN-GOLD", "version": "2024-01-25"},
        "questions": [
            {"question_key": "SYN-GOLD-q001"},
            {"question_key": "SYN-GOLD-q002"},
            {"question_key": "SYN-GOLD-q003"},
        ],
    }
    validate = {"exam": "SYN-GOLD", "pass": True, "questions": 3,
                "failures": [], "held": [], "import_ready": None}
    (run / "questions-index.json").write_text(
        json.dumps(index), encoding="utf-8")
    (run / "phase-reports" / "change-report.json").write_text(
        json.dumps(change), encoding="utf-8")
    (run / "validate-site.json").write_text(
        json.dumps(validate), encoding="utf-8")
    (run / "SYN-GOLD.site-format.v2.json").write_text(
        json.dumps(site), encoding="utf-8")
    return run


def write_golden(golden: Path, run: Path) -> None:
    """Write a golden dir derived from a run dir, like the real one."""
    golden.mkdir(parents=True, exist_ok=True)
    index = json.loads((run / "questions-index.json").read_text())
    change = json.loads(
        (run / "phase-reports" / "change-report.json").read_text())
    site = json.loads(
        (run / "SYN-GOLD.site-format.v2.json").read_text())
    validate = json.loads((run / "validate-site.json").read_text())
    for name, data in (
            ("counts.json", derive_counts(index, change, site)),
            ("fingerprints.json", derive_fingerprints(index)),
            ("validator.json", derive_validator(validate))):
        (golden / name).write_text(
            json.dumps(data, indent=2) + "\n", encoding="utf-8")


def load_run(run: Path) -> tuple[dict, dict, dict, dict]:
    index = json.loads((run / "questions-index.json").read_text())
    change = json.loads(
        (run / "phase-reports" / "change-report.json").read_text())
    site = json.loads(
        (run / "SYN-GOLD.site-format.v2.json").read_text())
    validate = json.loads((run / "validate-site.json").read_text())
    return index, change, site, validate


class GoldenCheckTests(unittest.TestCase):
    def test_matching_run_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = synthetic_run(Path(tmp))
            golden = Path(tmp) / "golden"
            write_golden(golden, run)
            index, change, site, validate = load_run(run)
            report = compare(golden, index, change, site, validate, [])
            self.assertEqual(report["status"], "passed")
            self.assertEqual(report["difference_count"], 0)
            self.assertEqual(report["derived"]["change_counts"]["new"], 3)
            self.assertEqual(report["derived"]["fingerprint_count"], 3)

    def test_changed_fingerprint_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = synthetic_run(Path(tmp))
            golden = Path(tmp) / "golden"
            write_golden(golden, run)
            index, change, site, validate = load_run(run)
            index["questions"][0]["fingerprint"] = "1" * 64
            report = compare(golden, index, change, site, validate, [])
            self.assertEqual(report["status"], "failed")
            self.assertEqual(report["unlisted_count"], 1)
            self.assertEqual(
                report["differences"][0]["where"],
                "fingerprints.SYN-GOLD-q001.fingerprint")

    def test_changed_count_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = synthetic_run(Path(tmp))
            golden = Path(tmp) / "golden"
            write_golden(golden, run)
            index, change, site, validate = load_run(run)
            change["counts"]["new"] = 2
            report = compare(golden, index, change, site, validate, [])
            self.assertEqual(report["status"], "failed")
            self.assertIn("counts.change_counts.new",
                          [d["where"] for d in report["differences"]])

    def test_validator_failure_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = synthetic_run(Path(tmp))
            golden = Path(tmp) / "golden"
            write_golden(golden, run)
            index, change, site, validate = load_run(run)
            validate["pass"] = False
            validate["failures"] = [{"question_key": "SYN-GOLD-q001"}]
            report = compare(golden, index, change, site, validate, [])
            self.assertEqual(report["status"], "failed")
            self.assertIn("validator.pass",
                          [d["where"] for d in report["differences"]])

    def test_listed_difference_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = synthetic_run(Path(tmp))
            golden = Path(tmp) / "golden"
            write_golden(golden, run)
            index, change, site, validate = load_run(run)
            index["questions"][0]["fingerprint"] = "1" * 64
            allowed = [{"where": "fingerprints.SYN-GOLD-q001.fingerprint",
                        "reason": "re-extracted with the fixed OCR recipe"}]
            report = compare(golden, index, change, site, validate, allowed)
            self.assertEqual(report["status"], "passed")
            self.assertEqual(report["allowed_count"], 1)
            self.assertEqual(report["unlisted_count"], 0)

    def test_unlisted_difference_still_fails_when_one_is_listed(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = synthetic_run(Path(tmp))
            golden = Path(tmp) / "golden"
            write_golden(golden, run)
            index, change, site, validate = load_run(run)
            index["questions"][0]["fingerprint"] = "1" * 64
            index["questions"][1]["fingerprint"] = "2" * 64
            allowed = [{"where": "fingerprints.SYN-GOLD-q001.fingerprint",
                        "reason": "re-extracted"}]
            report = compare(golden, index, change, site, validate, allowed)
            self.assertEqual(report["status"], "failed")
            self.assertEqual(report["allowed_count"], 1)
            self.assertEqual(report["unlisted_count"], 1)

    def test_cli_passes_and_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            run = synthetic_run(Path(tmp))
            golden = Path(tmp) / "golden"
            write_golden(golden, run)
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "check_golden.py"),
                 "--golden", str(golden), "--run-dir", str(run)],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0)
            self.assertIn("status: passed", proc.stdout)
            # Deliberate change: the check fails.
            index_path = run / "questions-index.json"
            index = json.loads(index_path.read_text())
            index["questions"][0]["fingerprint"] = "1" * 64
            index_path.write_text(json.dumps(index), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "check_golden.py"),
                 "--golden", str(golden), "--run-dir", str(run)],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 1)
            self.assertIn("status: failed", proc.stdout)
            # The same change listed in --allow passes.
            allow = Path(tmp) / "allow.json"
            allow.write_text(json.dumps([
                {"where": "fingerprints.SYN-GOLD-q001.fingerprint",
                 "reason": "re-extracted"}]), encoding="utf-8")
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "check_golden.py"),
                 "--golden", str(golden), "--run-dir", str(run),
                 "--allow", str(allow)],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0)
            self.assertIn("status: passed", proc.stdout)

    def test_cli_missing_input_exits_2(self):
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / "check_golden.py"),
             "--golden", str(GOLDEN), "--run-dir", "/nonexistent/run"],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)

    def test_committed_golden_set_shape(self):
        counts = json.loads((GOLDEN / "counts.json").read_text())
        self.assertEqual(counts["exam_code"], "2V0-21.23")
        self.assertEqual(counts["change_counts"]["new"], 107)
        self.assertEqual(counts["change_counts"]["held"], 3)
        self.assertEqual(counts["change_counts"]["exported"], 107)
        self.assertEqual(counts["change_counts"]["incoming"], 110)
        self.assertEqual(counts["site_question_count"], 107)
        self.assertEqual(counts["source_version"], "2024-01-25")
        fps = json.loads((GOLDEN / "fingerprints.json").read_text())
        self.assertEqual(fps["question_count"], 109)
        self.assertEqual(len(fps["questions"]), 109)
        val = json.loads((GOLDEN / "validator.json").read_text())
        self.assertTrue(val["pass"])
        self.assertEqual(val["questions"], 107)
        self.assertEqual(val["failure_count"], 0)

    def test_committed_golden_has_no_question_text(self):
        # Every fingerprint entry holds ids and 64-hex hashes only.
        fps = json.loads((GOLDEN / "fingerprints.json").read_text())
        for q in fps["questions"]:
            self.assertRegex(q["question_id"], r"^2V0-21\.23-q\d{3}$")
            self.assertRegex(q["fingerprint"], r"^[0-9a-f]{64}$")
            self.assertRegex(q["stem_fingerprint"], r"^[0-9a-f]{64}$")
            if q["image_fingerprint"]:
                self.assertRegex(q["image_fingerprint"], r"^[0-9a-f]{64}$")
            self.assertIn(q["status"], ("active",))
            self.assertIn(q["export_status"], ("exported", "held"))
        # The counts file holds ids and numbers only.
        counts = json.loads((GOLDEN / "counts.json").read_text())
        for qid in counts["held_question_ids"]:
            self.assertRegex(qid, r"^2V0-21\.23-q\d{3}$")
        self.assertRegex(counts["duplicate_kept_id"],
                         r"^2V0-21\.23-q\d{3}$")


if __name__ == "__main__":
    unittest.main()
