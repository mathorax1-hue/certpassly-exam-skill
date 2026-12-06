"""Synthetic tests for the bulk gates G68 to G70 (not used).

The builder never uses bulk CSV import. The engine returns not_used
when no bulk input is supplied, and the release check records all
three gates as not_used whatever is supplied. All fixtures are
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


class BulkNotUsedTest(unittest.TestCase):
    def test_g68_not_used_when_absent(self):
        row = h.gate({}, "G68")
        self.assertEqual(row["status"], "not_used")

    def test_g69_not_used_when_absent(self):
        row = h.gate({}, "G69")
        self.assertEqual(row["status"], "not_used")

    def test_g70_not_used_when_absent(self):
        row = h.gate({}, "G70")
        self.assertEqual(row["status"], "not_used")

    def test_g68_hold_oversize_when_supplied(self):
        row = h.gate({"bulk": {"size_kb": 20000, "headers": []}}, "G68")
        self.assertEqual(row["status"], "hold")

    def test_g68_pass_valid_when_supplied(self):
        row = h.gate({"bulk": {"size_kb": 100, "headers": []}}, "G68")
        self.assertEqual(row["status"], "pass")

    def test_release_check_records_bulk_not_used(self):
        with tempfile.TemporaryDirectory() as tmp:
            report = release.run_release_check(
                "SYN-100", {"exam_code": "SYN-100",
                            "bulk": {"size_kb": 100, "headers": []}},
                Path(tmp) / "release")
            for gate_id in ("G68", "G69", "G70"):
                row = next(g for g in report["gates"]
                           if g["gate"] == gate_id)
                self.assertEqual(row["status"], "not_used")


if __name__ == "__main__":
    unittest.main()
