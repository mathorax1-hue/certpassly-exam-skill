"""Tests for ORDER-029 Group A (skill 0.2.80, vendor patch p067).

Item 1 (SC-900): a Yes/No matrix and a drag-drop item read from the
PDF text layer, where the visual readers have nothing to read. The
Yes/No rows and key come from source_text and the answer line; the
drag-drop pairs come from numbered items, lettered slots and the
answer pairs, including the lowercase "Drag and drop" stem the old
marker missed. Both export with the right type and key.

Item 2 (CISSP): a multiple_select key maps answer letters to choice
ids by their position among the listed option ids, the same mapping
the fidelity gate uses, so a letter maps to the first choice when
option A is missing (its text sits in the stem). A letter that maps
to no option at all still holds the item. Two shapes that no rule
matched before now convert: options numbered in the text, and a
matrix layout with rows and columns but no marker.

All fixtures are synthetic (Acme Cloud / ACM-100). No real exam
text, keys or images are used. Skipped unless the patched upstream
checkout is available at skill/vendor/certpassly-exam-pipeline.
"""
import importlib.util
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT / "vendor" / "certpassly-exam-pipeline"
VENDOR_SCRIPTS = UPSTREAM / "scripts"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


if (VENDOR_SCRIPTS / "qtypes.py").is_file():
    sys.path.insert(0, str(VENDOR_SCRIPTS))
    sys.path.insert(0, str(ROOT / "scripts"))
    _old_skill_root = os.environ.get("CERTPASSLY_SKILL_ROOT")
    os.environ["CERTPASSLY_SKILL_ROOT"] = str(UPSTREAM)
    import qtypes
    import fidelity
    import build_technical_export as bte
    import build_structure_from_ensemble as bse
    _HAVE_VENDOR = True
else:
    _HAVE_VENDOR = False


def _item(key, stem, options=None, answer_raw="", source_text=None):
    return {"question_key": key, "stem": stem,
            "options": dict(options or {}), "answer_raw": answer_raw,
            "question_images": [], "answer_images": [],
            "source_text": source_text if source_text is not None else stem}


def _plain(rich):
    if isinstance(rich, str):
        return rich
    if isinstance(rich, dict):
        # A leaf text node carries the words under "text"; a block
        # node carries them under "content". Both shapes appear in
        # the rich text the exporter builds (plain_to_rich).
        if isinstance(rich.get("text"), str):
            return rich["text"]
        return "".join(_plain(v) for v in rich.get("content", []))
    if isinstance(rich, list):
        return " ".join(_plain(v) for v in rich)
    return ""


YES_NO_STEM = ("For each of the following statements, select Yes if "
               "the statement is true. Otherwise, select No.")
YES_NO_SOURCE = (YES_NO_STEM + "\n"
                 "Acme Cloud encrypts data at rest.\n"
                 "Acme Cloud bills per second.")
DRAG_STEM = ("Drag and drop the Acme Cloud features to the correct "
             "descriptions.")
DRAG_SOURCE = (DRAG_STEM + "\n1. Vault\n2. Archive\n"
               "A. stores backups\nB. stores logs")
OPTIONS_MISSING_A = {"b": "Vault", "c": "Archive",
                     "d": "Locker", "e": "Safe"}


@unittest.skipUnless(_HAVE_VENDOR, "patched upstream checkout is missing")
class YesNoTextTests(unittest.TestCase):
    def setUp(self):
        qtypes._RULES = None
        qtypes._MARKER_RX = None

    def tearDown(self):
        qtypes._RULES = None
        qtypes._MARKER_RX = None

    def test_text_rows_and_key_are_read(self):
        item = _item("q101", YES_NO_STEM, {}, "Yes, No", YES_NO_SOURCE)
        item = bte.with_structure(item)
        struct = item.get("_structure") or {}
        self.assertEqual(struct.get("type"), "yes_no_matrix")
        self.assertEqual([r["text"] for r in struct.get("rows") or []],
                         ["Acme Cloud encrypts data at rest.",
                          "Acme Cloud bills per second."])
        self.assertEqual(struct.get("key"), {"r1": "yes", "r2": "no"})

    def test_text_grid_exports_with_right_type_and_key(self):
        item = _item("q101", YES_NO_STEM, {}, "Yes, No", YES_NO_SOURCE)
        item = bte.with_structure(item)
        result = qtypes.classify_detailed(item, {})
        self.assertEqual(result["type"], "yes_no_matrix")
        self.assertFalse(result["held"])
        self.assertEqual(result["rule_id"], "yes_no_matrix_text")
        q, hold, _result, _gate = bte.export_one(
            item, {}, None, "ACM-100", "Acme Cloud Basics", None,
            fid_cfg=None)
        self.assertIsNone(hold)
        self.assertIsNotNone(q)
        self.assertEqual(q["type"], "yes_no_matrix")
        self.assertEqual(q["answer"]["answer_key"], {"r1": "yes", "r2": "no"})
        rows = q["learner"]["interaction"]["matrix"]["rows"]
        self.assertEqual([r["id"] for r in rows], ["r1", "r2"])
        self.assertEqual([_plain(r["text"]) for r in rows],
                         ["Acme Cloud encrypts data at rest.",
                          "Acme Cloud bills per second."])
        columns = q["learner"]["interaction"]["matrix"]["columns"]
        self.assertEqual([c["id"] for c in columns], ["yes", "no"])

    def test_text_key_is_certain(self):
        item = _item("q101", YES_NO_STEM, {}, "Yes, No", YES_NO_SOURCE)
        item = bte.with_structure(item)
        q, hold, _result, _gate = bte.export_one(
            item, {}, None, "ACM-100", "Acme Cloud Basics", None,
            fid_cfg=None)
        self.assertIsNone(hold)
        cfg = fidelity.load_fidelity_config(str(UPSTREAM))
        info = fidelity.key_certainty(item, "yes_no_matrix", q, {}, cfg)
        self.assertTrue(info["ok"])
        self.assertEqual(info["source"], "text")

    def test_answer_word_count_mismatch_stays_held(self):
        # One answer word for two statements: the grid was not read
        # exactly, so the item stays held instead of shipping a
        # guessed key.
        item = _item("q102", YES_NO_STEM, {}, "Yes", YES_NO_SOURCE)
        item = bte.with_structure(item)
        self.assertNotIn("yes_no_matrix",
                         (item.get("_structure") or {}).get("type", ""))
        result = qtypes.classify_detailed(item, {})
        self.assertTrue(result["held"])
        self.assertIsNone(result["type"])
        self.assertIn("matrix rows", result["reason"])


