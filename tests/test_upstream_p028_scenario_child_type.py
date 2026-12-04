"""Tests for upstream patch v1.3.1-p028-scenario-child-type.

The site type schema for scenario_standalone requires learner.interaction
with child_type, but build_learner never populated interaction for this
type, so every scenario_standalone export failed the type gate
(KCNA q264: "$.questions[262].learner: 'interaction' is a required
property"). p028 sets interaction.child_type to 'single_choice' for
scenario_standalone items. The value is derived from the type rule,
which pins answer_letter_count == 1 with options, so the wrapped
child question is always a single-choice question. All fixtures are
synthetic; no real exam text is used.

Skipped unless a patched upstream checkout is available
(CERTPASSLY_UPSTREAM or skill/vendor/certpassly-exam-pipeline).
"""
import json
import os
import re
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


def _scenario_item():
    return {"question_key": "qtest",
            "stem": "Scenario: A cluster is misbehaving. Which component is failing?",
            "options": {"a": "First component", "b": "Second component",
                        "c": "Third component", "d": "Fourth component"},
            "answer_raw": "A",
            "_structure": {"type": "scenario",
                           "scenario": "A cluster is misbehaving.",
                           "question": "Which component is failing?"}}


@unittest.skipUnless(BTE is not None, "needs a patched upstream checkout")
class ScenarioChildTypeTests(unittest.TestCase):
    def test_scenario_standalone_emits_child_type(self):
        learner, interaction, err = BTE.build_learner(
            "scenario_standalone", _scenario_item(), None, None, "TEST")
        self.assertIsNone(err)
        self.assertEqual(interaction, {"child_type": "single_choice"})
        self.assertEqual(learner.get("interaction"),
                         {"child_type": "single_choice"})

    def test_scenario_standalone_keeps_stem_choices_blocks(self):
        learner, interaction, err = BTE.build_learner(
            "scenario_standalone", _scenario_item(), None, None, "TEST")
        self.assertIsNone(err)
        self.assertEqual(len(learner.get("choices") or []), 4)
        blocks = learner.get("content_blocks") or []
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].get("type"), "case_study")

    def test_child_type_matches_schema_pattern(self):
        learner, interaction, err = BTE.build_learner(
            "scenario_standalone", _scenario_item(), None, None, "TEST")
        self.assertIsNone(err)
        child = (learner.get("interaction") or {}).get("child_type")
        self.assertIsInstance(child, str)
        self.assertRegex(child, r"^[a-z_]+$")

    def test_single_choice_unchanged_no_interaction(self):
        item = {"question_key": "qtest",
                "stem": "Which option is correct?",
                "options": {"a": "First", "b": "Second"},
                "answer_raw": "A"}
        learner, interaction, err = BTE.build_learner(
            "single_choice", item, None, None, "TEST")
        self.assertIsNone(err)
        self.assertEqual(interaction, {})
        self.assertNotIn("interaction", learner)

    def test_ordering_interaction_untouched(self):
        item = {"question_key": "qtest",
                "stem": "Order the steps.",
                "_structure": {"type": "ordering",
                               "items": ["First step", "Second step"]}}
        learner, interaction, err = BTE.build_learner(
            "ordering", item, None, None, "TEST")
        self.assertIsNone(err)
        self.assertIn("ordering", interaction)
        self.assertNotIn("child_type", interaction)

    def test_site_schema_requires_interaction_child_type(self):
        # Guard: the requirement p028 satisfies is real and comes from
        # the vendored site type file, not from memory.
        up = _upstream_dir()
        schema_path = (up / "reference" / "site-format" / "v2" / "types"
                       / "scenario_standalone.json")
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
