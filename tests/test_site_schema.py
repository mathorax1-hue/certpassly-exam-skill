"""Tests for ORDER-009 Phase A items 1 and 3: the 04ff schema gate.

Item 1: scripts/site_schema.py resolves the live 04ff67b84 main
  question.schema.json by sha256 (a946be9d...) and refuses every other
  file, including the patched pin schema and the pin working-tree
  schema. The file is vendored in the skill at
  docs/musi/site-types/04ff67b84/question.schema.json (ORDER-010),
  so the resolver returns it by default.

Item 3: the 04ff main schema rejects object drag_slots and
  interaction.prompt_template, proved against the real vendored
  04ff question.schema.json through the real validator
  (check_type_schema for drag_slots, validate_doc for
  prompt_template). No fragment stands in for the file: the type
  file alone allows prompt_template, only the main schema rejects
  it, so the prompt_template proof must run against the full file.

Item 5 (p023 removal): export_item must not fill learner.choices
  from answer_key.slots values. A drag_drop item with no other tile
  source exports without choices and stays held by the type gate.

All fixtures are synthetic and live in tests/fixtures/ or temp dirs.
No real exam text, no question text, no answer keys. No test is
skipped: the resolver tests use temp files, and the gate tests use
the vendored type files and the vendored 04ff main schema.
"""
import copy
import hashlib
import importlib.util
import json
import os
import shutil
import subprocess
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
TS = _load_upstream("text_structures")


def _fixture(name):
    return json.loads((FIXTURES / name).read_text(encoding="utf-8"))


def _vendored_main_schema():
    """The real live 04ff main schema, vendored in the skill.

    ORDER-010: every gate proof in this file runs against this file,
    never against the patched pin schema and never against a fragment.
    """
    path = ROOT / "docs" / "musi" / "site-types" / "04ff67b84" / "question.schema.json"
    schema = json.loads(path.read_text(encoding="utf-8"))
    assert site_schema.schema_is_04ff(path), "vendored 04ff file hash mismatch"
    return schema


