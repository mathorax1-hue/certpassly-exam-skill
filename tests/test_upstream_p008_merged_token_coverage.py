"""Tests for upstream patch v1.3.1-p008-merged-token-coverage.

A merged OCR token is a phantom, not a real word. When the OCR merges
two words into one token (for example "allindustries" for "all
industries"), that merged form is not in the PDF text layer and not in
the export, so it appears as a missing word and holds the item, even
though the export has the real words split. The patch replaces such a
src word by its pieces when the pieces appear consecutively in the
export, so the coverage check compares content, not tokenization, on
both sides (the merged form stops counting as missing, and its pieces
stop counting as extra). A word the PDF text layer contains is never
split, so a real word the export omits is never hidden. The dest side
also drops a single-character UI glyph ("l" from a vertical bar) that
is not in the PDF text layer and not in src. All fixtures here are
synthetic; no real exam text is used.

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
    return {"type": "single_choice", "matched_rules": [{"id": "single_choice"}]}


def _question(stem_text):
    return {"type": "single_choice",
            "learner": {"stem": [{"type": "paragraph", "content": [
                {"text": stem_text}]}]}}


@unittest.skipUnless(FID is not None, "needs a patched upstream checkout")
class MergedTokenTests(unittest.TestCase):
    def test_split_merged_finds_consecutive_pieces(self):
        dest = ["all", "industries", "define", "standards"]
        self.assertEqual(FID._split_merged("allindustries", dest),
                         ["all", "industries"])

    def test_split_merged_rejects_non_consecutive(self):
        # "all" and "industries" are in the export but not next to
        # each other, so they are not the split form of the word.
        dest = ["all", "other", "words", "industries"]
        self.assertIsNone(FID._split_merged("allindustries", dest))

    def test_split_merged_rejects_single_piece(self):
        dest = ["allindustries"]
        self.assertIsNone(FID._split_merged("allindustries", dest))

    def test_merged_token_not_a_missing_word(self):
        # The OCR merged "all" and "industries" into one token. The
        # PDF text layer has them split, the export has them split.
        # The merged form must not hold the item.
        statement = "An organization that defines standards across all industries."
        item = {"question_key": "qtest", "source_text": statement}
        words = [_w(w) for w in
                 ["An", "organization", "that", "defines", "standards",
                  "across", "allindustries."]]
        ocr = _ocr_item(words)
        out = FID.evaluate(item, _question(statement), _result(), ocr,
                           {"area": {"kind": "single_choice"}}, _cfg())
        self.assertNotIn("allindustries", out["missing_words"], out)
        self.assertEqual(out["missing_words"], [], out)

    def test_merged_token_pieces_not_extra_words(self):
        # The export has "all" and "industries" split; the src has
        # the merged form. After the split, neither side reports
        # the other as extra or missing.
        statement = "An organization that defines standards across all industries."
        item = {"question_key": "qtest", "source_text": statement}
        words = [_w(w) for w in
                 ["An", "organization", "that", "defines", "standards",
                  "across", "allindustries."]]
        ocr = _ocr_item(words)
        out = FID.evaluate(item, _question(statement), _result(), ocr,
                           {"area": {"kind": "single_choice"}}, _cfg())
        self.assertEqual(out["extra_words"], [], out)
        self.assertEqual(out["coverage_percent"], 100.0, out)

    def test_word_in_pdf_text_is_never_split(self):
        # The PDF text layer itself contains "allindustries" as one
        # word, so it is real content and must still be reported
        # missing when the export does not have it.
        statement = "An organization that defines standards across allindustries."
        item = {"question_key": "qtest", "source_text": statement}
        words = [_w(w) for w in
                 ["An", "organization", "that", "defines", "standards",
                  "across", "allindustries."]]
        ocr = _ocr_item(words)
        export_statement = ("An organization that defines standards "
                            "across all industries.")
        out = FID.evaluate(item, _question(export_statement), _result(),
                           ocr, {"area": {"kind": "single_choice"}},
                           _cfg())
        self.assertIn("allindustries", out["missing_words"], out)

    def test_single_char_glyph_not_an_extra_word(self):
        # The export read a vertical bar as a lone "l". It is not in
        # the PDF text layer and not in src, so it must not count as
        # an extra word.
        statement = "Select the correct option from the list."
        item = {"question_key": "qtest", "source_text": statement}
        words = [_w(w) for w in
                 ["Select", "the", "correct", "option", "from", "the",
                  "list."]]
        ocr = _ocr_item(words)
        export_statement = "Select the correct option from the list. l"
        out = FID.evaluate(item, _question(export_statement), _result(),
                           ocr, {"area": {"kind": "single_choice"}},
                           _cfg())
        self.assertNotIn("l", out["extra_words"], out)
        self.assertEqual(out["extra_words"], [], out)

    def test_real_single_letter_word_is_not_dropped(self):
        # A real single-letter word ("a") that is in the PDF text
        # layer is in src, so it is not an extra word and the
        # dest-side strip never touches it.
        statement = "Select a correct option from the list."
        item = {"question_key": "qtest", "source_text": statement}
        words = [_w(w) for w in
                 ["Select", "a", "correct", "option", "from", "the",
                  "list."]]
        ocr = _ocr_item(words)
        export_statement = "Select a correct option from the list."
        out = FID.evaluate(item, _question(export_statement), _result(),
                           ocr, {"area": {"kind": "single_choice"}},
                           _cfg())
        self.assertNotIn("a", out["extra_words"], out)
        self.assertNotIn("a", out["missing_words"], out)


if __name__ == "__main__":
    unittest.main()
