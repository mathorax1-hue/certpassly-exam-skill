"""Regression test for ORDER-017 T5 (patch p051): a type whose vendored
schema requires learner.media cannot export without it.

Run C (public run 47500037401) exported q008, an image_based_choice
question whose exhibit image has no OCR words, so the builder could
not write alt text and learner.media was empty. The site file then
failed validate_site with "$.questions[7].learner: 'media' is a
required property". The builder never invents alt text, so an exhibit
image with no OCR words leaves learner.media empty; exporting such a
question ships one the site schema rejects.

The fix holds the item instead: when the vendored per-type schema
requires learner.media and the built learner has none, export_one
holds the item with the reason "held_source_image; <type> requires
learner.media but no exhibit image has alt text" (ORDER-020 W0, p057:
the reason head is the machine-readable source code), kept in the run
report and the next research queue. Five types require it (active_screen,
hotspot_multi, hotspot_single, image_based_choice,
multimedia_stimulus), measured from the vendored files.

All fixtures are synthetic; no real exam text or key is used.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor" / "certpassly-exam-pipeline"
sys.path.insert(0, str(VENDOR / "scripts"))

import build_technical_export as bte


def _image_item(key, images):
    return {
        "question_key": key,
        "stem": "Refer to the exhibit. Which option is correct?",
        "options": {"a": "First option", "b": "Second option",
                    "c": "Third option", "d": "Fourth option"},
        "answer_raw": "C",
        "question_images": images,
    }


class MediaRequiredHoldTests(unittest.TestCase):
    def test_five_types_require_media(self):
        for typ in ("active_screen", "hotspot_multi", "hotspot_single",
                    "image_based_choice", "multimedia_stimulus"):
            self.assertTrue(bte._type_requires_media(typ), typ)

    def test_other_types_do_not_require_media(self):
        for typ in ("single_choice", "multiple_select", "true_false",
                    "ordering", "matching", "text_cloze"):
            self.assertFalse(bte._type_requires_media(typ), typ)

    def test_unknown_type_does_not_require_media(self):
        self.assertFalse(bte._type_requires_media("no_such_type"))

    def test_missing_media_hold_names_type(self):
        question = {"question_key": "TEST-P051-q001", "type": "image_based_choice",
                    "learner": {"stem": [], "choices": []}, "answer": {}}
        reason = bte._missing_media_hold({}, question, "image_based_choice")
        self.assertEqual(
            reason,
            "held_source_image; image_based_choice requires learner.media "
            "but no exhibit image has alt text")

    def test_missing_media_hold_empty_when_media_present(self):
        question = {"question_key": "TEST-P051-q001", "type": "image_based_choice",
                    "learner": {"media": [{"url": "/storage/TEST/media/p-1.jpg",
                                           "alt": "exhibit label"}]},
                    "answer": {}}
        self.assertEqual(
            bte._missing_media_hold({}, question, "image_based_choice"), "")

    def test_missing_media_hold_empty_when_type_does_not_require_it(self):
        question = {"question_key": "TEST-P051-q002", "type": "single_choice",
                    "learner": {"stem": [], "choices": []}, "answer": {}}
        self.assertEqual(
            bte._missing_media_hold({}, question, "single_choice"), "")

    def test_export_one_holds_media_less_image_item(self):
        item = _image_item("TEST-P051-q001", ["p-1_1.jpg"])
        q, hold, result, gate = bte.export_one(
            item, None, None, "TEST-P051", "Some Domain", 0.9, fid_cfg=None)
        self.assertIsNotNone(q)
        self.assertIsNotNone(hold)
        self.assertEqual(
            hold["reason"],
            "held_source_image; image_based_choice requires learner.media "
            "but no exhibit image has alt text")

    def test_export_one_exports_image_item_with_alt_text(self):
        item = _image_item("TEST-P051-q002", ["p-1_1.jpg"])
        ocr = {"images": [{"file": "p-1_1.jpg",
                           "words": [{"text": "exhibit"}, {"text": "label"}]}]}
        q, hold, result, gate = bte.export_one(
            item, None, ocr, "TEST-P051", "Some Domain", 0.9, fid_cfg=None)
        self.assertIsNone(hold)
        self.assertEqual(
            q["learner"]["media"],
            [{"url": "/storage/TEST-P051/media/p-1_1.jpg", "alt": "exhibit label"}])

    def test_export_one_does_not_hold_single_choice_without_media(self):
        item = {
            "question_key": "TEST-P051-q003",
            "stem": "Which option is correct?",
            "options": {"a": "First option", "b": "Second option",
                        "c": "Third option", "d": "Fourth option"},
            "answer_raw": "C",
        }
        q, hold, result, gate = bte.export_one(
            item, None, None, "TEST-P051", "Some Domain", 0.9, fid_cfg=None)
        self.assertEqual(result["type"], "single_choice")
        self.assertIsNone(hold)


if __name__ == "__main__":
    unittest.main()
