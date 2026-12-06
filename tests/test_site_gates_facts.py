"""Synthetic tests for the exam facts gates G111 to G113.

All fixtures are invented for these tests. No real exam content, no
real question text, no answer keys.
"""
from __future__ import annotations

import importlib.util
import tempfile
import unittest
from pathlib import Path

HELPERS = Path(__file__).resolve().parent / "_gates_helpers.py"
spec = importlib.util.spec_from_file_location("_gates_helpers", HELPERS)
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)


def _fact(**overrides):
    record = {
        "key": "exam_duration",
        "value": 90,
        "source_url": "https://www.vendor-official.example/syn-100",
        "verified_at": "2026-12-01",
        "status": "verified",
    }
    record.update(overrides)
    return record


class FactsGatesTest(unittest.TestCase):
    def test_g111_pass_payload(self):
        row = h.gate({"exam_facts": [_fact()]}, "G111")
        self.assertEqual(row["status"], "pass")

    def test_g111_hold_missing_source(self):
        row = h.gate({"exam_facts": [_fact(source_url="")]}, "G111")
        self.assertEqual(row["status"], "hold")

    def test_g111_uncertain_no_facts(self):
        row = h.gate({}, "G111")
        self.assertEqual(row["status"], "uncertain")

    def test_g112_hold_unknown_key(self):
        row = h.gate({"exam_facts": [_fact(key="made_up_key")]}, "G112")
        self.assertEqual(row["status"], "hold")
        self.assertIn("fact_key_bad", row["reason"])

    def test_g112_pass_allowed_keys(self):
        row = h.gate({"exam_facts": [_fact()]}, "G112")
        self.assertEqual(row["status"], "pass")

    def test_g113_hold_fallback_fact(self):
        row = h.gate({"exam_facts": [_fact(value=None, written=True)],
                      "review_date": "2026-12-01"}, "G113")
        self.assertEqual(row["status"], "hold")
        self.assertIn("fact_fallback", row["reason"])

    def test_g113_hold_certpassly_date_as_official(self):
        row = h.gate({"exam_facts": [_fact(
            official_version_date="2026-12-01")],
            "review_date": "2026-12-01"}, "G113")
        self.assertEqual(row["status"], "hold")

    def test_g113_pass_no_fallback(self):
        row = h.gate({"exam_facts": [_fact()],
                      "review_date": "2026-12-01"}, "G113")
        self.assertEqual(row["status"], "pass")

    def test_write_exam_facts_payload_writes_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "exam_facts.json"
            result = h.gates.write_exam_facts_payload([_fact()], out)
            self.assertTrue(out.is_file())
            self.assertEqual(result["rows"], 1)
            self.assertEqual(result["held"], [])

    def test_write_exam_facts_payload_holds_unknown_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "exam_facts.json"
            result = h.gates.write_exam_facts_payload(
                [_fact(key="made_up_key")], out)
            self.assertEqual(result["rows"], 0)
            self.assertEqual(len(result["held"]), 1)

    def test_write_exam_facts_payload_hides_null_fact(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "exam_facts.json"
            result = h.gates.write_exam_facts_payload(
                [_fact(value=None)], out)
            self.assertEqual(result["rows"], 0)
            self.assertEqual(result["held"], [])


if __name__ == "__main__":
    unittest.main()
