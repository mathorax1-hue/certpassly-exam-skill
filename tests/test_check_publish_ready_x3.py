#!/usr/bin/env python3
"""Tests for the ORDER-021 X3 fixes in scripts/check_publish_ready.py.

Synthetic fixtures only. No real exam content, no question text, no
answer keys, no site code. One test per fix, and every test fails on
the pristine tree and passes on the fixed tree.
"""
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import check_publish_ready as ready


def _question(key, typ="single_choice", choices=None, status="owner_key",
              explanation=None, references=None, domain="Domain A",
              topic=None):
    learner = {"stem": "What is the capital?"}
    if choices is not None:
        learner["choices"] = choices
    answer = {"answer_key": [0], "status": status}
    if explanation is not None:
        answer["explanation"] = explanation
    if references is not None:
        answer["references"] = references
    q = {"question_key": key, "version": 1, "type": typ, "domain": domain,
         "learner": learner, "answer": answer}
    if topic is not None:
        q["topic"] = topic
    return q


def _facts(**overrides):
    facts = {"exam_code": "SYN-100", "exam_exists": True,
             "exam_version_current": True, "duration_minutes": 60,
             "duration_source": "official", "question_count_official": 10,
             "domains": ["Domain A", "Domain B"],
             "topics": {}, "reviewer": "Reviewer One",
             "rubrics": {}, "allowed_reference_domains": ["example.com"],
             "exam_v2": True, "practice_mode_v2": True,
             "passing_percent": 70, "blocked_by_site": []}
    facts.update(overrides)
    return facts


LONG_EXPLANATION = "This explanation is long enough to pass the fifty " \
    "character minimum for a Lane A choice type item."
REFS = ["https://example.com/official-guide"]
# A v2 paragraph-block explanation, the shape the site file carries:
# a list of blocks, each with a content list of text runs.
BLOCK_EXPLANATION = [
    {"type": "paragraph",
     "content": [{"text": LONG_EXPLANATION}]},
]
REGISTRY = {"types": {
    "single_choice": {"publishable": True},
    "multiple_select": {"publishable": True},
    "true_false": {"publishable": True},
    "inline_dropdown": {"publishable": True},
    "simulation_ui": {"publishable": True},
    "long_answer": {"publishable": False},
    "sectioned_delivery": {"publishable": False},
}}
# The registry the runner can see when the vendor file is missing.
EMPTY_REGISTRY = {}