def _load_gate_tests():
    """The PHP gate driver from tests/test_site_import_gate.py.

    Loaded the same way this file loads upstream modules, so the
    builder test runs the verbatim gate functions, not a copy.
    """
    path = ROOT / "tests" / "test_site_import_gate.py"
    spec = importlib.util.spec_from_file_location("_gate_tests_driver", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["_gate_tests_driver"] = mod
    spec.loader.exec_module(mod)
    return mod


@unittest.skipUnless(VAL is not None, "no upstream checkout")
class ObjectDragSlotsTests(unittest.TestCase):
    """Item 3: the 04ff main schema rejects object drag_slots."""

    def test_object_drag_slots_fail_drag_drop_type_schema(self):
        schemas = VAL.load_type_schemas()
        main_schema = _vendored_main_schema()
        bad = _fixture("drag_drop_bad_object_slots.json")
        errs = VAL.check_type_schema(
            bad, "$.questions[0]", schemas, main_schema)
        self.assertEqual(len(errs), 1, errs)
        self.assertIn("drag_slots", errs[0])
        self.assertIn("not of type 'array'", errs[0])

    def test_object_drag_slots_fail_full_04ff_schema(self):
        # The full vendored 04ff main schema rejects the object
        # drag_slots too, at the main-schema level, through the real
        # CLI validator path (validate_doc, same function main()
        # calls). The bad fixture carries no other error, so the
        # rejection is exactly the drag_slots shape, reported twice:
        # once by the main schema (marked [main schema] first,
        # ORDER-029 item 15) and once by the type schema. Both
        # carry their question path (ORDER-029 item 14). The check
        # still runs in both places.
        main_schema = _vendored_main_schema()
        bad = _fixture("drag_drop_bad_object_slots.json")
        errs = VAL.validate_doc(
            bad, main_schema, VAL.load_registry(), VAL.load_allowlist())
        self.assertEqual(len(errs), 2, errs)
        self.assertTrue(all("not of type 'array'" in e for e in errs), errs)
        self.assertEqual(
            [e for e in errs if e.startswith("$.questions[0].learner.interaction.drag_slots")],
            ["$.questions[0].learner.interaction.drag_slots: "
             "{'slot-0': 'Tile one', 'slot-1': 'Tile two'} is not of type 'array'"])
        self.assertEqual(
            [e for e in errs if e.startswith("[main schema] $.questions[0].learner.interaction.drag_slots")],
            ["[main schema] $.questions[0].learner.interaction.drag_slots: "
             "{'slot-0': 'Tile one', 'slot-1': 'Tile two'} is not of type 'array'"])

    def test_good_drag_drop_fixture_passes_type_schema(self):
        # Item 4: the good fixture uses the shape live 8330 accepts:
        # drag_slots is an array of plain strings (the live 04ff
        # main schema requires string items; the drag_drop type file
        # also allows objects, but the main schema does not, so
        # object slots are not the good shape). choices is an array
        # of at least 2 rich_text tiles, and the key names the slot
        # strings. drag_slots is never an object here.
        schemas = VAL.load_type_schemas()
        main_schema = _vendored_main_schema()
        good = _fixture("drag_drop_good.json")
        self.assertIsInstance(good["learner"]["interaction"]["drag_slots"], list)
        self.assertTrue(
            all(isinstance(s, str)
                for s in good["learner"]["interaction"]["drag_slots"]))
        self.assertEqual(
            VAL.check_type_schema(good, "$.questions[0]", schemas, main_schema), [])
        # The same fixture passes the full main schema too: the
        # string slots are the shape both live files accept.
        self.assertEqual(
            VAL.validate_doc(
                good, main_schema, VAL.load_registry(),
                VAL.load_allowlist()), [])

    def test_object_slots_in_array_fail_main_schema(self):
        # ORDER-011 item 1 (p035) fixed the builder: it now emits
        # plain string slots (drag_slot_out returns the label text),
        # so this object-slots fixture is the negative proof that the
        # shape still fails the main schema even though it passes the
        # type file. The fixture itself is unchanged; the builder no
        # longer produces it.
        main_schema = _vendored_main_schema()
        q = _fixture("drag_drop_object_slots.json")
        errs = VAL.validate_doc(
            q, main_schema, VAL.load_registry(), VAL.load_allowlist())
        self.assertEqual(len(errs), 2, errs)
        self.assertTrue(all("not of type 'string'" in e for e in errs), errs)


@unittest.skipUnless(VAL is not None, "no upstream checkout")
class DragDropKeyFormTests(unittest.TestCase):
    """ORDER-012 item 7: which drag_drop key forms the live 04ff schema accepts.

    The key VALUE naming a slot is unconstrained by both the live
    04ff main schema (answer_key: {} at question.schema.json:450)
    and the drag_drop type file (answer_key is type object with
    minProperties 1, values unconstrained): a label string, a
    slot-<j> id, a numeric index and even an object value all pass
    validate_doc. The constraint lives elsewhere: the main schema
    requires drag_slots entries to be plain strings (lines 358-363),
    so object slots fail, and the skill gate (dragSlotIds /
    keyReferenceErrors in scripts/site_import_gate.php) accepts
    label, slot-<j> and numeric index but throws on an object
    value (Array to string conversion). The site itself is
    unconfirmed. No new fixture: all four forms are built in
    memory from the synthetic drag_drop_good.json fixture.
    """

    def _errors(self, key):
        q = copy.deepcopy(_fixture("drag_drop_good.json"))
        q["answer"]["answer_key"] = key
        return VAL.validate_doc(
            q, _vendored_main_schema(),
            VAL.load_registry(), VAL.load_allowlist())

    def test_label_string_key_passes(self):
        self.assertEqual(
            self._errors({"item-0": "Box one", "item-1": "Box two"}), [])

    def test_slot_id_key_passes(self):
        self.assertEqual(
            self._errors({"item-0": "slot-0", "item-1": "slot-1"}), [])

    def test_numeric_index_key_passes(self):
        self.assertEqual(self._errors({"item-0": 0, "item-1": 1}), [])

    def test_object_key_value_passes_schema_only(self):
        # Passes the schema because answer_key values are
        # unconstrained there; the skill gate rejects this form
        # (it throws Array to string conversion), so a schema
        # PASS here is not an import PASS.
        self.assertEqual(self._errors(
            {"item-0": {"id": "slot-0", "label": "Box one"},
             "item-1": {"id": "slot-1", "label": "Box two"}}), [])


@unittest.skipUnless(VAL is not None and EX is not None and TS is not None,
                     "no upstream checkout")
@unittest.skipUnless(shutil.which("php"), "php is not installed")
class DragDropBuilderKeyFormTests(unittest.TestCase):
    """ORDER-013 Phase 2: the key the real builder emits is accepted.

    ORDER-013A item 5: the key is no longer written by hand in
    the test. It comes from the real key generation in
    text_structures.py: detect() reads the numbered items, the
    lettered slots and the answer pairs from the source text and
    returns the key through _pair_struct (item-<i> -> slot-<j>).
    The test builds that key into the export item and checks the
    emitted key against the real PHP gate rule
    (keyReferenceErrors, through the same verbatim driver
    tests/test_site_import_gate.py uses) and against the real
    vendored 04ff schema (validate_doc).

    One limit, stated plainly: the builder does not emit
    learner.choices for drag_drop (ORDER-009 item 5), and the gate
    needs the tile list as choices, so the gate and schema checks
    run on the exported key and slots in a complete doc (the
    synthetic drag_drop_good.json shape, tiles as choices). They
    prove the emitted key form is accepted, not that a bare builder
    export passes the gate.
    """

    def _source_item(self):
        """Real builder inputs for the key generation.

        The DRAG DROP marker (uppercase: the marker regex has no
        case-insensitive flag), two numbered items, two lettered
        slots, and the answer pairs "1-B, 2-A": the first item
        goes to the second slot and the second item to the first.
        """
        return {
            "question_key": "SYN-DD-001",
            "stem": "DRAG DROP\nDrag each tile to the matching box.\n"
                    "1. First tile\n2. Second tile",
            "source_text": "DRAG DROP\nDrag each tile to the matching box.\n"
                           "1. First tile\n2. Second tile",
            "options": {"a": "Box one", "b": "Box two"},
            "answer_raw": "1-B, 2-A",
        }

    def _item(self, key):
        return {
            "question_key": "SYN-DD-001", "question_type": "drag_drop",
            "answer_key_status": "owner_key",
            "answer_key": {"slots": key},
            "prompt_text": "Drag each tile to the matching box.",
            "response_schema": {"content": {
                "prompt_template": "Drag {{s1}} and {{s2}} to the right boxes.",
                "slots": [{"id": "s1", "label": "Box one"},
                          {"id": "s2", "label": "Box two"}],
            }},
        }

    def _gate_errors(self, question):
        gate = _load_gate_tests()
        doc = {"exam": {"exam_code": "SYN-DD", "vendor_slug": "synthetic-vendor",
                        "vendor": "Synthetic Vendor", "name": "Synthetic"},
               "questions": [question]}
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site.json"
            site.write_text(json.dumps(doc), encoding="utf-8")
            driver = Path(tmp) / "driver.php"
            driver.write_text(gate._php_driver(), encoding="utf-8")
            proc = subprocess.run(
                [shutil.which("php"), str(driver), str(site)],
                capture_output=True, text=True, check=False)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stderr, "", "no PHP warning may leak")
            return json.loads(proc.stdout)[0]["semantic_errors"]

    def test_builder_key_accepted_by_gate_and_schema(self):
        # The key comes from the real generation, not from this
        # test: detect() parses the source text and _pair_struct
        # emits item-<i> -> slot-<j> for the pairs "1-B, 2-A".
        struct, why, _strong = TS.detect(self._source_item())
        self.assertIsNone(why, struct)
        self.assertIsNotNone(struct)
        self.assertEqual(struct["type"], "drag_drop")
        self.assertEqual(struct["key"],
                         {"item-0": "slot-1", "item-1": "slot-0"})
        out = EX.export_item(self._item(struct["key"]))
        # The builder passes the p013 form through unchanged and
        # emits plain string slots.
        self.assertEqual(out["answer"]["answer_key"],
                         {"item-0": "slot-1", "item-1": "slot-0"})
        self.assertEqual(out["learner"]["interaction"]["drag_slots"],
                         ["Box one", "Box two"])
        # The emitted key, in a complete doc with the tiles as
        # choices, is accepted by the gate rule ...
        q = copy.deepcopy(_fixture("drag_drop_good.json"))
        q["answer"]["answer_key"] = out["answer"]["answer_key"]
        q["learner"]["interaction"]["drag_slots"] = (
            out["learner"]["interaction"]["drag_slots"])
        self.assertEqual(self._gate_errors(q), [])
        # ... and by the vendored 04ff main schema.
        self.assertEqual(
            VAL.validate_doc(q, _vendored_main_schema(),
                             VAL.load_registry(), VAL.load_allowlist()), [])