@unittest.skipUnless(_HAVE_VENDOR, "patched upstream checkout is missing")
class DragDropTextTests(unittest.TestCase):
    def setUp(self):
        qtypes._RULES = None
        qtypes._MARKER_RX = None

    def tearDown(self):
        qtypes._RULES = None
        qtypes._MARKER_RX = None

    def test_lowercase_drag_and_drop_marker_is_read(self):
        item = _item("q103", DRAG_STEM,
                     {"a": "stores backups", "b": "stores logs"},
                     "1-B, 2-A", DRAG_SOURCE)
        item = bte.with_structure(item)
        struct = item.get("_structure") or {}
        self.assertEqual(struct.get("type"), "drag_drop")
        self.assertEqual(struct.get("key"),
                         {"item-0": "slot-1", "item-1": "slot-0"})

    def test_drag_drop_exports_with_right_type_and_key(self):
        item = _item("q103", DRAG_STEM,
                     {"a": "stores backups", "b": "stores logs"},
                     "1-B, 2-A", DRAG_SOURCE)
        item = bte.with_structure(item)
        result = qtypes.classify_detailed(item, {})
        self.assertEqual(result["type"], "drag_drop")
        self.assertFalse(result["held"])
        self.assertEqual(result["rule_id"], "drag_drop_text")
        q, hold, _result, _gate = bte.export_one(
            item, {}, None, "ACM-100", "Acme Cloud Basics", None,
            fid_cfg=None)
        self.assertIsNone(hold)
        self.assertIsNotNone(q)
        self.assertEqual(q["type"], "drag_drop")
        self.assertEqual(q["answer"]["answer_key"],
                         {"item-0": "slot-1", "item-1": "slot-0"})
        choices = [_plain(c) for c in q["learner"]["choices"]]
        self.assertEqual(choices, ["Vault", "Archive"])
        self.assertEqual(q["learner"]["interaction"]["drag_slots"],
                         ["stores backups", "stores logs"])

    def test_skill_builder_trigger_fires_on_drag_and_drop(self):
        # The ensemble builder used to miss "Drag and drop ..." stems
        # because "drag and drop" does not contain "drag drop". With
        # no images to read it still reports the drag-drop failure,
        # not "no structure rule matched".
        split_item = {"stem": DRAG_STEM, "question_images": [],
                      "answer_images": []}
        built = bse.build_structure_for_item("q103", split_item, {}, {})
        self.assertEqual(built["kind"], "none")
        self.assertTrue(built["reason"].startswith(
            "drag drop pairs could not be parsed"))


