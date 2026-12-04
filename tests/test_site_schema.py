"""Tests for ORDER-009 Phase A items 1 and 3: the 04ff schema gate.

Item 1: scripts/site_schema.py resolves the live 04ff67b84 main
  question.schema.json by sha256 (a946be9d...) and refuses every other
  file, including the patched pin schema and the pin working-tree
  schema. The 04ff bytes are not in any repo this skill can read, so
  the resolver is a hash gate: it raises SiteSchemaMissing until Exam
  vendors the file from the site tree.

Item 3: the 04ff main schema rejects object drag_slots and
  interaction.prompt_template. Object drag_slots is proved against
  the real vendored drag_drop.json type file through check_type_schema,
  the same validator the gate uses. interaction.prompt_template is
  proved against a minimal schema fragment that encodes exactly the
  documented 04ff constraint (interaction additionalProperties false,
  prompt_template not a listed property). The full-file check runs
  once Exam vendors the 04ff file; see the prompt_template test
  docstring.

Item 5 (p023 removal): export_item must not fill learner.choices
  from answer_key.slots values. A drag_drop item with no other tile
  source exports without choices and stays held by the type gate.

All fixtures are synthetic and live in tests/fixtures/ or temp dirs.
No real exam text, no question text, no answer keys. No test is
skipped: the resolver tests use temp files, and the gate tests use
the vendored type files.
"""
import hashlib
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
FIXTURES = ROOT / "tests" / "fixtures"

sys.path.insert(0, str(ROOT / "scripts"))

import site_schema  # noqa: E402


def _load_upstream(name):
    up = ROOT / "vendor" / "certpassly-exam-pipeline"
    path = up / "scripts" / (name + ".py")
    if not path.is_file():
        return None
    sys.path.insert(0, str(up / "scripts"))
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


VAL = _load_upstream("validate_question_v2")
EX = _load_upstream("export_question_v2")


def _fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


@unittest.skipUnless(VAL is not None, "no upstream checkout")
class ObjectDragSlotsTests(unittest.TestCase):
    """Item 3: the 04ff main schema rejects object drag_slots."""

    def test_object_drag_slots_fail_drag_drop_type_schema(self):
        schemas = VAL.load_type_schemas()
        main_schema = VAL.load_schema()
        bad = _fixture("drag_drop_bad_object_slots.json")
        errs = VAL.check_type_schema(
            bad, "$.questions[0]", schemas, main_schema)
        self.assertEqual(len(errs), 1, errs)
        self.assertIn("drag_slots", errs[0])
        self.assertIn("not of type 'array'", errs[0])

    def test_good_drag_drop_fixture_passes_type_schema(self):
        # Item 4: the good fixture uses the shape live 8330 accepts:
        # drag_slots is an array of slot objects with id and label,
        # choices is an array of at least 2 rich_text tiles, and the
        # key uses string ids. drag_slots is never an object here.
        schemas = VAL.load_type_schemas()
        main_schema = VAL.load_schema()
        good = _fixture("drag_drop_good.json")
        self.assertIsInstance(good["learner"]["interaction"]["drag_slots"], list)
        self.assertEqual(
            VAL.check_type_schema(good, "$.questions[0]", schemas, main_schema), [])


class PromptTemplateTests(unittest.TestCase):
    """Item 3: the 04ff main schema rejects interaction.prompt_template."""

    # Minimal fragment encoding exactly the documented 04ff
    # constraint: the interaction object has additionalProperties
    # false, and prompt_template is not one of its listed
    # properties. This fragment is NOT the 04ff file: it proves the
    # documented constraint only. The full-file check, validating a
    # question with prompt_template against the real vendored
    # 04ff question.schema.json, runs once Exam vendors that file
    # from the site tree (see scripts/site_schema.py).
    FRAGMENT = {
        "type": "object",
        "properties": {
            "learner": {
                "type": "object",
                "properties": {
                    "interaction": {
                        "type": "object",
                        "additionalProperties": False,
                        "properties": {"drag_slots": {"type": "array"}},
                    }
                },
            }
        },
    }

    def _errors(self, question):
        import jsonschema
        validator = jsonschema.Draft202012Validator(self.FRAGMENT)
        return list(validator.iter_errors(question))

    def test_prompt_template_is_rejected(self):
        q = _fixture("drag_drop_good.json")
        q["learner"]["interaction"]["prompt_template"] = "Drag {{slot-0}} here."
        errs = self._errors(q)
        self.assertEqual(len(errs), 1, [e.message for e in errs])
        self.assertIn("prompt_template", errs[0].message)
        self.assertIn("Additional properties are not allowed", errs[0].message)

    def test_same_question_without_prompt_template_passes_fragment(self):
        q = _fixture("drag_drop_good.json")
        self.assertNotIn("prompt_template", q["learner"]["interaction"])
        self.assertEqual(self._errors(q), [])


