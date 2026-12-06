#!/usr/bin/env python3
"""Tests for the P18 explanation style check (FULL-PLAN 21.8).

All fixtures are synthetic. No real exam text, no real answer keys,
no real receipts, no secrets.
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

from check_explanation_style import check, check_record, load_records  # noqa: E402


def good_record(key: str = "SYN-P18-q001") -> dict:
    """A short, grounded explanation that passes every P18 check."""
    return {
        "question_key": key,
        "body": (
            "Option B is right because one Supervisor spans all three "
            "zones in a three-zone deployment. "
            "Option A is wrong because no Supervisor is created per zone. "
            "Option C is wrong because namespaces spread across clusters, "
            "not zones. "
            "\"A three-zone deployment uses one Supervisor across all zones.\""
        ),
        "receipt_id": "syn-p18-good-8-0",
        "explanation": {
            "correct_options": [
                {"label": "B",
                 "text": "One Supervisor spans all three zones."}
            ],
            "wrong_options": [
                {"label": "A", "text": "One Supervisor per zone."},
                {"label": "C", "text": "Namespaces stay in one zone."},
            ],
        },
    }


class StyleCheckTests(unittest.TestCase):
    def test_good_explanation_passes(self):
        verdict = check_record(good_record())
        self.assertTrue(verdict["passed"], verdict["reasons"])
        self.assertEqual(verdict["failed_rules"], [])
        self.assertIn("P18-RECEIPT", verdict["passed_rules"])
        self.assertIn("P18-COVERAGE", verdict["passed_rules"])

    def test_ascii_hyphen_is_allowed(self):
        # "three-zone" uses a plain ASCII hyphen (U+002D); it must pass
        # the dash check.
        verdict = check_record(good_record())
        self.assertIn("P18-DASH", verdict["passed_rules"])

    def test_sentence_too_long_fails(self):
        record = good_record()
        record["body"] = (
            "Option B is right because one Supervisor spans all three "
            "zones in a three-zone deployment and it manages every "
            "cluster in each zone without creating a separate Supervisor "
            "for any single zone at all. "
            "Option A is wrong because no Supervisor is created per zone. "
            "Option C is wrong because namespaces spread across clusters, "
            "not zones. "
            "\"A three-zone deployment uses one Supervisor across all zones.\""
        )
        verdict = check_record(record)
        self.assertFalse(verdict["passed"])
        self.assertIn("P18-SENTENCE", verdict["failed_rules"])

    def test_banned_template_phrase_fails(self):
        record = good_record()
        record["body"] = (
            "Option B is the best answer. "
            "Option A is wrong because no Supervisor is created per zone. "
            "Option C is wrong because namespaces spread across clusters, "
            "not zones. "
            "\"A three-zone deployment uses one Supervisor across all zones.\""
        )
        verdict = check_record(record)
        self.assertFalse(verdict["passed"])
        self.assertIn("P18-TEMPLATE", verdict["failed_rules"])

    def test_banned_string_fails(self):
        record = good_record()
        record["body"] = (
            "Option B is right because one Supervisor spans all three "
            "zones. Furthermore, Option A is wrong because no Supervisor "
            "is created per zone. "
            "Option C is wrong because namespaces spread across clusters, "
            "not zones. "
            "\"A three-zone deployment uses one Supervisor across all zones.\""
        )
        verdict = check_record(record)
        self.assertFalse(verdict["passed"])
        self.assertIn("P18-TEMPLATE", verdict["failed_rules"])

    def test_em_dash_fails(self):
        record = good_record()
        record["body"] = record["body"].replace(
            "because one Supervisor", "because\u2014one Supervisor", 1)
        verdict = check_record(record)
        self.assertFalse(verdict["passed"])
        self.assertIn("P18-DASH", verdict["failed_rules"])

    def test_en_dash_fails(self):
        record = good_record()
        record["body"] = record["body"].replace(
            "because one Supervisor", "because\u2013one Supervisor", 1)
        verdict = check_record(record)
        self.assertFalse(verdict["passed"])
        self.assertIn("P18-DASH", verdict["failed_rules"])

    def test_emoji_fails(self):
        record = good_record()
        record["body"] = record["body"] + " \U0001F600"
        verdict = check_record(record)
        self.assertFalse(verdict["passed"])
        self.assertIn("P18-EMOJI", verdict["failed_rules"])

    def test_missing_receipt_fails(self):
        record = good_record()
        del record["receipt_id"]
        verdict = check_record(record)
        self.assertFalse(verdict["passed"])
        self.assertIn("P18-RECEIPT", verdict["failed_rules"])

    def test_receipt_in_additional_receipts_passes(self):
        record = good_record()
        del record["receipt_id"]
        record["additional_receipts"] = [
            {"receipt_id": "syn-p18-extra-8-0"}]
        verdict = check_record(record)
        self.assertIn("P18-RECEIPT", verdict["passed_rules"])

    def test_missing_quote_fails(self):
        record = good_record()
        record["body"] = (
            "Option B is right because one Supervisor spans all three "
            "zones in a three-zone deployment. "
            "Option A is wrong because no Supervisor is created per zone. "
            "Option C is wrong because namespaces spread across clusters, "
            "not zones."
        )
        verdict = check_record(record)
        self.assertFalse(verdict["passed"])
        self.assertIn("P18-QUOTE", verdict["failed_rules"])

    def test_wrong_option_not_named_fails(self):
        record = good_record()
        record["body"] = (
            "Option B is right because one Supervisor spans all three "
            "zones in a three-zone deployment. "
            "Option A is wrong because no Supervisor is created per zone. "
            "\"A three-zone deployment uses one Supervisor across all zones.\""
        )
        verdict = check_record(record)
        self.assertFalse(verdict["passed"])
        self.assertIn("P18-COVERAGE", verdict["failed_rules"])

    def test_correct_option_not_named_fails(self):
        record = good_record()
        record["body"] = (
            "The right choice spans all three zones in a three-zone "
            "deployment. "
            "Option A is wrong because no Supervisor is created per zone. "
            "Option C is wrong because namespaces spread across clusters, "
            "not zones. "
            "\"A three-zone deployment uses one Supervisor across all zones.\""
        )
        verdict = check_record(record)
        self.assertFalse(verdict["passed"])
        self.assertIn("P18-COVERAGE", verdict["failed_rules"])

    def test_writer_prose_too_long_fails(self):
        record = good_record()
        long_body = (
            "Option B is right because one Supervisor spans all three "
            "zones. " * 12
            + "Option A is wrong because no Supervisor is created per zone. "
            "Option C is wrong because namespaces spread across clusters, "
            "not zones. "
            "\"A three-zone deployment uses one Supervisor across all zones.\""
        )
        record["body"] = long_body
        verdict = check_record(record)
        self.assertFalse(verdict["passed"])
        self.assertIn("P18-LENGTH", verdict["failed_rules"])

    def test_check_counts_passed_and_failed(self):
        good = good_record("SYN-P18-q001")
        bad = good_record("SYN-P18-q002")
        del bad["receipt_id"]
        report = check([good, bad], exam="SYN-P18")
        self.assertEqual(report["checked_count"], 2)
        self.assertEqual(report["passed_count"], 1)
        self.assertEqual(report["failed_count"], 1)
        self.assertEqual(report["passed"], ["SYN-P18-q001"])
        self.assertEqual(report["failed"][0]["question_key"], "SYN-P18-q002")
        self.assertIn("P18-RECEIPT",
                      report["failed"][0]["failed_rules"])

    def test_load_records_from_dir_skips_non_records(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "good.json").write_text(
                json.dumps(good_record()), encoding="utf-8")
            (d / "not-a-record.json").write_text(
                json.dumps({"exam": "SYN-P18"}), encoding="utf-8")
            records, skipped = load_records([d], None)
            self.assertEqual(len(records), 1)
            self.assertEqual(len(skipped), 1)

    def test_cli_passes_and_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            d = Path(tmp)
            (d / "good.json").write_text(
                json.dumps(good_record("SYN-P18-q001")), encoding="utf-8")
            bad = good_record("SYN-P18-q002")
            del bad["receipt_id"]
            (d / "bad.json").write_text(
                json.dumps(bad), encoding="utf-8")
            out = Path(tmp) / "style.json"
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "check_explanation_style.py"),
                 "--explanations-dir", str(d), "--output", str(out),
                 "--exam", "SYN-P18"],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 1)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["checked_count"], 2)
            self.assertEqual(report["failed_count"], 1)
            # A dir with only good records exits 0.
            (d / "bad.json").unlink()
            proc = subprocess.run(
                [sys.executable, str(SCRIPTS / "check_explanation_style.py"),
                 "--explanations-dir", str(d), "--output", str(out)],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0)

    def test_cli_missing_input_exits_2(self):
        proc = subprocess.run(
            [sys.executable, str(SCRIPTS / "check_explanation_style.py"),
             "--input", "/nonexistent/records.json"],
            capture_output=True, text=True)
        self.assertEqual(proc.returncode, 2)


if __name__ == "__main__":
    unittest.main()
