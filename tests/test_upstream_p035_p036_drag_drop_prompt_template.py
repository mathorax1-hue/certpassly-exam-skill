"""Tests for ORDER-011 items 1 and 2 (p035/p036): the builder emits
plain string drag_slots and no interaction.prompt_template.

Item 1 (p035): export_question_v2.drag_slot_out returns the slot's
label text, and build_technical_export.build_learner reduces struct
slots the same way, so both builder paths emit plain strings, the
shape the live 04ff main schema requires.

Item 2 (p036): export_item no longer writes
interaction.prompt_template. The template still lives in the input
content, where the exporter's own cloze checks read it.

Every schema proof here runs REAL builder output (export_item and
build_learner, assembled exactly as export_one assembles it) through
the REAL validator CLI (validate_question_v2.py --schema) against the
FULL vendored 04ff main schema -- never a hand-written fragment and
never the pin schema. The negative cases mutate that same real output
back to the old shapes and prove the schema still rejects them.

All fixtures are synthetic; no real exam text is used.

Skipped unless a patched upstream checkout is available
(CERTPASSLY_UPSTREAM or skill/vendor/certpassly-exam-pipeline).
"""
import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCHEMA_04FF = (ROOT / "docs" / "musi" / "site-types" / "04ff67b84"
               / "question.schema.json")


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "export_question_v2.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "export_question_v2.py").is_file():
        return vend
    return None


