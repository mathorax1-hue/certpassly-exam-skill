"""Synthetic tests for the publish flow gates G116 to G122 and OWN-2/OWN-3.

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

RELEASE_COMMANDS = [
    "certpassly:publication-preflight", "exams:contamination-audit",
    "seo:launch-check", "exams:integrity-audit",
    "questions:option-explanation-gaps",
    "certpassly:publication-pilot-report",
    "certpassly:export-entity-release-matrix",
]


class PublishFlowGatesTest(unittest.TestCase):
    def test_g116_pass_no_published_status(self):
        row = h.gate({"template_v1": h.template_v1()}, "G116")
        self.assertEqual(row["status"], "pass")

    def test_g116_hold_published_template(self):
        template = h.template_v1()
        template["status"] = "published"
        row = h.gate({"template_v1": template}, "G116")
        self.assertEqual(row["status"], "hold")

    def test_g117_pass_no_legacy_import(self):
        with tempfile.TemporaryDirectory() as tmp:
            good = Path(tmp) / "note.md"
            good.write_text("Never use the legacy import path; it "
                            "publishes.\n", encoding="utf-8")
            row = h.gate({"scan_paths": [tmp]}, "G117")
            self.assertEqual(row["status"], "pass")

    def test_g117_fail_legacy_import_named(self):
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "run.sh"
            bad.write_text("php artisan catalog:import-json "
                           "--file=x.json\n", encoding="utf-8")
            row = h.gate({"scan_paths": [tmp]}, "G117")
            self.assertEqual(row["status"], "fail")
            self.assertIn("legacy_import_json", row["reason"])

    def test_g117_pass_no_scan_paths(self):
        row = h.gate({}, "G117")
        self.assertEqual(row["status"], "pass")

    def test_g118_pass_empty_push_set(self):
        row = h.gate({"retired_in_set": []}, "G118")
        self.assertEqual(row["status"], "pass")

    def test_g118_hold_retired_in_set(self):
        row = h.gate({"retired_in_set": ["q001"]}, "G118")
        self.assertEqual(row["status"], "hold")

    def test_g119_uncertain_no_hold_file(self):
        row = h.gate({}, "G119")
        self.assertEqual(row["status"], "uncertain")

    def test_g120_uncertain_no_steps(self):
        row = h.gate({}, "G120")
        self.assertEqual(row["status"], "uncertain")

    def test_g120_pass_all_commands_ran(self):
        row = h.gate({"site_steps": {c: {"status": "pass"}
                                     for c in RELEASE_COMMANDS}}, "G120")
        self.assertEqual(row["status"], "pass")

    def test_g120_hold_command_not_run(self):
        steps = {c: {"status": "pass"} for c in RELEASE_COMMANDS}
        del steps["exams:integrity-audit"]
        row = h.gate({"site_steps": steps}, "G120")
        self.assertEqual(row["status"], "hold")

    def test_g121_hold_exam_v2_off(self):
        row = h.gate({"site_flags": {"exam_v2": False,
                                     "defects_open": ["EXAM-001"]}},
                     "G121")
        self.assertEqual(row["status"], "hold")
        self.assertIn("blocked_by_site", row["reason"])

    def test_g121_pass_defects_closed_v2_on(self):
        row = h.gate({"site_flags": {"exam_v2": True,
                                     "defects_open": []}}, "G121")
        self.assertEqual(row["status"], "pass")

    def test_g122_pass_no_site_rights_check(self):
        row = h.gate({}, "G122")
        self.assertEqual(row["status"], "pass")

    def test_own2_pass_rights_allowed(self):
        row = h.gate({"rights": [{"question_key": "q001",
                                  "source": "official guide",
                                  "receipt_id": "r-1",
                                  "rights_status": "allowed"}]}, "OWN-2")
        self.assertEqual(row["status"], "pass")

    def test_own2_hold_rights_restricted(self):
        row = h.gate({"rights": [{"question_key": "q001",
                                  "source": "official guide",
                                  "receipt_id": "r-1",
                                  "rights_status": "restricted"}]}, "OWN-2")
        self.assertEqual(row["status"], "hold")
        self.assertIn("rights_restricted", row["reason"])

    def test_own2_hold_rights_missing(self):
        row = h.gate({"rights": [{"question_key": "q001"}]}, "OWN-2")
        self.assertEqual(row["status"], "hold")
        self.assertIn("rights_missing", row["reason"])

    def test_own3_report_only_similarity(self):
        row = h.gate({"similarity_pairs": [
            {"question_key": "q001", "similarity": 0.95,
             "source": "official guide"}]}, "OWN-3")
        self.assertEqual(row["status"], "pass")
        self.assertIn("reported only", row["reason"])


if __name__ == "__main__":
    unittest.main()
