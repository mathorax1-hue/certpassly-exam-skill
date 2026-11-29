"""Tests for Phase 0 dedupe (scripts/dedupe.py).

Synthetic fixtures only, no real exam content. Covers Pass 0a
(exact), Pass 0b (combined score), the stem collision rule, the site
rule check, and the dedupe report. Every rule has a pass and a fail
case.
"""
from __future__ import annotations

import json
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import dedupe  # noqa: E402


def q(key, stem, options, answer, rows=None, images=None):
    return {
        "question_key": key,
        "stem": stem,
        "options": options,
        "answer_raw": answer,
        "question_images": images or [],
    }


STEM_A = "A company is migrating its workloads to AWS. The company has sensitive data."
STEM_A2 = "A company is migrating its workloads to AWS. The company has critical data."
STEM_B = "An administrator is configuring Storage I O Control on five datastores."
OPTS_A = {
    "a": "Migrate the databases to Amazon EC2.",
    "b": "Migrate the databases to Amazon RDS.",
    "c": "Migrate the data to Amazon S3.",
    "d": "Migrate the database to Amazon DynamoDB.",
}
OPTS_A2 = {
    "a": "Migrate the databases to Amazon EC2 instances.",
    "b": "Migrate the databases to a Multi-AZ Amazon RDS.",
    "c": "Migrate the data to an Amazon S3 bucket.",
    "d": "Migrate the databases to Amazon DynamoDB.",
}
OPTS_B = {
    "a": "Enable Storage I O Control on each datastore.",
    "b": "Disable Storage I O Control on each datastore.",
    "c": "Create a new storage policy.",
    "d": "Delete the storage policy.",
}


class TestNormalize(unittest.TestCase):
    def test_normalize_text(self):
        self.assertEqual(
            dedupe.normalize_text("  Hello, World!  "),
            "hello world")
        self.assertEqual(dedupe.normalize_text("A-B_C 123"),
                         "a b c 123")

    def test_normalize_key_list(self):
        self.assertEqual(dedupe.normalize_key([0, 2]), ("0", "2"))
        self.assertEqual(dedupe.normalize_key([2, 0]), ("0", "2"))

    def test_normalize_key_letters(self):
        self.assertEqual(dedupe.normalize_key("AC"), ("a", "c"))
        self.assertEqual(dedupe.normalize_key("A"), ("a",))

    def test_normalize_key_dict(self):
        self.assertEqual(dedupe.normalize_key({"r1": "no", "r2": "yes"}),
                         ("r1=no", "r2=yes"))

    def test_rich_text_skips_block_type(self):
        # A paragraph block must not add the word "paragraph".
        blocks = [{"type": "paragraph",
                   "content": [{"text": "Hello world."}]}]
        self.assertEqual(dedupe.rich_text(blocks), "Hello world.")

    def test_rich_text_nested(self):
        blocks = [{"type": "paragraph",
                   "content": [{"text": "First "}, {"text": "second."}]}]
        self.assertEqual(dedupe.rich_text(blocks), "First  second.")


class TestNormalizeQuestion(unittest.TestCase):
    def test_extracted_format(self):
        nq = dedupe.normalize_question(
            q("q001", STEM_A, OPTS_A, "B"))
        self.assertEqual(nq["question_key"], "q001")
        self.assertEqual(nq["answer_key"], ("b",))
        self.assertEqual(len(nq["options"]), 4)
        self.assertTrue(nq["full_sha256"])

    def test_v2_format(self):
        v2 = {
            "question_key": "SAA-C03-q001",
            "type": "single_choice",
            "learner": {
                "stem": [{"type": "paragraph",
                          "content": [{"text": STEM_A}]}],
                "choices": [[{"type": "paragraph",
                              "content": [{"text": t}]}]
                            for t in OPTS_A.values()],
            },
            "answer": {"answer_key": [1]},
        }
        nq = dedupe.normalize_question(v2)
        self.assertEqual(nq["question_key"], "SAA-C03-q001")
        self.assertEqual(nq["answer_key"], ("1",))
        self.assertEqual(len(nq["options"]), 4)
        self.assertNotIn("paragraph", nq["stem_norm"])

    def test_options_dict_sorted(self):
        nq = dedupe.normalize_question(
            q("q001", STEM_A, {"b": "B text", "a": "A text"}, "A"))
        self.assertEqual(nq["options"], ["A text", "B text"])


