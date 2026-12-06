"""Synthetic tests for the vendor gates G1 to G6.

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


class VendorGatesTest(unittest.TestCase):
    def test_g1_pass_known_slug(self):
        row = h.gate({"vendor": h.vendor(),
                      "vendor_map": {"synthetic-vendor": "Synthetic Vendor"}},
                     "G1")
        self.assertEqual(row["status"], "pass")

    def test_g1_hold_bad_slug(self):
        row = h.gate({"vendor": h.vendor(slug="Bad_Slug!")}, "G1")
        self.assertEqual(row["status"], "hold")
        self.assertIn("vendor_slug_bad", row["reason"])

    def test_g1_hold_unknown_slug(self):
        row = h.gate({"vendor": h.vendor(),
                      "vendor_map": {"other-vendor": "Other Vendor"}}, "G1")
        self.assertEqual(row["status"], "hold")
        self.assertIn("vendor_slug_unknown", row["reason"])

    def test_g1_uncertain_no_vendor(self):
        row = h.gate({}, "G1")
        self.assertEqual(row["status"], "uncertain")

    def test_g2_hold_missing_name(self):
        row = h.gate({"vendor": h.vendor(name="")}, "G2")
        self.assertEqual(row["status"], "hold")

    def test_g2_pass_full_fields(self):
        row = h.gate({"vendor": h.vendor()}, "G2")
        self.assertEqual(row["status"], "pass")

    def test_g3_hold_unknown_status(self):
        row = h.gate({"vendor": h.vendor(status="bogus")}, "G3")
        self.assertEqual(row["status"], "hold")
        self.assertIn("vendor_status_unknown", row["reason"])

    def test_g3_pass_active_status(self):
        row = h.gate({"vendor": h.vendor()}, "G3")
        self.assertEqual(row["status"], "pass")

    def test_g4_hold_unverified_source(self):
        row = h.gate({"vendor": h.vendor(sources=[])}, "G4")
        self.assertEqual(row["status"], "hold")
        self.assertIn("vendor_source_unverified", row["reason"])

    def test_g4_pass_verified_source(self):
        row = h.gate({"vendor": h.vendor()}, "G4")
        self.assertEqual(row["status"], "pass")

    def test_g5_hold_vendor_not_active(self):
        row = h.gate({"vendor": h.vendor(status="draft")}, "G5")
        self.assertEqual(row["status"], "hold")

    def test_g6_uncertain_no_counts(self):
        row = h.gate({"vendor": h.vendor()}, "G6")
        self.assertEqual(row["status"], "uncertain")

    def test_g6_pass_indexed(self):
        row = h.gate({"vendor": h.vendor(),
                      "counts": {"live_exams_per_vendor": 1}}, "G6")
        self.assertEqual(row["status"], "pass")

    def test_g6_hold_no_live_exam(self):
        row = h.gate({"vendor": h.vendor(),
                      "counts": {"live_exams_per_vendor": 0}}, "G6")
        self.assertEqual(row["status"], "hold")


if __name__ == "__main__":
    unittest.main()
