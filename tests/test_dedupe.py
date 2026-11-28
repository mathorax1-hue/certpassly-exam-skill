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


if __name__ == "__main__":
    unittest.main()
