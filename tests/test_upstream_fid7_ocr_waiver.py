"""Tests for upstream patch v1.3.1-fid-7-ocr-waiver.

A screenshot page scores its OCR and coverage over the whole page,
including UI chrome (dropdowns, icons, gray helper text) that is not
part of the question. When the key is certain from agreeing pixel
methods and the question text (stem and choices) was actually built,
the page-level OCR and coverage holds are waived. The type rule and
the key certainty check still apply, and the waiver is recorded in
the report. All fixtures here are synthetic; no real exam text is
used. The q012 fixture mirrors the AB-730 q012 shape (inline
dropdown key D from three agreeing pixel methods, low page OCR,
low coverage) with synthetic wording.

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


def _choice_q(stem, options, key):
    choices = [{"id": k, "text": {"text": v}} for k, v in options.items()]
    return {
        "question_key": "q001",
        "version": 1,
        "type": "single_choice",
        "domain": "Unassigned",
        "learner": {"stem": {"text": stem}, "choices": choices},
        "answer": {"answer_key": key, "status": "owner_key",
                   "scoring_excluded": False, "reviewer_needed": False},
    }


def _result():
    return {"type": "single_choice",
            "matched_rules": [{"id": "single_choice"}]}


STEM = "Which service stores the encryption keys for the database?"
OPTS = {
    "a": "A vault service that holds secrets.",
    "b": "A notebook that holds documents.",
    "c": "A file type that is not supported.",
    "d": "A setting that blocks outside access.",
}
# The source text is the question plus UI chrome words that are on
# the page but are not part of the question. Those chrome words are
# the missing words that drag coverage down.
SOURCE = (STEM + " A. " + OPTS["a"] + " B. " + OPTS["b"] +
          " C. " + OPTS["c"] + " D. " + OPTS["d"] +
          " dropdown menu icon help settings profile search")


def _ocr_item_low():
    # Page OCR at 70.6 overall: below the 95 bar, and the passes
    # disagree, so without the waiver this holds on OCR alone.
    words = [_w(t, 70.6) for t in (STEM + " " + " ".join(OPTS.values())).split()]
    passes = {"p0": {"text": " ".join(OPTS.values())},
              "p1": {"text": STEM}}
    return {"images": [{"file": "page.jpg", "words": words,
                        "passes": passes}],
            "agree": False}


def _visual_agree():
    # Three pixel methods agreeing on D (index 3), from two families
    # (outline and difference), mirroring the q012 agreement.
    return {"key_by_method": {"marker_box": [3],
                              "ring_loop": [3],
                              "image_diff": [3]}}


@unittest.skipUnless(FID is not None, "needs a patched upstream checkout")
class OcrWaiverTests(unittest.TestCase):
    def test_q012_shape_exports_with_waiver(self):
        # Low page OCR (70.6), low coverage (chrome words missing),
        # but the key is certain from three agreeing pixel methods
        # and the text is present: it exports, and the waiver is
        # recorded.
        item = {"question_key": "q001", "stem": STEM, "options": OPTS,
                "answer_raw": "", "source_text": SOURCE}
        q = _choice_q(STEM, OPTS, [3])
        out = FID.evaluate(item, q, _result(), _ocr_item_low(),
                           _visual_agree(), _cfg())
        self.assertTrue(out["ok"], out)
        self.assertTrue(out.get("ocr_hold_waived"), out)
        self.assertEqual(out["key_source"], "pixel:image_diff+marker_box+ring_loop")

    def test_same_item_holds_without_pixel_agreement(self):
        # Same low OCR and low coverage, but no pixel methods agree:
        # the waiver does not apply, so it still holds on OCR.
        item = {"question_key": "q001", "stem": STEM, "options": OPTS,
                "answer_raw": "", "source_text": SOURCE}
        q = _choice_q(STEM, OPTS, [3])
        out = FID.evaluate(item, q, _result(), _ocr_item_low(),
                           {"key_by_method": {}}, _cfg())
        self.assertFalse(out["ok"], out)
        self.assertFalse(out.get("ocr_hold_waived"), out)
        self.assertIn("OCR overall confidence", out["reason"], out)

    def test_one_pixel_method_is_not_enough_for_waiver(self):
        # Only one pixel method fires: the key is not certain, so no
        # waiver and the item holds.
        item = {"question_key": "q001", "stem": STEM, "options": OPTS,
                "answer_raw": "", "source_text": SOURCE}
        q = _choice_q(STEM, OPTS, [3])
        visual = {"key_by_method": {"marker_box": [3]}}
        out = FID.evaluate(item, q, _result(), _ocr_item_low(),
                           visual, _cfg())
        self.assertFalse(out["ok"], out)
        self.assertFalse(out.get("ocr_hold_waived"), out)

    def test_no_text_means_no_waiver(self):
        # Pixel methods agree, but the question has no stem and no
        # choices, so there is no text to export: no waiver.
        item = {"question_key": "q001", "stem": "", "options": {},
                "answer_raw": "", "source_text": SOURCE}
        q = {"question_key": "q001", "version": 1, "type": "single_choice",
             "domain": "Unassigned",
             "learner": {"stem": {"text": ""}, "choices": []},
             "answer": {"answer_key": [3], "status": "owner_key",
                        "scoring_excluded": False, "reviewer_needed": False}}
        out = FID.evaluate(item, q, _result(), _ocr_item_low(),
                           _visual_agree(), _cfg())
        self.assertFalse(out["ok"], out)
        self.assertFalse(out.get("ocr_hold_waived"), out)

    def test_text_key_does_not_get_waiver(self):
        # The key comes from text, not from pixel marks: the waiver
        # is for screenshot questions whose key comes from marks, so
        # a text key does not waive the OCR hold.
        item = {"question_key": "q001", "stem": STEM, "options": OPTS,
                "answer_raw": "D", "source_text": SOURCE}
        q = _choice_q(STEM, OPTS, [3])
        out = FID.evaluate(item, q, _result(), _ocr_item_low(),
                           {"key_by_method": {}}, _cfg())
        self.assertFalse(out["ok"], out)
        self.assertFalse(out.get("ocr_hold_waived"), out)

    def test_good_ocr_exports_without_waiver(self):
        # High OCR and full coverage: exports on its own merits, and
        # no waiver is recorded. The source text is exactly the
        # exported stem and choice texts (no option letters, which
        # export strips), so coverage is 100 percent.
        src_text = STEM + " " + " ".join(OPTS.values())
        item = {"question_key": "q001", "stem": STEM, "options": OPTS,
                "answer_raw": "", "source_text": src_text}
        q = _choice_q(STEM, OPTS, [3])
        words = [_w(t, 98.0) for t in (STEM + " " + " ".join(OPTS.values())).split()]
        ocr = {"images": [{"file": "page.jpg", "words": words,
                           "passes": {"p0": {"text": STEM + " " + " ".join(OPTS.values())},
                                      "p1": {"text": STEM + " " + " ".join(OPTS.values())}}}],
               "agree": True}
        out = FID.evaluate(item, q, _result(), ocr,
                           _visual_agree(), _cfg())
        self.assertTrue(out["ok"], out)
        self.assertFalse(out.get("ocr_hold_waived"), out)


if __name__ == "__main__":
    unittest.main()
