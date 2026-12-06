"""Synthetic tests for the SEO gates G94 to G98.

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


class SeoGatesTest(unittest.TestCase):
    def test_g94_pass_seo_override(self):
        row = h.gate({"seo_overrides": [{"url_path": "/syn-100",
                                         "seo_title": "Synthetic Exam 100",
                                         "meta_description": "A synthetic "
                                         "description.",
                                         "robots": "index follow",
                                         "h1": "Synthetic Exam 100"}]},
                     "G94")
        self.assertEqual(row["status"], "pass")

    def test_g94_hold_long_title(self):
        row = h.gate({"seo_overrides": [{"url_path": "/syn-100",
                                         "seo_title": "T" * 300}]}, "G94")
        self.assertEqual(row["status"], "hold")

    def test_g94_hold_bad_robots(self):
        row = h.gate({"seo_overrides": [{"url_path": "/syn-100",
                                         "robots": "index, follow"}]},
                     "G94")
        self.assertEqual(row["status"], "hold")

    def test_g94_uncertain_no_overrides(self):
        row = h.gate({}, "G94")
        self.assertEqual(row["status"], "uncertain")

    def test_g95_hold_thin_page(self):
        row = h.gate({"counts": {"published_questions": 2}}, "G95")
        self.assertEqual(row["status"], "hold")
        self.assertIn("thin_page", row["reason"])

    def test_g95_pass_thick_page(self):
        row = h.gate({"counts": {"published_questions": 10}}, "G95")
        self.assertEqual(row["status"], "pass")

    def test_g96_uncertain_no_sitemap(self):
        row = h.gate({}, "G96")
        self.assertEqual(row["status"], "uncertain")

    def test_g96_hold_thin_page_in_sitemap(self):
        row = h.gate({"sitemap_candidates": [
            {"url_path": "/syn-100", "exam_questions": 2}]}, "G96")
        self.assertEqual(row["status"], "hold")

    def test_g97_pass_staging_sitemaps(self):
        row = h.gate({}, "G97")
        self.assertEqual(row["status"], "pass")

    def test_g98_uncertain_launch_check_not_run(self):
        row = h.gate({}, "G98")
        self.assertEqual(row["status"], "uncertain")

    def test_g98_pass_launch_check_ran(self):
        row = h.gate({"site_steps": {"seo:launch-check":
                                     {"status": "pass"}}}, "G98")
        self.assertEqual(row["status"], "pass")


if __name__ == "__main__":
    unittest.main()