class TestPass0a(unittest.TestCase):
    def test_exact_text_duplicate(self):
        qs = [dedupe.normalize_question(q("q001", STEM_A, OPTS_A, "B")),
              dedupe.normalize_question(q("q002", STEM_A, OPTS_A, "B"))]
        pairs = dedupe.pass_0a(qs)
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["kind"], "exact_text")
        self.assertEqual(pairs[0]["kept"], "q001")
        self.assertEqual(pairs[0]["held"], "q002")

    def test_exact_text_different_key_not_duplicate(self):
        qs = [dedupe.normalize_question(q("q001", STEM_A, OPTS_A, "B")),
              dedupe.normalize_question(q("q002", STEM_A, OPTS_A, "C"))]
        pairs = dedupe.pass_0a(qs)
        self.assertEqual(pairs, [])

    def test_exact_text_different_options_not_duplicate(self):
        qs = [dedupe.normalize_question(q("q001", STEM_A, OPTS_A, "B")),
              dedupe.normalize_question(q("q002", STEM_A, OPTS_B, "B"))]
        pairs = dedupe.pass_0a(qs)
        self.assertEqual(pairs, [])

    def test_exact_image_duplicate(self):
        h = "a" * 64
        qs = [dedupe.normalize_question(
                  q("q001", STEM_A, OPTS_A, "B", images=[{"sha256": h}])),
              dedupe.normalize_question(
                  q("q002", STEM_B, OPTS_B, "A", images=[{"sha256": h}]))]
        pairs = dedupe.pass_0a(qs)
        self.assertEqual(len(pairs), 1)
        self.assertEqual(pairs[0]["kind"], "exact_image")

    def test_no_images_no_image_duplicate(self):
        qs = [dedupe.normalize_question(q("q001", STEM_A, OPTS_A, "B")),
              dedupe.normalize_question(q("q002", STEM_A, OPTS_A, "B"))]
        pairs = dedupe.pass_0a(qs)
        self.assertEqual(
            [p for p in pairs if p["kind"] == "exact_image"], [])


class TestPass0b(unittest.TestCase):
    def test_near_duplicate_merged(self):
        qs = [dedupe.normalize_question(q("q001", STEM_A, OPTS_A, "B")),
              dedupe.normalize_question(q("q002", STEM_A2, OPTS_A2, "B"))]
        dups, colls = dedupe.pass_0b(qs, 0.619, 0.6208, 13)
        self.assertEqual(len(dups), 1)
        self.assertEqual(dups[0]["kept"], "q001")
        self.assertEqual(dups[0]["held"], "q002")
        self.assertTrue(dups[0]["same_key"])
        self.assertEqual(colls, [])

    def test_same_stem_different_options_is_collision(self):
        qs = [dedupe.normalize_question(q("q001", STEM_A, OPTS_A, "B")),
              dedupe.normalize_question(q("q002", STEM_A, OPTS_B, "B"))]
        dups, colls = dedupe.pass_0b(qs, 0.619, 0.6208, 13)
        self.assertEqual(dups, [])
        self.assertEqual(len(colls), 1)
        self.assertEqual(colls[0]["kind"], "stem_collision")
        self.assertEqual(colls[0]["question_a"], "q001")
        self.assertEqual(colls[0]["question_b"], "q002")

    def test_same_stem_different_key_is_collision(self):
        qs = [dedupe.normalize_question(q("q001", STEM_A, OPTS_A, "B")),
              dedupe.normalize_question(q("q002", STEM_A, OPTS_A, "C"))]
        dups, colls = dedupe.pass_0b(qs, 0.619, 0.6208, 13)
        self.assertEqual(dups, [])
        self.assertEqual(len(colls), 1)
        self.assertEqual(colls[0]["kind"], "stem_collision")

    def test_different_stem_not_merged(self):
        qs = [dedupe.normalize_question(q("q001", STEM_A, OPTS_A, "B")),
              dedupe.normalize_question(q("q002", STEM_B, OPTS_A, "B"))]
        dups, colls = dedupe.pass_0b(qs, 0.619, 0.6208, 13)
        self.assertEqual(dups, [])
        self.assertEqual(colls, [])

    def test_first_copy_kept_later_held(self):
        qs = [dedupe.normalize_question(q("q001", STEM_A, OPTS_A, "B")),
              dedupe.normalize_question(q("q002", STEM_A2, OPTS_A2, "B")),
              dedupe.normalize_question(q("q003", STEM_A2, OPTS_A2, "B"))]
        dups, _ = dedupe.pass_0b(qs, 0.619, 0.6208, 13)
        self.assertEqual(len(dups), 2)
        self.assertEqual({d["held"] for d in dups}, {"q002", "q003"})
        self.assertTrue(all(d["kept"] == "q001" for d in dups))

    def test_image_hash_alone_not_duplicate(self):
        # Same image hash but different stems and options: not a
        # duplicate. The image feature needs a text or option match.
        h = "a" * 64
        qs = [dedupe.normalize_question(
                  q("q001", STEM_A, OPTS_A, "B", images=[{"sha256": h}])),
              dedupe.normalize_question(
                  q("q002", STEM_B, OPTS_B, "A", images=[{"sha256": h}]))]
        dups, _ = dedupe.pass_0b(qs, 0.619, 0.6208, 13)
        self.assertEqual(dups, [])


