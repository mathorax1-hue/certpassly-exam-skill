"""Synthetic tests for the content gate fact-used counting (ORDER-018 U5).

A fact counts as used when its whole text appears inside one authored
file. Punctuation is a separator, so "Install, Configure, Manage [V8];
Operate" matches "Install Configure Manage V8 Operate". URL strings are
not page text, so a source_url sitting between a table label and its
value must not hide the fact the row carries. A fact split across two
files never counts as used.

All fixtures here are synthetic; no real exam text is used.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_content_gate.py"
spec = importlib.util.spec_from_file_location("check_content_gate", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


def _site():
    return {
        "exam": {"exam_code": "SYN-100"},
        "questions": [{
            "question_key": "syn-q1",
            "type": "single_choice",
            "learner": {"stem": [{"type": "paragraph",
                                  "content": [{"text": "Synthetic stem"}]}]},
            "answer": {
                "answer_key": [0],
                "status": "owner_key",
                "explanation": [{"type": "paragraph", "content": [
                    {"text": "Synthetic explanation."}]}],
            },
        }],
    }


def _facts(*items):
    return {"facts": [
        {"id": fid, "text": text,
         "receipt": {"url": "https://example.com/guide",
                     "sha256": "0" * 64,
                     "date_karachi": "2026-12-05T06:00:00+05:00",
                     "quote": "Synthetic quote."}}
        for fid, text in items]}


class FactsUsedTests(unittest.TestCase):
    def _run(self, tmp, pages, facts):
        site_path = Path(tmp) / "SYN-100.site-format.v2.json"
        site_path.write_text(json.dumps(_site()), encoding="utf-8")
        facts_path = Path(tmp) / "facts.json"
        facts_path.write_text(json.dumps(facts), encoding="utf-8")
        extras = []
        for name, doc in pages.items():
            p = Path(tmp) / name
            p.write_text(json.dumps(doc), encoding="utf-8")
            extras.append(p)
        args = ["--site-file", str(site_path),
                "--facts-file", str(facts_path),
                "--output", str(Path(tmp) / "gate.json")]
        for extra in extras:
            args += ["--extra", str(extra)]
        rc = tool.main(args)
        report = json.loads((Path(tmp) / "gate.json").read_text(encoding="utf-8"))
        return rc, report

    def test_table_label_and_value_count_as_used(self):
        # The fact text is a heading plus values, as research records
        # it; the page carries it as a table label and its value with
        # a source_url string between the two.
        page = {"body": "Synthetic page.",
                "tables": [{"heading": "Candidate profile", "rows": [
                    {"label": "Recommended courses",
                     "source_url": "https://example.com/guide",
                     "value": "Alpha Course [V8]; Beta Course [V8]"}]}]}
        facts = _facts(("fact-courses",
                        "Recommended Courses Alpha Course [V8] "
                        "Beta Course [V8]"))
        with tempfile.TemporaryDirectory() as tmp:
            _, report = self._run(tmp, {"page.json": page}, facts)
        self.assertIn("fact-courses", report["facts_used"])
        self.assertEqual(report["facts_not_used"], [])

    def test_punctuation_difference_still_counts_as_used(self):
        page = {"body": "The course list is Alpha Course, Beta Course."}
        facts = _facts(("fact-courses", "Alpha Course Beta Course"))
        with tempfile.TemporaryDirectory() as tmp:
            _, report = self._run(tmp, {"page.json": page}, facts)
        self.assertIn("fact-courses", report["facts_used"])

    def test_fact_split_across_two_files_not_used(self):
        first = {"body": "Recommended Courses Alpha Course"}
        second = {"body": "Beta Course [V8] finishes the list."}
        facts = _facts(("fact-courses",
                        "Recommended Courses Alpha Course [V8] "
                        "Beta Course [V8]"))
        with tempfile.TemporaryDirectory() as tmp:
            _, report = self._run(
                tmp, {"a.json": first, "b.json": second}, facts)
        self.assertIn("fact-courses", report["facts_not_used"])
        self.assertEqual(report["facts_used"], [])

    def test_fact_absent_still_not_used(self):
        page = {"body": "Synthetic page with no course names."}
        facts = _facts(("fact-courses",
                        "Recommended Courses Alpha Course [V8] "
                        "Beta Course [V8]"))
        with tempfile.TemporaryDirectory() as tmp:
            _, report = self._run(tmp, {"page.json": page}, facts)
        self.assertIn("fact-courses", report["facts_not_used"])

    def test_fact_verbatim_in_prose_counts_as_used(self):
        page = {"body": "This is a proctored exam delivered through Pearson VUE."}
        facts = _facts(("fact-delivery",
                        "This is a proctored exam delivered through Pearson VUE."))
        with tempfile.TemporaryDirectory() as tmp:
            _, report = self._run(tmp, {"page.json": page}, facts)
        self.assertIn("fact-delivery", report["facts_used"])


if __name__ == "__main__":
    unittest.main()
