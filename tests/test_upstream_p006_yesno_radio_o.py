"""Tests for upstream patch v1.3.1-p006-yesno-radio-o.

A yes/no grid's radio-button circles are read by the ensemble as a
standalone "O". That glyph is not in the PDF text layer and not in
the export, so it appears as a missing word and holds the item. It
is UI chrome, not question content: the coverage source drops a
standalone "o" for a yes/no grid only when the page has a PDF text
layer and that layer does not contain it, and the export does not
contain it. A real "o" in the PDF text layer is never hidden, and
the filter never applies outside a yes/no grid. All fixtures here
are synthetic; no real exam text is used.

Skipped unless a patched upstream checkout is available (CERTPASSLY_UPSTREAM
or skill/vendor/certpassly-exam-pipeline).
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


def _ocr_item(words):
    text = " ".join(w["text"] for w in words)
    im = {"file": "page.jpg", "words": words,
          "passes": {"p0": {"text": text}, "p1": {"text": text}}}
    return {"images": [im], "agree": True}


def _result():
    return {"type": "yes_no_matrix", "matched_rules": [{"id": "yes_no_matrix"}]}


def _question(stem_text):
    return {"type": "yes_no_matrix",
            "learner": {"stem": [{"type": "paragraph", "content": [
                {"text": stem_text}]}]}}


STATEMENT = "A standard plan is included in a free account."
WORDS = [_w(w) for w in
         ["A", "standard", "plan", "is", "included", "in", "a",
          "free", "account."]]


@unittest.skipUnless(FID is not None, "needs a patched upstream checkout")
class RadioCircleTests(unittest.TestCase):
    def test_radio_circle_o_not_a_missing_word(self):
        # The ensemble reads a radio-button circle as a standalone
        # "O". It is not in the PDF text layer and not in the
        # export, so it must not hold the item.
        item = {"question_key": "qtest", "source_text": STATEMENT}
        ocr = _ocr_item(WORDS + [_w("O")])
        out = FID.evaluate(item, _question(STATEMENT), _result(), ocr,
                           {"area": {"kind": "yes_no_grid"}}, _cfg())
        self.assertNotIn("o", out["missing_words"], out)
        self.assertEqual(out["missing_words"], [], out)

    def test_real_o_in_pdf_text_is_never_hidden(self):
        # The PDF text layer itself contains a standalone "o", so
        # it is real content and must still be reported missing
        # when the export does not have it.
        item = {"question_key": "qtest",
                "source_text": "A standard plan o is included in a free account."}
        ocr = _ocr_item(WORDS + [_w("O")])
        out = FID.evaluate(item, _question(STATEMENT), _result(), ocr,
                           {"area": {"kind": "yes_no_grid"}}, _cfg())
        self.assertIn("o", out["missing_words"], out)

    def test_o_kept_outside_a_yes_no_grid(self):
        # The filter applies only to a yes/no grid; a dropdown
        # whose OCR reads a stray "O" still reports it.
        item = {"question_key": "qtest", "source_text": STATEMENT}
        ocr = _ocr_item(WORDS + [_w("O")])
        out = FID.evaluate(item, _question(STATEMENT), _result(), ocr,
                           {"area": {"kind": "dropdown_lists"}}, _cfg())
        self.assertIn("o", out["missing_words"], out)


if __name__ == "__main__":
    unittest.main()
