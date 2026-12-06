#!/usr/bin/env python3
"""Tests for scripts/check_publish_ready.py (build step 0b).

Synthetic fixtures only. No real exam content, no question text, no
answer keys, no site code. Every check has a pass case and a fail case.
"""
import json
import os
import sqlite3
import sys
import tempfile
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import check_publish_ready as ready


def _question(key, typ="single_choice", choices=None, status="owner_key",
              explanation=None, references=None, domain="Domain A",
              topic=None, media=None, interaction=None):
    learner = {"stem": "What is the capital?"}
    if choices is not None:
        learner["choices"] = choices
    if media is not None:
        learner["media"] = media
    if interaction is not None:
        learner["interaction"] = interaction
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


REGISTRY = {"types": {
    "single_choice": {"publishable": True},
    "multiple_select": {"publishable": True},
    "true_false": {"publishable": True},
    "inline_dropdown": {"publishable": True},
    "simulation_ui": {"publishable": True},
    "long_answer": {"publishable": False},
    "sectioned_delivery": {"publishable": False},
}}

LONG_EXPLANATION = "This explanation is long enough to pass the fifty " \
    "character minimum for a Lane A choice type item."
REFS = ["https://example.com/official-guide"]


class ItemCheckTests(unittest.TestCase):
    def test_lane_a_ready_when_every_check_passes(self):
        q = _question("SYN-100-q001", choices=["A", "B", "C"],
                      explanation=LONG_EXPLANATION, references=REFS)
        facts = _facts(topics={"SYN-100-q001": "Topic One"})
        out = ready.check_item(q, facts, REGISTRY)
        self.assertEqual(out["status"], "ready")
        self.assertEqual(out["reasons"], [])

    def test_lane_b_is_draft_not_held(self):
        # ORDER-022 Y2: under the Y2 rule a domain field counts as a
        # topic, so this no-topic fixture must carry no domain.
        q = _question("SYN-100-q002", typ="inline_dropdown",
                      choices=["A", "B"], domain=None)
        out = ready.check_item(q, _facts(), REGISTRY)
        self.assertEqual(out["status"], "draft")
        self.assertEqual(out["reasons"], [])
        self.assertIn("topic", out["draft_needs"])
        self.assertIn("explanation", out["draft_needs"])

    def test_long_answer_held(self):
        q = _question("SYN-100-q003", typ="long_answer")
        out = ready.check_item(q, _facts(), REGISTRY)
        self.assertEqual(out["status"], "held")
        self.assertIn("long_answer_not_publishable", out["reasons"])

    def test_delivery_mode_held(self):
        q = _question("SYN-100-q004", typ="sectioned_delivery")
        out = ready.check_item(q, _facts(), REGISTRY)
        self.assertEqual(out["status"], "held")
        self.assertIn("delivery_mode_held", out["reasons"])

    def test_unknown_type_held(self):
        q = _question("SYN-100-q005", typ="made_up_type")
        out = ready.check_item(q, _facts(), REGISTRY)
        self.assertEqual(out["status"], "held")
        self.assertIn("unknown_type", out["reasons"])

    def test_answer_not_found_held(self):
        q = _question("SYN-100-q006", status="answer_not_found")
        out = ready.check_item(q, _facts(), REGISTRY)
        self.assertEqual(out["status"], "held")
        self.assertIn("answer_not_found", out["reasons"])

    def test_html_guard_holds_and_never_edits(self):
        q = _question("SYN-100-q007")
        q["learner"]["stem"] = "Which tag is <div> correct?"
        out = ready.check_item(q, _facts(), REGISTRY)
        self.assertEqual(out["status"], "held")
        self.assertIn("html_guard", out["reasons"])
        # The text is not edited by the check.
        self.assertEqual(q["learner"]["stem"],
                         "Which tag is <div> correct?")

    def test_html_guard_triggers_on_letter_bang_slash_question(self):
        for text in ("a <b tag", "a <! comment", "a </p> tag",
                     "a <? xml"):
            q = _question("SYN-100-q008")
            q["learner"]["stem"] = text
            out = ready.check_item(q, _facts(), REGISTRY)
            self.assertIn("html_guard", out["reasons"], text)
        # A less-than sign followed by a space or a digit is not a guard.
        q = _question("SYN-100-q009")
        q["learner"]["stem"] = "Is 3 < 4 true?"
        out = ready.check_item(q, _facts(), REGISTRY)
        self.assertNotIn("html_guard", out["reasons"])

    def test_choice_type_with_fewer_than_two_choices_held(self):
        q = _question("SYN-100-q010", choices=["A"])
        out = ready.check_item(q, _facts(), REGISTRY)
        self.assertIn("no_option_rows", out["reasons"])

    def test_lane_a_without_topic_held(self):
        # ORDER-022 Y2: under the Y2 rule a domain field counts as a
        # topic, so this no-topic fixture must carry no domain.
        q = _question("SYN-100-q011", choices=["A", "B"],
                      explanation=LONG_EXPLANATION, references=REFS,
                      domain=None)
        out = ready.check_item(q, _facts(), REGISTRY)
        self.assertIn("no_topic", out["reasons"])

    def test_lane_a_without_explanation_held(self):
        q = _question("SYN-100-q012", choices=["A", "B"], references=REFS)
        facts = _facts(topics={"SYN-100-q012": "Topic One"})
        out = ready.check_item(q, facts, REGISTRY)
        self.assertIn("no_explanation", out["reasons"])

    def test_lane_a_short_explanation_held(self):
        q = _question("SYN-100-q013", choices=["A", "B"],
                      explanation="Too short.", references=REFS)
        facts = _facts(topics={"SYN-100-q013": "Topic One"})
        out = ready.check_item(q, facts, REGISTRY)
        self.assertIn("short_explanation", out["reasons"])

    def test_lane_a_without_references_held(self):
        q = _question("SYN-100-q014", choices=["A", "B"],
                      explanation=LONG_EXPLANATION)
        facts = _facts(topics={"SYN-100-q014": "Topic One"})
        out = ready.check_item(q, facts, REGISTRY)
        self.assertIn("no_references", out["reasons"])

    def test_reference_on_bad_domain_held(self):
        q = _question("SYN-100-q015", choices=["A", "B"],
                      explanation=LONG_EXPLANATION,
                      references=["https://vendor.example/guide"])
        facts = _facts(topics={"SYN-100-q015": "Topic One"})
        out = ready.check_item(q, facts, REGISTRY)
        self.assertIn("ref_domain", out["reasons"])

    def test_reference_without_https_held(self):
        q = _question("SYN-100-q016", choices=["A", "B"],
                      explanation=LONG_EXPLANATION,
                      references=["http://example.com/guide"])
        facts = _facts(topics={"SYN-100-q016": "Topic One"})
        out = ready.check_item(q, facts, REGISTRY)
        self.assertIn("ref_domain", out["reasons"])

    def test_lane_a_without_reviewer_held(self):
        q = _question("SYN-100-q017", choices=["A", "B"],
                      explanation=LONG_EXPLANATION, references=REFS)
        facts = _facts(topics={"SYN-100-q017": "Topic One"},
                       reviewer=None)
        out = ready.check_item(q, facts, REGISTRY)
        self.assertIn("no_reviewer", out["reasons"])

    def test_reviewer_graded_without_rubric_held(self):
        q = _question("SYN-100-q018", typ="simulation_ui")
        out = ready.check_item(q, _facts(), REGISTRY)
        self.assertIn("no_rubric", out["reasons"])

    def test_reviewer_graded_with_rubric_not_held_for_rubric(self):
        q = _question("SYN-100-q019", typ="simulation_ui")
        facts = _facts(rubrics={"simulation_ui": "Rubric text"})
        out = ready.check_item(q, facts, REGISTRY)
        self.assertNotIn("no_rubric", out["reasons"])


