"""Regression test for ORDER-017 T4: the authored-fields merge writes
explanations into the site file.

Run C (public run 47500037401) failed the content gate with
blocked_needs_content and authored_fields_present false, because the
103 authoring files (7 pages + 96 explanations in
exams/2V0-21.23/authoring/) never reached the run: no merge step
existed, and run_three_phase.py called check_content_gate.py with no
--extra and no --facts-file. The site file carries 0 explanations.

The fix adds scripts/merge_authored_fields.py, which writes each
explanation record's body as the question's answer.explanation, a
single rich-text paragraph, and wires it into run_three_phase.py
after the domain mapper and before the content gate. Topic and
difficulty are NOT in the 04ff schema and are never written into the
site file; they stay in the explanation records.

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
        ],
    }


def _explanation(key, body):
    return {"question_key": key, "body": body, "topic": "Synthetic Topic",
            "difficulty": "medium",
            "explanation": {"text": body, "correct_option": "A",
                            "correct_options": ["A"], "wrong_options": {}}}


class MergeAuthoredFieldsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.site_path = self.root / "site.json"
        self.site_path.write_text(json.dumps(_site_file()), encoding="utf-8")
        self.exp_dir = self.root / "explanations"
        self.exp_dir.mkdir()
        (self.exp_dir / "SYN-T4-q001.json").write_text(
            json.dumps(_explanation("SYN-T4-q001", "Option A is right because the guide says so.")),
            encoding="utf-8")
        self.out_path = self.root / "merged.json"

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
        self.assertEqual(report["merged"], 1)

    def test_merge_lists_questions_without_an_explanation(self):
        report = tool.merge(self.site_path, self.exp_dir, self.out_path)
        self.assertEqual(report["missing"], ["SYN-T4-q002"])
        merged = json.loads(self.out_path.read_text(encoding="utf-8"))
        self.assertNotIn("explanation", merged["questions"][1]["answer"])

    def test_merge_never_writes_topic_or_difficulty_into_the_site_file(self):
        tool.merge(self.site_path, self.exp_dir, self.out_path)
        merged = json.loads(self.out_path.read_text(encoding="utf-8"))
        question = merged["questions"][0]
        self.assertNotIn("topic", question)
        self.assertNotIn("difficulty", question)

    def test_merge_main_returns_zero_and_reports_counts(self):
        import contextlib
        import io
        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = tool.main(["--site-file", str(self.site_path),
                              "--explanations-dir", str(self.exp_dir),
                              "--output", str(self.out_path)])
        self.assertEqual(code, 0)
        self.assertIn("merged 1 of 2 questions", out.getvalue())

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


if __name__ == "__main__":
    unittest.main()
