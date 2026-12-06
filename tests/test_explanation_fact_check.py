#!/usr/bin/env python3
"""Tests for the P39 explanation fact check (FULL-PLAN 22.14).

All fixtures are synthetic. The vendor is fictional Acme Cloud,
exam ACM-100. No real exam text, no real answer keys, no real
receipts, no secrets.
"""
from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

from explanation_fact_check import (  # noqa: E402
    HOLD_MISMATCH,
    check_all,
    check_explanation,
)

GOOD_TEXT = (
    "Acme Cloud Vault stores data in three zones. "
    "Each zone holds one copy of the data."
)
GOOD_QUOTE = (
    "Acme Cloud Vault stores data in three zones, and each zone "
    "holds one copy of the data."
)
WRONG_TEXT = (
    "Acme Cloud Vault stores data in four zones. "
    "Each zone holds one copy of the data."
)


def good_explanation(question_id: str = "ACM-100-q001") -> dict:
    return {"question_id": question_id, "text": GOOD_TEXT}


def good_receipts() -> dict:
    return {"ACM-100-q001": GOOD_QUOTE}


class FactCheckTests(unittest.TestCase):
    def test_matching_explanation_passes(self):
        verdict = check_explanation(
            "ACM-100-q001", GOOD_TEXT, GOOD_QUOTE
        )
        self.assertTrue(verdict["passed"], verdict)
        self.assertEqual(verdict["reason"], "")

    def test_wrong_fact_is_held_with_reason(self):
        verdict = check_explanation(
            "ACM-100-q002", WRONG_TEXT, GOOD_QUOTE
        )
        self.assertFalse(verdict["passed"])
        self.assertEqual(verdict["reason"], HOLD_MISMATCH)
        missing = verdict["mismatched_sentences"][0]["missing_terms"]
        self.assertIn("four", missing)

    def test_missing_receipt_is_held(self):
        verdict = check_explanation("ACM-100-q003", GOOD_TEXT, None)
        self.assertFalse(verdict["passed"])
        self.assertEqual(verdict["reason"], "explanation_receipt_missing")

    def test_hold_never_stops_other_items(self):
        explanations = [
            good_explanation("ACM-100-q001"),
            {"question_id": "ACM-100-q002", "text": WRONG_TEXT},
            good_explanation("ACM-100-q003"),
        ]
        receipts = {
            "ACM-100-q001": GOOD_QUOTE,
            "ACM-100-q002": GOOD_QUOTE,
            "ACM-100-q003": GOOD_QUOTE,
        }
        report = check_all(explanations, receipts)
        self.assertEqual(report["checked"], 3)
        self.assertEqual(report["passed"], 2)
        self.assertEqual(report["held"], 1)
        self.assertEqual(
            report["held_items"][0]["question_id"], "ACM-100-q002"
        )
        self.assertEqual(
            report["held_items"][0]["reason"], HOLD_MISMATCH
        )

    def test_cli_writes_report_and_exit_code(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            expl_path = tmp_path / "explanations.json"
            rec_path = tmp_path / "receipts.json"
            out_path = tmp_path / "report.json"
            expl_path.write_text(
                json.dumps([
                    good_explanation("ACM-100-q001"),
                    {"question_id": "ACM-100-q002", "text": WRONG_TEXT},
                ]),
                encoding="utf-8",
            )
            rec_path.write_text(
                json.dumps([
                    {"question_id": "ACM-100-q001", "quote": GOOD_QUOTE},
                    {"question_id": "ACM-100-q002", "quote": GOOD_QUOTE},
                ]),
                encoding="utf-8",
            )
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "explanation_fact_check.py"),
                 "--explanations", str(expl_path),
                 "--receipts", str(rec_path),
                 "--out", str(out_path)],
                capture_output=True, text=True,
            )
            self.assertEqual(proc.returncode, 1, proc.stderr)
            report = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(report["checked"], 2)
            self.assertEqual(report["passed"], 1)
            self.assertEqual(report["held"], 1)


if __name__ == "__main__":
    unittest.main()