class ExamCheckTests(unittest.TestCase):
    def _v2(self, questions):
        return {"exam": {"vendor": "Vendor", "certification": "SYN-100",
                         "exam_code": "SYN-100", "name": "SYN-100"},
                "questions": questions}

    def test_all_exam_checks_pass(self):
        q = _question("SYN-100-q001", choices=["A", "B"],
                      explanation=LONG_EXPLANATION, references=REFS)
        facts = _facts(topics={"SYN-100-q001": "Topic One"})
        checks = ready.check_exam(self._v2([q]), facts, [q])
        self.assertTrue(all(c["pass"] for c in checks), checks)
        self.assertEqual(len(checks), 10)

    def test_exam_not_found_fails(self):
        checks = ready.check_exam(self._v2([]), _facts(exam_exists=False), [])
        self.assertFalse([c for c in checks if c["check"] == "exam_exists"][0]["pass"])

    def test_duration_missing_or_not_official_fails(self):
        for facts in (_facts(duration_minutes=None),
                      _facts(duration_source="unknown"),
                      _facts(duration_minutes=0)):
            checks = ready.check_exam(self._v2([]), facts, [])
            self.assertFalse([c for c in checks if c["check"] == "duration_minutes"][0]["pass"])

    def test_question_count_missing_fails(self):
        checks = ready.check_exam(self._v2([]),
                                  _facts(question_count_official=None), [])
        self.assertFalse([c for c in checks if c["check"] == "question_count"][0]["pass"])

    def test_domain_mismatch_fails(self):
        q = _question("SYN-100-q001", domain="No Such Domain")
        checks = ready.check_exam(self._v2([q]), _facts(), [q])
        row = [c for c in checks if c["check"] == "domains_match"][0]
        self.assertFalse(row["pass"])
        self.assertIn("No Such Domain", row["detail"])

    def test_topics_missing_fails(self):
        # ORDER-022 Y2: under the Y2 rule a domain field counts as a
        # topic, so this no-topic fixture must carry no domain.
        q = _question("SYN-100-q001", domain=None)
        checks = ready.check_exam(self._v2([q]), _facts(), [q])
        self.assertFalse([c for c in checks if c["check"] == "topics"][0]["pass"])

    def test_passing_percent_not_70_fails(self):
        checks = ready.check_exam(self._v2([]), _facts(passing_percent=80), [])
        row = [c for c in checks if c["check"] == "passing_percent"][0]
        self.assertFalse(row["pass"])

    def test_exam_v2_off_fails(self):
        checks = ready.check_exam(self._v2([]), _facts(exam_v2=False), [])
        self.assertFalse([c for c in checks if c["check"] == "exam_v2"][0]["pass"])

    def test_practice_mode_off_fails(self):
        checks = ready.check_exam(self._v2([]), _facts(practice_mode_v2=False), [])
        self.assertFalse([c for c in checks if c["check"] == "practice_mode"][0]["pass"])

    def test_testlet_group_without_group_fails(self):
        q = _question("SYN-100-q001", typ="inline_dropdown")
        q["type"] = "testlet"
        q["learner"]["interaction"] = {"child_type": "single_choice"}
        checks = ready.check_exam(self._v2([q]), _facts(), [q])
        self.assertFalse([c for c in checks if c["check"] == "testlet_groups"][0]["pass"])

    def test_testlet_group_with_different_blocks_fails(self):
        q1 = _question("SYN-100-q001", typ="testlet")
        q1["learner"]["interaction"] = {"child_type": "single_choice",
                                        "testlet_group": "G1"}
        q1["learner"]["content_blocks"] = [{"type": "table", "rows": 1}]
        q2 = _question("SYN-100-q002", typ="testlet")
        q2["learner"]["interaction"] = {"child_type": "single_choice",
                                        "testlet_group": "G1"}
        q2["learner"]["content_blocks"] = [{"type": "table", "rows": 2}]
        checks = ready.check_exam(self._v2([q1, q2]), _facts(), [q1, q2])
        self.assertFalse([c for c in checks if c["check"] == "testlet_groups"][0]["pass"])

    def test_testlet_group_valid_passes(self):
        blocks = [{"type": "table", "rows": 1}]
        q1 = _question("SYN-100-q001", typ="testlet")
        q1["learner"]["interaction"] = {"child_type": "single_choice",
                                        "testlet_group": "G1"}
        q1["learner"]["content_blocks"] = blocks
        q2 = _question("SYN-100-q002", typ="testlet")
        q2["learner"]["interaction"] = {"child_type": "multiple_select",
                                        "testlet_group": "G1"}
        q2["learner"]["content_blocks"] = blocks
        checks = ready.check_exam(self._v2([q1, q2]), _facts(), [q1, q2])
        self.assertTrue([c for c in checks if c["check"] == "testlet_groups"][0]["pass"])

    def test_media_without_alt_fails(self):
        q = _question("SYN-100-q001", media=[{"url": "https://example.com/i.png",
                                              "alt": ""}])
        checks = ready.check_exam(self._v2([q]), _facts(), [q])
        self.assertFalse([c for c in checks if c["check"] == "media_alt"][0]["pass"])

    def test_media_with_alt_passes(self):
        q = _question("SYN-100-q001", media=[{"url": "https://example.com/i.png",
                                              "alt": "A diagram"}])
        checks = ready.check_exam(self._v2([q]), _facts(), [q])
        self.assertTrue([c for c in checks if c["check"] == "media_alt"][0]["pass"])