class TestSiteRule(unittest.TestCase):
    def test_site_rule_same_stem_same_options_same_key(self):
        qs = [dedupe.normalize_question(q("q001", STEM_A, OPTS_A, "B")),
              dedupe.normalize_question(q("q002", STEM_A, OPTS_A, "B"))]
        dups, colls = dedupe.site_rule_check(qs)
        self.assertEqual(len(dups), 1)
        self.assertEqual(dups[0]["kind"], "site_rule_duplicate")
        self.assertEqual(colls, [])

    def test_site_rule_same_stem_different_options_is_collision(self):
        qs = [dedupe.normalize_question(q("q001", STEM_A, OPTS_A, "B")),
              dedupe.normalize_question(q("q002", STEM_A, OPTS_B, "B"))]
        dups, colls = dedupe.site_rule_check(qs)
        self.assertEqual(dups, [])
        self.assertEqual(len(colls), 1)
        self.assertEqual(colls[0]["kind"], "stem_collision")

    def test_site_rule_short_stem_ignored(self):
        qs = [dedupe.normalize_question(q("q001", "Short stem", OPTS_A, "B")),
              dedupe.normalize_question(q("q002", "Short stem", OPTS_A, "B"))]
        dups, colls = dedupe.site_rule_check(qs)
        self.assertEqual(dups, [])
        self.assertEqual(colls, [])

    def test_site_rule_stem_only_not_full_text(self):
        # Same stem, different options: the site warns (stem only),
        # while our validator (full text) would pass it.
        qs = [dedupe.normalize_question(q("q001", STEM_A, OPTS_A, "B")),
              dedupe.normalize_question(q("q002", STEM_A, OPTS_B, "C"))]
        dups, colls = dedupe.site_rule_check(qs)
        self.assertEqual(dups, [])
        self.assertEqual(len(colls), 1)