@unittest.skipUnless(VAL is not None, "no upstream checkout")
class PromptTemplateTests(unittest.TestCase):
    """Item 3: the 04ff main schema rejects interaction.prompt_template.

    Proved against the real vendored 04ff question.schema.json
    through validate_doc, the same validator the CLI runs. The type
    file alone does NOT reject prompt_template: drag_drop.json lists
    it as a string property, so only the main schema (interaction
    additionalProperties false, prompt_template not listed) rejects
    it. No fragment stands in for the file here. The fixture uses
    string drag_slots, the shape the main schema allows, so the
    prompt_template rejection is the only error.
    """

    def _errors(self, question):
        return VAL.validate_doc(
            question, _vendored_main_schema(),
            VAL.load_registry(), VAL.load_allowlist())

    def test_prompt_template_is_rejected(self):
        q = _fixture("drag_drop_prompt_template.json")
        self.assertIn("prompt_template", q["learner"]["interaction"])
        errs = self._errors(q)
        self.assertEqual(len(errs), 1, errs)
        self.assertIn("prompt_template", errs[0])
        self.assertIn("Additional properties are not allowed", errs[0])

    def test_same_question_without_prompt_template_passes(self):
        q = _fixture("drag_drop_prompt_template.json")
        del q["learner"]["interaction"]["prompt_template"]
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
        # Point the skill root at the empty temp dir so the vendored
        # copy is not a fallback candidate here.
        with mock.patch.object(site_schema, "_skill_root",
                               return_value=self.dir):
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
        # Point the skill root at the empty temp dir so the vendored
        # copy is not a fallback candidate here.
        with mock.patch.object(site_schema, "_skill_root",
                               return_value=self.dir):
            with self.assertRaises(site_schema.SiteSchemaMissing) as cm:
                site_schema.resolve_04ff_schema()
        self.assertIn(site_schema.SITE_MAIN_SCHEMA_SHA256_04FF, str(cm.exception))

    def test_resolver_raises_when_no_candidate_exists(self):
        # No candidate can verify when the vendored copy is absent:
        # point the skill root at an empty temp dir so the vendored
        # path does not exist, and set no explicit path or env var.
        with mock.patch.object(site_schema, "_skill_root",
                               return_value=self.dir):
            with self.assertRaises(site_schema.SiteSchemaMissing):
                site_schema.resolve_04ff_schema()

    def test_resolver_returns_vendored_file_by_default(self):
        # ORDER-010: the 04ff file is vendored in the skill, so the
        # resolver returns it with no explicit path and no env var.
        got = site_schema.resolve_04ff_schema()
        self.assertEqual(
            got, ROOT / "docs" / "musi" / "site-types" / "04ff67b84" / "question.schema.json")
        self.assertTrue(site_schema.schema_is_04ff(got))

    def test_resolver_skips_pin_file_for_vendored_copy(self):
        # Even when CERTPASSLY_SITE_SCHEMA points at the patched pin
        # schema, the resolver never returns the pin path: it skips
        # the pin file and returns the vendored 04ff copy.
        vendor_schema = (
            ROOT / "vendor" / "certpassly-exam-pipeline" / "reference"
            / "site-format" / "v2" / "question.schema.json")
        os.environ["CERTPASSLY_SITE_SCHEMA"] = str(vendor_schema)
        got = site_schema.resolve_04ff_schema()
        self.assertNotEqual(got, vendor_schema)
        self.assertTrue(site_schema.schema_is_04ff(got))

    def test_resolver_accepts_a_matching_hash(self):
        # The resolver logic is tested with the expected hash
        # substituted for a temp file, so the test does not depend on
        # the vendored bytes.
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
        main_schema = _vendored_main_schema()
        errs = VAL.check_type_schema(out, "$.questions[0]", schemas, main_schema)
        self.assertTrue(any("choices" in e for e in errs), errs)


if __name__ == "__main__":
    unittest.main()
