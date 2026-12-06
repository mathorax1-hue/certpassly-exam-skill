"""Synthetic tests for the version gates G27 to G32.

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


class VersionGatesTest(unittest.TestCase):
    def test_g27_pass_current_version(self):
        row = h.gate({"version": h.version()}, "G27")
        self.assertEqual(row["status"], "pass")

    def test_g27_hold_missing_version_code(self):
        row = h.gate({"version": h.version(version_code="")}, "G27")
        self.assertEqual(row["status"], "hold")

    def test_g27_uncertain_no_version(self):
        row = h.gate({}, "G27")
        self.assertEqual(row["status"], "uncertain")

    def test_g28_pass_topic_keys(self):
        row = h.gate({"domains": h.domains()}, "G28")
        self.assertEqual(row["status"], "pass")

    def test_g28_hold_duplicate_topic_key(self):
        domains = h.domains()
        domains[0]["topics"] = [
            {"key": "same-key", "name": "Topic One"},
            {"key": "same-key", "name": "Topic Two"},
        ]
        row = h.gate({"domains": domains}, "G28")
        self.assertEqual(row["status"], "hold")

    def test_g29_pass_weights_sum_to_100(self):
        row = h.gate({"domains": h.domains()}, "G29")
        self.assertEqual(row["status"], "pass")

    def test_g29_hold_weights_do_not_sum(self):
        domains = h.domains()
        domains[0]["weight_percentage"] = 50
        domains.append({"number": 2, "name": "Synthetic Domain Two",
                        "weight_percentage": 25, "topics": []})
        row = h.gate({"domains": domains}, "G29")
        self.assertEqual(row["status"], "hold")

    def test_g29_hold_weight_out_of_range(self):
        domains = h.domains()
        domains[0]["weight_percentage"] = 150
        row = h.gate({"domains": domains}, "G29")
        self.assertEqual(row["status"], "hold")

    def test_g30_hold_duplicate_domain_number(self):
        domains = h.domains()
        domains.append({"number": 1, "name": "Synthetic Domain Two",
                        "weight_percentage": 0, "topics": []})
        row = h.gate({"domains": domains}, "G30")
        self.assertEqual(row["status"], "hold")

    def test_g30_pass_unique_numbers(self):
        row = h.gate({"domains": h.domains()}, "G30")
        self.assertEqual(row["status"], "pass")

    def test_g31_hold_scaffold_verified(self):
        domains = h.domains()
        domains[0]["status"] = "scaffold"
        domains[0]["verified"] = True
        row = h.gate({"domains": domains}, "G31")
        self.assertEqual(row["status"], "hold")
        self.assertIn("scaffold_verified", row["reason"])

    def test_g31_pass_real_version(self):
        row = h.gate({"domains": h.domains()}, "G31")
        self.assertEqual(row["status"], "pass")

    def test_g32_pass_v2_domain_matches(self):
        row = h.gate({"v2": {"questions": [
            {"question_key": "q001",
             "domain": "Synthetic Domain One"}]},
            "domains": h.domains()}, "G32")
        self.assertEqual(row["status"], "pass")

    def test_g32_hold_unmapped_domain(self):
        row = h.gate({"v2": {"questions": [
            {"question_key": "q001", "domain": "Other Domain"}]},
            "domains": h.domains()}, "G32")
        self.assertEqual(row["status"], "hold")

    def test_g32_uncertain_no_v2(self):
        row = h.gate({"domains": h.domains()}, "G32")
        self.assertEqual(row["status"], "uncertain")


if __name__ == "__main__":
    unittest.main()
