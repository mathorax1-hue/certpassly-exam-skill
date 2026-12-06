#!/usr/bin/env python3
"""Tests for scripts/check_vendor_neutral.py (ORDER-025 addendum A2 item 1).

The audit fails on a hard-coded vendor term in builder code, allows
the two config data files, and reports test fixtures and pilot
history without failing.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _run_audit(root: Path) -> subprocess.CompletedProcess:
    return subprocess.run(
        [sys.executable, str(ROOT / "scripts" / "check_vendor_neutral.py"),
         "--root", str(root)],
        capture_output=True, text=True, timeout=120)


def _tree(base: Path) -> None:
    for d in ("scripts", "config", "tests", "docs"):
        (base / d).mkdir(parents=True)


class VendorNeutralTests(unittest.TestCase):
    def test_audit_passes_on_the_skill_tree(self):
        proc = _run_audit(ROOT)
        self.assertEqual(proc.returncode, 0, proc.stdout)
        self.assertIn("passed", proc.stdout)

    def test_audit_fails_on_vendor_term_in_builder_code(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _tree(root)
            (root / "scripts" / "some_tool.py").write_text(
                "# helper\nVENDOR = \"vmware\"\n", encoding="utf-8")
            proc = _run_audit(root)
            self.assertEqual(proc.returncode, 1, proc.stdout)
            self.assertIn("some_tool.py", proc.stdout)

    def test_audit_fails_on_vendor_term_in_other_config(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _tree(root)
            (root / "config" / "other.json").write_text(
                json.dumps({"vendor": "vmware"}), encoding="utf-8")
            proc = _run_audit(root)
            self.assertEqual(proc.returncode, 1, proc.stdout)
            self.assertIn("other.json", proc.stdout)

    def test_audit_allows_the_two_config_data_files(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _tree(root)
            (root / "config" / "official_vendor_hosts.json").write_text(
                json.dumps({"hosts": {"vmware": ["docs.broadcom.com"]}}),
                encoding="utf-8")
            (root / "config" / "vendor_display_names.json").write_text(
                json.dumps({"vendors": {"vmware": {"display_name": "VMware"}}}),
                encoding="utf-8")
            proc = _run_audit(root)
            self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_audit_reports_test_fixtures_without_failing(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _tree(root)
            (root / "tests" / "test_example.py").write_text(
                "# fixture uses the pilot vendor\nVENDOR = \"vmware\"\n",
                encoding="utf-8")
            report = Path(td) / "report.json"
            proc = subprocess.run(
                [sys.executable,
                 str(ROOT / "scripts" / "check_vendor_neutral.py"),
                 "--root", str(root), "--report", str(report)],
                capture_output=True, text=True, timeout=120)
            self.assertEqual(proc.returncode, 0, proc.stdout)
            data = json.loads(report.read_text(encoding="utf-8"))
            self.assertEqual(data["violation_count"], 0)
            self.assertEqual(len(data["info"]), 1)
            self.assertEqual(data["info"][0]["file"],
                             "tests/test_example.py")

    def test_word_boundary_vcp_and_esxi(self):
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            _tree(root)
            # A word containing the letters is not a match.
            (root / "scripts" / "clean.py").write_text(
                "# vcpx and esxii are not vendor terms\n",
                encoding="utf-8")
            proc = _run_audit(root)
            self.assertEqual(proc.returncode, 0, proc.stdout)
            # A bare VCP is a match.
            (root / "scripts" / "bad.py").write_text(
                "# cert VCP-DCV\n", encoding="utf-8")
            proc = _run_audit(root)
            self.assertEqual(proc.returncode, 1, proc.stdout)


if __name__ == "__main__":
    unittest.main()
