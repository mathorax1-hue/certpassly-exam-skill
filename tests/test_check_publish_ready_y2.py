#!/usr/bin/env python3
"""Tests for the ORDER-022 Y2/Z5 fixes in scripts/check_publish_ready.py.

Synthetic fixtures only. No real exam content, no question text, no
answer keys, no site code. The topic of an exported question is its
mapped domain, the same name as the section: the checker resolves it
from the site file topic field, then the site file domain field,
then the reviewed domain map (--domain-map), then the facts topics
(publish-facts topics merged with the topics sidecar). A question
counts as no_topic only when no source yields a topic. Explanation
records are never read for topics.

One test per fix, and every test fails on the pristine 0.2.68 tree
and passes on the fixed tree, including the checker-vs-builder
equality test in 4.3, which also needs the Z1 builder fix in
build_template_v1.py (folded into the same 0.2.69 tree).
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


def _load_builder():
    spec = importlib.util.spec_from_file_location(
        "build_template_v1",
        os.path.join(ROOT, "scripts", "build_template_v1.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


def _load_runner():
    spec = importlib.util.spec_from_file_location(
        "run_three_phase",
        os.path.join(ROOT, "scripts", "run_three_phase.py"))
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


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


def _domain_map(rows, unmapped=None):
    """A domain-mapping report dict from (key, domain) rows."""
    report = {"mapped": [{"question_key": key, "domain": domain}
                         for key, domain in rows]}
    if unmapped is not None:
        report["unmapped"] = [{"question_key": key} for key in unmapped]
    return report


LONG_EXPLANATION = "This explanation is long enough to pass the fifty " \
    "character minimum for a Lane A choice type item."
REFS = ["https://example.com/official-guide"]
REGISTRY = {"types": {
    "single_choice": {"publishable": True},
    "multiple_select": {"publishable": True},
    "true_false": {"publishable": True},
    "inline_dropdown": {"publishable": True},
    "image_based_choice": {"publishable": True},
    "simulation_ui": {"publishable": True},
    "long_answer": {"publishable": False},
    "sectioned_delivery": {"publishable": False},
}}
# The registry the runner can see when the vendor file is missing.
EMPTY_REGISTRY = {}


class MappedItemTests(unittest.TestCase):
    """4.1: a mapped item is not no_topic."""

    def test_a_site_domain_resolves_topic(self):
        # A Lane A question with a domain field and no topic
        # field, no facts topics, no sidecar, no domain map flag.
        q = _question("SYN-100-q001", choices=["A", "B"],
                      explanation=LONG_EXPLANATION, references=REFS)
        out = ready.check_item(q, _facts(), REGISTRY)
        self.assertNotIn("no_topic", out["reasons"])
        self.assertEqual(out["topic_source"], "site_domain")

    def test_b_domain_map_only_resolves_topic(self):
        # The domain comes only from a --domain-map file: the
        # question has neither a topic nor a domain field.
        q = _question("SYN-100-q001", choices=["A", "B"],
                      explanation=LONG_EXPLANATION, references=REFS,
                      domain=None)
        domain_map = ready._normalize_domain_map(_domain_map(
            [("SYN-100-q001", "Domain A")]))
        out = ready.check_item(q, _facts(), REGISTRY, domain_map)
        self.assertNotIn("no_topic", out["reasons"])
        self.assertEqual(out["topic_source"], "domain_map")

    def test_c_facts_topic_still_resolves_topic(self):
        # The topic comes only from the facts topics / sidecar
        # (today's behavior): it still works, and the source is
        # recorded as facts_topics.
        q = _question("SYN-100-q001", choices=["A", "B"],
                      explanation=LONG_EXPLANATION, references=REFS,
                      domain=None)
        facts = _facts(topics={"SYN-100-q001": "Topic One"})
        out = ready.check_item(q, facts, REGISTRY)
        self.assertNotIn("no_topic", out["reasons"])
        self.assertEqual(out["topic_source"], "facts_topics")

    def test_d_lane_b_mapped_item_loses_topic_draft_need(self):
        # A Lane B item with a mapped domain no longer lists
        # topic as a draft need. It keeps reviewer.
        q = _question("SYN-100-q001", typ="image_based_choice",
                      choices=["A", "B"], domain="Domain A")
        facts = _facts(reviewer=None)
        out = ready.check_item(q, facts, REGISTRY)
        self.assertEqual(out["status"], "draft")
        self.assertNotIn("topic", out["draft_needs"])
        self.assertIn("reviewer", out["draft_needs"])


class NoTopicAnywhereTests(unittest.TestCase):
    """4.2: an item with no topic in any source still is no_topic."""

    def test_a_no_source_at_all_is_no_topic(self):
        q = _question("SYN-100-q001", choices=["A", "B"],
                      explanation=LONG_EXPLANATION, references=REFS,
                      domain=None)
        out = ready.check_item(q, _facts(), REGISTRY)
        self.assertIn("no_topic", out["reasons"])
        self.assertEqual(out["status"], "held")
        self.assertEqual(out["topic_source"], "none")

    def test_b_empty_or_whitespace_domain_still_counts(self):
        for domain in ("", "   "):
            q = _question("SYN-100-q001", choices=["A", "B"],
                          explanation=LONG_EXPLANATION, references=REFS,
                          domain=domain)
            out = ready.check_item(q, _facts(), REGISTRY)
            self.assertIn("no_topic", out["reasons"], repr(domain))
            self.assertEqual(out["topic_source"], "none")

    def test_c_empty_map_row_domain_still_counts(self):
        q = _question("SYN-100-q001", choices=["A", "B"],
                      explanation=LONG_EXPLANATION, references=REFS,
                      domain=None)
        domain_map = ready._normalize_domain_map(_domain_map(
            [("SYN-100-q001", "   ")]))
        out = ready.check_item(q, _facts(), REGISTRY, domain_map)
        self.assertIn("no_topic", out["reasons"])
        self.assertEqual(out["topic_source"], "none")

    def test_d_unmapped_list_question_still_counts(self):
        # A question on the map's unmapped list has no mapped
        # domain, so it counts as no_topic when it has no domain
        # anywhere else.
        q = _question("SYN-100-q001", choices=["A", "B"],
                      explanation=LONG_EXPLANATION, references=REFS,
                      domain=None)
        domain_map = ready._normalize_domain_map(_domain_map(
            [], unmapped=["SYN-100-q001"]))
        out = ready.check_item(q, _facts(), REGISTRY, domain_map)
        self.assertIn("no_topic", out["reasons"])
        self.assertEqual(out["topic_source"], "none")

    def test_e_exam_check_5_fails_and_names_the_key(self):
        q1 = _question("SYN-100-q001", choices=["A", "B"],
                       explanation=LONG_EXPLANATION, references=REFS,
                       domain=None)
        q2 = _question("SYN-100-q002", choices=["A", "B"],
                       explanation=LONG_EXPLANATION, references=REFS)
        v2 = {"exam": {"exam_code": "SYN-100"}, "questions": [q1, q2]}
        checks = ready.check_exam(v2, _facts(), [q1, q2])
        row = [c for c in checks if c["check"] == "topics"][0]
        self.assertFalse(row["pass"])
        self.assertIn("SYN-100-q001", row["detail"])
        self.assertNotIn("SYN-100-q002", row["detail"])

    def test_f_exam_check_5_passes_when_all_resolve(self):
        q1 = _question("SYN-100-q001", choices=["A", "B"],
                       explanation=LONG_EXPLANATION, references=REFS,
                       domain=None)
        q2 = _question("SYN-100-q002", choices=["A", "B"],
                       explanation=LONG_EXPLANATION, references=REFS)
        v2 = {"exam": {"exam_code": "SYN-100"}, "questions": [q1, q2]}
        domain_map = ready._normalize_domain_map(_domain_map(
            [("SYN-100-q001", "Domain A")]))
        checks = ready.check_exam(v2, _facts(), [q1, q2], domain_map)
        row = [c for c in checks if c["check"] == "topics"][0]
        self.assertTrue(row["pass"], row)
        self.assertEqual(row["detail"], "every question has a topic")


class PrecedenceTests(unittest.TestCase):
    """4.4: first non-empty string wins, in the Y2 order."""

    def test_a_site_topic_wins_over_all(self):
        q = _question("SYN-100-q001", choices=["A", "B"],
                      explanation=LONG_EXPLANATION, references=REFS,
                      domain="Domain B", topic="Site Topic")
        domain_map = ready._normalize_domain_map(_domain_map(
            [("SYN-100-q001", "Map Domain")]))
        facts = _facts(topics={"SYN-100-q001": "Facts Topic"})
        topic, source = ready._resolve_topic(q, facts, domain_map)
        self.assertEqual(topic, "Site Topic")
        self.assertEqual(source, "site_topic")

    def test_b_site_domain_wins_over_map(self):
        # Site domain and map disagree: the site domain wins, and
        # the disagreement is visible in the report as a warning.
        q = _question("SYN-100-q001", choices=["A", "B"],
                      explanation=LONG_EXPLANATION, references=REFS,
                      domain="Domain A")
        domain_map = ready._normalize_domain_map(_domain_map(
            [("SYN-100-q001", "Domain B")]))
        topic, source = ready._resolve_topic(q, _facts(), domain_map)
        self.assertEqual(topic, "Domain A")
        self.assertEqual(source, "site_domain")
        v2 = {"exam": {"exam_code": "SYN-100"}, "questions": [q]}
        report = ready.build_report(v2, _facts(), REGISTRY,
                                    domain_map=domain_map)
        self.assertEqual(report["topic_warnings"],
                         [{"question_key": "SYN-100-q001",
                           "site_domain": "Domain A",
                           "map_domain": "Domain B"}])

    def test_c_map_wins_over_sidecar(self):
        # Site domain absent, map and sidecar disagree: the map
        # wins. This is the Z5 rule: the topic is the mapped
        # domain.
        q = _question("SYN-100-q001", choices=["A", "B"],
                      explanation=LONG_EXPLANATION, references=REFS,
                      domain=None)
        domain_map = ready._normalize_domain_map(_domain_map(
            [("SYN-100-q001", "Domain A")]))
        facts = _facts(topics={"SYN-100-q001": "Sidecar Topic"})
        topic, source = ready._resolve_topic(q, facts, domain_map)
        self.assertEqual(topic, "Domain A")
        self.assertEqual(source, "domain_map")

    def test_d_sidecar_equal_to_domain_resolves_from_site(self):
        # The Run H shape for the 4 owner items: the sidecar
        # topic equals the mapped domain, so the topic comes from
        # the site domain field.
        q = _question("SYN-100-q001", choices=["A", "B"],
                      explanation=LONG_EXPLANATION, references=REFS,
                      domain="Domain A")
        facts = _facts(topics={"SYN-100-q001": "Domain A"})
        topic, source = ready._resolve_topic(q, facts)
        self.assertEqual(topic, "Domain A")
        self.assertEqual(source, "site_domain")

    def test_e_whitespace_site_topic_falls_through_to_domain(self):
        q = _question("SYN-100-q001", choices=["A", "B"],
                      explanation=LONG_EXPLANATION, references=REFS,
                      domain="Domain A", topic="   ")
        topic, source = ready._resolve_topic(q, _facts())
        self.assertEqual(topic, "Domain A")
        self.assertEqual(source, "site_domain")

    def test_f_bare_key_map_row_matches_full_key(self):
        # A map row keyed by the bare key matches a full-key
        # question, the same rule the sidecars use.
        q = _question("SYN-100-q001", choices=["A", "B"],
                      explanation=LONG_EXPLANATION, references=REFS,
                      domain=None)
        domain_map = ready._normalize_domain_map(_domain_map(
            [("q001", "Domain A")]))
        topic, source = ready._resolve_topic(q, _facts(), domain_map)
        self.assertEqual(topic, "Domain A")
        self.assertEqual(source, "domain_map")


class DomainMapLoadTests(unittest.TestCase):
    """The --domain-map loader: shape, bare keys, bad input."""

    def test_malformed_map_raises(self):
        for bad in (["not", "an", "object"],
                    {"mapped": "not a list"},
                    {"unmapped": []}):
            with self.assertRaises(ValueError, msg=repr(bad)):
                ready._normalize_domain_map(bad)

    def test_rows_without_usable_domain_are_dropped(self):
        domain_map = ready._normalize_domain_map(_domain_map(
            [("SYN-100-q001", "Domain A"),
             ("SYN-100-q002", ""),
             ("SYN-100-q003", "   "),
             ("", "Domain A"),
             (None, "Domain A")]))
        self.assertEqual(domain_map,
                         {"SYN-100-q001": "Domain A",
                          "q001": "Domain A"})


class CliTests(unittest.TestCase):
    """4.5: --domain-map on the command line."""

    def _write(self, tmp, name, data):
        path = os.path.join(tmp, name)
        with open(path, "w", encoding="utf-8") as fh:
            json.dump(data, fh)
        return path

    def _run_cli(self, tmp, v2, facts, extra):
        v2path = self._write(tmp, "v2.json", v2)
        factspath = self._write(tmp, "facts.json", facts)
        regpath = self._write(tmp, "reg.json", REGISTRY)
        reportpath = os.path.join(tmp, "report.json")
        code = ready.main([v2path, "--facts", factspath,
                           "--registry", regpath,
                           "--report", reportpath] + extra)
        report = None
        if os.path.isfile(reportpath):
            report = json.load(open(reportpath, encoding="utf-8"))
        return code, report

    def test_a_domain_map_flag_is_read(self):
        with tempfile.TemporaryDirectory() as tmp:
            mappath = self._write(tmp, "domain-mapping.json",
                                  _domain_map(
                                      [("SYN-100-q001", "Domain A")]))
            q = _question("SYN-100-q001", choices=["A", "B"],
                          explanation=LONG_EXPLANATION, references=REFS,
                          domain=None)
            v2 = {"exam": {"exam_code": "SYN-100"}, "questions": [q]}
            code, report = self._run_cli(tmp, v2, _facts(),
                                         ["--domain-map", mappath])
            self.assertEqual(code, 0)
            self.assertTrue(report["domain_map"]["consulted"])
            self.assertEqual(report["domain_map"]["path"], mappath)
            self.assertNotIn("no_topic",
                             report["items"][0]["reasons"])
            self.assertEqual(report["items"][0]["topic_source"],
                             "domain_map")

    def test_b_missing_map_file_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            q = _question("SYN-100-q001", choices=["A", "B"],
                          explanation=LONG_EXPLANATION, references=REFS,
                          domain=None)
            v2 = {"exam": {"exam_code": "SYN-100"}, "questions": [q]}
            code, report = self._run_cli(
                tmp, v2, _facts(),
                ["--domain-map", os.path.join(tmp, "no-such.json")])
            self.assertEqual(code, 1)
            self.assertIsNone(report)

    def test_c_malformed_map_file_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            badpath = os.path.join(tmp, "bad.json")
            with open(badpath, "w", encoding="utf-8") as fh:
                fh.write('{"mapped": "not a list"}')
            q = _question("SYN-100-q001", choices=["A", "B"],
                          explanation=LONG_EXPLANATION, references=REFS,
                          domain=None)
            v2 = {"exam": {"exam_code": "SYN-100"}, "questions": [q]}
            code, report = self._run_cli(tmp, v2, _facts(),
                                         ["--domain-map", badpath])
            self.assertEqual(code, 1)
            self.assertIsNone(report)

    def test_d_omitted_map_is_not_an_error_and_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            q = _question("SYN-100-q001", choices=["A", "B"],
                          explanation=LONG_EXPLANATION, references=REFS,
                          domain="Domain A")
            v2 = {"exam": {"exam_code": "SYN-100"}, "questions": [q]}
            code, report = self._run_cli(tmp, v2, _facts(), [])
            self.assertEqual(code, 0)
            self.assertFalse(report["domain_map"]["consulted"])
            self.assertIsNone(report["domain_map"]["path"])
            self.assertIn("not consulted",
                          report["domain_map"]["note"])
            # The site domain still resolves the topic.
            self.assertNotIn("no_topic",
                             report["items"][0]["reasons"])
            self.assertEqual(report["items"][0]["topic_source"],
                             "site_domain")


class RunnerTests(unittest.TestCase):
    """4.5: run_three_phase.py passes --domain-map when it exists."""

    def test_flag_present_when_map_exists(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = os.path.join(tmp, "domain-mapping.json")
            with open(path, "w", encoding="utf-8") as fh:
                json.dump(_domain_map([]), fh)
            mod = _load_runner()
            self.assertEqual(mod._publish_ready_domain_map(path),
                             ["--domain-map", path])

    def test_flag_omitted_when_map_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            mod = _load_runner()
            self.assertEqual(
                mod._publish_ready_domain_map(
                    os.path.join(tmp, "domain-mapping.json")), [])


PERF_DOMAIN = "Performance-tuning, Optimization, and Upgrades"
ADMIN_DOMAIN = "Administrative and Operational Tasks"


class CheckerBuilderEqualityTests(unittest.TestCase):
    """4.3: the checker topic equals the Template v1 topic key.

    This is the joint acceptance test for Z5: it needs the Z1
    builder fix as well as the Y2 checker fix. On the folded
    0.2.69 tree both are present, so the q110-shaped question
    takes its topic from the mapped domain on both sides.
    """

    def _site_and_records(self):
        q1 = _question("SYN-100-q001", choices=["A", "B"],
                       explanation=LONG_EXPLANATION, references=REFS,
                       domain="Domain A")
        # q110 shape: site domain is the mapped domain, but the
        # explanation record carries a different topic.
        q2 = _question("SYN-100-q002", choices=["A", "B"],
                       explanation=LONG_EXPLANATION, references=REFS,
                       domain=PERF_DOMAIN)
        site = {"exam": {"exam_code": "SYN-100"},
                "questions": [q1, q2]}
        record = lambda topic: {
            "question_key": "SYN-100-q001",
            "topic": topic, "difficulty": "easy",
            "explanation": LONG_EXPLANATION,
            "rationales": {
                "A": "This rationale is long enough to pass.",
                "B": "This rationale is long enough to pass."},
        }
        r1 = record("Domain A")
        r2 = record(ADMIN_DOMAIN)
        r2["question_key"] = "SYN-100-q002"
        explanations = {"SYN-100-q001": r1, "SYN-100-q002": r2}
        references = {
            "SYN-100-q001": [{"url": "https://example.com/guide",
                              "verified_at": "2026-12-05",
                              "title": "Synthetic Guide"}],
            "SYN-100-q002": [{"url": "https://example.com/guide",
                              "verified_at": "2026-12-05",
                              "title": "Synthetic Guide"}],
        }
        # 0.2.69 builder contract: object headers, not strings.
        metadata = {
            "vendor": {"slug": "syn", "name": "Synthetic Vendor"},
            "certification": {"name": "Synthetic Certification",
                              "code": "SYN-100",
                              "level": "professional"},
            "exam": {"code": "SYN-100", "name": "Synthetic Exam",
                     "slug": "syn-100"},
            "version": {"version_code": "REV. 1/2026",
                        "effective_date": "2026-01-15"},
        }
        return site, explanations, references, metadata

    def test_checker_topic_equals_builder_topic_and_section(self):
        site, explanations, references, metadata = \
            self._site_and_records()
        builder = _load_builder()
        domain_map = _domain_map(
            [("SYN-100-q001", "Domain A"),
             ("SYN-100-q002", PERF_DOMAIN)])
        # Synthetic weights: this test is about topic equality,
        # not weights, and the builder blocks without a weight
        # for every domain (ORDER-022 Z1).
        template, report = builder.build_template_v1(
            site, explanations, references, metadata,
            domain_map=domain_map,
            weights={"Domain A": 50, PERF_DOMAIN: 50})
        self.assertIsNotNone(template, report)
        self.assertEqual(report["status"], "built")
        facts = _facts(domains=["Domain A", PERF_DOMAIN])
        checker_map = ready._normalize_domain_map(domain_map)
        section_by_topic = {}
        for section in template["sections"]:
            for topic in section["topics"]:
                section_by_topic[topic["key"]] = section["name"]
        built = {q["key"]: q["topic"]
                 for q in template["questions"]}
        self.assertEqual(len(built), 2)
        for q in site["questions"]:
            key = q["question_key"]
            checker_topic, _source = ready._resolve_topic(
                q, facts, checker_map)
            builder_topic = built[key]
            self.assertEqual(checker_topic, builder_topic, key)
            self.assertEqual(checker_topic,
                             section_by_topic[builder_topic], key)


if __name__ == "__main__":
    unittest.main()
