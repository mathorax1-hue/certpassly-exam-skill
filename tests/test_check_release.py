"""Synthetic tests for scripts/check_release.py.

Runs all gates on a fixture set and asserts the report shape and the
publish_ready rule. All fixtures are invented for these tests. No real
exam content, no real question text, no answer keys.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

HELPERS = Path(__file__).resolve().parent / "_gates_helpers.py"
spec = importlib.util.spec_from_file_location("_gates_helpers", HELPERS)
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)
release = h.load_script("check_release")


def _full_inputs():
    reference = {"title": "Synthetic Guide",
                 "url": "https://www.vendor-official.example/guide",
                 "verified_at": "2026-12-01"}
    v2_question = {
        "question_key": "q001",
        "type": "single_choice",
        "domain": "Synthetic Domain One",
        "learner": {
            "stem": "A synthetic question stem that is long enough "
                    "to pass the gate.",
            "choices": [{"text": "Alpha"}, {"text": "Beta"},
                        {"text": "Gamma"}, {"text": "Delta"}],
            "media": [],
        },
        "answer": {"answer_key": [0]},
    }
    return {
        "exam_code": "SYN-100",
        "vendor": h.vendor(),
        "vendor_map": {"synthetic-vendor": "Synthetic Vendor"},
        "certification": h.certification(
            links=[{"type": "required", "valid_from": "2026-01-01"}]),
        "exam": h.exam(),
        "version": h.version(),
        "domains": h.domains(),
        "template_v1": h.template_v1(),
        "v2": {"exam": {"exam_code": "SYN-100",
                        "name": "Synthetic Domain One"},
               "questions": [v2_question]},
        "explanations": {"q001": h.explanation()},
        "references": {"q001": [reference]},
        "review_hashes": {"q001": {"content_hash": "a" * 64,
                                   "reviewed_hash": "a" * 64}},
        "review_dates": {"q001": "2026-12-01"},
        "counts": {"published_questions": 10,
                   "live_exams_per_vendor": 1,
                   "live_exams_per_cert": 1,
                   "free_preview_count": 1,
                   "verified_reference_count": 1,
                   "exam_questions": 10},
        "site_flags": {"exam_v2": True, "defects_open": [],
                       "faithful_layouts": False, "rows_created": False},
        "site_steps": {"exam:template validate": {"status": "pass"},
                       "seo:launch-check": {"status": "pass"},
                       "certpassly:publication-preflight": {"status": "pass"},
                       "exams:contamination-audit": {"status": "pass"},
                       "exams:integrity-audit": {"status": "pass"},
                       "questions:option-explanation-gaps": {"status": "pass"},
                       "certpassly:publication-pilot-report": {"status": "pass"},
                       "certpassly:export-entity-release-matrix": {"status": "pass"}},
        "exam_exists": True,
        "allowed_hosts": ["www.vendor-official.example"],
        "type_registry": {"single_choice": True},
        "duplicate_stems": [],
        "needs_faithful_layouts": False,
        "facts": [{"key": "exam_duration", "value": 90,
                   "source_url": "https://www.vendor-official.example/syn-100",
                   "verified_at": "2026-12-01", "status": "verified"}],
        "exam_facts": [{"key": "exam_duration", "value": 90,
                        "source_url": "https://www.vendor-official.example/syn-100",
                        "verified_at": "2026-12-01",
                        "status": "verified"}],
        "review_date": "2026-12-01",
        "publication_hold": [],
        "retired_in_set": [],
        "rights": [{"question_key": "q001",
                    "source": "official guide", "receipt_id": "r-1",
                    "rights_status": "allowed"}],
        "similarity_pairs": [],
        "reviewer_records_written": [],
        "scan_paths": [],
        "locale": "en",
        "locales": ["en"],
        "structured_data_types": ["BreadcrumbList"],
        "has_real_reviews": False,
        "slugs": {"vendor": ["synthetic-vendor"],
                  "certification": ["syn-100"]},
        "redirects": [],
        "urls": [],
        "categories": {"exam_categories": ["Synthetic Category"]},
        "sitemap_candidates": [],
        "seo_overrides": [],
        "media": [],
        "practice_sets": [],
        "simulator": {"exam_code": "SYN-100",
                      "scoring": {"exam": "all_or_nothing",
                                  "practice": "partial"}},
        "guides": [],
        "faq": [],
        "update_logs": [],
        "vendor_changes": [],
        "corrections": [],
        "p32_flow": {"correction_to_verify": False},
        "page_copy": {"exam": {
            "questions_intro": "Synthetic questions introduction.",
            "editorial_status": "draft"}},
    }


class ReleaseCheckTest(unittest.TestCase):
    def test_report_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "release"
            report = release.run_release_check("SYN-100", _full_inputs(),
                                               out, run_id="test-run")
            self.assertEqual(report["gate_count"], 126)
            self.assertEqual(len(report["gates"]), 126)
            for row in report["gates"]:
                self.assertIn(row["status"], ("pass", "fail", "hold",
                                              "handoff", "not_used",
                                              "uncertain"))
                self.assertIn("gate", row)
                self.assertIn("reason", row)
            self.assertTrue((out / "release-report.json").is_file())
            self.assertTrue((out / "release-report.md").is_file())
            markdown = (out / "release-report.md").read_text(
                encoding="utf-8")
            self.assertIn("publish_ready", markdown)

    def test_publish_ready_false_while_v2_off(self):
        inputs = _full_inputs()
        inputs["site_flags"] = {"exam_v2": False,
                                "defects_open": ["EXAM-001", "EXAM-002",
                                                 "EXAM-003", "EXAM-004"]}
        with tempfile.TemporaryDirectory() as tmp:
            report = release.run_release_check("SYN-100", inputs,
                                               Path(tmp) / "release")
            self.assertFalse(report["publish_ready"])
            self.assertTrue(any("blocked_by_site" in b
                                for b in report["blockers"]))

    def test_publish_ready_false_with_retired_item(self):
        inputs = _full_inputs()
        inputs["retired_in_set"] = ["q001"]
        with tempfile.TemporaryDirectory() as tmp:
            report = release.run_release_check("SYN-100", inputs,
                                               Path(tmp) / "release")
            self.assertFalse(report["publish_ready"])

    def test_publish_ready_false_with_uncertain_gate(self):
        inputs = _full_inputs()
        del inputs["allowed_hosts"]
        with tempfile.TemporaryDirectory() as tmp:
            report = release.run_release_check("SYN-100", inputs,
                                               Path(tmp) / "release")
            self.assertFalse(report["publish_ready"])

    def test_hard_fail_exits_2(self):
        inputs = _full_inputs()
        with tempfile.TemporaryDirectory() as tmp:
            bad = Path(tmp) / "run.sh"
            bad.write_text("php artisan catalog:import-json --file=x\n",
                           encoding="utf-8")
            inputs["scan_paths"] = [tmp]
            inputs_path = Path(tmp) / "inputs.json"
            inputs_path.write_text(json.dumps(inputs), encoding="utf-8")
            out = Path(tmp) / "release"
            code = release.main(["--exam", "SYN-100", "--inputs",
                                 str(inputs_path), "--output-dir",
                                 str(out)])
            self.assertEqual(code, 2)
            report = json.loads((out / "release-report.json").read_text(
                encoding="utf-8"))
            self.assertFalse(report["publish_ready"])

    def test_cli_writes_report_and_exits_0(self):
        inputs = _full_inputs()
        with tempfile.TemporaryDirectory() as tmp:
            inputs_path = Path(tmp) / "inputs.json"
            inputs_path.write_text(json.dumps(inputs), encoding="utf-8")
            out = Path(tmp) / "release"
            code = release.main(["--exam", "SYN-100", "--inputs",
                                 str(inputs_path), "--output-dir",
                                 str(out)])
            self.assertEqual(code, 0)
            self.assertTrue((out / "release-report.json").is_file())


if __name__ == "__main__":
    unittest.main()