class TestDedupeExam(unittest.TestCase):
    def test_report_counts(self):
        qs = [dedupe.normalize_question(q("q001", STEM_A, OPTS_A, "B")),
              dedupe.normalize_question(q("q002", STEM_A, OPTS_A, "B")),
              dedupe.normalize_question(q("q003", STEM_A, OPTS_B, "B")),
              dedupe.normalize_question(q("q004", STEM_B, OPTS_B, "A"))]
        report = dedupe.dedupe_exam(qs, {}, "TEST")
        counts = report["counts"]
        self.assertEqual(counts["questions_in"], 4)
        self.assertEqual(counts["questions_kept"], 3)
        self.assertEqual(counts["duplicates_held"], 1)
        self.assertEqual(counts["exact_text"], 1)
        self.assertEqual(report["held_keys"], ["q002"])
        self.assertEqual(report["kept_keys"], ["q001", "q003", "q004"])
        self.assertEqual(counts["stem_collision"], 1)

    def test_report_has_no_question_text(self):
        qs = [dedupe.normalize_question(q("q001", STEM_A, OPTS_A, "B")),
              dedupe.normalize_question(q("q002", STEM_A, OPTS_A, "B"))]
        report = dedupe.dedupe_exam(qs, {}, "TEST")
        text = json.dumps(report)
        self.assertNotIn("migrating its workloads", text)
        self.assertNotIn("Migrate the databases", text)

    def test_duplicate_never_fails_exam(self):
        qs = [dedupe.normalize_question(q("q001", STEM_A, OPTS_A, "B")),
              dedupe.normalize_question(q("q002", STEM_A, OPTS_A, "B"))]
        report = dedupe.dedupe_exam(qs, {}, "TEST")
        self.assertEqual(report["counts"]["questions_kept"], 1)
        self.assertEqual(report["counts"]["duplicates_held"], 1)

    def test_thresholds_from_config(self):
        qs = [dedupe.normalize_question(q("q001", STEM_A, OPTS_A, "B")),
              dedupe.normalize_question(q("q002", STEM_A2, OPTS_A2, "B"))]
        thresholds = {
            "stem_jaccard_threshold": {"threshold": 0.619},
            "option_jaccard_threshold": {"threshold": 0.6208},
            "image_hamming_threshold": {"threshold": 13},
        }
        report = dedupe.dedupe_exam(qs, thresholds, "TEST")
        self.assertEqual(report["counts"]["near_duplicate"], 1)
        self.assertEqual(report["thresholds"]["stem_jaccard"], 0.619)


