"""Tests for scripts/compute_dedupe_thresholds.py.

Synthetic fixtures only. No real exam content. The image hash test
uses a small synthetic image built with Pillow.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
import compute_dedupe_thresholds as dt  # noqa: E402

try:
    from PIL import Image
except ImportError:  # pragma: no cover
    Image = None


def text_pair(pair_id, expected, text_a, text_b):
    return {
        "pair_id": pair_id,
        "kind": "near_duplicate" if expected == "duplicate" else "same_stem",
        "expected": expected,
        "item_a": {"text": text_a},
        "item_b": {"text": text_b},
    }


class JaccardTests(unittest.TestCase):
    def test_identical_text_is_one(self):
        words = dt.normalize_words("the quick brown fox")
        self.assertEqual(dt.jaccard(words, words), 1.0)

    def test_disjoint_text_is_zero(self):
        self.assertEqual(
            dt.jaccard(dt.normalize_words("alpha beta"),
                       dt.normalize_words("gamma delta")), 0.0)

    def test_partial_overlap(self):
        a = dt.normalize_words("one two three four")
        b = dt.normalize_words("one two five six")
        self.assertAlmostEqual(dt.jaccard(a, b), 2 / 6)

    def test_empty_text_is_zero(self):
        self.assertEqual(dt.jaccard(set(), {"a"}), 0.0)

    def test_normalize_words_lowercase_and_punctuation(self):
        self.assertEqual(
            dt.normalize_words("Hello, World! Azure-123."),
            {"hello", "world", "azure", "123"})


class TextThresholdTests(unittest.TestCase):
    def test_picks_zero_false_merges_then_max_recall(self):
        pairs = [
            text_pair("dup_1", "duplicate",
                      "alpha beta gamma delta",
                      "alpha beta gamma epsilon"),
            text_pair("dup_2", "duplicate",
                      "one two three four five",
                      "one two three four six"),
            text_pair("not_1", "not_duplicate",
                      "alpha beta gamma delta",
                      "alpha beta zeta eta theta"),
            text_pair("not_2", "not_duplicate",
                      "red blue green",
                      "red blue yellow"),
        ]
        result, scored = dt.pick_text_threshold(pairs)
        self.assertEqual(result["false_merges"], 0)
        # The threshold must be above the highest not_duplicate
        # similarity, so no not_duplicate pair is merged.
        self.assertGreater(
            result["threshold"], result["max_not_duplicate_similarity"])
        self.assertGreaterEqual(result["recall"], 0.0)
        self.assertLessEqual(result["recall"], 1.0)

    def test_clean_separation_gives_full_recall(self):
        pairs = [
            text_pair("dup_1", "duplicate",
                      "alpha beta gamma delta epsilon",
                      "alpha beta gamma delta zeta"),
            text_pair("dup_2", "duplicate",
                      "one two three four five six",
                      "one two three four five seven"),
            text_pair("not_1", "not_duplicate",
                      "alpha beta gamma",
                      "red blue green yellow purple"),
            text_pair("not_2", "not_duplicate",
                      "one two three",
                      "seven eight nine ten eleven"),
        ]
        result, _ = dt.pick_text_threshold(pairs)
        self.assertEqual(result["false_merges"], 0)
        self.assertEqual(result["recall"], 1.0)

    def test_no_threshold_returns_none_when_all_overlap(self):
        # The not_duplicate pair has identical text (similarity 1.0),
        # so every candidate threshold merges it. No threshold gives
        # zero false merges, so the function returns None.
        pairs = [
            text_pair("dup_1", "duplicate",
                      "alpha beta gamma",
                      "alpha beta delta"),
            text_pair("not_1", "not_duplicate",
                      "alpha beta gamma delta",
                      "alpha beta gamma delta"),
        ]
        result, _ = dt.pick_text_threshold(pairs)
        self.assertIsNone(result)


@unittest.skipIf(Image is None, "Pillow is required")
class ImageHashTests(unittest.TestCase):
    def _gradient(self, size=(16, 16)):
        # A horizontal gradient: pixel values run 0 to 255 left to
        # right. A solid image has an all zero hash, so a gradient
        # is used here instead.
        image = Image.new("L", size)
        width, height = size
        for x in range(width):
            for y in range(height):
                image.putpixel((x, y), int(255 * x / max(width - 1, 1)))
        return image

    def _inverse_gradient(self, size=(16, 16)):
        image = Image.new("L", size)
        width, height = size
        for x in range(width):
            for y in range(height):
                image.putpixel((x, y), int(255 * (width - 1 - x)
                                           / max(width - 1, 1)))
        return image

    def test_identical_images_have_zero_distance(self):
        image = self._gradient()
        self.assertEqual(
            dt.hamming(dt.average_hash(image), dt.average_hash(image)), 0)

    def test_different_images_have_positive_distance(self):
        self.assertGreater(
            dt.hamming(dt.average_hash(self._gradient()),
                       dt.average_hash(self._inverse_gradient())), 0)

    def test_crop_image_uses_fractions(self):
        image = Image.new("RGB", (100, 50), (255, 255, 255))
        cropped = dt.crop_image(
            image, {"left": 0.0, "top": 0.0, "right": 0.5, "bottom": 1.0})
        self.assertEqual(cropped.size, (50, 50))

    def test_pick_image_threshold_clean_separation(self):
        # Build a synthetic image whose top half is a horizontal
        # gradient and whose bottom half is a vertical gradient, so
        # the two halves have different patterns (an average hash
        # normalizes away a global brightness difference, so the
        # halves must differ in pattern, not only in brightness).
        # The full vs inset crops are near identical; the top vs
        # bottom halves are different content.
        base = Image.new("RGB", (64, 64), (255, 255, 255))
        for x in range(64):
            for y in range(64):
                if y < 32:
                    shade = int(255 * x / 63)
                else:
                    shade = int(255 * y / 63)
                base.putpixel((x, y), (shade, shade, shade))
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "img.png"
            base.save(path)
            pairs = [
                {"pair_id": "crop_dup", "kind": "same_image_crop",
                 "expected": "duplicate", "image_path": "img.png",
                 "crop_a": {"left": 0.0, "top": 0.0,
                            "right": 1.0, "bottom": 1.0},
                 "crop_b": {"left": 0.05, "top": 0.05,
                            "right": 0.95, "bottom": 0.95}},
                {"pair_id": "crop_not", "kind": "same_image_crop",
                 "expected": "not_duplicate", "image_path": "img.png",
                 "crop_a": {"left": 0.0, "top": 0.0,
                            "right": 1.0, "bottom": 0.5},
                 "crop_b": {"left": 0.0, "top": 0.5,
                            "right": 1.0, "bottom": 1.0}},
            ]
            result, scored = dt.pick_image_threshold(pairs, tmp)
            self.assertEqual(result["false_merges"], 0)
            self.assertEqual(result["recall"], 1.0)
            self.assertLess(
                result["max_duplicate_distance"],
                result["min_not_duplicate_distance"])


if __name__ == "__main__":
    unittest.main()
