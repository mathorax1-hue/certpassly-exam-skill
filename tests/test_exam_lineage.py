#!/usr/bin/env python3
"""Exam lineage tests (FULL-PLAN section 18.3). All fixtures are synthetic.

Covers: loading and validating the lineage file; the check that every
lineage code exists under raw-exam exams/; reuse candidates between two
index files (review only, never auto-imported).
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import exam_lineage as EL
import question_fingerprint as Q

STEM_A = "TEST-LINEAGE fixture stem alpha one"
STEM_B = "TEST-LINEAGE fixture stem bravo two"
CHOICE_1 = "TEST-LINEAGE choice one label"
CHOICE_2 = "TEST-LINEAGE choice two label"


def site_question(key, stem, choices, answer_key):
    return {
        "question_key": key,
        "type": "single_choice",
        "learner": {
            "stem": [{"type": "paragraph", "content": [{"text": stem}]}],
            "choices": [[{"type": "paragraph", "content": [{"text": c}]}] for c in choices],
        },
        "answer": {"answer_key": answer_key},
    }


def write_index(path: Path, items: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"exam_code": "TEST", "questions": items}, indent=2) + "\n", encoding="utf-8")


class LineageTests(unittest.TestCase):
    def test_validate_accepts_good_lineage(self):
        lineage = {
            "NEW-100": {"supersedes": "OLD-100", "retire_on": "2027-01-01"},
            "OLD-100": {"superseded_by": "NEW-100"},
        }
        self.assertEqual(EL.validate_lineage(lineage), [])

    def test_validate_rejects_bad_code_and_date(self):
        lineage = {"BAD CODE": {"supersedes": "OLD-100", "retire_on": "Jan 2027"}}
        problems = EL.validate_lineage(lineage)
        self.assertTrue(any("bad code" in p for p in problems))

    def test_validate_rejects_self_supersede(self):
        lineage = {"EXAM-1": {"supersedes": "EXAM-1"}}
        problems = EL.validate_lineage(lineage)
        self.assertTrue(any("itself" in p for p in problems))

    def test_check_codes_exist_flags_missing_folder(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            exams = tmp / "exams"
            (exams / "OLD-100").mkdir(parents=True)
            lineage = {"NEW-100": {"supersedes": "OLD-100"}}
            missing = EL.check_codes_exist(lineage, exams)
            self.assertEqual(missing, ["NEW-100"])

    def test_check_codes_exist_passes_when_all_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            exams = tmp / "exams"
            (exams / "OLD-100").mkdir(parents=True)
            (exams / "NEW-100").mkdir(parents=True)
            lineage = {"NEW-100": {"supersedes": "OLD-100"}}
            self.assertEqual(EL.check_codes_exist(lineage, exams), [])

    def test_reuse_candidates_match_by_fingerprint(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            old_items = [
                Q.item_from_site_question(site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0])),
                Q.item_from_site_question(site_question("q002", STEM_B, [CHOICE_1, CHOICE_2], [1])),
            ]
            new_items = [
                Q.item_from_site_question(site_question("q101", STEM_A, [CHOICE_1, CHOICE_2], [0])),
            ]
            old_index = tmp / "old-index.json"
            new_index = tmp / "new-index.json"
            write_index(old_index, old_items)
            write_index(new_index, new_items)
            result = EL.reuse_candidates(old_index, new_index)
            self.assertEqual(result["count"], 1)
            self.assertEqual(result["candidates"][0]["question_id"], "q001")
            self.assertEqual(result["candidates"][0]["new_question_id"], "q101")
            # No question text in the report.
            self.assertNotIn(STEM_A, json.dumps(result))

    def test_reuse_skips_retired_old_questions(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            old_items = [Q.item_from_site_question(site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0]))]
            old_items[0]["status"] = "retired"
            new_items = [Q.item_from_site_question(site_question("q101", STEM_A, [CHOICE_1, CHOICE_2], [0]))]
            old_index = tmp / "old-index.json"
            new_index = tmp / "new-index.json"
            write_index(old_index, old_items)
            write_index(new_index, new_items)
            result = EL.reuse_candidates(old_index, new_index)
            self.assertEqual(result["count"], 0)


if __name__ == "__main__":
    unittest.main()
