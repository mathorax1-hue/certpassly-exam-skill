"""Synthetic tests for the slug gates G101 to G103.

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


class SlugGatesTest(unittest.TestCase):
    def test_g101_pass_unique_slugs(self):
        row = h.gate({"slugs": {"vendor": ["synthetic-vendor"],
                                "certification": ["syn-100"]}}, "G101")
        self.assertEqual(row["status"], "pass")

    def test_g101_hold_duplicate_slug(self):
        row = h.gate({"slugs": {"vendor": ["syn-100", "syn-100"]}},
                     "G101")
        self.assertEqual(row["status"], "hold")
        self.assertIn("slug_duplicate", row["reason"])

    def test_g101_hold_bad_slug(self):
        row = h.gate({"slugs": {"vendor": ["Bad_Slug"]}}, "G101")
        self.assertEqual(row["status"], "hold")

    def test_g101_uncertain_no_slugs(self):
        row = h.gate({}, "G101")
        self.assertEqual(row["status"], "uncertain")

    def test_g102_pass_redirect_codes(self):
        row = h.gate({"redirects": [{"source": "/old", "target": "/new",
                                     "status_code": 301}]}, "G102")
        self.assertEqual(row["status"], "pass")

    def test_g102_hold_bad_code(self):
        row = h.gate({"redirects": [{"source": "/old", "target": "/new",
                                     "status_code": 200}]}, "G102")
        self.assertEqual(row["status"], "hold")
        self.assertIn("redirect_bad", row["reason"])

    def test_g102_pass_no_redirects(self):
        row = h.gate({"redirects": []}, "G102")
        self.assertEqual(row["status"], "pass")

    def test_g103_pass_renamed_slug(self):
        row = h.gate({"urls": ["/google-cloud/syn-100"],
                      "slug_changes": [{"from": "gcp",
                                        "to": "google-cloud",
                                        "redirect_301": True}]}, "G103")
        self.assertEqual(row["status"], "pass")

    def test_g103_hold_old_slug_still_used(self):
        row = h.gate({"urls": ["/gcp/syn-100"],
                      "slug_changes": [{"from": "gcp",
                                        "to": "google-cloud",
                                        "redirect_301": True}]}, "G103")
        self.assertEqual(row["status"], "hold")


if __name__ == "__main__":
    unittest.main()
