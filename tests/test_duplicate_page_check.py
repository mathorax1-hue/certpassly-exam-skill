#!/usr/bin/env python3
"""Duplicate page check tests (ORDER-026 P40, FULL-PLAN section 22.15).

All fixtures are synthetic. The vendor is fictional Acme Cloud and
the exam is fictional ACM-100. No real exam text is used.

Covers: a fixture with two near-identical pages is flagged with its
score; a fixture with distinct pages is not flagged; a flag never
deletes a page.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import duplicate_page_check as DPC

NEAR_A = (
    "Welcome to the Acme Cloud associate exam page. "
    "This page explains the Acme Cloud associate exam, its objectives, "
    "its format, and how to prepare for the exam with practice and study. "
    "The exam covers cloud basics, console use, and billing."
)
NEAR_B = (
    "Welcome to the Acme Cloud associate exam page. "
    "This page explains the Acme Cloud associate exam, its objectives, "
    "its format, and how to prepare for the exam with practice and study. "
    "The exam covers cloud basics, console use, and billing today."
)
DISTINCT_A = (
    "The Acme Cloud vendor page describes the company, its history, "
    "its offices around the world, and its partner program for schools."
)
DISTINCT_B = (
    "The ACM-100 practice test gives timed questions with a score at "
    "the end, a review of each answer, and a report on weak topics."
)


def write_page(pages_dir: Path, folder: str, text: str, purpose: str) -> Path:
    page_dir = pages_dir / folder
    page_dir.mkdir(parents=True, exist_ok=True)
    (page_dir / "draft.md").write_text(text + "\n", encoding="utf-8")
    (page_dir / "seo.json").write_text(
        json.dumps({"title": folder, "meta": "", "slug": folder,
                    "structured_data": {}, "purpose": purpose},
                   indent=2) + "\n", encoding="utf-8")
    return page_dir


class DuplicatePageCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.pages = self.root / "pages"
        self.pages.mkdir()
        self.out = self.root / "report.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_near_identical_pages_flagged_with_score(self):
        write_page(self.pages, "exam-page", NEAR_A, "exam page")
        write_page(self.pages, "study-guide", NEAR_B, "study guide page")
        report = DPC.run_duplicate_check(self.pages, 0.70)
        self.assertEqual(len(report["flags"]), 1)
        flag = report["flags"][0]
        self.assertGreaterEqual(flag["score"], 0.70)
        self.assertLessEqual(flag["score"], 1.0)
        self.assertEqual(flag["threshold"], 0.70)
        self.assertIn("exam page", flag["purpose_a"])
        self.assertIn("study guide page", flag["purpose_b"])
        self.assertIn("exam page", flag["note"])
        self.assertIn("study guide page", flag["note"])
        self.assertFalse(report["blocks_build"])
        self.assertEqual(report["deleted"], [])

    def test_distinct_pages_not_flagged(self):
        write_page(self.pages, "vendor-page", DISTINCT_A, "vendor page")
        write_page(self.pages, "practice-test", DISTINCT_B, "practice test page")
        report = DPC.run_duplicate_check(self.pages, 0.70)
        self.assertEqual(report["flags"], [])
        self.assertEqual(report["pages_checked"], 2)
        self.assertEqual(report["pairs_checked"], 1)

    def test_flag_never_deletes_a_page(self):
        page_a = write_page(self.pages, "exam-page", NEAR_A, "exam page")
        page_b = write_page(self.pages, "study-guide", NEAR_B, "study guide page")
        before_a = (page_a / "draft.md").read_bytes()
        before_b = (page_b / "draft.md").read_bytes()
        self.assertEqual(DPC.main(["--pages", str(self.pages),
                                   "--out", str(self.out)]), 0)
        self.assertTrue((page_a / "draft.md").is_file())
        self.assertTrue((page_b / "draft.md").is_file())
        self.assertEqual((page_a / "draft.md").read_bytes(), before_a)
        self.assertEqual((page_b / "draft.md").read_bytes(), before_b)
        report = json.loads(self.out.read_text(encoding="utf-8"))
        self.assertEqual(len(report["flags"]), 1)
        self.assertEqual(report["deleted"], [])
        self.assertFalse(report["blocks_build"])

    def test_threshold_from_config(self):
        write_page(self.pages, "exam-page", NEAR_A, "exam page")
        write_page(self.pages, "study-guide", NEAR_B, "study guide page")
        config = self.root / "page_checks.yaml"
        config.write_text(
            "duplicate_page_check:\n  similarity_threshold: 0.99\n",
            encoding="utf-8")
        self.assertEqual(DPC.main(["--pages", str(self.pages),
                                   "--out", str(self.out),
                                   "--config", str(config)]), 0)
        report = json.loads(self.out.read_text(encoding="utf-8"))
        self.assertEqual(report["threshold"], 0.99)
        self.assertEqual(report["flags"], [])


if __name__ == "__main__":
    unittest.main()
