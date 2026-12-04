#!/usr/bin/env python3
"""Tests for scripts/check_domain_map.py.

All fixtures are synthetic; no real exam text and no answer keys.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_domain_map.py"

spec = importlib.util.spec_from_file_location("check_domain_map", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

DOMAINS = ["Synthetic Domain One", "Synthetic Domain Two"]


def site_file(keys) -> dict:
    return {
        "exam": {"exam_code": "TEST-FIXTURE"},
        "questions": [{"question_key": key, "type": "single_choice"}
                      for key in keys],
    }


class CheckDomainMapTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.questions = self.base / "questions.json"
        self.questions.write_text(
            json.dumps(site_file(["q001", "q002", "q003"]), indent=2),
            encoding="utf-8")
        self.domains = self.base / "domains.json"
        self.domains.write_text(json.dumps({"domains": DOMAINS}, indent=2),
                                encoding="utf-8")
        self.mapping = self.base / "mapping.json"
        self.out = self.base / "report.json"

    def tearDown(self):
        self.tmp.cleanup()

    def write_mapping(self, rows):
        self.mapping.write_text(json.dumps(rows, indent=2), encoding="utf-8")

    def run_cli(self, mapping=None, domains=None):
        return tool.main([
            "--questions", str(self.questions),
            "--mapping", str(mapping or self.mapping),
            "--domains", str(domains or self.domains),
            "--output", str(self.out),
        ])

    def read_report(self):
        return json.loads(self.out.read_text(encoding="utf-8"))

    def test_full_map_passes(self):
        self.write_mapping([
            {"question_key": "q001", "domain": "Synthetic Domain One"},
            {"question_key": "q002", "domain": "Synthetic Domain Two"},
            {"question_key": "q003", "domain": "Synthetic Domain One"},
        ])
        rc = self.run_cli()
        self.assertEqual(rc, 0)
        report = self.read_report()
        self.assertEqual(report["status"], "mapped")
        self.assertEqual(report["question_count"], 3)
        self.assertEqual(report["mapped_count"], 3)
        self.assertEqual(report["unmapped_count"], 0)
        self.assertFalse(report["promotion_blocker"])
        self.assertFalse(report["promotion_blocked"])

    def test_missing_mapping_file_lists_all_unmapped(self):
        missing = self.base / "no-such-mapping.json"
        rc = self.run_cli(mapping=missing)
        self.assertEqual(rc, 1)
        report = self.read_report()
        self.assertEqual(report["status"], "domain_unmapped")
        self.assertEqual(report["unmapped_count"], 3)
        self.assertEqual([u["question_key"] for u in report["unmapped"]],
                         ["q001", "q002", "q003"])
        self.assertTrue(all(u["reason"] == "domain_unmapped"
                            for u in report["unmapped"]))
        self.assertTrue(report["promotion_blocker"])
        self.assertTrue(report["promotion_blocked"])
        # Promotion stays blocked: the report never claims a map.
        self.assertEqual(report["mapped_count"], 0)

    def test_unknown_domain_fails_that_question(self):
        self.write_mapping([
            {"question_key": "q001", "domain": "Synthetic Domain One"},
            {"question_key": "q002", "domain": "Not A Real Domain"},
            {"question_key": "q003", "domain": "Synthetic Domain Two"},
        ])
        rc = self.run_cli()
        self.assertEqual(rc, 1)
        report = self.read_report()
        self.assertEqual(report["status"], "domain_unmapped")
        self.assertEqual(report["mapped_count"], 2)
        self.assertEqual(report["unmapped_count"], 1)
        bad = report["unmapped"][0]
        self.assertEqual(bad["question_key"], "q002")
        self.assertEqual(bad["reason"], "domain_unmapped")
        self.assertIn("Not A Real Domain", bad["error"])
        self.assertTrue(report["promotion_blocked"])

    def test_missing_row_leaves_question_unmapped(self):
        self.write_mapping([
            {"question_key": "q001", "domain": "Synthetic Domain One"},
            {"question_key": "q002", "domain": "Synthetic Domain Two"},
        ])
        rc = self.run_cli()
        self.assertEqual(rc, 1)
        report = self.read_report()
        self.assertEqual(report["unmapped_count"], 1)
        self.assertEqual(report["unmapped"][0]["question_key"], "q003")
        self.assertEqual(report["unmapped"][0]["reason"], "domain_unmapped")

    def test_mapping_file_never_writes_unassigned(self):
        before = self.questions.read_bytes()
        self.write_mapping([
            {"question_key": "q001", "domain": "Synthetic Domain One"},
        ])
        rc = self.run_cli()
        self.assertEqual(rc, 1)
        self.assertEqual(self.questions.read_bytes(), before)
        self.assertNotIn("Unassigned",
                         self.questions.read_text(encoding="utf-8"))
        self.assertNotIn("Unassigned",
                         self.out.read_text(encoding="utf-8"))

    def test_missing_domains_file_blocks_everything(self):
        self.write_mapping([
            {"question_key": "q001", "domain": "Synthetic Domain One"},
            {"question_key": "q002", "domain": "Synthetic Domain Two"},
            {"question_key": "q003", "domain": "Synthetic Domain One"},
        ])
        rc = self.run_cli(domains=self.base / "no-such-domains.json")
        self.assertEqual(rc, 1)
        report = self.read_report()
        self.assertEqual(report["unmapped_count"], 3)
        self.assertTrue(report["promotion_blocked"])


if __name__ == "__main__":
    unittest.main()