class TestBoilerplateStems(unittest.TestCase):
    """AZ-900 run 46183517328: 160 questions were held as exact-text
    duplicates of 4 boilerplate stems. The stems are instruction
    templates (the real content lives in the images), the options
    are empty and there is no key. They are not duplicates.

    The stems below are the Microsoft instruction templates from
    that run, not exam content: they name no question, no answer
    and no key.
    """

    YES_NO_STEM = (
        "HOTSPOT For each of the following statements, select Yes "
        "if the statement is true. Otherwise, select No. NOTE: Each "
        "correct selection is worth one point. Hot Area:")
    SENTENCE_STEM = (
        "HOTSPOT To complete the sentence, select the appropriate "
        "option in the answer area. Hot Area:")
    COMPLETE_STEM = (
        "HOTSPOT Select the answer that correctly completes the "
        "sentence. Hot Area:")
    DRAG_DROP_STEM = (
        "DRAG DROP Match the Azure service to the correct "
        "description. Instructions: To answer, drag the appropriate "
        "Azure service from the column on the left to its "
        "description on the right. Each service may be used once, "
        "more than once, or not at all. NOTE: Each correct "
        "selection is worth one point. Select and Place:")

    def test_boilerplate_stem_strips_to_empty(self):
        for stem in (self.YES_NO_STEM, self.SENTENCE_STEM,
                     self.COMPLETE_STEM):
            self.assertEqual(dedupe.strip_boilerplate(stem), "")

    def test_drag_drop_stem_strips_to_empty(self):
        # The whole stem is instruction template; no content remains.
        content = dedupe.strip_boilerplate(self.DRAG_DROP_STEM)
        self.assertEqual(content, "")

    def test_yes_no_group_not_duplicates(self):
        # q040 and two items held as duplicates of it in the run.
        # Different images, no options, no key.
        qs = [
            dedupe.normalize_question(q(
                "q040", self.YES_NO_STEM, {}, "",
                images=[{"sha256": "a" * 64}])),
            dedupe.normalize_question(q(
                "q041", self.YES_NO_STEM, {}, "",
                images=[{"sha256": "b" * 64}])),
            dedupe.normalize_question(q(
                "q042", self.YES_NO_STEM, {}, "",
                images=[{"sha256": "c" * 64}])),
        ]
        report = dedupe.dedupe_exam(qs, {}, "TEST")
        self.assertEqual(report["counts"]["duplicates_held"], 0)
        self.assertEqual(report["counts"]["questions_kept"], 3)

    def test_sentence_group_not_duplicates(self):
        qs = [
            dedupe.normalize_question(q(
                "q062", self.SENTENCE_STEM, {}, "",
                images=[{"sha256": "d" * 64}])),
            dedupe.normalize_question(q(
                "q063", self.SENTENCE_STEM, {}, "",
                images=[{"sha256": "e" * 64}])),
            dedupe.normalize_question(q(
                "q141", self.COMPLETE_STEM, {}, "",
                images=[{"sha256": "f" * 64}])),
        ]
        report = dedupe.dedupe_exam(qs, {}, "TEST")
        self.assertEqual(report["counts"]["duplicates_held"], 0)
        self.assertEqual(report["counts"]["questions_kept"], 3)

    def test_drag_drop_group_not_duplicates(self):
        # Same topic words, different images, no options, no key.
        qs = [
            dedupe.normalize_question(q(
                "q004", self.DRAG_DROP_STEM, {}, "",
                images=[{"sha256": "1" * 64}])),
            dedupe.normalize_question(q(
                "q007", self.DRAG_DROP_STEM, {}, "",
                images=[{"sha256": "2" * 64}])),
        ]
        report = dedupe.dedupe_exam(qs, {}, "TEST")
        self.assertEqual(report["counts"]["duplicates_held"], 0)
        self.assertEqual(report["counts"]["questions_kept"], 2)

    def test_real_duplicate_still_caught(self):
        # Same real stem, same options, same key: still a duplicate.
        qs = [dedupe.normalize_question(q("q001", STEM_A, OPTS_A, "B")),
              dedupe.normalize_question(q("q002", STEM_A, OPTS_A, "B"))]
        report = dedupe.dedupe_exam(qs, {}, "TEST")
        self.assertEqual(report["counts"]["duplicates_held"], 1)
        self.assertEqual(report["duplicates"][0]["kind"], "exact_text")

    def test_real_duplicate_with_boilerplate_prefix_still_caught(self):
        # A real question that starts with a HOTSPOT instruction
        # still matches when the real content is identical.
        stem = ("HOTSPOT " + STEM_A +
                " To answer, select the appropriate options in the "
                "answer area.")
        qs = [dedupe.normalize_question(q("q001", stem, OPTS_A, "B")),
              dedupe.normalize_question(q("q002", stem, OPTS_A, "B"))]
        report = dedupe.dedupe_exam(qs, {}, "TEST")
        self.assertEqual(report["counts"]["duplicates_held"], 1)


