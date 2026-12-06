"""Tests for ORDER-027 item 6 (skill 0.2.78): generic type rules and
the SC-900 yes/no-grid wiring.

When no specific rule in config/question_type_rules.json matches, the
generic shape rules in vendor qtypes.py assign a site-supported type
from the item's shape: lettered options with at most one answer
letter mean single_choice, two or more answer letters mean
multiple_select, two True/False or Yes/No options mean true_false,
a Yes/No grid read from the layout means yes_no_matrix, and a
single True/False statement means true_false. An item no rule fits
at all gets the explicit cannot_convert hold, never a silent hold
with no type.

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


def _item(key, stem, options=None, answer_raw="", structure=None):
    item = {"question_key": key, "stem": stem,
            "options": dict(options or {}), "answer_raw": answer_raw,
            "question_images": [], "answer_images": []}
    if structure is not None:
        item["_structure"] = structure
    return item


OPTIONS_4 = {"a": "Vault", "b": "Archive", "c": "Locker", "d": "Safe"}
GRID_ROWS = [{"id": "r1", "text": "Acme Cloud encrypts data at rest."},
             {"id": "r2", "text": "Acme Cloud bills per second."}]
GRID_COLUMNS = [{"id": "yes", "text": "Yes"}, {"id": "no", "text": "No"}]
GRID_KEY = {"r1": "yes", "r2": "no"}


def _grid_visual():
    return {"kind": "yes_no", "rows": list(GRID_ROWS),
            "columns": list(GRID_COLUMNS), "key": dict(GRID_KEY)}


@unittest.skipUnless(_HAVE_VENDOR, "patched upstream checkout is missing")
class GenericTypeRulesTests(unittest.TestCase):
    def setUp(self):
        qtypes._RULES = None
        qtypes._MARKER_RX = None

    def tearDown(self):
        qtypes._RULES = None
        qtypes._MARKER_RX = None

    def test_options_with_incidental_dropdown_word_get_single_choice(self):
        # CISSP-style: the stem mentions "drop-down" in passing, which
        # blocks the specific single_choice rule, while no drop-down
        # rule matches (there are no blanks). The shape is plain
        # lettered options with one answer letter.
        item = _item("q001",
                     "Which Acme Cloud feature opens the drop-down list of backups?",
                     OPTIONS_4, "B")
        result = qtypes.classify_detailed(item, {})
        self.assertEqual(result["type"], "single_choice")
        self.assertFalse(result["held"])
        self.assertEqual(result["rule_id"], "generic_single_choice")
        self.assertEqual(result["matched_rules"], ["generic_single_choice"])

    def test_options_in_scenario_with_two_letters_get_multiple_select(self):
        # CISSP-style: two answer letters inside a scenario block. The
        # scenario rule needs one letter, and the specific
        # multiple_select rule is blocked by the structure block.
        item = _item("q002",
                     "Scenario: Acme Cloud stores backups. Which two features store backups?",
                     OPTIONS_4, "A B",
                     {"type": "scenario",
                      "question": "Which two features store backups?"})
        result = qtypes.classify_detailed(item, {})
        self.assertEqual(result["type"], "multiple_select")
        self.assertFalse(result["held"])
        self.assertEqual(result["rule_id"], "generic_multiple_select")

    def test_true_false_options_with_structure_block_get_true_false(self):
        # Two True/False options with a structure block: the specific
        # true_false rule is blocked by has_structure, and the
        # two-letter key keeps the scenario rule from matching.
        item = _item("q003", "Acme Cloud encrypts data at rest.",
                     {"a": "True", "b": "False"}, "A B",
                     {"type": "scenario",
                      "question": "Acme Cloud encrypts data at rest."})
        result = qtypes.classify_detailed(item, {})
        self.assertEqual(result["type"], "true_false")
        self.assertFalse(result["held"])
        self.assertEqual(result["rule_id"], "generic_true_false_options")

    def test_yes_no_grid_rows_without_stem_marker_get_yes_no_matrix(self):
        # SC-900-style: the rows were read from the layout (kind
        # yes_no, Yes/No columns) but the stem lacks the exact marker
        # phrase the specific yes_no_matrix rule needs. One grid item.
        item = _item("q004", "For each statement, choose Yes or No.")
        result = qtypes.classify_detailed(item, _grid_visual())
        self.assertEqual(result["type"], "yes_no_matrix")
        self.assertFalse(result["held"])
        self.assertEqual(result["rule_id"], "generic_yes_no_grid")
        self.assertEqual(result["matched_rules"], ["generic_yes_no_grid"])

    def test_single_true_false_statement_gets_true_false(self):
        item = _item("q005", "Acme Cloud encrypts data at rest.",
                     {}, "True")
        result = qtypes.classify_detailed(item, {})
        self.assertEqual(result["type"], "true_false")
        self.assertFalse(result["held"])
        self.assertEqual(result["rule_id"], "generic_true_false_statement")

    def test_no_rule_at_all_gets_explicit_cannot_convert_hold(self):
        # No options, no rows, no key: nothing fits. The hold names
        # the reason and the item carries no type, so it lands in
        # cannot-convert.json with a reason instead of dropping out
        # silently.
        item = _item("q006", "Describe the Acme Cloud backup flow.")
        result = qtypes.classify_detailed(item, {})
        self.assertTrue(result["held"])
        self.assertIsNone(result["type"])
        self.assertIsNone(result["rule_id"])
        self.assertEqual(result["matched_rules"], [])
        self.assertTrue(result["reason"].startswith("cannot_convert:"))
        self.assertIn("no type rule matched", result["reason"])

    def test_specific_rule_still_wins_over_generic(self):
        # Plain A-D options with one letter match the specific
        # single_choice rule. The generic rule must not also match:
        # the fidelity gate exports only when exactly one rule
        # matches.
        item = _item("q007", "Which Acme Cloud feature stores backups?",
                     OPTIONS_4, "B")
        result = qtypes.classify_detailed(item, {})
        self.assertEqual(result["type"], "single_choice")
        self.assertFalse(result["held"])
        self.assertEqual(result["rule_id"], "single_choice")
        self.assertEqual(result["matched_rules"], ["single_choice"])

    def test_layout_item_does_not_become_single_choice(self):
        # A drag and drop layout (pairs) with lettered options: the
        # stem word "drop-down" blocks the specific single_choice
        # rule, and no drag and drop rule matches without the marker.
        # The generic single_choice rule must not claim it either:
        # rows, blanks, regions or pairs mean the shape is a layout
        # item, so it stays held with the explicit cannot_convert
        # reason instead of shipping as the wrong type.
        item = _item("q008",
                     "Which Acme Cloud feature opens the drop-down list of backups?",
                     OPTIONS_4, "B")
        visual = {"pairs": [["Vault", "stores backups"],
                            ["Archive", "stores logs"]]}
        result = qtypes.classify_detailed(item, visual)
        self.assertTrue(result["held"])
        self.assertIsNone(result["type"])
        # The hold names the specific cause (the drop-down layout
        # was not read), so the item lands in cannot-convert.json
        # with a reason instead of dropping out silently.
        self.assertIn("drop-down marker", result["reason"])

    def test_reviewer_graded_marker_still_holds(self):
        # A lab item with lettered options must stay held for human
        # review. The generic rules never override the reviewer gate.
        item = _item("q009",
                     "LAB: Sign in to the lab and store a backup. Which feature stores backups?",
                     OPTIONS_4, "B")
        result = qtypes.classify_detailed(item, {})
        self.assertTrue(result["held"])
        self.assertEqual(result["type"], "lab_task")
        self.assertIn("reviewer-graded", result["reason"])


@unittest.skipUnless(_HAVE_VENDOR, "patched upstream checkout is missing")
class TrueFalseStatementExportTests(unittest.TestCase):
    def setUp(self):
        qtypes._RULES = None
        qtypes._MARKER_RX = None

    def tearDown(self):
        qtypes._RULES = None
        qtypes._MARKER_RX = None

    def test_statement_builds_true_false_choices_and_key(self):
        # The export builds the type's fixed True/False choice pair
        # and maps the PDF answer word to its index.
        item = _item("q010", "Acme Cloud encrypts data at rest.",
                     {}, "True")
        learner, _interaction, err = bte.build_learner(
            "true_false", item, {}, None, "ACM-100")
        self.assertIsNone(err)
        choices = ["".join(seg.get("text", "") for block in choice
                           for seg in block.get("content", []))
                   for choice in learner["choices"]]
        self.assertEqual(choices, ["True", "False"])
        key, complete = bte.build_answer_key("true_false", item, {}, learner)
        self.assertTrue(complete)
        self.assertEqual(key, [0])
        item_false = _item("q011", "Acme Cloud bills per minute.",
                           {}, "False")
        key_false, complete_false = bte.build_answer_key(
            "true_false", item_false, {}, learner)
        self.assertTrue(complete_false)
        self.assertEqual(key_false, [1])

    def test_statement_key_is_certain_from_text(self):
        item = _item("q010", "Acme Cloud encrypts data at rest.",
                     {}, "True")
        question = {"learner": {"choices": [{}, {}]},
                    "answer": {"answer_key": [0]}}
        info = fidelity.key_certainty(
            item, "true_false", question, {},
            {"key": {"min_agreeing_methods": 2}})
        self.assertTrue(info["ok"])
        self.assertEqual(info["source"], "text")

    def test_statement_exports(self):
        item = _item("q010", "Acme Cloud encrypts data at rest.",
                     {}, "True")
        q, hold, result, _gate = bte.export_one(
            item, {}, None, "ACM-100", "Acme Cloud Basics", None,
            fid_cfg=None)
        self.assertIsNone(hold)
        self.assertIsNotNone(q)
        self.assertEqual(q["type"], "true_false")
        self.assertEqual(q["answer"]["answer_key"], [0])
        self.assertEqual(result["rule_id"], "generic_true_false_statement")


@unittest.skipUnless(_HAVE_VENDOR, "patched upstream checkout is missing")
class YesNoGridExportTests(unittest.TestCase):
    def setUp(self):
        qtypes._RULES = None
        qtypes._MARKER_RX = None

    def tearDown(self):
        qtypes._RULES = None
        qtypes._MARKER_RX = None

    def test_grid_exports_one_grid_item(self):
        item = _item("q012", "For each statement, choose Yes or No.")
        q, hold, result, _gate = bte.export_one(
            item, _grid_visual(), None, "ACM-100", "Acme Cloud Basics",
            None, fid_cfg=None)
        self.assertIsNone(hold)
        self.assertIsNotNone(q)
        self.assertEqual(q["type"], "yes_no_matrix")
        self.assertEqual(result["rule_id"], "generic_yes_no_grid")
        rows = q["learner"]["interaction"]["matrix"]["rows"]
        self.assertEqual([r["id"] for r in rows], ["r1", "r2"])
        columns = q["learner"]["interaction"]["matrix"]["columns"]
        self.assertEqual([c["id"] for c in columns], ["yes", "no"])
        self.assertEqual(q["answer"]["answer_key"], dict(GRID_KEY))

    def test_structure_builder_rows_feed_the_generic_rule(self):
        # The wiring: the skill structure builder parses the Yes/No
        # rows from the ensemble text and OCR lines, writes them
        # into the visual draft, and the generic rule then assigns
        # yes_no_matrix from those rows, even though the stem lacks
        # the exact marker phrase.
        def ocr_line(text, x, y):
            return {"t": text, "x": x, "y": y, "c": 95}

        ensemble_text = ("Statements Yes No "
                         "Acme Cloud encrypts data at rest. "
                         "Acme Cloud bills per second.")
        visual_item = {"ocr": [
            ocr_line("Answer Area", 0.16, 0.03),
            ocr_line("Statements", 0.35, 0.16),
            ocr_line("Yes", 0.82, 0.17),
            ocr_line("No", 0.94, 0.17),
            ocr_line("Acme Cloud encrypts data at rest.", 0.04, 0.34),
            ocr_line("Acme Cloud bills per second.", 0.04, 0.59),
        ]}
        split_item = {"stem": "For each statement, select Yes or No.",
                      "question_images": ["qimg.png"],
                      "answer_images": []}
        ensemble_by_image = {"qimg.png": {"text": ensemble_text}}
        built = bse.build_structure_for_item(
            "q012", split_item, visual_item, ensemble_by_image)
        self.assertEqual(built["kind"], "yes_no")
        self.assertEqual(len(built["rows"]), 2)
        visual = {"kind": "yes_no",
                  "rows": [{"id": "r%d" % (i + 1), "text": r}
                           for i, r in enumerate(built["rows"])],
                  "columns": list(GRID_COLUMNS),
                  "key": dict(GRID_KEY)}
        item = _item("q012", "For each statement, select Yes or No.")
        result = qtypes.classify_detailed(item, visual)
        self.assertEqual(result["type"], "yes_no_matrix")
        self.assertEqual(result["rule_id"], "generic_yes_no_grid")


if __name__ == "__main__":
    unittest.main()
