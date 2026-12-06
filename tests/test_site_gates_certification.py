"""Synthetic tests for the certification gates G7 to G12.

All fixtures are invented for these tests. No real exam content, no
real question text, no answer keys.
"""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

HELPERS = Path(__file__).resolve().parent / "_gates_helpers.py"
spec = importlib.util.spec_from_file_location("_gates_helpers", HELPERS)
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)


class CertificationGatesTest(unittest.TestCase):
    def test_g7_pass_name_and_code(self):
        row = h.gate({"certification": h.certification()}, "G7")
        self.assertEqual(row["status"], "pass")

    def test_g7_hold_missing_code(self):
        row = h.gate({"certification": h.certification(code="")}, "G7")
        self.assertEqual(row["status"], "hold")

    def test_g7_uncertain_no_certification(self):
        row = h.gate({}, "G7")
        self.assertEqual(row["status"], "uncertain")

    def test_g8_hold_bad_level(self):
        row = h.gate({"certification": h.certification(level="master")},
                     "G8")
        self.assertEqual(row["status"], "hold")

    def test_g8_pass_level(self):
        row = h.gate({"certification": h.certification()}, "G8")
        self.assertEqual(row["status"], "pass")

    def test_g9_hold_unknown_status(self):
        row = h.gate({"certification": h.certification(status="bogus")},
                     "G9")
        self.assertEqual(row["status"], "hold")
        self.assertIn("cert_status_unknown", row["reason"])

    def test_g9_pass_active_status(self):
        row = h.gate({"certification": h.certification()}, "G9")
        self.assertEqual(row["status"], "pass")

    def test_g10_hold_unverified_source(self):
        row = h.gate({"certification": h.certification(sources=[]),
                      "vendor": h.vendor()}, "G10")
        self.assertEqual(row["status"], "hold")
        self.assertIn("cert_source_unverified", row["reason"])

    def test_g10_pass_verified_source(self):
        row = h.gate({"certification": h.certification(),
                      "vendor": h.vendor()}, "G10")
        self.assertEqual(row["status"], "pass")

    def test_g11_uncertain_no_counts(self):
        row = h.gate({"certification": h.certification()}, "G11")
        self.assertEqual(row["status"], "uncertain")

    def test_g12_hold_bad_link_type(self):
        row = h.gate({"certification": h.certification(
            links=[{"type": "bogus"}])}, "G12")
        self.assertEqual(row["status"], "hold")
        self.assertIn("cert_link_bad", row["reason"])

    def test_g12_pass_exam_link(self):
        row = h.gate({"certification": h.certification(
            links=[{"type": "required",
                    "valid_from": "2026-01-01"}])}, "G12")
        self.assertEqual(row["status"], "pass")


if __name__ == "__main__":
    unittest.main()