class TestMatrixRowsFromOcrTable(unittest.TestCase):
    """0.2.36 item 2: AZ-900 q166 and q178 in run 46200368944 are
    the same yes/no matrix question (same boilerplate stem, same
    three statements, same key), but the dedupe kept both, because
    it never read the matrix rows: for split items rows was always
    empty, and the boilerplate stem strips to nothing. The site
    validator then failed the run on the duplicate, and
    run_three_phase exited 1 without writing public-summary.json.
    The rows now come from the extract-stage ocr_table. The row
    texts below are synthetic; the shape (header rows, statement
    rows, first cell) mirrors the real ocr_table."""

    TABLE_A = [
        ["", "Statements", "Yes", "No"],
        ["A test town can have two mayors.", "", "", ""],
        ["A test town can be in two counties.", "", "", ""],
        ["A test town can span two time zones.", "", "", ""],
    ]
    TABLE_A_WITH_ANSWER_AREA = [
        ["Answer Area", "", "", ""],
        ["", "Statements", "Yes", "No"],
        ["A test town can have two mayors.", "", "", ""],
        ["A test town can be in two counties.", "", "", ""],
        ["A test town can span two time zones.", "", "", ""],
    ]
    TABLE_B = [
        ["", "Statements", "Yes", "No"],
        ["A test town has one library.", "", "", ""],
        ["A test town has one school.", "", "", ""],
    ]

    def _matrix_q(self, key, table):
        return {
            "question_key": key,
            "stem": TestBoilerplateStems.YES_NO_STEM,
            "options": {},
            "answer_raw": "",
            "question_images": ["p-%s_1.png" % key],
            "ocr_table": table,
        }

    def test_rows_from_ocr_table_skips_headers(self):
        rows = dedupe.rows_from_ocr_table(self.TABLE_A)
        self.assertEqual(rows, [
            "A test town can have two mayors.",
            "A test town can be in two counties.",
            "A test town can span two time zones.",
        ])
        rows = dedupe.rows_from_ocr_table(self.TABLE_A_WITH_ANSWER_AREA)
        self.assertEqual(rows, [
            "A test town can have two mayors.",
            "A test town can be in two counties.",
            "A test town can span two time zones.",
        ])
        self.assertEqual(dedupe.rows_from_ocr_table(None), [])
        self.assertEqual(dedupe.rows_from_ocr_table([]), [])

    def test_same_rows_same_boilerplate_stem_is_duplicate(self):
        # The q166/q178 case: same stem, same rows, same (empty) key.
        qs = [
            dedupe.normalize_question(self._matrix_q("q166", self.TABLE_A)),
            dedupe.normalize_question(self._matrix_q("q178", self.TABLE_A_WITH_ANSWER_AREA)),
        ]
        self.assertEqual(qs[0]["rows"], qs[1]["rows"])
        report = dedupe.dedupe_exam(qs, {}, "TEST")
        self.assertEqual(report["counts"]["duplicates_held"], 1)
        self.assertEqual(report["counts"]["questions_kept"], 1)
        self.assertEqual(report["duplicates"][0]["kind"], "exact_text")
        self.assertEqual(report["duplicates"][0]["kept"], "q166")
        self.assertEqual(report["duplicates"][0]["held"], "q178")

    def test_same_stem_different_rows_not_duplicate(self):
        # Same boilerplate stem, different statements: not the same
        # question. The boilerplate protection still holds.
        qs = [
            dedupe.normalize_question(self._matrix_q("q166", self.TABLE_A)),
            dedupe.normalize_question(self._matrix_q("q200", self.TABLE_B)),
        ]
        report = dedupe.dedupe_exam(qs, {}, "TEST")
        self.assertEqual(report["counts"]["duplicates_held"], 0)
        self.assertEqual(report["counts"]["questions_kept"], 2)


class TestEmptyStemHeldItems(unittest.TestCase):
    """Skill 0.2.33 empties the stem of a held item. Dedupe runs
    after the overlay, so it sees those empty stems. Two held items
    with empty stems must never be marked duplicates of each other,
    and a held item must never be marked a duplicate of a kept one
    on an empty stem."""

    def test_empty_stems_never_duplicate(self):
        qs = [
            dedupe.normalize_question(q("q001", "", {}, "")),
            dedupe.normalize_question(q("q002", "", {}, "")),
            dedupe.normalize_question(q("q003", "", {}, "")),
        ]
        report = dedupe.dedupe_exam(qs, {}, "TEST")
        self.assertEqual(report["counts"]["duplicates_held"], 0)
        self.assertEqual(report["counts"]["questions_kept"], 3)

    def test_empty_stem_not_duplicate_of_kept(self):
        qs = [
            dedupe.normalize_question(q("q001", STEM_A, OPTS_A, "B")),
            dedupe.normalize_question(q("q002", "", {}, "")),
        ]
        report = dedupe.dedupe_exam(qs, {}, "TEST")
        self.assertEqual(report["counts"]["duplicates_held"], 0)
        self.assertEqual(report["counts"]["questions_kept"], 2)

    def test_empty_key_is_no_key(self):
        # Two questions with no key are not "same key".
        self.assertEqual(dedupe.normalize_key(""), ())
        self.assertEqual(dedupe.normalize_key("   "), ())
        a = dedupe.normalize_question(q("q001", STEM_A, OPTS_A, ""))
        b = dedupe.normalize_question(q("q002", STEM_A, OPTS_A, ""))
        self.assertFalse(dedupe.same_key(a, b))

    def test_short_stem_never_duplicate(self):
        # A stem of only a few characters has no content to match.
        qs = [
            dedupe.normalize_question(q("q001", "What?", OPTS_A, "B")),
            dedupe.normalize_question(q("q002", "What?", OPTS_A, "B")),
        ]
        report = dedupe.dedupe_exam(qs, {}, "TEST")
        self.assertEqual(report["counts"]["duplicates_held"], 0)


