#!/usr/bin/env python3
"""Emission of verified lab tasks into the site file (t44u bug 5).

Covers run_three_phase._emit_ship_flagged_lab_tasks: a cannot_convert
item whose stem states a verified hands-on lab task ships as type
lab_task into the site file (answer_not_found, reviewer_needed true,
scoring excluded, no machine key) and leaves cannot-convert.json;
an unverified lab task and a multiple_select item with an empty key
stay held. This is the ORDER-029 item 3 follow-up (backlog item 16):
on CKA run 47709112304 the 25 verified lab tasks were flagged in
the public summary and the sidecar but never reached the site file,
so the run exported 0 questions. All fixtures are synthetic; no
real exam text.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import run_three_phase as r3p  # noqa: E402

EXAM = "SYNTH-LAB"

LAB_STEM = ("Create a pod named demo-pod with image nginx in the "
            "namespace test-ns and expose it on port 80.")
UNVERIFIED_STEM = ("Scale the deployment web-server to 6 pods and "
                   "confirm all 6 reach the ready state.")
MS_STEM = "Select the two correct options from the list below."


def _site_doc():
    return {"exam": {"vendor": "Test", "certification": EXAM,
                     "exam_code": EXAM, "name": EXAM,
                     "question_count": 0},
            "questions": []}


def _cannot_item(key, reason, fid, ocr_conf):
    return {"question_key": key, "reason": reason,
            "ocr_confidence": ocr_conf, "rule_id": None, "markers": [],
            "suggested_type": None, "matched_rules": [],
            "fidelity": fid}


def _bank(records):
    return {"questions": records}


def _lab_fidelity(agree, conf):
    return {"ok": False, "status": "held", "coverage_percent": 0.0,
            "missing_words": [], "ocr_agree": agree,
            "ocr_overall_confidence": conf, "type": None, "rule_id": None}


class EmissionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.site_path = self.base / (EXAM + ".site-format.v2.json")
        self.cannot_path = self.base / "cannot-convert.json"
        self.questions_path = self.base / "questions.json"

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, site, cannot, bank):
        self.site_path.write_text(json.dumps(site, indent=2),
                                  encoding="utf-8")
        self.cannot_path.write_text(json.dumps(cannot, indent=2),
                                    encoding="utf-8")
        self.questions_path.write_text(json.dumps(bank, indent=2),
                                       encoding="utf-8")

    def _read_site(self):
        return json.loads(self.site_path.read_text(encoding="utf-8"))

    def _read_cannot(self):
        return json.loads(self.cannot_path.read_text(encoding="utf-8"))

    def test_verified_lab_task_emitted_into_site_file(self):
        cannot = [
            _cannot_item(EXAM + "-q001",
                         "cannot_convert: no type rule matched; "
                         "answer key is not certain",
                         _lab_fidelity(True, 91.0), 91.0),
            _cannot_item(EXAM + "-q002",
                         "cannot_convert: no type rule matched; "
                         "answer key is not certain",
                         _lab_fidelity(False, 82.0), 82.0),
            _cannot_item(EXAM + "-q003",
                         "multiple_select key is empty; answer "
                         "letters do not map to existing choice "
                         "ids; OCR words below 90",
                         _lab_fidelity(False, 82.0), 82.0),
        ]
        bank = _bank([
            {"question_key": EXAM + "-q001", "question_type": "cannot_convert",
             "stem": LAB_STEM},
            {"question_key": EXAM + "-q002", "question_type": "cannot_convert",
             "stem": UNVERIFIED_STEM},
            {"question_key": EXAM + "-q003", "question_type": "multiple_select",
             "stem": MS_STEM},
        ])
        self._write(_site_doc(), cannot, bank)
        emitted = r3p._emit_ship_flagged_lab_tasks(
            self.site_path, self.cannot_path, self.questions_path)
        self.assertEqual(emitted, [EXAM + "-q001"])
        site = self._read_site()
        self.assertEqual(site["exam"]["question_count"], 1)
        self.assertEqual(len(site["questions"]), 1)
        q = site["questions"][0]
        self.assertEqual(q["question_key"], EXAM + "-q001")
        self.assertEqual(q["version"], 1)
        self.assertEqual(q["type"], "lab_task")
        self.assertEqual(q["domain"], "Unassigned")
        self.assertEqual(q["learner"]["stem"],
                         [{"type": "paragraph",
                           "content": [{"text": LAB_STEM}]}])
        self.assertEqual(q["answer"]["answer_key"], [])
        self.assertEqual(q["answer"]["status"], "answer_not_found")
        self.assertTrue(q["answer"]["reviewer_needed"])
        self.assertTrue(q["answer"]["scoring_excluded"])
        kept = self._read_cannot()
        self.assertEqual([i["question_key"] for i in kept],
                         [EXAM + "-q002", EXAM + "-q003"])

    def test_nothing_emitted_when_nothing_verifiable(self):
        cannot = [
            _cannot_item(EXAM + "-q002",
                         "cannot_convert: no type rule matched; "
                         "answer key is not certain",
                         _lab_fidelity(False, 82.0), 82.0),
        ]
        bank = _bank([
            {"question_key": EXAM + "-q002", "question_type": "cannot_convert",
             "stem": UNVERIFIED_STEM},
        ])
        site = _site_doc()
        self._write(site, cannot, bank)
        emitted = r3p._emit_ship_flagged_lab_tasks(
            self.site_path, self.cannot_path, self.questions_path)
        self.assertEqual(emitted, [])
        self.assertEqual(self._read_site()["exam"]["question_count"], 0)
        self.assertEqual(self._read_site()["questions"], [])
        self.assertEqual(len(self._read_cannot()), 1)

    def test_already_present_key_is_not_duplicated(self):
        site = _site_doc()
        site["questions"] = [{
            "question_key": EXAM + "-q001", "version": 1, "type": "lab_task",
            "domain": "Unassigned",
            "learner": {"stem": r3p._site_rich_text(LAB_STEM)},
            "answer": {"answer_key": [], "status": "answer_not_found",
                       "reviewer_needed": True, "scoring_excluded": True},
        }]
        site["exam"]["question_count"] = 1
        cannot = [
            _cannot_item(EXAM + "-q001",
                         "cannot_convert: no type rule matched; "
                         "answer key is not certain",
                         _lab_fidelity(True, 91.0), 91.0),
        ]
        bank = _bank([
            {"question_key": EXAM + "-q001", "question_type": "cannot_convert",
             "stem": LAB_STEM},
        ])
        self._write(site, cannot, bank)
        emitted = r3p._emit_ship_flagged_lab_tasks(
            self.site_path, self.cannot_path, self.questions_path)
        self.assertEqual(emitted, [])
        self.assertEqual(len(self._read_site()["questions"]), 1)
        self.assertEqual(len(self._read_cannot()), 1)

    def test_emitted_question_passes_type_schema(self):
        vendor = ROOT / "vendor" / "certpassly-exam-pipeline"
        validator = vendor / "scripts" / "validate_question_v2.py"
        if not validator.is_file():
            self.skipTest("no vendored upstream checkout")
        cannot = [
            _cannot_item(EXAM + "-q001",
                         "cannot_convert: no type rule matched; "
                         "answer key is not certain",
                         _lab_fidelity(True, 91.0), 91.0),
        ]
        bank = _bank([
            {"question_key": EXAM + "-q001", "question_type": "cannot_convert",
             "stem": LAB_STEM},
        ])
        self._write(_site_doc(), cannot, bank)
        r3p._emit_ship_flagged_lab_tasks(
            self.site_path, self.cannot_path, self.questions_path)
        sys.path.insert(0, str(vendor / "scripts"))
        spec = importlib.util.spec_from_file_location(
            "validate_question_v2", validator)
        mod = importlib.util.module_from_spec(spec)
        sys.modules["validate_question_v2"] = mod
        spec.loader.exec_module(mod)
        schemas = mod.load_type_schemas()
        main_schema = mod.load_schema(
            ROOT / "docs" / "musi" / "site-types" / "04ff67b84"
            / "question.schema.json")
        site = self._read_site()
        errors = mod.check_type_schema(
            site["questions"][0], "$.questions[0]", schemas, main_schema)
        self.assertEqual(errors, [])


if __name__ == "__main__":
    unittest.main()