class X3FixTests(unittest.TestCase):
    def test_a_text_of_reads_paragraph_block_explanation(self):
        # (a) The v2 paragraph-block form must yield its text, so a
        # question carrying it is not counted no_explanation.
        text = ready._text_of(BLOCK_EXPLANATION)
        self.assertEqual(text, LONG_EXPLANATION)
        q = _question("SYN-100-q001", choices=["A", "B"],
                      explanation=BLOCK_EXPLANATION, references=REFS)
        facts = _facts(topics={"SYN-100-q001": "Topic One"})
        out = ready.check_item(q, facts, REGISTRY)
        self.assertNotIn("no_explanation", out["reasons"])
        self.assertNotIn("short_explanation", out["reasons"])

    def test_b_known_v2_types_not_unknown_without_registry(self):
        # (b) single_choice, multiple_select and image_based_choice
        # are real v2 types, not unknown, even when the registry
        # file is missing and the registry is empty.
        for typ in ("single_choice", "multiple_select",
                    "image_based_choice"):
            q = _question("SYN-100-q001", typ=typ,
                          choices=["A", "B"],
                          explanation=LONG_EXPLANATION, references=REFS)
            facts = _facts(topics={"SYN-100-q001": "Topic One"})
            out = ready.check_item(q, facts, EMPTY_REGISTRY)
            self.assertNotIn("unknown_type", out["reasons"], typ)
            self.assertNotIn("type_not_publishable", out["reasons"], typ)
        # A made-up type is still unknown with an empty registry.
        q = _question("SYN-100-q002", typ="made_up_type")
        out = ready.check_item(q, _facts(), EMPTY_REGISTRY)
        self.assertIn("unknown_type", out["reasons"])

    def test_c_topics_sidecar_removes_no_topic(self):
        # (c) A question with a topic in the authoring topics
        # sidecar must not be counted no_topic. A question the
        # sidecar does not cover still is.
        with tempfile.TemporaryDirectory() as tmp:
            topics_path = os.path.join(tmp, "topics-SYN-100.json")
            with open(topics_path, "w") as fh:
                json.dump({"topics": {
                    "SYN-100-q001": {"topic": "Topic One"}}}, fh)
            # ORDER-022 Y2: under the Y2 rule a domain field counts
            # as a topic, so both questions carry no domain here:
            # q1's topic then comes only from the sidecar, and q2
            # has no topic anywhere.
            q1 = _question("SYN-100-q001", choices=["A", "B"],
                           explanation=LONG_EXPLANATION, references=REFS,
                           domain=None)
            q2 = _question("SYN-100-q002", choices=["A", "B"],
                           explanation=LONG_EXPLANATION, references=REFS,
                           domain=None)
            v2 = {"exam": {"exam_code": "SYN-100"},
                  "questions": [q1, q2]}
            facts = _facts(blocked_by_site=[])
            v2path = os.path.join(tmp, "v2.json")
            factspath = os.path.join(tmp, "facts.json")
            regpath = os.path.join(tmp, "reg.json")
            reportpath = os.path.join(tmp, "report.json")
            with open(v2path, "w") as fh:
                json.dump(v2, fh)
            with open(factspath, "w") as fh:
                json.dump(facts, fh)
            with open(regpath, "w") as fh:
                json.dump(REGISTRY, fh)
            code = ready.main([v2path, "--facts", factspath,
                               "--registry", regpath,
                               "--topics", topics_path,
                               "--report", reportpath])
            self.assertEqual(code, 0)
            report = json.load(open(reportpath))
            by_key = {i["question_key"]: i for i in report["items"]}
            self.assertNotIn("no_topic", by_key["SYN-100-q001"]["reasons"])
            self.assertIn("no_topic", by_key["SYN-100-q002"]["reasons"])

    def test_c_topics_sidecar_found_next_to_references(self):
        # (c) Default discovery: when --topics is omitted, the
        # topics sidecar is found next to the --references file.
        with tempfile.TemporaryDirectory() as tmp:
            topics_path = os.path.join(tmp, "topics-SYN-100.json")
            with open(topics_path, "w") as fh:
                json.dump({"topics": {
                    "SYN-100-q001": {"topic": "Topic One"}}}, fh)
            refs_path = os.path.join(tmp, "references-verified.json")
            with open(refs_path, "w") as fh:
                json.dump({}, fh)
            q1 = _question("SYN-100-q001", choices=["A", "B"],
                           explanation=LONG_EXPLANATION, references=REFS)
            v2 = {"exam": {"exam_code": "SYN-100"}, "questions": [q1]}
            v2path = os.path.join(tmp, "v2.json")
            factspath = os.path.join(tmp, "facts.json")
            regpath = os.path.join(tmp, "reg.json")
            reportpath = os.path.join(tmp, "report.json")
            with open(v2path, "w") as fh:
                json.dump(v2, fh)
            with open(factspath, "w") as fh:
                json.dump(_facts(blocked_by_site=[]), fh)
            with open(regpath, "w") as fh:
                json.dump(REGISTRY, fh)
            code = ready.main([v2path, "--facts", factspath,
                               "--registry", regpath,
                               "--references", refs_path,
                               "--report", reportpath])
            self.assertEqual(code, 0)
            report = json.load(open(reportpath))
            self.assertNotIn("no_topic",
                             report["items"][0]["reasons"])

    def test_d_references_sidecar_removes_no_references(self):
        # (d) A question with a verified reference in the sidecar
        # must not be counted no_references. An entry with no
        # verified_at value does not count.
        with tempfile.TemporaryDirectory() as tmp:
            refs_path = os.path.join(tmp, "references-verified.json")
            with open(refs_path, "w") as fh:
                json.dump({
                    "SYN-100-q001": [{"url": "https://example.com/guide",
                                      "verified_at": "2026-12-05T00:00:00+05:00"}],
                    "SYN-100-q002": [{"url": "https://example.com/guide",
                                      "verified_at": ""}]}, fh)
            q1 = _question("SYN-100-q001", choices=["A", "B"],
                           explanation=LONG_EXPLANATION)
            q2 = _question("SYN-100-q002", choices=["A", "B"],
                           explanation=LONG_EXPLANATION)
            v2 = {"exam": {"exam_code": "SYN-100"},
                  "questions": [q1, q2]}
            facts = _facts(topics={"SYN-100-q001": "Topic One",
                                   "SYN-100-q002": "Topic One"},
                           blocked_by_site=[])
            v2path = os.path.join(tmp, "v2.json")
            factspath = os.path.join(tmp, "facts.json")
            regpath = os.path.join(tmp, "reg.json")
            reportpath = os.path.join(tmp, "report.json")
            with open(v2path, "w") as fh:
                json.dump(v2, fh)
            with open(factspath, "w") as fh:
                json.dump(facts, fh)
            with open(regpath, "w") as fh:
                json.dump(REGISTRY, fh)
            code = ready.main([v2path, "--facts", factspath,
                               "--registry", regpath,
                               "--references", refs_path,
                               "--report", reportpath])
            self.assertEqual(code, 0)
            report = json.load(open(reportpath))
            by_key = {i["question_key"]: i for i in report["items"]}
            self.assertNotIn("no_references",
                             by_key["SYN-100-q001"]["reasons"])
            self.assertIn("no_references",
                          by_key["SYN-100-q002"]["reasons"])

    def test_e_no_reviewer_reported_as_open_gap(self):
        # (e) A missing reviewer stays reported as no_reviewer, and
        # the report names it as a genuine open gap with its
        # reason. No reviewer is invented anywhere in the output.
        q = _question("SYN-100-q001", choices=["A", "B"],
                      explanation=LONG_EXPLANATION, references=REFS)
        facts = _facts(topics={"SYN-100-q001": "Topic One"},
                       reviewer=None, blocked_by_site=[])
        v2 = {"exam": {"exam_code": "SYN-100"}, "questions": [q]}
        report = ready.build_report(v2, facts, REGISTRY)
        self.assertIn("no_reviewer", report["items"][0]["reasons"])
        self.assertEqual(report["items"][0]["open_gaps"],
                         [{"reason": "no_reviewer",
                           "note": ready.NO_REVIEWER_NOTE}])
        gap = report["open_gaps"]["no_reviewer"]
        self.assertEqual(gap["count"], 1)
        self.assertEqual(gap["items"], ["SYN-100-q001"])
        self.assertIn("no human reviewer", gap["note"])
        self.assertFalse(report["verdict"]["publish_ready"])
        self.assertFalse(report["verdict"]["practice_ready"])
        # No reviewer value appears anywhere in the report.
        self.assertNotIn("Reviewer One", json.dumps(report))


if __name__ == "__main__":
    unittest.main()