def _load(name):
    up = _upstream_dir()
    if up is None:
        return None
    sys.path.insert(0, str(up / "scripts"))
    spec = importlib.util.spec_from_file_location(name, up / "scripts" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


EX = _load("export_question_v2")
BT = _load("build_technical_export")

TEMPLATE = "Drag {{s1}} and {{s2}} to the right boxes."
OBJECT_SLOTS = [
    {"id": "s1", "label": "Box one", "shape": "rect",
     "coords": [0.1, 0.2, 0.3, 0.4]},
    {"id": "s2", "label": "Box two"},
]


def _export_item():
    return {
        "question_key": "SYN-DD-001", "question_type": "drag_drop",
        "answer_key_status": "owner_key",
        "answer_key": {"slots": {"s1": "a", "s2": "b"}},
        "prompt_text": "Drag each tile to the matching box.",
        "response_schema": {"content": {
            "prompt_template": TEMPLATE,
            "slots": OBJECT_SLOTS,
        }},
    }


def _struct_item(slots=None):
    return {
        "question_key": "SYN-DD-001",
        "stem": "Drag each tile to the matching box.",
        "options": {},
        "_structure": {
            "type": "drag_drop",
            "intro": "Drag each tile to the matching box.",
            "items": ["Tile one", "Tile two"],
            "slots": slots if slots is not None else list(OBJECT_SLOTS),
            "key": {"item-0": "slot-0", "item-1": "slot-1"},
        },
    }


def _exam_doc(question):
    return {
        "exam": {"vendor": "Example", "certification": "Example",
                 "exam_code": "EX-DD", "name": "Example",
                 "domains": [{"name": "Format examples", "weight": 100}]},
        "questions": [question],
    }


def _build_learner_doc():
    """A full drag_drop question from the real struct builder.

    Assembled exactly as build_technical_export.export_one assembles
    it: build_learner for the learner, build_answer_key for the key,
    strip_private before export, owner_key status.
    """
    item = _struct_item()
    learner, _interaction, err = BT.build_learner(
        "drag_drop", item, {}, None, "SYN")
    assert err is None, err
    key, complete = BT.build_answer_key("drag_drop", item, {}, learner)
    assert complete, key
    return {
        "question_key": "SYN-DD-001", "version": 1, "type": "drag_drop",
        "domain": "Format examples",
        "learner": BT.strip_private(learner),
        "answer": {"answer_key": key, "status": "owner_key",
                   "scoring_excluded": False, "reviewer_needed": False},
    }


def _validate_cli(doc):
    """Run the real validator CLI against the full vendored 04ff
    main schema. Returns (returncode, stdout)."""
    up = _upstream_dir()
    validator = up / "scripts" / "validate_question_v2.py"
    with tempfile.TemporaryDirectory() as tmp:
        path = Path(tmp) / "doc.json"
        path.write_text(json.dumps(doc), encoding="utf-8")
        proc = subprocess.run(
            [sys.executable, str(validator), "--schema",
             str(SCHEMA_04FF), str(path)],
            capture_output=True, text=True, timeout=120)
        return proc.returncode, proc.stdout


@unittest.skipUnless(EX is not None and BT is not None,
                     "no upstream checkout")
class BuilderStringSlotsTests(unittest.TestCase):
    def test_export_item_object_slots_become_label_strings(self):
        out = EX.export_item(_export_item())
        slots = out["learner"]["interaction"]["drag_slots"]
        self.assertEqual(slots, ["Box one", "Box two"])
        self.assertTrue(all(isinstance(s, str) for s in slots))

    def test_build_learner_object_struct_slots_become_label_strings(self):
        learner, _inter, err = BT.build_learner(
            "drag_drop", _struct_item(), {}, None, "SYN")
        self.assertIsNone(err)
        slots = learner["interaction"]["drag_slots"]
        self.assertEqual(slots, ["Box one", "Box two"])
        self.assertTrue(all(isinstance(s, str) for s in slots))

    def test_build_learner_string_struct_slots_pass_through(self):
        item = _struct_item(slots=["Box one", "Box two"])
        learner, _inter, err = BT.build_learner(
            "drag_drop", item, {}, None, "SYN")
        self.assertIsNone(err)
        self.assertEqual(
            learner["interaction"]["drag_slots"], ["Box one", "Box two"])

    def test_build_learner_categorization_object_slots_become_strings(self):
        item = _struct_item()
        item["_structure"] = dict(item["_structure"], type="categorization")
        learner, _inter, err = BT.build_learner(
            "categorization", item, {}, None, "SYN")
        self.assertIsNone(err)
        self.assertEqual(
            learner["interaction"]["drag_slots"], ["Box one", "Box two"])

    def test_drag_slot_out_label_fallbacks(self):
        self.assertEqual(EX.drag_slot_out({"text": "Text slot"}, 0),
                         "Text slot")
        self.assertEqual(EX.drag_slot_out({"id": "s9"}, 0), "s9")
        self.assertEqual(EX.drag_slot_out({}, 0), " ")
        self.assertEqual(EX.drag_slot_out("plain-string-slot", 0),
                         "plain-string-slot")

    def test_export_item_writes_no_interaction_prompt_template(self):
        out = EX.export_item(_export_item())
        self.assertNotIn("prompt_template", out["learner"]["interaction"])
        # The template is still in the input content for the
        # exporter's own cloze checks; only the interaction field
        # is gone.
        self.assertEqual(
            _export_item()["response_schema"]["content"]["prompt_template"],
            TEMPLATE)


@unittest.skipUnless(EX is not None and BT is not None,
                     "no upstream checkout")
class Full04ffSchemaTests(unittest.TestCase):
    def test_real_builder_doc_passes_full_04ff_schema(self):
        rc, out = _validate_cli(_exam_doc(_build_learner_doc()))
        self.assertEqual(rc, 0, out)
        self.assertIn("PASS", out)

    def test_export_item_doc_has_only_the_choices_error(self):
        # export_item emits no tile list (p023 removed), so the doc
        # is held by the type gate for missing choices -- and that
        # must be the ONLY error: no drag_slots error, no
        # prompt_template error. Proved through the real CLI against
        # the full vendored 04ff schema. ORDER-029 item 15: stdout
        # carries the public form only (question key, reason code,
        # path); the raw message ("'choices' is a required
        # property") stays in the --detail-out file.
        rc, out = _validate_cli(_exam_doc(EX.export_item(_export_item())))
        self.assertEqual(rc, 1, out)
        self.assertIn("(1 issues, 1 questions)", out)
        self.assertIn("SYN-DD-001: schema_required at $.questions[0].learner", out)
        self.assertNotIn("drag_slots", out)
        self.assertNotIn("prompt_template", out)

    def test_object_slots_doc_fails_full_04ff_schema(self):
        # Negative control: the same real builder output with
        # drag_slots mutated back to the old object shape fails.
        # ORDER-029 item 15: the raw message ("... is not of type
        # 'string'") embeds the slot text, so stdout carries the
        # reason code and the path instead.
        doc = _exam_doc(_build_learner_doc())
        doc["questions"][0]["learner"]["interaction"]["drag_slots"] = (
            list(OBJECT_SLOTS))
        rc, out = _validate_cli(doc)
        self.assertEqual(rc, 1, out)
        self.assertIn("SYN-DD-001: schema_type at "
                      "$.questions[0].learner.interaction.drag_slots[0]", out)

    def test_object_shaped_drag_slots_doc_fails_full_04ff_schema(self):
        # Negative control: the old object-map shape fails too.
        # ORDER-029 item 15: stdout carries the reason code and
        # the path; the slot text stays in the detail file.
        doc = _exam_doc(_build_learner_doc())
        doc["questions"][0]["learner"]["interaction"]["drag_slots"] = {
            "slot-0": "Tile one", "slot-1": "Tile two"}
        rc, out = _validate_cli(doc)
        self.assertEqual(rc, 1, out)
        self.assertIn("SYN-DD-001: schema_type at "
                      "$.questions[0].learner.interaction.drag_slots", out)

    def test_prompt_template_doc_fails_full_04ff_schema(self):
        # Negative control: the same real builder output with
        # interaction.prompt_template added back fails. ORDER-029
        # item 15: the rejection names the question and the reason
        # code, not the property name; the raw message stays in
        # the --detail-out file.
        doc = _exam_doc(_build_learner_doc())
        doc["questions"][0]["learner"]["interaction"]["prompt_template"] = (
            "Drag {{s1}} here.")
        rc, out = _validate_cli(doc)
        self.assertEqual(rc, 1, out)
        self.assertIn("SYN-DD-001: schema_extra_property at "
                      "$.questions[0].learner.interaction", out)


if __name__ == "__main__":
    unittest.main()