class TestVisualRowsDedupe(unittest.TestCase):
    """Order 0.2.42: the dedupe compares the clean visual rows the
    export uses, not the noisy ocr_table rows. Two identical yes/no
    matrix questions whose ocr_table rows differ on OCR noise (a
    merged word, a glyph fragment) are held as duplicates when the
    visual draft has the same complete rows for both; without the
    visual draft the noisy ocr_table rows do not match and the
    duplicate reaches the site file, failing validate_site.
    Synthetic fixtures only.
    """
    STEM = ("HOTSPOT For each of the following statements, select Yes "
            "if the statement is true. Otherwise, select No.")
    ROWS = ["From the portal, you can distinguish services.",
            "After a service becomes available, it is no longer updated.",
            "When you create resources, you must recreate them."]

    def _item(self, key, ocr_rows):
        item = q(key, self.STEM, {}, "")
        item["ocr_table"] = ocr_rows
        return item

    def _visual(self):
        rows = [{"id": "r%d" % (i + 1), "text": t}
                for i, t in enumerate(self.ROWS)]
        return {"q001": {"rows": rows, "alt_read": {"rows": rows}},
                "q002": {"rows": rows, "alt_read": {"rows": rows}}}

    def test_visual_rows_catch_duplicate_ocr_table_misses(self):
        # q001's ocr_table rows are clean; q002's carry OCR noise
        # (a merged word and a glyph fragment), so the ocr_table
        # rows do not match. The visual draft has the same complete
        # rows for both, so they are duplicates.
        ocr_clean = [["Answer Area", "", "", ""],
                     ["", "Statements", "Yes", "No"],
                     [self.ROWS[0], "", "O", ""],
                     [self.ROWS[1], "", "", ""],
                     [self.ROWS[2], "", "", ""]]
        ocr_noisy = [["Answer Area", "", "", ""],
                     ["", "Statements", "Yes", "No"],
                     [self.ROWS[0], "", "O", ""],
                     ["After a service becomes available, the serviceis",
                      "", "", ""],
                     [self.ROWS[2], "", "", ""]]
        a = dedupe.normalize_question(self._item("q001", ocr_clean))
        b = dedupe.normalize_question(self._item("q002", ocr_noisy))
        self.assertNotEqual(a["full_text"], b["full_text"])
        visual = self._visual()
        a2 = dedupe.normalize_question(self._item("q001", ocr_clean),
                                       visual=visual)
        b2 = dedupe.normalize_question(self._item("q002", ocr_noisy),
                                       visual=visual)
        self.assertEqual(a2["full_text"], b2["full_text"])
        report = dedupe.dedupe_exam([a2, b2], {}, "TEST")
        self.assertEqual(report["counts"]["duplicates_held"], 1)
        self.assertEqual(report["duplicates"][0]["held"], "q002")
        self.assertEqual(report["duplicates"][0]["kept"], "q001")

    def test_alt_read_rows_win_over_fragment_top_level_rows(self):
        # The top-level rows are fragments (the upstream visual
        # analysis split the statements), but the alt_read rows are
        # complete. The dedupe uses the alt_read rows.
        rows = [{"id": "r%d" % (i + 1), "text": t}
                for i, t in enumerate(self.ROWS)]
        frag = [{"id": "r1", "text": self.ROWS[0]},
                {"id": "r2", "text": "it is no longer updated."},
                {"id": "r3", "text": "you must recreate them."}]
        visual = {"q001": {"rows": frag, "alt_read": {"rows": rows}},
                  "q002": {"rows": frag, "alt_read": {"rows": rows}}}
        a = dedupe.normalize_question(self._item("q001", []), visual=visual)
        b = dedupe.normalize_question(self._item("q002", []), visual=visual)
        self.assertEqual(a["rows"], self.ROWS)
        self.assertEqual(a["full_text"], b["full_text"])


if __name__ == "__main__":
    unittest.main()
