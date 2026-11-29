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

    def test_terms_defs_from_ocr_lines(self):
        terms, defs = B.terms_defs_from_ocr_lines(self._visual())
        self.assertEqual(terms, ["Azure Government", "GDPR", "ISO", "NIST"])
        self.assertEqual(len(defs), 4)
        self.assertTrue(defs[0].startswith("An organization that defines international"))

    def test_long_left_column_line_is_not_a_term(self):
        # A long left-column line is definition text, not a term:
        # it is dropped from the terms column by the length filter.
        visual = {"ocr": [
            ocr_line("A very long definition sentence that is not a term at all", 0.04, 0.21),
            ocr_line("Short Term", 0.04, 0.41),
            ocr_line("A second definition here for testing purposes today.", 0.57, 0.21),
            ocr_line("A third definition here for testing purposes today.", 0.57, 0.41),
        ]}
        terms, defs = B.terms_defs_from_ocr_lines(visual)
        self.assertEqual(terms, ["Short Term"])
        self.assertEqual(len(defs), 2)

    def test_wrapped_term_merges(self):
        # A wrapped service name ('Azure Cognitive' + 'Services')
        # merges into one term; a lone 'Services' header at the top
        # is filtered, but the fragment inside the column is kept.
        visual = {"ocr": [
            ocr_line("Services", 0.04, 0.02),
            ocr_line("Azure Cognitive", 0.04, 0.21),
            ocr_line("Services", 0.04, 0.29),
            ocr_line("Azure DevOps", 0.04, 0.41),
            ocr_line("A first definition here for testing.", 0.57, 0.21),
            ocr_line("A second definition here for testing.", 0.57, 0.41),
        ]}
        terms, _ = B.terms_defs_from_ocr_lines(visual)
        self.assertEqual(terms, ["Azure Cognitive Services", "Azure DevOps"])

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
        # The term for a definition must equal exactly one term; a
        # definition whose surrounding words match no term is a hold.
        answer = ("An organization that defines international Banana standards. "
                  "A second definition here for testing.")
        pairs, err = B.parse_drag_drop_pairs(
            answer, ["ISO", "NIST"],
            ["An organization that defines international standards.",
             "A second definition here for testing."])
        self.assertIsNone(pairs)
        self.assertIn("term not found", err)

    def test_pairs_reject_count_mismatch(self):
        # The term count must match the definition count. More
        # terms than definitions could be a distractor, but it
        # could also be a missing definition (q023: 3 services,
        # 2 scenarios in every source), and the builder cannot
        # tell the two apart, so it holds the item.
        pairs, err = B.parse_drag_drop_pairs(
            "Some answer text.", ["ISO", "NIST"],
            ["First definition here.", "Second definition here.",
             "Third definition here."])
        self.assertIsNone(pairs)
        self.assertIn("do not match", err)
        pairs, err = B.parse_drag_drop_pairs(
            "Some answer text.", ["ISO", "NIST", "GDPR"],
            ["First definition here.", "Second definition here."])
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


