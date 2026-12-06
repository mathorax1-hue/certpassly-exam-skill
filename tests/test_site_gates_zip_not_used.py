"""Synthetic tests for the ZIP gates G71 to G74 (not used).

The builder never uses a ZIP package import. The engine returns
not_used when no ZIP input is supplied, and the release check records
all four gates as not_used whatever is supplied. All fixtures are
invented.
"""
from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

HELPERS = Path(__file__).resolve().parent / "_gates_helpers.py"
spec = importlib.util.spec_from_file_location("_gates_helpers", HELPERS)
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)
release = h.load_script("check_release")


class ZipNotUsedTest(unittest.TestCase):
    def test_g71_not_used_when_absent(self):
        row = h.gate({}, "G71")
        self.assertEqual(row["status"], "not_used")

    def test_g72_not_used_when_absent(self):
        row = h.gate({}, "G72")
        self.assertEqual(row["status"], "not_used")

    def test_g73_not_used_when_absent(self):
        row = h.gate({}, "G73")
        self.assertEqual(row["status"], "not_used")

    def test_g74_not_used_when_absent(self):
        row = h.gate({}, "G74")
        self.assertEqual(row["status"], "not_used")

    def test_g71_hold_manifest_missing_when_supplied(self):
        row = h.gate({"zip_package": {"has_manifest": False}}, "G71")
        self.assertEqual(row["status"], "hold")

    def test_g71_pass_valid_when_supplied(self):
        row = h.gate({"zip_package": {"has_manifest": True,
                                      "format": "certpassly-package",
                                      "stage_only": True}}, "G71")
        self.assertEqual(row["status"], "pass")

    def test_release_check_records_zip_not_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = release.run_release_check(
                "SYN-100", {"exam_code": "SYN-100",
                            "zip_package": {"has_manifest": True,
                                            "format": "certpassly-package",
                                            "stage_only": True}},
                Path(tmp) / "release")
            for gate_id in ("G71", "G72", "G73", "G74"):
                row = next(g for g in report["gates"]
                           if g["gate"] == gate_id)
                self.assertEqual(row["status"], "not_used")


if __name__ == "__main__":
    unittest.main()