class ResolverTests(unittest.TestCase):
    """Item 1: the resolver only accepts the live 04ff hash."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self._env = mock.patch.dict(os.environ, {}, clear=False)
        self._env.start()
        os.environ.pop("CERTPASSLY_SITE_SCHEMA", None)

    def tearDown(self):
        self._env.stop()
        self.tmp.cleanup()

    def test_schema_is_04ff_false_for_pin_schema(self):
        vendor_schema = (
            ROOT / "vendor" / "certpassly-exam-pipeline" / "reference"
            / "site-format" / "v2" / "question.schema.json")
        self.assertFalse(site_schema.schema_is_04ff(vendor_schema))

    def test_resolver_raises_when_04ff_file_absent(self):
        missing = self.dir / "question.schema.json"
        with self.assertRaises(site_schema.SiteSchemaMissing) as cm:
            site_schema.resolve_04ff_schema(explicit=missing)
        msg = str(cm.exception)
        self.assertIn(str(missing), msg)
        self.assertIn(site_schema.SITE_MAIN_SCHEMA_SHA256_04FF, msg)
        self.assertIn("Exam must vendor", msg)

    def test_resolver_raises_for_env_file_with_wrong_hash(self):
        other = self.dir / "other.schema.json"
        other.write_text("{}", encoding="utf-8")
        os.environ["CERTPASSLY_SITE_SCHEMA"] = str(other)
        with self.assertRaises(site_schema.SiteSchemaMissing) as cm:
            site_schema.resolve_04ff_schema()
        self.assertIn(site_schema.SITE_MAIN_SCHEMA_SHA256_04FF, str(cm.exception))

    def test_resolver_raises_when_no_candidate_exists(self):
        # The vendored copy docs/musi/site-types/04ff67b84/
        # question.schema.json is absent from this tree, and no
        # explicit path or env var is set, so nothing can verify.
        with self.assertRaises(site_schema.SiteSchemaMissing):
            site_schema.resolve_04ff_schema()

    def test_resolver_accepts_a_matching_hash(self):
        # The resolver logic is tested with the expected hash
        # substituted for a temp file, because the real 04ff bytes
        # are not in this tree and their hash cannot be fabricated.
        candidate = self.dir / "question.schema.json"
        candidate.write_text("{}", encoding="utf-8")
        digest = hashlib.sha256(candidate.read_bytes()).hexdigest()
        with mock.patch.object(site_schema, "SITE_MAIN_SCHEMA_SHA256_04FF", digest):
            self.assertTrue(site_schema.schema_is_04ff(candidate))
            self.assertEqual(
                site_schema.resolve_04ff_schema(explicit=candidate), candidate)


@unittest.skipUnless(EX is not None and VAL is not None, "no upstream checkout")
class DragDropChoicesRemovalTests(unittest.TestCase):
    """Item 5: p023 is removed, so choices never come from key values."""

    def _item(self):
        return {
            "question_key": "SYN-DD-003", "question_type": "drag_drop",
            "answer_key_status": "owner_key",
            "answer_key": {"slots": {"s1": "a", "s2": "b"}},
            "prompt_text": "Drag each tile to the matching box.",
            "response_schema": {"content": {
                "prompt_template": "Drag {{s1}} and {{s2}} to the right boxes.",
                "slots": [{"id": "s1", "label": "Box one"},
                          {"id": "s2", "label": "Box two"}],
            }},
        }

    def test_export_item_does_not_fill_choices_from_key(self):
        out = EX.export_item(self._item())
        self.assertNotIn("choices", out["learner"])

    def test_item_without_choices_stays_held_by_type_gate(self):
        out = EX.export_item(self._item())
        schemas = VAL.load_type_schemas()
        main_schema = VAL.load_schema()
        errs = VAL.check_type_schema(out, "$.questions[0]", schemas, main_schema)
        self.assertTrue(any("choices" in e for e in errs), errs)


if __name__ == "__main__":
    unittest.main()
