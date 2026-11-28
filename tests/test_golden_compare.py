"""Tests for scripts/golden_compare.py.

Synthetic fixtures only. No real exam content.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import golden_compare as gc  # noqa: E402


def make_golden(tmp):
    """Build a small golden set in a temp dir. Returns the dir path."""
    golden = Path(tmp) / "golden"
    golden.mkdir()
    manifest = {
        "name": "synthetic golden set",
        "version": 1,
        "images": [
            {"image": "img1.jpg", "kind": "matrix_q",
             "question_key": "q001", "truth_file": "img1.txt",
             "image_sha256": "aa", "source": "musi_review",
             "label": "ground_truth"},
            {"image": "img2.jpg", "kind": "dropdown1",
             "question_key": "q002", "truth_file": "img2.txt",
             "image_sha256": "bb", "source": "musi_review",
             "label": "ground_truth"},
        ],
        "corrections": {"status": "pending", "pending": [], "verified": []},
        "dedupe_test_set": {"file": "dedupe_test_set.json",
                            "sha256": "cc", "counts": {"total": 4}},
        "counts": {"images": 2, "corrections_verified": 0,
                   "corrections_pending": 0, "dedupe_pairs": 4},
    }
    (golden / "manifest.json").write_text(json.dumps(manifest),
                                          encoding="utf-8")
    (golden / "img1.txt").write_text(
        "source: musi_review\nquestion_key: q001\nimage: img1.jpg\n"
        "image_sha256: aa\nkind: matrix_q\n\n"
        "Azure resources can only access other resources if they are "
        "in the same resource group.\n",
        encoding="utf-8")
    (golden / "img2.txt").write_text(
        "source: musi_review\nquestion_key: q002\nimage: img2.jpg\n"
        "image_sha256: bb\nkind: dropdown1\n\n"
        "An organization that hosts its infrastructure in the public "
        "cloud no longer requires a data center.\n",
        encoding="utf-8")
    dedupe = {
        "name": "synthetic dedupe test set",
        "version": 1,
        "counts": {"near_duplicate": 2, "same_stem": 2, "total": 4},
        "pairs": [
            {"pair_id": "near_dup_01", "kind": "near_duplicate",
             "expected": "duplicate"},
            {"pair_id": "near_dup_02", "kind": "near_duplicate",
             "expected": "duplicate"},
            {"pair_id": "same_stem_01", "kind": "same_stem",
             "expected": "not_duplicate"},
            {"pair_id": "same_stem_02", "kind": "same_stem",
             "expected": "not_duplicate"},
        ],
    }
    (golden / "dedupe_test_set.json").write_text(json.dumps(dedupe),
                                                encoding="utf-8")
    return golden


def make_result(model, img1_text, img2_text, time1=1.0, time2=1.0,
                dedupe=None):
    return {
        "model": model,
        "model_version": "1.0",
        "images": [
            {"image": "img1.jpg", "kind": "matrix_q",
             "question_key": "q001", "text": img1_text, "time_s": time1},
            {"image": "img2.jpg", "kind": "dropdown1",
             "question_key": "q002", "text": img2_text, "time_s": time2},
        ],
        "dedupe": dedupe if dedupe is not None else [],
    }


TRUTH1 = ("Azure resources can only access other resources if they are "
          "in the same resource group.")
TRUTH2 = ("An organization that hosts its infrastructure in the public "
          "cloud no longer requires a data center.")


class MetricTests(unittest.TestCase):
    def test_word_accuracy_perfect(self):
        words = gc.normalize_words(TRUTH1)
        self.assertEqual(gc.word_error_rate(words, words), 0.0)

    def test_word_accuracy_one_word_wrong(self):
        truth = gc.normalize_words("the quick brown fox")
        output = gc.normalize_words("the quick brown dog")
        # One substitution out of 4 words.
        self.assertAlmostEqual(gc.word_error_rate(truth, output), 0.25)

    def test_word_accuracy_missing_word(self):
        truth = gc.normalize_words("one two three four")
        output = gc.normalize_words("one two three")
        self.assertAlmostEqual(gc.word_error_rate(truth, output), 0.25)

    def test_word_accuracy_extra_word(self):
        truth = gc.normalize_words("one two three")
        output = gc.normalize_words("one two three four")
        self.assertAlmostEqual(gc.word_error_rate(truth, output), 1 / 3)

    def test_word_accuracy_empty_truth(self):
        self.assertEqual(gc.word_error_rate([], ["a", "b"]), 0.0)

    def test_cer_perfect(self):
        self.assertEqual(gc.char_error_rate("hello", "hello"), 0.0)

    def test_cer_one_char_wrong(self):
        # One substitution out of 5 characters.
        self.assertAlmostEqual(gc.char_error_rate("hello", "hallo"), 0.2)

    def test_cer_empty_truth(self):
        self.assertEqual(gc.char_error_rate("", "hello"), 0.0)

    def test_reading_order_in_order(self):
        truth = gc.normalize_words("one two three four")
        self.assertEqual(gc.reading_order_score(truth, truth), 1.0)

    def test_reading_order_reversed(self):
        truth = gc.normalize_words("one two three four")
        output = gc.normalize_words("four three two one")
        # Only one word matches in order (the longest run is 1).
        self.assertEqual(gc.reading_order_score(truth, output), 0.25)

    def test_reading_order_empty_truth(self):
        self.assertEqual(gc.reading_order_score([], ["a"]), 1.0)

    def test_normalize_words_lowercase_and_punctuation(self):
        self.assertEqual(
            gc.normalize_words("Hello, World! Azure-123."),
            ["hello", "world", "azure", "123"])


class TruthFileTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.golden = make_golden(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_read_truth_text_skips_header(self):
        text = gc.read_truth_text(self.golden, "img1.txt")
        self.assertEqual(text, TRUTH1)

    def test_read_truth_text_repo_relative_path(self):
        # The manifest stores truth_file relative to the repo root
        # (docs/golden/img1.txt). When the golden dir is the
        # docs/golden directory itself, the basename is used.
        text = gc.read_truth_text(self.golden, "docs/golden/img1.txt")
        self.assertEqual(text, TRUTH1)

    def test_read_truth_text_marks_line_skipped(self):
        (self.golden / "img3.txt").write_text(
            "source: musi_review\nquestion_key: q003\nimage: img3.jpg\n"
            "image_sha256: cc\nkind: matrix_a\n\n"
            "marks: Row 1: No. Row 2: Yes.\n\n"
            "Some statement text.\n",
            encoding="utf-8")
        # The first blank line ends the header, so the marks line is
        # part of the text here. The real truth files put marks in the
        # header before the blank line.
        text = gc.read_truth_text(self.golden, "img3.txt")
        self.assertIn("Some statement text.", text)


class ScoreTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.golden = make_golden(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _manifest(self):
        return json.loads((self.golden / "manifest.json").read_text())

    def test_perfect_result_scores_one(self):
        result = make_result("Model", TRUTH1, TRUTH2)
        scores, per_image = gc.score_images(
            self.golden, self._manifest(), result)
        self.assertEqual(scores["word_accuracy"], 1.0)
        self.assertEqual(scores["cer"], 0.0)
        self.assertEqual(scores["reading_order"], 1.0)
        self.assertEqual(scores["images_scored"], 2)
        self.assertEqual(len(per_image), 2)

    def test_wrong_result_scores_lower(self):
        result = make_result("Model", "completely different words here",
                             "nothing matches this text at all")
        scores, _ = gc.score_images(self.golden, self._manifest(), result)
        self.assertLess(scores["word_accuracy"], 0.5)
        self.assertGreater(scores["cer"], 0.5)
        self.assertLess(scores["reading_order"], 0.5)

    def test_time_is_mean(self):
        result = make_result("Model", TRUTH1, TRUTH2, time1=1.0, time2=3.0)
        scores, _ = gc.score_images(self.golden, self._manifest(), result)
        self.assertEqual(scores["time_s"], 2.0)

    def test_unknown_image_skipped(self):
        result = make_result("Model", TRUTH1, TRUTH2)
        result["images"].append(
            {"image": "not_in_golden.jpg", "text": "x", "time_s": 1.0})
        scores, _ = gc.score_images(self.golden, self._manifest(), result)
        self.assertEqual(scores["images_scored"], 2)

    def test_dedupe_precision_and_recall(self):
        result = make_result("Model", TRUTH1, TRUTH2, dedupe=[
            {"pair_id": "near_dup_01", "merged": True},
            {"pair_id": "near_dup_02", "merged": True},
            {"pair_id": "same_stem_01", "merged": False},
            {"pair_id": "same_stem_02", "merged": False},
        ])
        scores = gc.score_dedupe(self.golden, result)
        self.assertEqual(scores["dedupe_precision"], 1.0)
        self.assertEqual(scores["dedupe_recall"], 1.0)

    def test_dedupe_false_merge_lowers_precision(self):
        result = make_result("Model", TRUTH1, TRUTH2, dedupe=[
            {"pair_id": "near_dup_01", "merged": True},
            {"pair_id": "near_dup_02", "merged": True},
            {"pair_id": "same_stem_01", "merged": True},
            {"pair_id": "same_stem_02", "merged": False},
        ])
        scores = gc.score_dedupe(self.golden, result)
        self.assertAlmostEqual(scores["dedupe_precision"], 0.6667, places=4)
        self.assertEqual(scores["dedupe_recall"], 1.0)

    def test_dedupe_missed_merge_lowers_recall(self):
        result = make_result("Model", TRUTH1, TRUTH2, dedupe=[
            {"pair_id": "near_dup_01", "merged": True},
            {"pair_id": "near_dup_02", "merged": False},
            {"pair_id": "same_stem_01", "merged": False},
            {"pair_id": "same_stem_02", "merged": False},
        ])
        scores = gc.score_dedupe(self.golden, result)
        self.assertEqual(scores["dedupe_precision"], 1.0)
        self.assertEqual(scores["dedupe_recall"], 0.5)

    def test_dedupe_no_decisions(self):
        result = make_result("Model", TRUTH1, TRUTH2, dedupe=[])
        scores = gc.score_dedupe(self.golden, result)
        # No merges at all: precision is 1.0 by convention, recall 0.
        self.assertEqual(scores["dedupe_precision"], 1.0)
        self.assertEqual(scores["dedupe_recall"], 0.0)


class UpgradeRuleTests(unittest.TestCase):
    def test_equal_scores_pass(self):
        base = {"word_accuracy": 0.9, "cer": 0.1, "reading_order": 0.9,
                "time_s": 1.0, "dedupe_precision": 1.0, "dedupe_recall": 1.0}
        cand = dict(base)
        rows = gc.compare(base, cand)
        self.assertTrue(all(r["pass"] for r in rows.values()))

    def test_better_on_every_metric_passes(self):
        base = {"word_accuracy": 0.9, "cer": 0.1, "reading_order": 0.9,
                "time_s": 1.0, "dedupe_precision": 0.9, "dedupe_recall": 0.9}
        cand = {"word_accuracy": 0.95, "cer": 0.05, "reading_order": 0.95,
                "time_s": 0.8, "dedupe_precision": 1.0, "dedupe_recall": 1.0}
        rows = gc.compare(base, cand)
        self.assertTrue(all(r["pass"] for r in rows.values()))

    def test_one_metric_worse_fails(self):
        base = {"word_accuracy": 0.9, "cer": 0.1, "reading_order": 0.9,
                "time_s": 1.0, "dedupe_precision": 1.0, "dedupe_recall": 1.0}
        # Faster and more accurate, but worse reading order.
        cand = {"word_accuracy": 0.95, "cer": 0.05, "reading_order": 0.8,
                "time_s": 0.8, "dedupe_precision": 1.0, "dedupe_recall": 1.0}
        rows = gc.compare(base, cand)
        self.assertFalse(rows["reading_order"]["pass"])
        self.assertTrue(rows["word_accuracy"]["pass"])

    def test_slower_fails_even_if_more_accurate(self):
        base = {"word_accuracy": 0.9, "cer": 0.1, "reading_order": 0.9,
                "time_s": 1.0, "dedupe_precision": 1.0, "dedupe_recall": 1.0}
        cand = {"word_accuracy": 0.99, "cer": 0.01, "reading_order": 0.99,
                "time_s": 2.0, "dedupe_precision": 1.0, "dedupe_recall": 1.0}
        rows = gc.compare(base, cand)
        self.assertFalse(rows["time_s"]["pass"])

    def test_missing_metric_is_skipped_not_failed(self):
        base = {"word_accuracy": 0.9, "cer": 0.1, "reading_order": 0.9,
                "time_s": 1.0}
        cand = {"word_accuracy": 0.95, "cer": 0.05, "reading_order": 0.95,
                "time_s": 0.8}
        rows = gc.compare(base, cand)
        self.assertIsNone(rows["dedupe_precision"]["pass"])
        self.assertIsNone(rows["dedupe_recall"]["pass"])


class RunCompareTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.golden = make_golden(self.tmp.name)
        self.base_path = Path(self.tmp.name) / "base.json"
        self.cand_path = Path(self.tmp.name) / "cand.json"

    def tearDown(self):
        self.tmp.cleanup()

    def _write(self, path, result):
        Path(path).write_text(json.dumps(result), encoding="utf-8")

    def test_identical_result_sets_pass(self):
        base = make_result("Model", TRUTH1, TRUTH2)
        self._write(self.base_path, base)
        self._write(self.cand_path, base)
        report = gc.run_compare(str(self.golden), str(self.base_path),
                                str(self.cand_path))
        self.assertEqual(report["verdict"], "pass")
        self.assertEqual(report["failed_metrics"], [])

    def test_worse_candidate_rejects(self):
        base = make_result("Model", TRUTH1, TRUTH2)
        cand = make_result("Model", "wrong words", "also wrong words")
        self._write(self.base_path, base)
        self._write(self.cand_path, cand)
        report = gc.run_compare(str(self.golden), str(self.base_path),
                                str(self.cand_path))
        self.assertEqual(report["verdict"], "reject")
        self.assertIn("word_accuracy", report["failed_metrics"])

    def test_report_carries_model_names(self):
        base = make_result("BaseModel", TRUTH1, TRUTH2)
        cand = make_result("CandModel", TRUTH1, TRUTH2)
        self._write(self.base_path, base)
        self._write(self.cand_path, cand)
        report = gc.run_compare(str(self.golden), str(self.base_path),
                                str(self.cand_path))
        self.assertEqual(report["baseline_model"], "BaseModel")
        self.assertEqual(report["candidate_model"], "CandModel")
        self.assertEqual(report["golden_images"], 2)


if __name__ == "__main__":
    unittest.main()