class VerdictTests(unittest.TestCase):
    def test_verdict_never_ready_while_site_defect_open(self):
        q = _question("SYN-100-q001", choices=["A", "B"],
                      explanation=LONG_EXPLANATION, references=REFS)
        facts = _facts(topics={"SYN-100-q001": "Topic One"},
                       blocked_by_site=["EXAM-001"])
        v2 = {"exam": {"exam_code": "SYN-100"}, "questions": [q]}
        report = ready.build_report(v2, facts, REGISTRY)
        self.assertFalse(report["verdict"]["publish_ready"])
        self.assertFalse(report["verdict"]["practice_ready"])
        self.assertIn("EXAM-001", report["verdict"]["blocked_by_site"])

    def test_verdict_never_ready_while_exam_v2_off(self):
        q = _question("SYN-100-q001", choices=["A", "B"],
                      explanation=LONG_EXPLANATION, references=REFS)
        facts = _facts(topics={"SYN-100-q001": "Topic One"},
                       blocked_by_site=[], exam_v2=False)
        v2 = {"exam": {"exam_code": "SYN-100"}, "questions": [q]}
        report = ready.build_report(v2, facts, REGISTRY)
        self.assertFalse(report["verdict"]["publish_ready"])
        self.assertIn("exam_v2_off", report["verdict"]["blocked_by_site"])

    def test_verdict_ready_when_nothing_blocks(self):
        q = _question("SYN-100-q001", choices=["A", "B"],
                      explanation=LONG_EXPLANATION, references=REFS)
        facts = _facts(topics={"SYN-100-q001": "Topic One"},
                       blocked_by_site=[])
        v2 = {"exam": {"exam_code": "SYN-100"}, "questions": [q]}
        report = ready.build_report(v2, facts, REGISTRY)
        self.assertTrue(report["verdict"]["publish_ready"])
        self.assertEqual(report["counts"], {"items": 1, "ready": 1,
                                            "draft": 0, "held": 0,
                                            "held_by_reason": {},
                                            # ORDER-027 t436u: the
                                            # counts also carry the
                                            # flagged ready items.
                                            "ready_with_flag": 0,
                                            "flagged_by_reason": {}})

    def test_counts_by_held_reason(self):
        # ORDER-022 Y2: under the Y2 rule a domain field counts as a
        # topic, so q1 (the no-topic case here) must carry no domain.
        q1 = _question("SYN-100-q001", status="answer_not_found",
                       domain=None)
        q2 = _question("SYN-100-q002", typ="long_answer")
        q3 = _question("SYN-100-q003", typ="inline_dropdown")
        v2 = {"exam": {"exam_code": "SYN-100"},
              "questions": [q1, q2, q3]}
        report = ready.build_report(v2, _facts(), REGISTRY)
        self.assertEqual(report["counts"]["held"], 2)
        self.assertEqual(report["counts"]["draft"], 1)
        # q1 is a Lane A choice type with no choices, no topic, no
        # explanation and no references, so it carries all four reasons
        # plus answer_not_found. q2 is long_answer. q3 is Lane B draft.
        self.assertEqual(report["counts"]["held_by_reason"],
                         {"answer_not_found": 1,
                          "long_answer_not_publishable": 1,
                          "no_explanation": 1,
                          "no_option_rows": 1,
                          "no_references": 1,
                          "no_topic": 1})


