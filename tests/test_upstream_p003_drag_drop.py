"""Tests for upstream patch v1.3.1-p003-drag-drop, as superseded by
ORDER-011 items 1 and 2 (p035/p036).

A drag_drop export now emits plain string slots (p035): an object
slot is reduced to its label text, with the p003 fallbacks (label,
then text, then id, then a blank); plain string slots still work.
interaction.prompt_template is no longer written (p036): the live
04ff main schema rejects it. ORDER-009 Phase A item 5 removed p023,
so an item with no tile list exports without learner.choices and is
held by the type gate; the held outcome is asserted, not a pass. All
fixtures here are synthetic; no real exam text is used.

Skipped unless a patched upstream checkout is available (CERTPASSLY_UPSTREAM
or skill/vendor/certpassly-exam-pipeline).
"""
import importlib.util
import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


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
FID = _load("fidelity")
VAL = _load("validate_question_v2")


def _item(slots, template="Drag {{s1}} and {{s2}} to the right boxes."):
    return {
        "question_key": "Q1", "question_type": "drag_drop",
        "answer_key_status": "owner_key",
        "answer_key": {"slots": {"s1": "a", "s2": "b"}},
        "prompt_text": "Drag each item to the right box.",
        "response_schema": {"content": {
            "prompt_template": template,
            "slots": slots,
        }},
    }


def _doc(question):
    return {
        "exam": {"vendor": "Example", "certification": "Example",
                 "exam_code": "EX-DD", "name": "Example",
                 "domains": [{"name": "Format examples", "weight": 100}]},
        "questions": [question],
    }


@unittest.skipUnless(EX is not None, "no upstream checkout")
class DragDropSlotsTests(unittest.TestCase):
    def test_object_slots_become_label_strings(self):
        # ORDER-011 item 1 (p035): the live 04ff main schema requires
        # plain string drag_slots, so an object slot keeps only its
        # label text. Its id, shape and coords do not survive.
        out = EX.export_item(_item([
            {"id": "s1", "label": "Alpha", "shape": "rect",
             "coords": [0.1, 0.2, 0.3, 0.4]},
        ]))
        slots = out["learner"]["interaction"]["drag_slots"]
        self.assertEqual(slots, ["Alpha"])

    def test_string_slots_still_work(self):
        out = EX.export_item(_item(["plain-string-slot"]))
        slots = out["learner"]["interaction"]["drag_slots"]
        self.assertEqual(slots, ["plain-string-slot"])

    def test_mixed_slots_become_label_strings(self):
        out = EX.export_item(_item([
            {"id": "s1", "label": "Alpha", "shape": "rect",
             "coords": [0.1, 0.2, 0.3, 0.4]},
            {"id": "s2", "label": "Beta"},
            "plain-string-slot",
        ]))
        slots = out["learner"]["interaction"]["drag_slots"]
        self.assertEqual(slots, ["Alpha", "Beta", "plain-string-slot"])

    def test_bad_slot_coords_do_not_block_the_label(self):
        # Coords are no longer emitted at all (p035), so an
        # out-of-range coord cannot drop or change the slot: the
        # label still exports as a plain string.
        out = EX.export_item(_item([
            {"id": "s3", "label": "Gamma", "shape": "rect",
             "coords": [2.0, 0.2, 0.3, 0.4]},
        ]))
        slots = out["learner"]["interaction"]["drag_slots"]
        self.assertEqual(slots, ["Gamma"])

    def test_prompt_template_is_not_copied(self):
        # ORDER-011 item 2 (p036): interaction.prompt_template is no
        # longer written; the live 04ff main schema rejects it. The
        # template still lives in the input content, where the
        # exporter's own cloze checks read it.
        out = EX.export_item(_item([
            {"id": "s1", "label": "Alpha"},
        ]))
        self.assertNotIn(
            "prompt_template", out["learner"]["interaction"])

    def test_string_slots_export_stays_held_without_tile_list(self):
        # ORDER-009 Phase A item 5 neutralised p023 as a no-op:
        # export_item no longer fills learner.choices from
        # answer_key.slots values, and this fixture item has no tile
        # question has no choices and the type gate holds it. The
        # object slots in the input are reduced to label strings by
        # p035; only choices are missing. The single error must be
        # exactly the missing choices error, nothing about the slots.
        up = _upstream_dir()
        schema = json.loads(
            (up / "reference" / "site-format" / "v2"
             / "question.schema.json").read_text(encoding="utf-8"))
        registry = json.loads(
            (up / "reference" / "site-format" / "v2"
             / "question_types.json").read_text(encoding="utf-8"))
        question = EX.export_item(_item([
            {"id": "s1", "label": "Alpha", "shape": "rect",
             "coords": [0.1, 0.2, 0.3, 0.4]},
            {"id": "s2", "label": "Beta"},
            "plain-string-slot",
        ]))
        self.assertEqual(
            question["learner"]["interaction"]["drag_slots"],
            ["Alpha", "Beta", "plain-string-slot"])
        errs = VAL.validate_doc(_doc(question), schema, registry)
        self.assertEqual(
            errs, ["$.questions[0].learner: 'choices' is a required property"])

    def test_fidelity_keeps_slot_labels_in_coverage_text(self):
        question = EX.export_item(_item([
            {"id": "s1", "label": "Alpha", "shape": "rect",
             "coords": [0.1, 0.2, 0.3, 0.4]},
        ]))
        text = FID.export_text(question)
        self.assertIn("Alpha", text)


if __name__ == "__main__":
    unittest.main()
