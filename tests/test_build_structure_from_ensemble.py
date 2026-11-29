"""Tests for scripts/build_structure_from_ensemble.py (order 0.2.37).

Fixtures are synthetic (no real exam text, keys or images): the
Yes/No rows mirror the AZ-900 run 46200368944 shape (statement
lines with x/y, a Statements Yes No header, wrapped lines), the
DRAG DROP fixtures mirror q001 (terms in a left column, definitions
in a right column, the answer text with each term embedded in its
definition), and the choice fixtures are generic A/B/C/D options.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import build_structure_from_ensemble as B


def ocr_line(text, x, y):
    return {"t": text, "x": x, "y": y, "c": 95}


class YesNoRowsTests(unittest.TestCase):
    def test_rows_from_ocr_lines(self):
        visual = {"ocr": [
            ocr_line("Answer Area", 0.16, 0.03),
            ocr_line("Statements", 0.35, 0.16),
            ocr_line("Yes", 0.82, 0.17),
            ocr_line("No", 0.94, 0.17),
            ocr_line("By creating additional resource groups in an Azure", 0.04, 0.34),
            ocr_line("subscription, additional costs are incurred.", 0.04, 0.42),
            ocr_line("By copying data to Azure over a VPN, extra", 0.04, 0.59),
            ocr_line("transfer costs are incurred.", 0.04, 0.66),
        ]}
        rows = B.rows_from_ocr_lines(visual)
        self.assertEqual(len(rows), 2)
        self.assertTrue(rows[0].startswith("By creating additional"))
        self.assertTrue(rows[0].endswith("incurred."))
        self.assertTrue(rows[1].startswith("By copying data"))

    def test_wrapped_line_merges_only_on_lowercase_start(self):
        # A wrapped line (no terminal punctuation, next starts
        # lowercase) merges; a complete line (ends with a period)
        # does not merge even when the next line starts lowercase.
        visual = {"ocr": [
            ocr_line("Azure China is operated by Microsoft.", 0.04, 0.38),
            ocr_line("Azure Government is available only to US", 0.04, 0.75),
            ocr_line("government agencies and their partners.", 0.04, 0.88),
        ]}
        rows = B.rows_from_ocr_lines(visual)
        self.assertEqual(len(rows), 2)
        self.assertEqual(rows[1],
                         "Azure Government is available only to US "
                         "government agencies and their partners.")

    def test_header_lines_are_skipped(self):
        visual = {"ocr": [
            ocr_line("Statements", 0.35, 0.16),
            ocr_line("Yes", 0.82, 0.17),
            ocr_line("First statement here is true.", 0.04, 0.34),
            ocr_line("Second statement here is false.", 0.04, 0.55),
        ]}
        rows = B.rows_from_ocr_lines(visual)
        self.assertEqual(rows, ["First statement here is true.",
                                "Second statement here is false."])

    def test_parse_yes_no_prefers_ensemble_sentences(self):
        text = ("Answer Area Statements Yes No First statement is true. "
                "Second statement is false.")
        rows = B.parse_yes_no_rows(text, {"ocr": []})
        self.assertEqual(rows, ["First statement is true",
                                "Second statement is false"])


class DragDropTests(unittest.TestCase):
    def _visual(self):
        return {"ocr": [
            ocr_line("Answer Options", 0.01, 0.01),
            ocr_line("Answer Area", 0.34, 0.02),
            ocr_line("Azure Government", 0.04, 0.21),
            ocr_line("An organization that defines international", 0.57, 0.14),
            ocr_line("standards across all industries.", 0.57, 0.22),
            ocr_line("GDPR", 0.04, 0.41),
            ocr_line("An organization that defines standards used by", 0.57, 0.35),
            ocr_line("the United States government.", 0.57, 0.42),
            ocr_line("ISO", 0.04, 0.61),
            ocr_line("A European policy that regulates data privacy", 0.57, 0.57),
            ocr_line("and data protection.", 0.57, 0.64),
            ocr_line("NIST", 0.04, 0.81),
            ocr_line("A dedicated public cloud for federal and state", 0.57, 0.77),
            ocr_line("agencies in the United States.", 0.57, 0.85),
        ]}

    def test_terms_from_left_column(self):
        terms = B.terms_from_left_column(self._visual())
        self.assertEqual(terms, ["Azure Government", "GDPR", "ISO", "NIST"])

    def test_long_left_column_line_is_not_a_term(self):
        visual = {"ocr": [
            ocr_line("A very long definition sentence that is not a term at all", 0.04, 0.21),
            ocr_line("Short Term", 0.04, 0.41),
        ]}
        self.assertEqual(B.terms_from_left_column(visual), ["Short Term"])

    def test_pairs_by_word_alignment(self):
        answer = ("An organization that defines international ISO standards "
                  "across all industries An organization that defines standards "
                  "used by NIST the United States government. A European policy "
                  "that regulates data privacy GDPR and data protection. "
                  "A dedicated public cloud for federal and state Azure Government "
                  "agencies in the United States.")
        terms = ["Azure Government", "GDPR", "ISO", "NIST"]
        definitions = [
            "An organization that defines international standards across all industries.",
            "An organization that defines standards used by the United States government.",
            "A European policy that regulates data privacy and data protection.",
            "A dedicated public cloud for federal and state agencies in the United States.",
        ]
        pairs, err = B.parse_drag_drop_pairs(answer, terms, definitions)
        self.assertEqual(err, "")
        self.assertEqual([t for t, _ in pairs],
                         ["ISO", "NIST", "GDPR", "Azure Government"])

    def test_pairs_reject_wrong_term(self):
        # The inserted words must equal exactly one term; a
        # definition whose inserted words match no term is a hold.
        answer = ("An organization that defines international Banana standards. "
                  "A second definition here for testing.")
        pairs, err = B.parse_drag_drop_pairs(
            answer, ["ISO", "NIST"],
            ["An organization that defines international standards.",
             "A second definition here for testing."])
        self.assertIsNone(pairs)
        self.assertIn("not a term", err)

    def test_pairs_reject_count_mismatch(self):
        pairs, err = B.parse_drag_drop_pairs(
            "Some answer text.", ["ISO", "NIST"],
            ["First definition here.", "Second definition here.",
             "Third definition here."])
        self.assertIsNone(pairs)
        self.assertIn("do not match", err)


class ChoiceOptionsTests(unittest.TestCase):
    def test_parse_choice_options(self):
        text = ("Which service is best? A. First option B. Second option "
                "C. Third option D. Fourth option")
        self.assertEqual(B.parse_choice_options(text), {
            "a": "First option", "b": "Second option",
            "c": "Third option", "d": "Fourth option"})

    def test_parse_choice_options_needs_two(self):
        self.assertIsNone(B.parse_choice_options("Only A. one option here"))


class BuildStructureTests(unittest.TestCase):
    def test_yes_no_item_gets_rows(self):
        split_item = {
            "question_key": "q040",
            "stem": "HOTSPOT For each of the following statements, select Yes if the statement is true.",
            "question_images": ["p-290_1.jpg"],
            "answer_images": ["p-291_1.jpg"],
        }
        visual = {"ocr": [
            ocr_line("Statements", 0.35, 0.16),
            ocr_line("First statement is true.", 0.04, 0.34),
            ocr_line("Second statement is false.", 0.04, 0.55),
        ]}
        by_image = {
            "p-290_1.jpg": {"text": "Statements Yes No First statement is true. Second statement is false.",
                            "held": False},
            "p-291_1.jpg": {"text": "Statements Yes No First statement is true. Second statement is false.",
                            "held": False},
        }
        built = B.build_structure_for_item("q040", split_item, visual, by_image)
        self.assertEqual(built["kind"], "yes_no")
        self.assertEqual(len(built["rows"]), 2)

    def test_unparseable_item_stays_held(self):
        split_item = {"question_key": "q999", "stem": "Some stem.",
                      "question_images": [], "answer_images": []}
        built = B.build_structure_for_item("q999", split_item, {}, {})
        self.assertEqual(built["kind"], "none")
        self.assertIn("reason", built)


if __name__ == "__main__":
    unittest.main()
