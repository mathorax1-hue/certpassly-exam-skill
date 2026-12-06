"""Synthetic tests for the v2 gates G45 to G58.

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


def _v2_question(**overrides):
    record = {
        "question_key": "q001",
        "type": "single_choice",
        "domain": "Synthetic Domain One",
        "learner": {"stem": [{"type": "text",
                              "text": "A synthetic question stem that is "
                                      "long enough to pass the gate."}],
                    "choices": [{"text": "Alpha"}, {"text": "Beta"},
                                {"text": "Gamma"}, {"text": "Delta"}]},
        "answer_key": [0],
    }
    record.update(overrides)
    return record


def _v2(**overrides):
    record = {
        "exam": {"exam_code": "SYN-100", "name": "Synthetic Exam 100",
                 "vendor": "synthetic-vendor",
                 "certification": "Synthetic Certification"},
        "questions": [_v2_question()],
    }
    record.update(overrides)
    return record


class V2GatesTest(unittest.TestCase):
    def test_g45_uncertain_no_v2(self):
        row = h.gate({}, "G45")
        self.assertEqual(row["status"], "uncertain")

    def test_g46_uncertain_no_hosts(self):
        row = h.gate({"v2": _v2()}, "G46")
        self.assertEqual(row["status"], "uncertain")

    def test_g46_pass_official_host(self):
        row = h.gate({"v2": _v2(),
                      "allowed_hosts": ["www.vendor-official.example"]},
                     "G46")
        self.assertEqual(row["status"], "pass")

    def test_g47_uncertain_no_registry(self):
        row = h.gate({"v2": _v2()}, "G47")
        self.assertEqual(row["status"], "uncertain")

    def test_g48_hold_held_type(self):
        v2 = _v2()
        v2["questions"][0]["type"] = "long_answer"
        row = h.gate({"v2": v2}, "G48")
        self.assertEqual(row["status"], "hold")
        self.assertIn("type_not_publishable", row["reason"])

    def test_g48_pass_lane_type(self):
        row = h.gate({"v2": _v2()}, "G48")
        self.assertEqual(row["status"], "pass")

    def test_g49_uncertain_no_v2(self):
        row = h.gate({}, "G49")
        self.assertEqual(row["status"], "uncertain")

    def test_g50_uncertain_no_v2(self):
        row = h.gate({}, "G50")
        self.assertEqual(row["status"], "uncertain")

    def test_g51_pass_no_hotspot(self):
        row = h.gate({"v2": _v2()}, "G51")
        self.assertEqual(row["status"], "pass")

    def test_g51_hold_hotspot_without_regions(self):
        v2 = _v2()
        v2["questions"][0]["type"] = "hotspot"
        v2["questions"][0]["learner"] = {}
        row = h.gate({"v2": v2}, "G51")
        self.assertEqual(row["status"], "hold")
        self.assertIn("hotspot_label_missing", row["reason"])

    def test_g52_uncertain_no_v2(self):
        row = h.gate({}, "G52")
        self.assertEqual(row["status"], "uncertain")

    def test_g53_pass_duplicates_warned_by_default(self):
        row = h.gate({"v2": _v2(),
                      "duplicate_stems": ["q001", "q002"]}, "G53")
        self.assertEqual(row["status"], "pass")

    def test_g53_hold_duplicate_stem_when_policy_is_hold(self):
        row = h.gate({"v2": _v2(), "duplicate_policy": "hold",
                      "duplicate_stems": ["q001", "q002"]}, "G53")
        self.assertEqual(row["status"], "hold")
        self.assertIn("duplicate_stem", row["reason"])

    def test_g54_uncertain_no_exam_state(self):
        row = h.gate({"v2": _v2()}, "G54")
        self.assertEqual(row["status"], "uncertain")

    def test_g55_pass_no_rows_made(self):
        row = h.gate({"v2": _v2(),
                      "site_flags": {"rows_created": False}}, "G55")
        self.assertEqual(row["status"], "pass")

    def test_g56_hold_exam_v2_off(self):
        row = h.gate({"v2": _v2(),
                      "site_flags": {"exam_v2": False}}, "G56")
        self.assertEqual(row["status"], "hold")

    def test_g56_pass_exam_v2_on(self):
        row = h.gate({"v2": _v2(),
                      "site_flags": {"exam_v2": True}}, "G56")
        self.assertEqual(row["status"], "pass")

    def test_g57_pass_exam_block(self):
        row = h.gate({"v2": _v2()}, "G57")
        self.assertEqual(row["status"], "pass")

    def test_g58_pass_no_faithful_layout_needed(self):
        row = h.gate({"v2": _v2(), "needs_faithful_layouts": False,
                      "site_flags": {"faithful_layouts": False}}, "G58")
        self.assertEqual(row["status"], "pass")

    def test_g58_hold_layout_needed_but_off(self):
        row = h.gate({"v2": _v2(), "needs_faithful_layouts": True,
                      "site_flags": {"faithful_layouts": False}}, "G58")
        self.assertEqual(row["status"], "hold")


if __name__ == "__main__":
    unittest.main()
