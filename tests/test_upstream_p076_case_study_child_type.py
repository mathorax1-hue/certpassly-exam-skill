"""Tests for upstream patch v1.3.1-p076-case-study-child-type.

The site type schema for case_study_group requires learner.interaction
with child_type, but build_learner never populated interaction for this
type, so every case_study_group export failed the type gate (AIGP
rerun run #95 47699433499 on skill 0.2.80: 39 split case-study
questions held at validate_site, each "$.questions[N].learner:
'interaction' is a required property"). p076 sets
interaction.child_type to 'single_choice' for case_study_group items.
The value is derived from the type rule, which pins
answer_letter_count == 1 with options, so the wrapped child question
is always a single-choice question, the same as scenario_standalone
(p028). All fixtures are synthetic; no real exam text is used.

Skipped unless a patched upstream checkout is available
(CERTPASSLY_UPSTREAM or skill/vendor/certpassly-exam-pipeline).
"""
import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "build_technical_export.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "build_technical_export.py").is_file():
        return vend
    return None


def _load_bte():
    up = _upstream_dir()
    if up is None:
        return None
    sys.path.insert(0, str(up / "scripts"))
    import build_technical_export as bte
    return bte


BTE = _load_bte()


def _case_study_item():
    return {"question_key": "ACM-100-q005",
            "stem": "Case Study: A company stores data in Acme Cloud. "
                    "Which storage option fits the retention rule?",
            "options": {"a": "First option", "b": "Second option",
                        "c": "Third option", "d": "Fourth option"},
            "answer_raw": "A",
            "_structure": {"type": "case_study",
                           "case": {"title": "Acme Cloud storage case",
                                    "text": "A company stores data in "
                                            "Acme Cloud."},
                           "question": "Which storage option fits the "
                                       "retention rule?"}}


@unittest.skipUnless(BTE is not None, "needs a patched upstream checkout")
class CaseStudyChildTypeTests(unittest.TestCase):
    def test_case_study_group_emits_child_type(self):
        learner, interaction, err = BTE.build_learner(
            "case_study_group", _case_study_item(), None, None, "ACM-100")
        self.assertIsNone(err)
        self.assertEqual(interaction, {"child_type": "single_choice"})
        self.assertEqual(learner.get("interaction"),
                         {"child_type": "single_choice"})

    def test_case_study_group_keeps_stem_choices_blocks(self):
        learner, interaction, err = BTE.build_learner(
            "case_study_group", _case_study_item(), None, None, "ACM-100")
        self.assertIsNone(err)
        self.assertEqual(len(learner.get("choices") or []), 4)
        blocks = learner.get("content_blocks") or []
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].get("type"), "case_study")

    def test_child_type_matches_schema_pattern(self):
        learner, interaction, err = BTE.build_learner(
            "case_study_group", _case_study_item(), None, None, "ACM-100")
        self.assertIsNone(err)
        child = (learner.get("interaction") or {}).get("child_type")
        self.assertIsInstance(child, str)
        self.assertRegex(child, r"^[a-z_]+$")

    def test_scenario_standalone_still_emits_child_type(self):
        item = {"question_key": "ACM-100-q006",
                "stem": "Scenario: A cluster is misbehaving. "
                        "Which component is failing?",
                "options": {"a": "First component", "b": "Second component",
                            "c": "Third component", "d": "Fourth component"},
                "answer_raw": "A",
                "_structure": {"type": "scenario",
                               "scenario": "A cluster is misbehaving.",
                               "question": "Which component is failing?"}}
        learner, interaction, err = BTE.build_learner(
            "scenario_standalone", item, None, None, "ACM-100")
        self.assertIsNone(err)
        self.assertEqual(interaction, {"child_type": "single_choice"})

    def test_single_choice_unchanged_no_interaction(self):
        item = {"question_key": "ACM-100-q007",
                "stem": "Which option is correct?",
                "options": {"a": "First", "b": "Second"},
                "answer_raw": "A"}
        learner, interaction, err = BTE.build_learner(
            "single_choice", item, None, None, "ACM-100")
        self.assertIsNone(err)
        self.assertEqual(interaction, {})
        self.assertNotIn("interaction", learner)

    def test_site_schema_requires_interaction_child_type(self):
        # Guard: the requirement p076 satisfies is real and comes from
        # the vendored site type file, not from memory.
        up = _upstream_dir()
        schema_path = (up / "reference" / "site-format" / "v2" / "types"
                       / "case_study_group.json")
        self.assertTrue(schema_path.is_file(), "vendored type file missing")
        schema = json.loads(schema_path.read_text(encoding="utf-8"))
        learner_req = schema["properties"]["learner"]["required"]
        self.assertIn("interaction", learner_req)
        inter = schema["properties"]["learner"]["properties"]["interaction"]
        self.assertIn("child_type", inter["required"])
        self.assertEqual(
            inter["properties"]["child_type"]["pattern"], "^[a-z_]+$")


if __name__ == "__main__":
    unittest.main()
