"""Tests for upstream patch v1.3.1-fid-8-waiver-interaction.

The 0.2.34 waiver (fid-7) could never fire for dropdown and yes/no/matrix
questions: _question_text_present read only learner.choices, and those
types carry no choices -- their rows and blank options live in
learner.interaction. fid-8 counts interaction text (cloze segments and
blank options, matrix rows) as the choices, so the waiver fires for them
with every 0.2.34 guardrail intact: at least two pixel methods from
different families agreeing on the same key, stem and options present,
waives only page-level OCR confidence/coverage holds, type rule and key
certainty still apply, waiver recorded in the report. All fixtures here
are synthetic; no real exam text is used. The dropdown fixture mirrors
the AB-730 q012 shape (inline dropdown, key from three agreeing pixel
methods, low page OCR) with synthetic wording.

Skipped unless a patched upstream checkout is available
(CERTPASSLY_UPSTREAM or skill/vendor/certpassly-exam-pipeline).
"""
import importlib.util
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "fidelity.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "fidelity.py").is_file():
        return vend
    return None


def _load_fidelity():
    up = _upstream_dir()
    if up is None:
        return None
    os.environ["CERTPASSLY_SKILL_ROOT"] = str(up)
    sys.path.insert(0, str(up / "scripts"))
    spec = importlib.util.spec_from_file_location("fidelity", up / "scripts" / "fidelity.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["fidelity"] = mod
    spec.loader.exec_module(mod)
    return mod, up


_LOADED = _load_fidelity()
FID, UP = _LOADED if _LOADED else (None, None)


def _cfg():
    cfg = FID.load_fidelity_config(str(UP))
    cfg["require_certain_key"] = False
    return cfg


def _w(text, conf=96.0):
    return {"text": text, "conf": conf}


def _ocr_item_low(stem_text):
    # Page OCR at 70.6 overall: below the 95 bar, and the passes
    # disagree, so without the waiver this holds on OCR alone.
    words = [_w(t, 70.6) for t in stem_text.split()]
    passes = {"p0": {"text": stem_text},
              "p1": {"text": ""}}
    return {"images": [{"file": "page.jpg", "words": words,
                        "passes": passes}],
            "agree": False}


def _dropdown_q(stem, key):
    blanks = [{
        "id": "blank1", "label": "blank1", "kind": "dropdown",
        "options": [
            {"id": "blank1_o1", "text": "cannot change the settings"},
            {"id": "blank1_o2", "text": "can change the settings"},
            {"id": "blank1_o3", "text": "can add a setting"},
            {"id": "blank1_o4", "text": "can remove a setting"},
        ],
    }]
    return {
        "question_key": "q001",
        "version": 1,
        "type": "inline_dropdown",
        "domain": "Unassigned",
        "learner": {
            "stem": {"text": stem},
            "interaction": {
                "cloze": {
                    "segments": [
                        {"text": "From the app, you "},
                        {"blank": "blank1"},
                        {"text": " of the shared workspace."},
                    ],
                    "blanks": blanks,
                },
            },
        },
        "answer": {"answer_key": key, "status": "owner_key",
                   "scoring_excluded": False, "reviewer_needed": False},
    }


def _multi_blank_q(stem, key):
    blanks = [
        {"id": "blank1", "label": "blank1", "kind": "dropdown",
         "options": [{"id": "blank1_o1", "text": "once an hour"},
                     {"id": "blank1_o2", "text": "once a day"}]},
        {"id": "blank2", "label": "blank2", "kind": "dropdown",
         "options": [{"id": "blank2_o1", "text": "ten times"},
                     {"id": "blank2_o2", "text": "fifteen times"}]},
    ]
    return {
        "question_key": "q001",
        "version": 1,
        "type": "multi_blank_dropdown",
        "domain": "Unassigned",
        "learner": {
            "stem": {"text": stem},
            "interaction": {
                "cloze": {
                    "segments": [
                        {"text": "You can run the prompt as often as: "},
                        {"blank": "blank1"},
                        {"text": " The most runs allowed is: "},
                        {"blank": "blank2"},
                    ],
                    "blanks": blanks,
                },
            },
        },
        "answer": {"answer_key": key, "status": "owner_key",
                   "scoring_excluded": False, "reviewer_needed": False},
    }


def _row(text):
    return [{"type": "paragraph", "content": [{"text": text}]}]


def _matrix_q(stem, key):
    return {
        "question_key": "q001",
        "version": 1,
        "type": "yes_no_matrix",
        "domain": "Unassigned",
        "learner": {
            "stem": {"text": stem},
            "interaction": {
                "matrix": {
                    "rows": [
                        {"id": "r1", "text": _row("Agents you create are shared automatically.")},
                        {"id": "r2", "text": _row("You can use an agent from a chat app.")},
                        {"id": "r3", "text": _row("A shared user can change the agent instructions.")},
                    ],
                },
            },
        },
        "answer": {"answer_key": key, "status": "owner_key",
                   "scoring_excluded": False, "reviewer_needed": False},
    }


def _result(typ):
    return {"type": typ, "matched_rules": [{"id": typ}]}


DROPDOWN_STEM = "Select the answer that correctly completes the sentence."
MATRIX_STEM = ("For each of the following statements, select Yes if the "
               "statement is true. Otherwise, select No.")
MULTI_STEM = "Select the options that complete the two sentences."


def _item(q):
    # The split source_text is the full page text: stem plus the
    # interaction text (cloze segments and blank options, matrix
    # rows), which is what the coverage check compares against.
    stem = FID._plain_rich((q.get("learner") or {}).get("stem"))
    src = " ".join(p for p in (stem, FID._interaction_text(
        (q.get("learner") or {}).get("interaction"))) if p)
    return {"question_key": "q001", "stem": stem, "options": {},
            "answer_raw": "", "source_text": src}


def _item_stem_only(stem):
    return {"question_key": "q001", "stem": stem, "options": {},
            "answer_raw": "", "source_text": stem}


@unittest.skipUnless(FID is not None, "needs a patched upstream checkout")
class WaiverInteractionTests(unittest.TestCase):
    def test_inline_dropdown_exports_with_waiver(self):
        # Low page OCR (70.6) and disagreeing passes, but the key is
        # certain from three agreeing pixel methods and the interaction
        # text is present: it exports, and the waiver is recorded.
        q = _dropdown_q(DROPDOWN_STEM, {"blank1": "blank1_o2"})
        visual = {"key_by_method": {
            "marker_box": {"blank1": "can change the settings"},
            "ring_loop": {"blank1": "can change the settings"},
            "image_diff": {"blank1": "can change the settings"},
        }}
        out = FID.evaluate(_item(q), q,
                           _result("inline_dropdown"),
                           _ocr_item_low(DROPDOWN_STEM), visual, _cfg())
        self.assertTrue(out["ok"], out)
        self.assertTrue(out.get("ocr_hold_waived"), out)
        self.assertEqual(out["key_source"],
                         "pixel:image_diff+marker_box+ring_loop")

    def test_multi_blank_dropdown_exports_with_waiver(self):
        q = _multi_blank_q(MULTI_STEM,
                           {"blank1": "blank1_o1", "blank2": "blank2_o2"})
        visual = {"key_by_method": {
            "marker_box": {"blank1": "once an hour",
                           "blank2": "fifteen times"},
            "image_diff": {"blank1": "once an hour",
                           "blank2": "fifteen times"},
        }}
        out = FID.evaluate(_item(q), q,
                           _result("multi_blank_dropdown"),
                           _ocr_item_low(MULTI_STEM), visual, _cfg())
        self.assertTrue(out["ok"], out)
        self.assertTrue(out.get("ocr_hold_waived"), out)

    def test_yes_no_matrix_exports_with_waiver(self):
        q = _matrix_q(MATRIX_STEM,
                      {"r1": "no", "r2": "yes", "r3": "yes"})
        visual = {"key_by_method": {
            "marker_box": {"r1": "no", "r2": "yes", "r3": "yes"},
            "checked_box": {"r1": "no", "r2": "yes", "r3": "yes"},
            "image_diff": {"r1": "no", "r2": "yes", "r3": "yes"},
        }}
        out = FID.evaluate(_item(q), q,
                           _result("yes_no_matrix"),
                           _ocr_item_low(MATRIX_STEM), visual, _cfg())
        self.assertTrue(out["ok"], out)
        self.assertTrue(out.get("ocr_hold_waived"), out)
        self.assertEqual(out["key_source"],
                         "pixel:checked_box+image_diff+marker_box")

    def test_dropdown_holds_without_pixel_agreement(self):
        # Same low OCR, but no pixel methods agree: the waiver does
        # not apply, so it still holds on OCR.
        q = _dropdown_q(DROPDOWN_STEM, {"blank1": "blank1_o2"})
        out = FID.evaluate(_item(q), q,
                           _result("inline_dropdown"),
                           _ocr_item_low(DROPDOWN_STEM),
                           {"key_by_method": {}}, _cfg())
        self.assertFalse(out["ok"], out)
        self.assertFalse(out.get("ocr_hold_waived"), out)
        self.assertIn("OCR overall confidence", out["reason"], out)

    def test_dropdown_holds_when_pixel_methods_disagree(self):
        # Two methods fire on different options: the key is not
        # certain, so no waiver and the item holds.
        q = _dropdown_q(DROPDOWN_STEM, {"blank1": "blank1_o2"})
        visual = {"key_by_method": {
            "marker_box": {"blank1": "can change the settings"},
            "image_diff": {"blank1": "cannot change the settings"},
        }}
        out = FID.evaluate(_item(q), q,
                           _result("inline_dropdown"),
                           _ocr_item_low(DROPDOWN_STEM), visual, _cfg())
        self.assertFalse(out["ok"], out)
        self.assertFalse(out.get("ocr_hold_waived"), out)

    def test_one_pixel_method_is_not_enough_for_dropdown(self):
        # Only one pixel method fires: the key is not certain, so no
        # waiver and the item holds.
        q = _dropdown_q(DROPDOWN_STEM, {"blank1": "blank1_o2"})
        visual = {"key_by_method": {
            "marker_box": {"blank1": "can change the settings"},
        }}
        out = FID.evaluate(_item(q), q,
                           _result("inline_dropdown"),
                           _ocr_item_low(DROPDOWN_STEM), visual, _cfg())
        self.assertFalse(out["ok"], out)
        self.assertFalse(out.get("ocr_hold_waived"), out)

    def test_no_stem_means_no_waiver(self):
        # Pixel methods agree and the blanks are built, but there is
        # no stem, so there is no question text to export: no waiver.
        # The OCR item carries the page words (the interaction text)
        # at low confidence, so without the waiver this holds on OCR.
        q = _dropdown_q("", {"blank1": "blank1_o2"})
        visual = {"key_by_method": {
            "marker_box": {"blank1": "can change the settings"},
            "ring_loop": {"blank1": "can change the settings"},
            "image_diff": {"blank1": "can change the settings"},
        }}
        out = FID.evaluate(_item(q), q,
                           _result("inline_dropdown"),
                           _ocr_item_low("From the app, you can change "
                                         "the settings of the shared "
                                         "workspace."),
                           visual, _cfg())
        self.assertFalse(out["ok"], out)
        self.assertFalse(out.get("ocr_hold_waived"), out)
        self.assertIn("OCR overall confidence", out["reason"], out)

    def test_empty_interaction_means_no_waiver(self):
        # Stem present, but no choices and an empty interaction: the
        # question was not built, so no waiver.
        q = {"question_key": "q001", "version": 1,
             "type": "inline_dropdown", "domain": "Unassigned",
             "learner": {"stem": {"text": DROPDOWN_STEM},
                         "interaction": {}},
             "answer": {"answer_key": {"blank1": "blank1_o2"},
                        "status": "owner_key",
                        "scoring_excluded": False, "reviewer_needed": False}}
        visual = {"key_by_method": {
            "marker_box": {"blank1": "can change the settings"},
            "image_diff": {"blank1": "can change the settings"},
        }}
        out = FID.evaluate(_item(q), q,
                           _result("inline_dropdown"),
                           _ocr_item_low(DROPDOWN_STEM), visual, _cfg())
        self.assertFalse(out["ok"], out)
        self.assertFalse(out.get("ocr_hold_waived"), out)

    def test_question_text_present_unit(self):
        # Direct unit checks of the gate: choices still count, cloze
        # and matrix text count, ids alone do not, empty does not.
        self.assertTrue(FID._question_text_present(
            {"learner": {"stem": {"text": "S"},
                         "choices": [{"text": {"text": "A"}}]}}))
        self.assertTrue(FID._question_text_present(
            _dropdown_q(DROPDOWN_STEM, {"blank1": "blank1_o2"})))
        self.assertTrue(FID._question_text_present(
            _matrix_q(MATRIX_STEM, {"r1": "no", "r2": "yes", "r3": "yes"})))
        self.assertFalse(FID._question_text_present(
            {"learner": {"stem": {"text": "S"}, "choices": [],
                         "interaction": {}}}))
        self.assertFalse(FID._question_text_present(
            {"learner": {"stem": {"text": "S"}, "choices": [],
                         "interaction": {"cloze": {"blanks": [
                             {"id": "blank1", "label": "blank1",
                              "kind": "dropdown", "options": []}]}}}}))
        self.assertFalse(FID._question_text_present(None))
        self.assertFalse(FID._question_text_present(
            {"learner": {"stem": {"text": ""}, "choices": []}}))


if __name__ == "__main__":
    unittest.main()