@unittest.skipUnless(_HAVE_VENDOR, "patched upstream checkout is missing")
class MultipleSelectLetterMapTests(unittest.TestCase):
    def setUp(self):
        qtypes._RULES = None
        qtypes._MARKER_RX = None

    def tearDown(self):
        qtypes._RULES = None
        qtypes._MARKER_RX = None

    def test_letter_maps_to_option_position_not_alphabet(self):
        # Option A is missing (its text sits in the stem), so the
        # options start at B. Letter B is the first choice, not the
        # second, and D is the third, not the fourth.
        self.assertEqual(
            bte.letter_indexes("B D", 4, OPTIONS_MISSING_A), [0, 2])
        self.assertEqual(
            bte.letter_indexes("B", 4, OPTIONS_MISSING_A), [0])
        # Plain A-D options still map the old way.
        self.assertEqual(
            bte.letter_indexes("B D", 4,
                               {"a": "one", "b": "two", "c": "three",
                                "d": "four"}), [1, 3])

    def test_multiple_select_key_maps(self):
        item = _item("q104",
                     "Acme Cloud feature A stores backups. "
                     "Which two features store backups?",
                     OPTIONS_MISSING_A, "B D")
        key, complete = bte.build_answer_key("multiple_select", item, {}, {})
        self.assertTrue(complete)
        self.assertEqual(key, [0, 2])

    def test_mapped_key_is_certain_and_unmapped_stays_held(self):
        cfg = fidelity.load_fidelity_config(str(UPSTREAM))
        item = _item("q104",
                     "Acme Cloud feature A stores backups. "
                     "Which two features store backups?",
                     OPTIONS_MISSING_A, "B D")
        question = {"type": "multiple_select",
                    "answer": {"answer_key": [0, 2]},
                    "learner": {"choices": [{}, {}, {}, {}]}}
        info = fidelity.key_certainty(item, "multiple_select", question,
                                      {}, cfg)
        self.assertTrue(info["ok"])
        self.assertEqual(info["source"], "text")
        # A letter that names no option holds the item: no letter
        # maps at all is not the only hold, a letter with no option
        # is never skipped silently by the gate.
        item_bad = _item("q105", "Which two features store backups?",
                         OPTIONS_MISSING_A, "B Z")
        info_bad = fidelity.key_certainty(item_bad, "multiple_select",
                                          question, {}, cfg)
        self.assertFalse(info_bad["ok"])
        self.assertEqual(info_bad["source"], "text_unmapped")


@unittest.skipUnless(_HAVE_VENDOR, "patched upstream checkout is missing")
class CannotConvertTests(unittest.TestCase):
    def setUp(self):
        qtypes._RULES = None
        qtypes._MARKER_RX = None

    def tearDown(self):
        qtypes._RULES = None
        qtypes._MARKER_RX = None

    def test_numbered_options_convert_to_multiple_select(self):
        source = ("Which two Acme Cloud features store backups?\n"
                  "1. Vault\n2. Archive\n3. Locker\n4. Safe")
        item = _item("q106",
                     "Which two Acme Cloud features store backups?",
                     {}, "2, 4", source)
        item = bte.with_structure(item)
        self.assertEqual(item.get("options"),
                         {"a": "Vault", "b": "Archive",
                          "c": "Locker", "d": "Safe"})
        self.assertEqual(item.get("answer_raw"), "B, D")
        result = qtypes.classify_detailed(item, {})
        self.assertEqual(result["type"], "multiple_select")
        self.assertFalse(result["held"])
        q, hold, _result, _gate = bte.export_one(
            item, {}, None, "ACM-100", "Acme Cloud Basics", None,
            fid_cfg=None)
        self.assertIsNone(hold)
        self.assertIsNotNone(q)
        self.assertEqual(q["type"], "multiple_select")
        self.assertEqual(q["answer"]["answer_key"], [1, 3])

    def test_matrix_layout_without_marker_converts(self):
        item = _item("q107",
                     "For each Acme Cloud feature, choose the correct region.",
                     {}, "")
        visual = {"kind": "matrix",
                  "rows": [{"id": "r1", "text": "Vault"},
                           {"id": "r2", "text": "Archive"}],
                  "columns": [{"id": "c1", "text": "North"},
                              {"id": "c2", "text": "South"}],
                  "key": {"r1": "c1", "r2": "c2"}}
        result = qtypes.classify_detailed(item, visual)
        self.assertEqual(result["type"], "single_choice_matrix")
        self.assertFalse(result["held"])
        # The specific JSON rule single_choice_matrix matches a
        # kind "matrix" layout with rows first, so it is the rule
        # that fires here. The generic rule is the fallback for the
        # shapes the JSON rule misses (for example area kind
        # "matrix" with no top-level kind).
        self.assertEqual(result["rule_id"], "single_choice_matrix")
        q, hold, _result, _gate = bte.export_one(
            item, visual, None, "ACM-100", "Acme Cloud Basics", None,
            fid_cfg=None)
        self.assertIsNone(hold)
        self.assertIsNotNone(q)
        self.assertEqual(q["type"], "single_choice_matrix")
        self.assertEqual(q["answer"]["answer_key"], {"r1": "c1", "r2": "c2"})

    def test_matrix_key_that_misses_a_row_stays_held(self):
        item = _item("q108",
                     "For each Acme Cloud feature, choose the correct region.",
                     {}, "")
        visual = {"kind": "matrix",
                  "rows": [{"id": "r1", "text": "Vault"},
                           {"id": "r2", "text": "Archive"}],
                  "columns": [{"id": "c1", "text": "North"},
                              {"id": "c2", "text": "South"}],
                  "key": {"r1": "c1"}}
        result = qtypes.classify_detailed(item, visual)
        self.assertTrue(result["held"])
        # The type is known (a single choice matrix) but the item
        # stays held because the key names only one of two rows.
        # classify_detailed returns the assigned type with held
        # True in that case, the same as for a layout hold.
        self.assertEqual(result["type"], "single_choice_matrix")
        self.assertIn("does not name every row", result["reason"])


if __name__ == "__main__":
    unittest.main()
