#!/usr/bin/env python3
"""Tests for the ORDER-023 A8 topic_mismatch gate in
scripts/check_publish_ready.py.

Synthetic fixtures only. No real exam content, no question text, no
answer keys, no site code. When an explanations dir is given
(--explanations-dir), every explanation record topic must equal the
mapped domain for that item. A record whose topic differs holds the
item with reason topic_mismatch and never fails the run: the report
is still written and the exit code stays 0. A record with no topic
is not a mismatch, and an item with no mapped domain anywhere is
not compared. The mapped domain is the reviewed domain map first,
then the site file domain field, then the site file topic field.

One test per rule. Every test fails on the pristine tree (no gate)
and passes on the fixed tree.
"""
import importlib.util
import json
import os
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import check_publish_ready as ready

ROOT = os.path.join(os.path.dirname(__file__), "..")


def _load_runner():
    spec = importlib.util.spec_from_file_location(
        "run_three_phase",
        os.path.join(ROOT, "scripts", "run_three_phase.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _question(key, typ="single_choice", domain="Domain A", topic=None):
    q = {"question_key": key, "version": 1, "type": typ,
         "domain": domain,
         "learner": {"stem": "What is the capital?",
                     "choices": [{"letter": "A", "text": "One"},
                                 {"letter": "B", "text": "Two"}]},
         "answer": {"answer_key": [0], "status": "owner_key",
                    "explanation": "A long enough explanation that "
                                   "passes the fifty character bar.",
                    "references": ["https://example.com/guide"]}}
    if topic is not None:
        q["topic"] = topic
    return q


def _v2(questions):
    return {"exam": {"exam_code": "SYN-100", "vendor": "Vendor",
                     "name": "Synthetic Exam"},
            "questions": questions}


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


def _domain_map(rows):
    return {"mapped": [{"question_key": key, "domain": domain}
                       for key, domain in rows],
            "unmapped": []}


def _record(key, topic=None, body="Body text."):
    record = {"question_key": key, "body": body}
    if topic is not None:
        record["topic"] = topic
    return record


class TopicMismatchGateTests(unittest.TestCase):
    def test_matching_record_passes(self):
        topics = {"SYN-100-q001": "Domain A"}
        item = ready.check_item(
            _question("SYN-100-q001"), _facts(), {}, None, topics)
        self.assertEqual(item["status"], "ready")
        self.assertNotIn("topic_mismatch", item["reasons"])
        self.assertNotIn("topic_mismatch", item)

    def test_mismatched_record_holds_item(self):
        topics = {"SYN-100-q001": "Stale Topic"}
        item = ready.check_item(
            _question("SYN-100-q001"), _facts(), {}, None, topics)
        self.assertEqual(item["status"], "held")
        self.assertIn("topic_mismatch", item["reasons"])
        self.assertEqual(item["topic_mismatch"]["record_topic"],
                         "Stale Topic")
        self.assertEqual(item["topic_mismatch"]["mapped_domain"],
                         "Domain A")

    def test_mismatch_against_domain_map(self):
        topics = {"SYN-100-q001": "Stale Topic"}
        domain_map = ready._normalize_domain_map(
            _domain_map([("SYN-100-q001", "Domain B")]))
        item = ready.check_item(
            _question("SYN-100-q001", domain="Domain A"),
            _facts(), {}, domain_map, topics)
        self.assertIn("topic_mismatch", item["reasons"])
        self.assertEqual(item["topic_mismatch"]["mapped_domain"],
                         "Domain B")

    def test_matching_map_domain_passes_despite_site_domain(self):
        topics = {"SYN-100-q001": "Domain B"}
        domain_map = ready._normalize_domain_map(
            _domain_map([("SYN-100-q001", "Domain B")]))
        item = ready.check_item(
            _question("SYN-100-q001", domain="Domain A"),
            _facts(), {}, domain_map, topics)
        self.assertNotIn("topic_mismatch", item["reasons"])

    def test_record_without_topic_is_not_a_mismatch(self):
        # A record with no topic field loads to no entry at all.
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "q001.json"), "w") as fh:
                json.dump(_record("SYN-100-q001", topic=None), fh)
            loaded = ready._load_explanation_topics(tmp)
        self.assertEqual(loaded, {})
        item = ready.check_item(
            _question("SYN-100-q001"), _facts(), {}, None, loaded)
        self.assertNotIn("topic_mismatch", item["reasons"])

    def test_item_without_mapped_domain_is_not_compared(self):
        topics = {"SYN-100-q001": "Some Topic"}
        question = _question("SYN-100-q001", domain=None)
        question.pop("domain", None)
        item = ready.check_item(question, _facts(), {}, None, topics)
        self.assertNotIn("topic_mismatch", item["reasons"])
        self.assertIn("no_topic", item["reasons"])

    def test_bare_key_record_matches_full_key_question(self):
        topics = {"q001": "Stale Topic"}
        item = ready.check_item(
            _question("SYN-100-q001"), _facts(), {}, None, topics)
        self.assertIn("topic_mismatch", item["reasons"])

    def test_record_key_from_file_stem(self):
        with tempfile.TemporaryDirectory() as tmp:
            record = _record("SYN-100-q001", topic="Stale Topic")
            del record["question_key"]
            with open(os.path.join(tmp, "SYN-100-q001.json"), "w") as fh:
                json.dump(record, fh)
            loaded = ready._load_explanation_topics(tmp)
        self.assertEqual(loaded.get("SYN-100-q001"), "Stale Topic")

    def test_lane_b_mismatch_is_held_not_draft(self):
        topics = {"SYN-100-q001": "Stale Topic"}
        item = ready.check_item(
            _question("SYN-100-q001", typ="image_based_choice"),
            _facts(), {}, None, topics)
        self.assertEqual(item["status"], "held")
        self.assertIn("topic_mismatch", item["reasons"])

    def test_gate_off_without_explanations(self):
        item = ready.check_item(
            _question("SYN-100-q001"), _facts(), {}, None, None)
        self.assertEqual(item["status"], "ready")
        self.assertNotIn("topic_mismatch", item["reasons"])

    def test_unreadable_record_is_skipped_not_fatal(self):
        with tempfile.TemporaryDirectory() as tmp:
            with open(os.path.join(tmp, "bad.json"), "w") as fh:
                fh.write("{not json")
            with open(os.path.join(tmp, "good.json"), "w") as fh:
                json.dump(_record("SYN-100-q001", topic="Domain A"), fh)
            loaded = ready._load_explanation_topics(tmp)
        self.assertEqual(loaded.get("SYN-100-q001"), "Domain A")

    def test_report_lists_mismatches_with_both_values(self):
        v2 = _v2([_question("SYN-100-q001"),
                  _question("SYN-100-q002", domain="Domain B")])
        topics = {"SYN-100-q001": "Stale Topic",
                  "SYN-100-q002": "Domain B"}
        report = ready.build_report(v2, _facts(), {}, None, None, None,
                                    topics, "/tmp/explanations")
        self.assertTrue(report["topic_mismatches"]["checked"])
        self.assertEqual(report["topic_mismatches"]["count"], 1)
        self.assertEqual(report["topic_mismatches"]["items"], [
            {"question_key": "SYN-100-q001",
             "record_topic": "Stale Topic",
             "mapped_domain": "Domain A"}])
        self.assertEqual(
            report["counts"]["held_by_reason"].get("topic_mismatch"), 1)
        self.assertEqual(report["counts"]["held"], 1)

    def test_report_says_gate_off_when_no_explanations(self):
        v2 = _v2([_question("SYN-100-q001")])
        report = ready.build_report(v2, _facts(), {}, None, None, None,
                                    None, None)
        self.assertFalse(report["topic_mismatches"]["checked"])
        self.assertEqual(report["topic_mismatches"]["count"], 0)
        self.assertIn("not checked",
                      report["topic_mismatches"]["note"])

    def test_unmatched_record_is_ignored(self):
        topics = {"SYN-100-q999": "Stale Topic"}
        v2 = _v2([_question("SYN-100-q001")])
        report = ready.build_report(v2, _facts(), {}, None, None, None,
                                    topics, "/tmp/explanations")
        self.assertEqual(report["topic_mismatches"]["count"], 0)
        self.assertEqual(report["counts"]["held"], 0)