class Run530RegressionTests(unittest.TestCase):
    """Order 0.2.40 regression: run 46211438530 exported 28, not
    the rescore's 54, because the builder overwrote the upstream's
    correct 3-row Yes/No matrices with 2 merged sentence rows.

    The failure shape (sanitized statements, no real exam text):
    the ensemble OCR drops the period between statements 2 and 3
    (they are separated by a line break in the image, not a
    period), so the sentence split merges them into one row. The
    coordinate grouping (y position) still sees 3 rows. The
    builder must not overwrite rows the upstream already built,
    and when it does build it must prefer the coordinate count.
    """

    STATEMENTS = [
        "A standard support plan is included in a free account.",
        "A premier support plan can only be purchased by companies that have an enterprise agreement.",
        "Support from forums is only provided to companies that have a pay-as-you-go subscription.",
    ]

    def _ensemble_text(self):
        # The period between statements 2 and 3 is missing, as in
        # the real run 46211438530 ensemble read for q046.
        return ("Yes No " + self.STATEMENTS[0] + " " + self.STATEMENTS[1][:-1]
                + " " + self.STATEMENTS[2])

    def _ocr_lines(self):
        return {"ocr": [
            ocr_line("Yes", 0.55, 0.10),
            ocr_line("No", 0.70, 0.10),
            ocr_line(self.STATEMENTS[0], 0.04, 0.25),
            ocr_line(self.STATEMENTS[1], 0.04, 0.40),
            ocr_line(self.STATEMENTS[2], 0.04, 0.60),
        ]}

    def test_sentence_merge_is_caught_by_coordinate_count(self):
        # The sentence split alone gives 2 rows (statements 2 and 3
        # merged); the coordinate grouping gives 3. The parser must
        # return the 3 coordinate rows.
        rows = B.parse_yes_no_rows(self._ensemble_text(), self._ocr_lines())
        self.assertEqual(len(rows), 3)
        self.assertEqual(rows[1], self.STATEMENTS[1])
        self.assertEqual(rows[2], self.STATEMENTS[2])

    def test_existing_rows_are_not_overwritten(self):
        # The upstream already built the 3 correct rows. The builder
        # must leave them alone, even though the sentence split
        # would give a wrong 2-row answer.
        visual = self._ocr_lines()
        visual["rows"] = [{"id": "r%d" % (i + 1), "text": s}
                          for i, s in enumerate(self.STATEMENTS)]
        split_item = {
            "question_key": "q046",
            "stem": ("HOTSPOT For each of the following statements, select "
                     "Yes if the statement is true. Otherwise, select No."),
            "question_images": ["p-304_1.jpg"],
            "answer_images": ["p-305_1.jpg"],
        }
        by_image = {
            "p-304_1.jpg": {"text": self._ensemble_text(), "held": False},
            "p-305_1.jpg": {"text": self._ensemble_text(), "held": False},
        }
        built = B.build_structure_for_item("q046", split_item, visual, by_image)
        self.assertEqual(built["kind"], "none")
        self.assertIn("not overwritten", built["reason"])

    def test_full_run_path_preserves_exported_rows_and_builds_missing(self):
        # The real run path: split.json, ensemble.json and
        # visual_draft.json files in a run dir, build_structure
        # called the way run_three_phase stage 2b calls it. One
        # item already has upstream rows (must be preserved); one
        # has none (must get 3 coordinate rows, not 2 merged ones).
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            split = {
                "q046": {
                    "question_key": "q046",
                    "stem": ("HOTSPOT For each of the following statements, "
                             "select Yes if the statement is true. Otherwise, select No."),
                    "question_images": ["p-304_1.jpg"],
                    "answer_images": ["p-305_1.jpg"],
                },
                "q053": {
                    "question_key": "q053",
                    "stem": ("HOTSPOT For each of the following statements, "
                             "select Yes if the statement is true. Otherwise, select No."),
                    "question_images": ["p-321_1.jpg"],
                    "answer_images": ["p-322_1.jpg"],
                },
            }
            ensemble = {"results": [
                {"image": "p-304_1.jpg", "text": self._ensemble_text(),
                 "held": False},
                {"image": "p-305_1.jpg", "text": self._ensemble_text(),
                 "held": False},
                {"image": "p-321_1.jpg",
                 "text": ("Answer Area Statements Yes No First statement is true. "
                          "Second statement is false Third statement is true."),
                 "held": False},
                {"image": "p-322_1.jpg",
                 "text": ("Answer Area Statements Yes No First statement is true. "
                          "Second statement is false Third statement is true."),
                 "held": False},
            ]}
            visual = {
                "q046": dict(self._ocr_lines(), rows=[
                    {"id": "r%d" % (i + 1), "text": s}
                    for i, s in enumerate(self.STATEMENTS)]),
                "q053": {"ocr": [
                    ocr_line("Statements", 0.35, 0.16),
                    ocr_line("First statement is true.", 0.04, 0.34),
                    ocr_line("Second statement is false.", 0.04, 0.55),
                    ocr_line("Third statement is true.", 0.04, 0.76),
                ]},
            }
            split_path = tmp / "split.json"
            ens_path = tmp / "ensemble.json"
            vis_path = tmp / "visual_draft.json"
            out_path = tmp / "structure.json"
            split_path.write_text(json.dumps(split), encoding="utf-8")
            ens_path.write_text(json.dumps(ensemble), encoding="utf-8")
            vis_path.write_text(json.dumps(visual), encoding="utf-8")
            result = B.build_structure(split_path, ens_path, vis_path,
                                       out_path, dry_run=False)
            # q046 keeps its upstream rows, untouched.
            self.assertEqual(result["items"]["q046"]["kind"], "none")
            self.assertIn("not overwritten",
                          result["items"]["q046"]["reason"])
            # q053 gets 3 rows, not the 2 merged sentence rows.
            self.assertEqual(result["items"]["q053"]["kind"], "yes_no")
            self.assertEqual(len(result["items"]["q053"]["rows"]), 3)
            # The written visual draft still has q046's original rows.
            written = json.loads(vis_path.read_text(encoding="utf-8"))
            self.assertEqual(
                [r["text"] for r in written["q046"]["rows"]],
                self.STATEMENTS)
            self.assertEqual(len(written["q053"]["rows"]), 3)


