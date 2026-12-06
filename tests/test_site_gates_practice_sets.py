"""Synthetic tests for the practice set gates G89 and G90.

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


def _practice_set(**overrides):
    record = {
        "exam_code": "SYN-100",
        "question_count": 20,
        "time_limit_minutes": 30,
        "passing_score_percentage": 70,
        "set_type": "practice_test",
        "mode": "timed_exam",
        "status": "draft",
    }
    record.update(overrides)
    return record


class PracticeSetGatesTest(unittest.TestCase):
    def test_g89_pass_practice_set(self):
        row = h.gate({"practice_sets": [_practice_set()]}, "G89")
        self.assertEqual(row["status"], "pass")

    def test_g89_hold_too_few_questions(self):
        row = h.gate({"practice_sets": [_practice_set(question_count=3)]},
                     "G89")
        self.assertEqual(row["status"], "hold")

    def test_g89_hold_bad_passing_score(self):
        row = h.gate({"practice_sets": [_practice_set(
            passing_score_percentage=20)]}, "G89")
        self.assertEqual(row["status"], "hold")

    def test_g89_hold_bad_set_type(self):
        row = h.gate({"practice_sets": [_practice_set(
            set_type="other")]}, "G89")
        self.assertEqual(row["status"], "hold")

    def test_g89_uncertain_no_sets(self):
        row = h.gate({}, "G89")
        self.assertEqual(row["status"], "uncertain")

    def test_g90_uncertain_no_simulator(self):
        row = h.gate({}, "G90")
        self.assertEqual(row["status"], "uncertain")

    def test_g90_pass_simulator(self):
        row = h.gate({"simulator": {"exam_code": "SYN-100",
                                    "scoring": {"exam": "all_or_nothing",
                                                "practice": "partial"}}},
                     "G90")
        self.assertEqual(row["status"], "pass")

    def test_g90_hold_bad_exam_scoring(self):
        row = h.gate({"simulator": {"exam_code": "SYN-100",
                                    "scoring": {"exam": "partial"}}},
                     "G90")
        self.assertEqual(row["status"], "hold")
        self.assertIn("simulator_bad", row["reason"])


if __name__ == "__main__":
    unittest.main()