class TopicMismatchCliTests(unittest.TestCase):
    def _run_cli(self, tmp, v2, facts, records, domain_map=None,
                 with_explanations=True):
        v2_path = os.path.join(tmp, "site.json")
        facts_path = os.path.join(tmp, "facts.json")
        report_path = os.path.join(tmp, "report.json")
        with open(v2_path, "w") as fh:
            json.dump(v2, fh)
        with open(facts_path, "w") as fh:
            json.dump(facts, fh)
        argv = [v2_path, "--facts", facts_path, "--report", report_path]
        expl_dir = None
        if with_explanations:
            expl_dir = os.path.join(tmp, "explanations")
            os.makedirs(expl_dir)
            for name, record in records.items():
                with open(os.path.join(expl_dir, name), "w") as fh:
                    json.dump(record, fh)
            argv += ["--explanations-dir", expl_dir]
        if domain_map is not None:
            map_path = os.path.join(tmp, "domain-map.json")
            with open(map_path, "w") as fh:
                json.dump(domain_map, fh)
            argv += ["--domain-map", map_path]
        rc = ready.main(argv)
        with open(report_path) as fh:
            report = json.load(fh)
        return rc, report

    def test_cli_mismatch_holds_item_and_exits_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            v2 = _v2([_question("SYN-100-q001")])
            records = {"SYN-100-q001.json":
                       _record("SYN-100-q001", topic="Stale Topic")}
            rc, report = self._run_cli(tmp, v2, _facts(), records)
            self.assertEqual(rc, 0)
            self.assertEqual(report["topic_mismatches"]["count"], 1)
            self.assertEqual(
                report["counts"]["held_by_reason"].get("topic_mismatch"),
                1)
            item = report["items"][0]
            self.assertEqual(item["status"], "held")
            self.assertIn("topic_mismatch", item["reasons"])

    def test_cli_matching_record_passes_and_exits_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            v2 = _v2([_question("SYN-100-q001")])
            records = {"SYN-100-q001.json":
                       _record("SYN-100-q001", topic="Domain A")}
            rc, report = self._run_cli(tmp, v2, _facts(), records)
            self.assertEqual(rc, 0)
            self.assertEqual(report["topic_mismatches"]["count"], 0)
            self.assertNotIn("topic_mismatch",
                             report["counts"]["held_by_reason"])

    def test_cli_gate_off_without_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            v2 = _v2([_question("SYN-100-q001")])
            records = {"SYN-100-q001.json":
                       _record("SYN-100-q001", topic="Stale Topic")}
            rc, report = self._run_cli(tmp, v2, _facts(), records,
                                       with_explanations=False)
            self.assertEqual(rc, 0)
            self.assertFalse(report["topic_mismatches"]["checked"])
            self.assertEqual(report["topic_mismatches"]["count"], 0)

    def test_cli_missing_explanations_dir_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            v2_path = os.path.join(tmp, "site.json")
            facts_path = os.path.join(tmp, "facts.json")
            with open(v2_path, "w") as fh:
                json.dump(_v2([_question("SYN-100-q001")]), fh)
            with open(facts_path, "w") as fh:
                json.dump(_facts(), fh)
            rc = ready.main([v2_path, "--facts", facts_path,
                             "--explanations-dir",
                             os.path.join(tmp, "no-such-dir")])
            self.assertEqual(rc, 1)


class RunnerWiringTests(unittest.TestCase):
    def test_runner_passes_explanations_dir_when_present(self):
        runner = _load_runner()
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(
                runner._publish_ready_explanations_dir(tmp),
                ["--explanations-dir", tmp])
            self.assertEqual(
                runner._publish_ready_explanations_dir(
                    os.path.join(tmp, "no-such-dir")), [])
            self.assertEqual(
                runner._publish_ready_explanations_dir(None), [])


if __name__ == "__main__":
    unittest.main()
