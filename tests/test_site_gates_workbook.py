"""Synthetic tests for the workbook gates G75 to G81.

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


def _workbook(sheet_names=None, headers=None):
    names = sheet_names or list(h.CFG["workbook"]["sheets"])
    sheets = {}
    for name in names:
        fields = headers.get(name) if headers else None
        if fields is None:
            fields = [h.CFG["workbook"]["sheets"][name]["key_field"]]
            count = h.CFG["workbook"]["sheets"][name]["field_count"]
            fields += [f"field_{i}" for i in range(1, count)]
        sheets[name] = {"headers": fields, "rows": []}
    return {"status": "built", "sheets": sheets}


def _contract():
    return {"sheets": {
        name: {"key_field": spec["key_field"],
               "fields": [spec["key_field"]] +
                         [f"field_{i}" for i in
                          range(1, spec["field_count"])]}
        for name, spec in h.CFG["workbook"]["sheets"].items()}}


class WorkbookGatesTest(unittest.TestCase):
    def test_g75_hold_no_contract(self):
        row = h.gate({"workbook": {"status": "held", "sheets": {}},
                      "contract_available": False}, "G75")
        self.assertEqual(row["status"], "hold")
        self.assertIn("workbook_contract_unavailable", row["reason"])

    def test_g75_uncertain_no_workbook(self):
        row = h.gate({}, "G75")
        self.assertEqual(row["status"], "uncertain")

    def test_g75_hold_missing_sheet(self):
        workbook = _workbook(sheet_names=["Vendors"])
        row = h.gate({"workbook": workbook, "contract": _contract()},
                     "G75")
        self.assertEqual(row["status"], "hold")
        self.assertIn("workbook_sheet_missing", row["reason"])

    def test_g75_hold_header_mismatch(self):
        workbook = _workbook()
        workbook["sheets"]["Exams"]["headers"] = ["wrong", "headers"]
        row = h.gate({"workbook": workbook, "contract": _contract()},
                     "G75")
        self.assertEqual(row["status"], "hold")
        self.assertIn("workbook_header_bad", row["reason"])

    def test_g75_pass_contract_headers(self):
        row = h.gate({"workbook": _workbook(), "contract": _contract()},
                     "G75")
        self.assertEqual(row["status"], "pass")

    def test_g76_uncertain_no_workbook(self):
        row = h.gate({}, "G76")
        self.assertEqual(row["status"], "uncertain")

    def test_g77_uncertain_no_workbook(self):
        row = h.gate({}, "G77")
        self.assertEqual(row["status"], "uncertain")

    def test_g77_pass_keys_unique(self):
        workbook = _workbook()
        workbook["sheets"]["Exams"]["rows"] = [
            {"exam_key": "SYN-100"}, {"exam_key": "SYN-200"}]
        row = h.gate({"workbook": workbook}, "G77")
        self.assertEqual(row["status"], "pass")

    def test_g77_hold_duplicate_key(self):
        workbook = _workbook()
        workbook["sheets"]["Exams"]["rows"] = [
            {"exam_key": "SYN-100"}, {"exam_key": "SYN-100"}]
        row = h.gate({"workbook": workbook}, "G77")
        self.assertEqual(row["status"], "hold")
        self.assertIn("workbook_key_bad", row["reason"])

    def test_g78_pass_no_promotion_fields(self):
        row = h.gate({"workbook": _workbook()}, "G78")
        self.assertEqual(row["status"], "pass")

    def test_g78_hold_promotion_field(self):
        workbook = _workbook()
        workbook["sheets"]["Exams"]["headers"].append("published_at")
        row = h.gate({"workbook": workbook}, "G78")
        self.assertEqual(row["status"], "hold")
        self.assertIn("workbook_promotion_field", row["reason"])

    def test_g79_pass_no_publish(self):
        row = h.gate({"workbook": _workbook()}, "G79")
        self.assertEqual(row["status"], "pass")

    def test_g79_hold_published_question(self):
        workbook = _workbook()
        workbook["sheets"]["Questions"]["rows"] = [
            {"key": "q001", "publication_state": "published"}]
        row = h.gate({"workbook": workbook}, "G79")
        self.assertEqual(row["status"], "hold")

    def test_g80_pass_rights_ok(self):
        row = h.gate({"workbook": _workbook()}, "G80")
        self.assertEqual(row["status"], "pass")

    def test_g80_hold_scaffold_verified(self):
        workbook = _workbook()
        workbook["sheets"]["Topics"]["rows"] = [
            {"topic_name": "Synthetic Topic", "status": "scaffold",
             "verified": True}]
        row = h.gate({"workbook": workbook}, "G80")
        self.assertEqual(row["status"], "hold")

    def test_g81_uncertain_dry_run_not_run(self):
        row = h.gate({"workbook": _workbook()}, "G81")
        self.assertEqual(row["status"], "uncertain")

    def test_g81_pass_dry_run_ran(self):
        row = h.gate({"workbook": _workbook(),
                      "site_steps": {
                          "certpassly:catalog-workbook-import --mode=dry_run":
                          {"status": "pass"}}}, "G81")
        self.assertEqual(row["status"], "pass")


if __name__ == "__main__":
    unittest.main()
