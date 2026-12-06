#!/usr/bin/env python3
"""Trademark check tests (ORDER-026 P41, FULL-PLAN section 22.16).

All fixtures are synthetic. The vendor is fictional Acme Cloud and
the exam is fictional ACM-100. No real exam text is used.

Covers: a fixture page without the disclaimer fails; a fixture
with a misspelled vendor name fails; a fixture with a logo and no
recorded permission fails. A good page passes, and a logo with a
recorded permission passes.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import trademark_check as TC

DISCLAIMER = ("All vendor names and trademarks belong to their respective "
              "owners. CertPassly is not affiliated with, endorsed by, "
              "or sponsored by any vendor.")
VENDOR_MAP = {"vendors": {"acme-cloud": {"display_name": "Acme Cloud",
                                         "source_url": "https://example.invalid/acme"}}}

GOOD_BODY = (
    "Welcome to the Acme Cloud associate exam page. "
    "This page helps you prepare for the ACM-100 exam. "
)


def write_config(root: Path) -> tuple[Path, Path]:
    config = root / "page_checks.yaml"
    config.write_text(
        "trademark_check:\n  disclaimer: \"%s\"\n" % DISCLAIMER,
        encoding="utf-8")
    vendor_map = root / "vendor_display_names.json"
    vendor_map.write_text(json.dumps(VENDOR_MAP, indent=2) + "\n",
                          encoding="utf-8")
    return config, vendor_map


def write_page(pages_dir: Path, folder: str, text: str) -> Path:
    page_dir = pages_dir / folder
    page_dir.mkdir(parents=True, exist_ok=True)
    (page_dir / "draft.md").write_text(text + "\n", encoding="utf-8")
    return page_dir


def reasons(report: dict, folder: str) -> list:
    for item in report["results"]:
        if item["folder"] == folder:
            return [failure["reason"] for failure in item["failures"]]
    return []


class TrademarkCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.pages = self.root / "pages"
        self.pages.mkdir()
        self.config, self.vendor_map = write_config(self.root)
        self.out = self.root / "report.json"

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self) -> dict:
        code = TC.main(["--pages", str(self.pages),
                        "--out", str(self.out),
                        "--config", str(self.config),
                        "--vendor-map", str(self.vendor_map)])
        self.assertIn(code, (0, 1))
        return json.loads(self.out.read_text(encoding="utf-8"))

    def test_good_page_passes(self):
        write_page(self.pages, "exam-page", GOOD_BODY + DISCLAIMER)
        report = self.run_cli()
        self.assertTrue(report["passed"])
        self.assertEqual(report["pages_failed"], 0)

    def test_page_without_disclaimer_fails(self):
        write_page(self.pages, "exam-page", GOOD_BODY)
        report = self.run_cli()
        self.assertFalse(report["passed"])
        self.assertIn("disclaimer_missing", reasons(report, "exam-page"))

    def test_misspelled_vendor_name_fails(self):
        write_page(self.pages, "exam-page",
                   "Welcome to the Acme Clod associate exam page. "
                   "This page helps you prepare. " + DISCLAIMER)
        report = self.run_cli()
        self.assertFalse(report["passed"])
        self.assertIn("vendor_name_misspelled", reasons(report, "exam-page"))

    def test_wrong_case_vendor_name_fails(self):
        write_page(self.pages, "exam-page",
                   "Welcome to the acme cloud associate exam page. "
                   "This page helps you prepare. " + DISCLAIMER)
        report = self.run_cli()
        self.assertFalse(report["passed"])
        self.assertIn("vendor_name_misspelled", reasons(report, "exam-page"))

    def test_logo_without_permission_fails(self):
        page_dir = write_page(self.pages, "exam-page",
                              GOOD_BODY + "![Acme Cloud logo](logo.png) "
                              + DISCLAIMER)
        (page_dir / "logo.png").write_bytes(b"not a real image")
        report = self.run_cli()
        self.assertFalse(report["passed"])
        self.assertIn("logo_without_permission", reasons(report, "exam-page"))

    def test_logo_with_recorded_permission_passes(self):
        page_dir = write_page(self.pages, "exam-page",
                              GOOD_BODY + "![Acme Cloud logo](logo.png) "
                              + DISCLAIMER)
        (page_dir / "logo.png").write_bytes(b"not a real image")
        (page_dir / "permissions.json").write_text(
            json.dumps({"logo": "Acme Cloud allows the logo in writing, "
                               "letter dated 2026-12-01."},
                       indent=2) + "\n", encoding="utf-8")
        report = self.run_cli()
        self.assertTrue(report["passed"], report["results"])

    def test_disclaimer_loaded_from_config(self):
        self.assertEqual(TC.load_disclaimer(self.config), DISCLAIMER)


if __name__ == "__main__":
    unittest.main()
