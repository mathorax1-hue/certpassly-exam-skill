"""Regression test for ORDER-017 T4: the content gate does not flag a
fact the vendor does not publish for a missing quote.

The 2V0-21.23 facts file has 4 facts whose value is "Not published
by Broadcom" (question types, languages, price and currency, retake
or renewal). Their receipts carry a note saying what was checked,
but no quote, because there is no official page stating the fact.
The authoring pages state "Not published by Broadcom" for those
facts, so the gate sees them as used. Before this fix the gate
flagged all 4 as fact_without_receipt (missing quote) and reported
blocked_violations, even though the facts are correctly recorded as
not published. The worklist already counts them as not_published,
not missing; the gate now does the same.

A published fact whose text appears in the authored text and whose
receipt lacks a quote is still flagged.

All fixtures are synthetic; no real exam text or key is used.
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


def _receipt(quote=None):
    receipt = {"url": "https://docs.synthetic.example/exam-guide",
               "sha256": "a" * 64,
               "date_karachi": "2026-12-05T06:01:19+05:00"}
    if quote is not None:
        receipt["quote"] = quote
    else:
        receipt["note"] = "checked the official page; no such fact is stated"
    return receipt


def _facts():
    return {"facts": [
        {"id": "fact-languages",
         "text": "Not published by Synthetic Vendor",
         "receipt": _receipt()},
        {"id": "fact-duration",
         "text": "Candidates are given an exam time of 90 minutes.",
         "receipt": _receipt("Candidates are given an exam time of 90 minutes.")},
        {"id": "fact-passing_score",
         "text": "passing score of 300 using a scaled method",
         "receipt": _receipt()},
    ]}


def _site(explanation_text):
    return {
        "exam": {"exam_code": "SYN-T4"},
        "questions": [{
            "question_key": "syn-q1",
            "type": "single_choice",
            "learner": {"stem": [{"type": "paragraph",
                                  "content": [{"text": "Synthetic stem"}]}]},
            "answer": {
                "answer_key": [0],
                "status": "owner_key",
                "explanation": [{"type": "paragraph",
                                 "content": [{"text": explanation_text}]}],
            },
        }],
    }


class ContentGateNotPublishedTests(unittest.TestCase):
    def _run(self, explanation_text, facts=None):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            site_path = tmp_path / "site.json"
            site_path.write_text(json.dumps(_site(explanation_text)),
                                 encoding="utf-8")
            facts_path = tmp_path / "facts.json"
            facts_path.write_text(json.dumps(facts if facts is not None else _facts()),
                                  encoding="utf-8")
            return tool.check(site_path, facts_path=facts_path)

    def test_not_published_fact_is_used_but_not_flagged(self):
        report = self._run(
            "The exam languages are Not published by Synthetic Vendor. "
            "Candidates are given an exam time of 90 minutes.")
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["flag_count"], 0)
        self.assertIn("fact-languages", report["facts_used"])
        self.assertIn("fact-duration", report["facts_used"])
        self.assertEqual(report["facts_without_receipt"], [])

    def test_published_fact_without_a_quote_is_still_flagged(self):
        report = self._run(
            "The exam has a passing score of 300 using a scaled method.")
        self.assertEqual(report["status"], "blocked_violations")
        self.assertEqual(report["flag_count"], 1)
        self.assertEqual(report["flags"][0]["code"], "fact_without_receipt")
        self.assertEqual(report["facts_without_receipt"],
                         [{"id": "fact-passing_score", "missing": ["quote"]}])

    def test_not_published_fact_not_in_text_is_not_used(self):
        report = self._run("The official guide says option A is correct.")
        self.assertEqual(report["status"], "passed")
        self.assertNotIn("fact-languages", report["facts_used"])
        self.assertIn("fact-languages", report["facts_not_used"])


if __name__ == "__main__":
    unittest.main()
