"""Regression test for ORDER-017 T3: the research worklist accepts the
committed research facts file shape.

Run C (public run 47500037401) reported missing_exam_facts_count 16
even though exams/2V0-21.23/research/facts.json holds 16 facts (12
captured with a verbatim quote and receipt, 4 "Not published by
Broadcom"). Two disconnects: run_three_phase.py never passed
--research to build_research_worklist.py, and _exam_facts only
accepted a dict keyed by fact name, while the committed file is a
list of items {"id": "fact-<name>", "text": ..., "receipt": {...}},
the same shape the content gate reads.

The fix makes _exam_facts accept the list shape (converting it to
the dict keyed by canonical fact name) and wires --research through
run_three_phase.py with a G3 default to exams/<CODE>/research/
facts.json. A list item whose text is "Not published by ..." counts
as not_published, not missing.

All fixtures are synthetic; no real exam text or key is used.
"""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "build_research_worklist.py"

spec = importlib.util.spec_from_file_location("build_research_worklist", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

SITE = {"exam": {"vendor": "Synthetic Vendor", "exam_code": "SYN-T3"}}


def _receipt():
    return {"url": "https://docs.synthetic.example/exam-guide",
            "sha256": "a" * 64,
            "quote": "The synthetic exam takes 90 minutes.",
            "date_karachi": "2026-12-05"}


def _list_research():
    facts = []
    for name in tool.EXAM_FACTS:
        if name in ("question_types_if_published", "languages",
                    "price_and_currency", "retake_or_renewal_if_published"):
            facts.append({"id": "fact-" + name,
                          "text": "Not published by Synthetic Vendor",
                          "receipt": {"url": "https://docs.synthetic.example/exam-guide",
                                      "sha256": "b" * 64,
                                      "note": "checked the official page; no such fact",
                                      "date_karachi": "2026-12-05"}})
        else:
            facts.append({"id": "fact-" + name,
                          "text": "Synthetic value for " + name,
                          "receipt": _receipt()})
    return {"facts": facts}


def _dict_research():
    facts = {}
    for name in tool.EXAM_FACTS:
        facts[name] = {"value": "Synthetic value for " + name,
                       "url": "https://docs.synthetic.example/exam-guide",
                       "sha256": "a" * 64,
                       "quote": "The synthetic exam takes 90 minutes."}
    return {"facts": facts}


class ResearchWorklistFactsListTests(unittest.TestCase):
    def test_list_shape_reports_12_verified_4_not_published_0_missing(self):
        rows = tool._exam_facts(SITE, _list_research())
        statuses = {}
        for row in rows:
            statuses[row["status"]] = statuses.get(row["status"], 0) + 1
        self.assertEqual(len(rows), 16)
        self.assertEqual(statuses.get("verified"), 12)
        self.assertEqual(statuses.get("not_published"), 4)
        self.assertEqual(statuses.get("missing", 0), 0)

    def test_list_shape_not_published_names_are_the_four(self):
        rows = tool._exam_facts(SITE, _list_research())
        not_published = sorted(row["fact"] for row in rows
                               if row["status"] == "not_published")
        self.assertEqual(not_published, [
            "languages", "price_and_currency",
            "question_types_if_published", "retake_or_renewal_if_published"])

    def test_dict_shape_still_works(self):
        rows = tool._exam_facts(SITE, _dict_research())
        statuses = {}
        for row in rows:
            statuses[row["status"]] = statuses.get(row["status"], 0) + 1
        self.assertEqual(len(rows), 16)
        self.assertEqual(statuses.get("verified"), 16)
        self.assertEqual(statuses.get("missing", 0), 0)

    def test_list_item_with_value_but_no_receipt_is_missing(self):
        research = {"facts": [
            {"id": "fact-duration", "text": "90 minutes", "receipt": {}}]}
        rows = tool._exam_facts(SITE, research)
        duration = [row for row in rows if row["fact"] == "duration"][0]
        self.assertEqual(duration["status"], "missing")

    def test_list_item_for_unknown_fact_is_ignored(self):
        research = {"facts": [
            {"id": "fact-not_a_fact", "text": "something",
             "receipt": _receipt()}]}
        rows = tool._exam_facts(SITE, research)
        self.assertEqual(len(rows), 16)
        self.assertEqual(
            sum(1 for row in rows if row["status"] == "missing"), 16)


if __name__ == "__main__":
    unittest.main()
