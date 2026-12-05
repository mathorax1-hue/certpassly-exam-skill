"""Regression test for ORDER-018 U1: the content gate passes only when
the exported site file itself carries an explanation for every
exported question.

Run D (public run 47506969870, skill 0.2.63) passed the gate with
authored_fields_present true while 4 exported questions (q033, q080,
q092, q102) had no explanation at all: the gate only checked that
some authored text exists somewhere, and the 7 authoring pages alone
satisfy that. The gate must report blocked_needs_content with the
list of question keys whenever any exported question lacks an
explanation in the site file itself. Pages given with --extra count
for the writing checks, never as a per-question explanation.

All fixtures are synthetic; no real exam text or key is used.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "check_content_gate.py"

spec = importlib.util.spec_from_file_location("check_content_gate", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


def _rich(text):
    return [{"type": "paragraph", "content": [{"text": text}]}]


def _site_file(explained_keys):
    questions = []
    for key in ("SYN-G-q001", "SYN-G-q002", "SYN-G-q003"):
        answer = {"answer_key": [0], "status": "owner_key"}
        if key in explained_keys:
            answer["explanation"] = _rich("Option A is right because the guide says so.")
        questions.append({
            "question_key": key, "version": 1, "type": "single_choice",
            "domain": "Synthetic Domain",
            "learner": {"stem": _rich("Stem for " + key)},
            "answer": answer,
        })
    return {"exam": {"vendor": "Synthetic Vendor", "exam_code": "SYN-G"},
            "questions": questions}


class ContentGateRequiresEveryExplanationTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _report(self, explained_keys, extras=None):
        path = self.root / "site.json"
        path.write_text(json.dumps(_site_file(explained_keys)), encoding="utf-8")
        return tool.check(path, extras or [], None)

    def test_gate_passes_when_every_question_has_an_explanation(self):
        report = self._report({"SYN-G-q001", "SYN-G-q002", "SYN-G-q003"})
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["questions_with_explanation"], 3)
        self.assertEqual(report["questions_without_explanation"], [])

    def test_gate_blocks_and_lists_questions_without_an_explanation(self):
        report = self._report({"SYN-G-q001", "SYN-G-q003"})
        self.assertEqual(report["status"], "blocked_needs_content")
        self.assertEqual(report["questions_without_explanation"], ["SYN-G-q002"])
        self.assertEqual(report["questions_with_explanation"], 2)
        self.assertTrue(report["authored_fields_present"])

    def test_gate_blocks_when_no_question_has_an_explanation(self):
        report = self._report(set())
        self.assertEqual(report["status"], "blocked_needs_content")
        self.assertEqual(report["questions_without_explanation"],
                         ["SYN-G-q001", "SYN-G-q002", "SYN-G-q003"])
        self.assertFalse(report["authored_fields_present"])

    def test_pages_alone_do_not_satisfy_per_question_coverage(self):
        page = self.root / "page.json"
        page.write_text(json.dumps(
            {"title": "Synthetic page", "body": "Plenty of authored prose here."}),
            encoding="utf-8")
        report = self._report(set(), extras=[page])
        self.assertEqual(report["status"], "blocked_needs_content")
        self.assertEqual(report["questions_without_explanation"],
                         ["SYN-G-q001", "SYN-G-q002", "SYN-G-q003"])
        self.assertTrue(report["authored_fields_present"])

    def test_gate_main_exits_two_when_a_question_lacks_an_explanation(self):
        import contextlib
        import io
        site_path = self.root / "site.json"
        site_path.write_text(
            json.dumps(_site_file({"SYN-G-q001", "SYN-G-q003"})), encoding="utf-8")
        out_path = self.root / "gate.json"
        with contextlib.redirect_stdout(io.StringIO()):
            code = tool.main(["--site-file", str(site_path),
                              "--output", str(out_path)])
        self.assertEqual(code, 2)
        report = json.loads(out_path.read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "blocked_needs_content")
        self.assertEqual(report["questions_without_explanation"], ["SYN-G-q002"])


if __name__ == "__main__":
    unittest.main()