class Run715RegressionTests(unittest.TestCase):
    """Order 0.2.41 regression: run 46220187715 exported 29, not 42,
    because the export stage discarded the builder's DRAG DROP
    _structure (with_structure popped it and re-derived from text,
    which has no pairs) and because the builder wrote the key in
    the wrong shape (slot label -> term text) for the fidelity
    gate, which expects item index -> slot index.

    The failure shape (sanitized terms/definitions, no real exam
    text): four terms in a left column, four definitions in a
    right column, the answer text embedding each term in its
    definition. The builder pairs them; the key must map each
    term's index in items to its definition's index in slots,
    both as strings, so the gate's "key must place every item"
    check passes.
    """

    TERMS = ["Azure Government", "GDPR", "ISO", "NIST"]
    DEFINITIONS = [
        "An organization that defines international standards across all industries.",
        "An organization that defines standards used by the United States government.",
        "A European policy that regulates data privacy and data protection.",
        "A dedicated public cloud for federal and state agencies in the United States.",
    ]
    ANSWER = ("An organization that defines international ISO standards "
              "across all industries An organization that defines standards "
              "used by NIST the United States government. A European policy "
              "that regulates data privacy GDPR and data protection. "
              "A dedicated public cloud for federal and state Azure Government "
              "agencies in the United States.")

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

    def test_drag_drop_key_is_item_index_to_slot_index(self):
        # The real run path: split.json, ensemble.json and
        # visual_draft.json files in a run dir, build_structure
        # called the way run_three_phase stage 2b calls it.
        import json
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            split = {
                "q001": {
                    "question_key": "q001",
                    "stem": ("DRAG DROP Match the terms to the "
                             "appropriate definitions."),
                    "question_images": ["p-100_1.jpg"],
                    "answer_images": ["p-101_1.jpg"],
                },
            }
            ensemble = {"results": [
                {"image": "p-100_1.jpg",
                 "text": "DRAG DROP Match the terms to the appropriate definitions.",
                 "held": False},
                {"image": "p-101_1.jpg", "text": self.ANSWER, "held": False},
            ]}
            visual = {"q001": self._visual()}
            split_path = tmp / "split.json"
            ens_path = tmp / "ensemble.json"
            vis_path = tmp / "visual_draft.json"
            out_path = tmp / "structure.json"
            split_path.write_text(json.dumps(split), encoding="utf-8")
            ens_path.write_text(json.dumps(ensemble), encoding="utf-8")
            vis_path.write_text(json.dumps(visual), encoding="utf-8")
            result = B.build_structure(split_path, ens_path, vis_path,
                                       out_path, dry_run=False)
            self.assertEqual(result["items"]["q001"]["kind"], "drag_drop")
            written = json.loads(split_path.read_text(encoding="utf-8"))
            struct = written["q001"]["_structure"]
            self.assertEqual(struct["type"], "drag_drop")
            self.assertEqual(struct["items"], self.TERMS)
            self.assertEqual(struct["slots"], self.DEFINITIONS)
            # pairs in definition order: ISO->def1, NIST->def2,
            # GDPR->def3, Azure Government->def4. The key maps each
            # term's index in items to its definition's index in
            # slots: ISO is items[2] -> slots[0], NIST items[3] ->
            # slots[1], GDPR items[1] -> slots[2], Azure Government
            # items[0] -> slots[3]. 0.2.43 (p013): stable string ids
            # (item-<i> -> slot-<j>); a JSON object whose keys are the
            # consecutive strings "0","1","2",... is read by PHP
            # json_decode as a list, so the site rejects the key.
            self.assertEqual(struct["key"],
                             {"item-2": "slot-0", "item-3": "slot-1",
                              "item-1": "slot-2", "item-0": "slot-3"})
            # The key passes the fidelity gate's shape check: every
            # item index once, every value a slot index that exists.
            self.assertEqual(set(struct["key"]),
                             {"item-%d" % i for i in range(len(self.TERMS))})
            self.assertTrue(all(v.startswith("slot-") and v[5:].isdigit()
                                and int(v[5:]) < len(self.DEFINITIONS)
                                for v in struct["key"].values()))


