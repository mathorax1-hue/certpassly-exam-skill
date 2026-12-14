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


def _load(name):
    up = _upstream_dir()
    if up is None:
        return None
    sys.path.insert(0, str(up / "scripts"))
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        name, up / "scripts" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


FID = _load("fidelity") if BTE is not None else None
VAL = _load("validate_question_v2") if BTE is not None else None
FID_CFG = FID.load_fidelity_config() if FID is not None else None


def _export(item):
    item = BTE.with_structure(dict(item))
    return BTE.export_one(item, None, {}, "ACM-100", "Format examples",
                          40.0, fid_cfg=FID_CFG)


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


    def test_supported_child_exports_with_group_link_and_passes_validation(self):
        # t60u P1-4: a supported child (one valid choice index, case
        # block present) keeps its type and group link through the
        # real export path and passes the type-schema gate.
        q, hold, result, gate = _export(_case_study_item())
        self.assertEqual(result.get("type"), "case_study_group")
        self.assertIsNotNone(q)
        self.assertEqual(q["type"], "case_study_group")
        self.assertEqual(q["question_key"], "ACM-100-q005")
        self.assertEqual(
            q["learner"]["interaction"], {"child_type": "single_choice"})
        self.assertEqual(q["answer"]["answer_key"], [0])
        blocks = q["learner"].get("content_blocks") or []
        self.assertEqual(len(blocks), 1)
        self.assertEqual(blocks[0].get("type"), "case_study")
        schemas = VAL.load_type_schemas()
        main_schema = VAL.load_schema(
            ROOT / "docs" / "musi" / "site-types" / "04ff67b84"
            / "question.schema.json")
        errs = VAL.check_type_schema(q, "$.questions[0]", schemas,
                                     main_schema)
        self.assertEqual(errs, [], errs)

    def test_out_of_range_key_is_held_with_an_explicit_reason(self):
        # t60u P1-4: an unsupported child (the key names a choice
        # that does not exist) is held with an explicit reason and
        # never ships as a case_study_group.
        item = _case_study_item()
        item["answer_raw"] = "E"
        q, hold, result, gate = _export(item)
        self.assertEqual(result.get("type"), "case_study_group")
        self.assertFalse((gate or {}).get("ok"))
        self.assertIn("case_study_group key must be one valid choice "
                      "index", (gate or {}).get("reason") or "")
        self.assertIn("case_study_group key must be one valid choice "
                      "index", (hold or {}).get("reason") or "")

    def test_missing_case_block_is_held_with_an_explicit_reason(self):
        # t60u P1-4: a case_study_group question with no case_study
        # block loses its group link, so the fidelity gate holds it
        # with an explicit reason.
        q, hold, result, gate = _export(_case_study_item())
        self.assertIsNotNone(q)
        stripped = json.loads(json.dumps(q))
        stripped["learner"] = dict(stripped["learner"])
        stripped["learner"].pop("content_blocks", None)
        item = BTE.with_structure(_case_study_item())
        gate2 = FID.evaluate(item, stripped, result, {}, None, FID_CFG)
        self.assertFalse(gate2.get("ok"))
        self.assertIn("case_study_group needs its scenario or case "
                      "text as a case_study block", gate2.get("reason") or "")

    def test_two_children_of_one_case_share_the_block(self):
        # t60u P1-4: two questions of one case carry the identical
        # case_study block (the group link) with distinct IDs.
        first = _case_study_item()
        second = _case_study_item()
        second["question_key"] = "ACM-100-q006"
        second["stem"] = ("Case Study: A company stores data in Acme "
                          "Cloud. Which retention rule applies?")
        second["_structure"] = {
            "type": "case_study",
            "case": {"title": "Acme Cloud storage case",
                     "text": "A company stores data in Acme Cloud."},
            "question": "Which retention rule applies?"}
        q1, _h1, _r1, _g1 = _export(first)
        q2, _h2, _r2, _g2 = _export(second)
        self.assertIsNotNone(q1)
        self.assertIsNotNone(q2)
        self.assertNotEqual(q1["question_key"], q2["question_key"])
        b1 = q1["learner"]["content_blocks"]
        b2 = q2["learner"]["content_blocks"]
        self.assertEqual(b1, b2)
        self.assertEqual(b1[0].get("type"), "case_study")


if __name__ == "__main__":
    unittest.main()
