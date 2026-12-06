"""Synthetic tests for the media gates G91 to G93.

All fixtures are invented for these tests. No real exam content, no
real question text, no answer keys.
"""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

HELPERS = Path(__file__).resolve().parent / "_gates_helpers.py"
spec = importlib.util.spec_from_file_location("_gates_helpers", HELPERS)
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)


def _media(**overrides):
    record = {
        "name": "synthetic-exhibit.png",
        "extension": "png",
        "mime": "image/png",
        "size_bytes": 1024,
    }
    record.update(overrides)
    return record


def _v2_question(media=None, qtype="single_choice"):
    record = {
        "question_key": "q001",
        "type": qtype,
        "domain": "Synthetic Domain One",
        "learner": {
            "stem": "A synthetic question stem that is long enough "
                    "to pass the gate.",
            "choices": [{"text": "Alpha"}, {"text": "Beta"}],
            "media": media or [],
        },
        "answer": {"answer_key": [0]},
    }
    return record


class MediaGatesTest(unittest.TestCase):
    def test_g91_pass_media_upload(self):
        row = h.gate({"media": [_media()]}, "G91")
        self.assertEqual(row["status"], "pass")

    def test_g91_hold_forbidden_extension(self):
        row = h.gate({"media": [_media(name="script.php",
                                       extension="php",
                                       mime="application/x-php")]}, "G91")
        self.assertEqual(row["status"], "hold")
        self.assertIn("media_forbidden", row["reason"])

    def test_g91_hold_too_large(self):
        row = h.gate({"media": [_media(size_bytes=30_000_000)]}, "G91")
        self.assertEqual(row["status"], "hold")
        self.assertIn("media_too_large", row["reason"])

    def test_g91_hold_mime_mismatch(self):
        row = h.gate({"media": [_media(mime="image/jpeg")]}, "G91")
        self.assertEqual(row["status"], "hold")

    def test_g91_uncertain_no_media(self):
        row = h.gate({}, "G91")
        self.assertEqual(row["status"], "uncertain")

    def test_g92_pass_media_alt(self):
        question = _v2_question(media=[{
            "url": "https://www.vendor-official.example/img.png",
            "alt": "A synthetic exhibit image."}])
        row = h.gate({"v2": {"questions": [question]}}, "G92")
        self.assertEqual(row["status"], "pass")

    def test_g92_hold_missing_alt(self):
        question = _v2_question(media=[{
            "url": "https://www.vendor-official.example/img.png",
            "alt": ""}])
        row = h.gate({"v2": {"questions": [question]}}, "G92")
        self.assertEqual(row["status"], "hold")
        self.assertIn("media_alt_missing", row["reason"])

    def test_g92_uncertain_no_v2(self):
        row = h.gate({}, "G92")
        self.assertEqual(row["status"], "uncertain")

    def test_g93_pass_no_hotspot(self):
        row = h.gate({"v2": {"questions": [_v2_question()]}}, "G93")
        self.assertEqual(row["status"], "pass")

    def test_g93_hold_active_screen_without_image(self):
        question = _v2_question(media=[], qtype="active_screen")
        row = h.gate({"v2": {"questions": [question]}}, "G93")
        self.assertEqual(row["status"], "hold")
        self.assertIn("media_missing", row["reason"])


if __name__ == "__main__":
    unittest.main()