class SqliteTests(unittest.TestCase):
    def test_sqlite_cross_check_matches(self):
        q = _question("SYN-100-q001")
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "sandbox.sqlite")
            conn = sqlite3.connect(db)
            conn.execute("CREATE TABLE questions (question_key TEXT)")
            conn.execute("INSERT INTO questions VALUES (?)",
                         ("SYN-100-q001",))
            conn.commit()
            conn.close()
            out = ready.check_sqlite(db, [q])
            self.assertTrue(out["checked"])
            self.assertTrue(out["pass"])

    def test_sqlite_cross_check_mismatch(self):
        q = _question("SYN-100-q001")
        with tempfile.TemporaryDirectory() as tmp:
            db = os.path.join(tmp, "sandbox.sqlite")
            conn = sqlite3.connect(db)
            conn.execute("CREATE TABLE questions (question_key TEXT)")
            conn.execute("INSERT INTO questions VALUES (?)",
                         ("SYN-100-q999",))
            conn.commit()
            conn.close()
            out = ready.check_sqlite(db, [q])
            self.assertTrue(out["checked"])
            self.assertFalse(out["pass"])
            self.assertIn("SYN-100-q001", out["detail"])

    def test_sqlite_skipped_when_no_db(self):
        out = ready.check_sqlite(None, [])
        self.assertFalse(out["checked"])


class CliTests(unittest.TestCase):
    def test_cli_writes_report(self):
        q = _question("SYN-100-q001", choices=["A", "B"],
                      explanation=LONG_EXPLANATION, references=REFS)
        v2 = {"exam": {"exam_code": "SYN-100"}, "questions": [q]}
        facts = _facts(topics={"SYN-100-q001": "Topic One"},
                       blocked_by_site=[])
        with tempfile.TemporaryDirectory() as tmp:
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
                               "--report", reportpath])
            self.assertEqual(code, 0)
            report = json.load(open(reportpath))
            self.assertEqual(report["exam_code"], "SYN-100")
            self.assertTrue(report["verdict"]["publish_ready"])

    def test_cli_bad_file_returns_1(self):
        code = ready.main(["/no/such/file.json", "--facts", "/no/such.json"])
        self.assertEqual(code, 1)


if __name__ == "__main__":
    unittest.main()