class OcrLinesFallbackTests(unittest.TestCase):
    """Order 0.2.42: when the ensemble answer text is empty (the
    ensemble held the answer image, so there is no answer text) or
    does not pair, the DRAG DROP pairing tries the Tesseract OCR-lines
    text (the same image read by a local model) for the same
    candidate. The pairing rules are unchanged: exact term match,
    >=70 percent definition match, no term used twice.

    The failure shape (sanitized, no real exam text): four terms in
    a left column, four definitions in a right column, the answer
    image held by the ensemble so its text is empty. The OCR lines
    in reading order interleave each term with its definition, so
    the fallback text pairs them.
    """

    TERMS = ["Azure Government", "GDPR", "ISO", "NIST"]
    DEFINITIONS = [
        "An organization that defines international standards across all industries.",
        "An organization that defines standards used by the United States government.",
        "A European policy that regulates data privacy and data protection.",
        "A dedicated public cloud for federal and state agencies in the United States.",
    ]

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

    def _split_item(self):
        return {"question_key": "qtest",
                "stem": "DRAG DROP Match the terms to the appropriate definitions.",
                "question_images": ["p-100_1.jpg"],
                "answer_images": ["p-101_1.jpg"]}

    def test_fallback_pairs_when_ensemble_answer_is_empty(self):
        # The ensemble held the answer image, so there is no answer
        # text. The OCR lines still pair the terms.
        by_image = {
            "p-100_1.jpg": {"text": "DRAG DROP Match the terms to the appropriate definitions.",
                            "held": False},
            "p-101_1.jpg": {"text": "", "held": True},
        }
        built = B.build_structure_for_item("qtest", self._split_item(),
                                           self._visual(), by_image)
        self.assertEqual(built["kind"], "drag_drop", built)
        self.assertTrue(built["source"].startswith("ocr_lines+"), built)
        self.assertEqual(len(built["pairs"]), 4)
        self.assertEqual({t for t, _ in built["pairs"]}, set(self.TERMS))

    def test_fallback_not_used_when_ensemble_pairs(self):
        # When the ensemble answer text pairs, the fallback is not
        # needed and the source stays ensemble.
        answer = ("An organization that defines international ISO standards "
                  "across all industries An organization that defines standards "
                  "used by NIST the United States government. A European policy "
                  "that regulates data privacy GDPR and data protection. "
                  "A dedicated public cloud for federal and state Azure Government "
                  "agencies in the United States.")
        by_image = {
            "p-100_1.jpg": {"text": "DRAG DROP Match the terms to the appropriate definitions.",
                            "held": False},
            "p-101_1.jpg": {"text": answer, "held": False},
        }
        built = B.build_structure_for_item("qtest", self._split_item(),
                                           self._visual(), by_image)
        self.assertEqual(built["kind"], "drag_drop", built)
        self.assertTrue(built["source"].startswith("ensemble+"), built)


if __name__ == "__main__":
    unittest.main()
