"""Synthetic end-to-end identity accounting for an exam code ending in a dash."""
from pathlib import Path
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "vendor" / "certpassly-exam-pipeline" / "scripts"))
sys.path.insert(0, str(ROOT / "scripts"))

from build_technical_export import site_question_key
from question_fingerprint import normalize_question_id
from run_three_phase import _intake_reconciliation


class ExactExamScopeTests(unittest.TestCase):
    def test_distinct_admitted_codes_never_alias_a_trailing_dash(self):
        plain = site_question_key("TEST-TRAIL", "q007")
        dashed = site_question_key("TEST-TRAIL-", "q007")
        self.assertEqual(plain, "TEST-TRAIL-q007")
        self.assertEqual(dashed, "TEST-TRAIL--q007")
        self.assertNotEqual(plain, dashed)
        self.assertEqual(dashed, normalize_question_id("q007", "TEST-TRAIL-"))
        self.assertEqual(site_question_key("TEST-TRAIL-", dashed), dashed)

    def test_literal_maximum_length_and_safe_legacy_behavior(self):
        long_code = "TEST-" + "Z" * 74 + "-"
        self.assertEqual(len(long_code), 80)
        self.assertEqual(site_question_key(long_code, "q014"), long_code + "-q014")
        self.assertEqual(site_question_key("TEST-X_3.1", "q014"), "TEST-X_3.1-q014")
        self.assertEqual(site_question_key("TEST/X!", "q014"), "TEST-X-q014")

    def test_real_intake_counts_occurrences_in_one_scope(self):
        code = "TEST-TRAIL-"
        ids = [normalize_question_id(f"q{i:03d}", code) for i in (1, 2, 3)]
        exported = site_question_key(code, "q001")
        held = [{"id": ids[1], "reason": "shape_unreadable"}]
        dup = [{"id": ids[2], "reason": "exact duplicate", "kept_id": ids[0]}]
        gate = _intake_reconciliation(3, [exported], held, dup, dispatched_ids=ids)
        self.assertEqual(gate["status"], "pass", gate.get("failures"))
        for invalid in ([exported, exported], ["TEST-TRAIL-q001"], [exported, ids[1]]):
            with self.subTest(invalid=invalid):
                result = _intake_reconciliation(3, invalid, held, dup, dispatched_ids=ids)
                self.assertEqual(result["status"], "fail")
