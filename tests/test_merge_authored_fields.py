"""Regression test for ORDER-018 U1: the authored-fields merge writes
explanations, difficulty and references into both built files, and the
content gate passes only when every exported question is explained.

Run D (public run 47506969870, skill 0.2.63) proved the 0.2.63 merge
ran: its site file carries answer.explanation on 102 of 106 questions.
But questions.json carries 0 of 109 explanations and no difficulty at
all, because the merge touched only the site file and only the
explanation, while questions.json is built by the vendor export from
pipeline items that never see the authoring records. The site file
also carries difficulty on 0 of 106 questions, and the content gate
passed anyway, because it only checked that some authored text exists
somewhere (the 7 pages alone satisfy it), never that every exported
question has an explanation.

The ORDER-018 verdict counted learner.explanation (0 of 106), but
that field cannot exist: the v2 schema gives learner only stem,
choices, content_blocks, media and interaction with
additionalProperties false, and validate_question_v2.py lists
explanation in FORBIDDEN_LEARNER_KEYS. Explanation belongs under
answer, difficulty at the top level of the question (a schema field
the vendor exporter already writes), and references in questions.json
only, never in the site file (the vendor keeps only certpassly.com
hosts in answer.references).

The fix extends scripts/merge_authored_fields.py to write difficulty
onto the site question and to merge explanation, difficulty and
references into questions.json, wires --questions-file into
run_three_phase.py, and makes scripts/check_content_gate.py report
blocked_needs_content with the list of question keys whenever any
exported question lacks an explanation in the site file itself.

All fixtures are synthetic; no real exam text or key is used.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "merge_authored_fields.py"

spec = importlib.util.spec_from_file_location("merge_authored_fields", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


def _site_file():
    return {
        "exam": {"vendor": "Synthetic Vendor", "exam_code": "SYN-T4"},
        "questions": [
            {"question_key": "SYN-T4-q001", "version": 1, "type": "single_choice",
             "domain": "Synthetic Domain",
             "learner": {"stem": [{"type": "paragraph", "content": [{"text": "Stem one"}]}]},
             "answer": {"answer_key": [0], "status": "owner_key"}},
            {"question_key": "SYN-T4-q002", "version": 1, "type": "single_choice",
             "domain": "Synthetic Domain",
             "learner": {"stem": [{"type": "paragraph", "content": [{"text": "Stem two"}]}]},
             "answer": {"answer_key": [1], "status": "owner_key"}},
            {"question_key": "SYN-T4-q003", "version": 1, "type": "single_choice",
             "domain": "Synthetic Domain",
             "learner": {"stem": [{"type": "paragraph", "content": [{"text": "Stem three"}]}]},
             "answer": {"answer_key": [0], "status": "owner_key"}},
        ],
    }


def _questions_file():
    return {
        "exam_key": "SYN-T4",
        "exam_code": "SYN-T4",
        "questions": [
            {"question_key": "SYN-T4-q001", "stem": "Stem one",
             "answer_key": [0]},
            {"question_key": "SYN-T4-q002", "stem": "Stem two",
             "answer_key": [1]},
            {"question_key": "q003", "stem": "Stem three",
             "answer_key": [0]},
        ],
        "cannot_convert": [],
    }


def _explanation(key, body, difficulty="medium"):
    return {"question_key": key, "body": body, "topic": "Synthetic Topic",
            "difficulty": difficulty,
            "explanation": {"text": body, "correct_option": "A",
                            "correct_options": ["A"], "wrong_options": {},
                            "source_url": "https://techdocs.example.com/syn/page"},
            "other_pages": ["https://docs.example.com/syn/other"]}


class MergeAuthoredFieldsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.site_path = self.root / "site.json"
        self.site_path.write_text(json.dumps(_site_file()), encoding="utf-8")
        self.questions_path = self.root / "questions.json"
        self.questions_path.write_text(json.dumps(_questions_file()), encoding="utf-8")
        self.exp_dir = self.root / "explanations"
        self.exp_dir.mkdir()
        (self.exp_dir / "SYN-T4-q001.json").write_text(
            json.dumps(_explanation("SYN-T4-q001", "Option A is right because the guide says so.")),
            encoding="utf-8")
        (self.exp_dir / "SYN-T4-q003.json").write_text(
            json.dumps(_explanation("SYN-T4-q003", "Option A is right for the third stem.", "hard")),
            encoding="utf-8")
        (self.exp_dir / "SYN-T4-q009.json").write_text(
            json.dumps(_explanation("SYN-T4-q009", "Body with a bad difficulty.", "tricky")),
            encoding="utf-8")
        self.out_path = self.root / "merged.json"
        self.qout_path = self.root / "merged-questions.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_merge_writes_explanation_as_one_rich_text_paragraph(self):
        report = tool.merge(self.site_path, self.exp_dir, self.out_path)
        merged = json.loads(self.out_path.read_text(encoding="utf-8"))
        question = merged["questions"][0]
        self.assertEqual(
            question["answer"]["explanation"],
            [{"type": "paragraph",
              "content": [{"text": "Option A is right because the guide says so."}]}])
        self.assertEqual(report["merged"], 2)

    def test_merge_lists_questions_without_an_explanation(self):
        report = tool.merge(self.site_path, self.exp_dir, self.out_path)
        self.assertEqual(report["missing"], ["SYN-T4-q002"])
        merged = json.loads(self.out_path.read_text(encoding="utf-8"))
        self.assertNotIn("explanation", merged["questions"][1]["answer"])

    def test_merge_writes_difficulty_on_the_site_question(self):
        report = tool.merge(self.site_path, self.exp_dir, self.out_path)
        merged = json.loads(self.out_path.read_text(encoding="utf-8"))
        self.assertEqual(merged["questions"][0]["difficulty"], "medium")
        self.assertEqual(merged["questions"][2]["difficulty"], "hard")
        self.assertNotIn("difficulty", merged["questions"][1])
        self.assertEqual(report["difficulty_written"], 2)

    def test_merge_never_writes_topic_or_learner_explanation(self):
        tool.merge(self.site_path, self.exp_dir, self.out_path)
        merged = json.loads(self.out_path.read_text(encoding="utf-8"))
        for question in merged["questions"]:
            self.assertNotIn("topic", question)
            self.assertNotIn("explanation", question["learner"])

    def test_merge_skips_an_invalid_difficulty_and_reports_it(self):
        report = tool.merge(self.site_path, self.exp_dir, self.out_path)
        self.assertIn("SYN-T4-q009", report["invalid_difficulty"])
        merged = json.loads(self.out_path.read_text(encoding="utf-8"))
        difficulties = [q.get("difficulty") for q in merged["questions"]]
        self.assertNotIn("tricky", difficulties)
        self.assertEqual(merged["questions"][0]["difficulty"], "medium")

    def test_merge_questions_writes_explanation_difficulty_references(self):
        report = tool.merge_questions(self.questions_path, self.exp_dir, self.qout_path)
        merged = json.loads(self.qout_path.read_text(encoding="utf-8"))
        row = merged["questions"][0]
        self.assertEqual(row["explanation"], "Option A is right because the guide says so.")
        self.assertEqual(row["difficulty"], "medium")
        self.assertEqual(row["references"], [
            "https://techdocs.example.com/syn/page",
            "https://docs.example.com/syn/other"])
        self.assertEqual(report["merged"], 2)
        self.assertEqual(report["difficulty_written"], 2)
        self.assertEqual(report["references_written"], 2)
        self.assertEqual(report["missing"], ["SYN-T4-q002"])

    def test_merge_questions_matches_a_bare_row_key(self):
        report = tool.merge_questions(self.questions_path, self.exp_dir, self.qout_path)
        merged = json.loads(self.qout_path.read_text(encoding="utf-8"))
        row = merged["questions"][2]
        self.assertEqual(row["question_key"], "q003")
        self.assertEqual(row["explanation"], "Option A is right for the third stem.")
        self.assertEqual(row["difficulty"], "hard")
        self.assertIn("q003", report["merged_keys"])

    def test_merge_main_returns_zero_and_reports_counts(self):
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = tool.main(["--site-file", str(self.site_path),
                              "--explanations-dir", str(self.exp_dir),
                              "--output", str(self.out_path)])
        self.assertEqual(code, 0)
        self.assertIn("merged 2 of 3 questions", out.getvalue())

    def test_merge_main_with_questions_file_merges_both_files(self):
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = tool.main(["--site-file", str(self.site_path),
                              "--explanations-dir", str(self.exp_dir),
                              "--output", str(self.out_path),
                              "--questions-file", str(self.questions_path),
                              "--questions-output", str(self.qout_path)])
        self.assertEqual(code, 0)
        self.assertIn("questions.json merged 2 of 3 rows", out.getvalue())
        merged = json.loads(self.qout_path.read_text(encoding="utf-8"))
        self.assertEqual(merged["questions"][0]["difficulty"], "medium")

    def test_merge_main_returns_one_for_missing_site_file(self):
        code = tool.main(["--site-file", str(self.root / "no-such.json"),
                          "--explanations-dir", str(self.exp_dir),
                          "--output", str(self.out_path)])
        self.assertEqual(code, 1)

    def test_merge_main_returns_one_for_missing_explanations_dir(self):
        code = tool.main(["--site-file", str(self.site_path),
                          "--explanations-dir", str(self.root / "no-such"),
                          "--output", str(self.out_path)])
        self.assertEqual(code, 1)

    def test_merge_main_returns_one_for_missing_questions_file(self):
        code = tool.main(["--site-file", str(self.site_path),
                          "--explanations-dir", str(self.exp_dir),
                          "--output", str(self.out_path),
                          "--questions-file", str(self.root / "no-such.json")])
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
