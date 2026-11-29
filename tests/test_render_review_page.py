"""Tests for scripts/render_review_page.py (step 8b Phase 2).

Synthetic fixtures only; no real exam content, no network.
The tests check the page is self-contained (no external
URLs, no external scripts or fonts), the item rendering,
the OCR guess label, and the section split for large packs.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import render_review_page as rrp


def _item(qid, kind, question, stem="", options=None, marked=None,
          guess=None, images=None, queue="owner"):
    return {
        "qid": qid,
        "exam": "SYN-100",
        "run": "run1",
        "queue": queue,
        "hold_reasons": ["OCR overall confidence 70.6 is below 95"],
        "question_kind": kind,
        "question": question,
        "stem": stem,
        "options": options or {},
        "marked_answer": marked,
        "key_source": None,
        "pages": [1],
        "image_paths": images or [],
        "ocr_best_guess": guess,
    }


class RenderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.pack = self.root / "review" / "run1"
        (self.pack / "items").mkdir(parents=True)
        self.items = [
            _item("q001", "text_right", "Is this text right?",
                  stem="Which service stores keys?",
                  options={"a": "Vault", "b": "Notes"},
                  marked="A", guess="Which service stores keys?",
                  images=["images/q001-1.png"]),
            _item("q002", "which_answer", "Which answer does the page mark?",
                  stem="Pick the right word.",
                  options={"a": "hot", "b": "cool"}, queue="research"),
            _item("q003", "type_it",
                  "Type the question, choices and answer",
                  guess="some guessed text"),
        ]
        for item in self.items:
            with open(self.pack / "items" / (item["qid"] + ".json"),
                      "w", encoding="utf-8") as fh:
                json.dump(item, fh)
        with open(self.pack / "manifest.json", "w",
                  encoding="utf-8") as fh:
            json.dump({"exam": "SYN-100", "run": "run1", "held": 3,
                       "owner_queue": 2, "research_queue": 1}, fh)
        self.out = self.pack / "index.html"

    def tearDown(self):
        self.tmp.cleanup()

    def _render(self, page_size=50):
        count, groups = rrp.render_page(self.pack, self.out, page_size)
        return count, groups, self.out.read_text(encoding="utf-8")

    def test_renders_all_items_in_one_group(self):
        count, groups, text = self._render()
        self.assertEqual(count, 3)
        self.assertEqual(groups, 1)
        for qid in ("q001", "q002", "q003"):
            self.assertIn('id="%s"' % qid, text)

    def test_no_external_urls_scripts_or_fonts(self):
        _, _, text = self._render()
        self.assertNotIn("http://", text)
        self.assertNotIn("https://", text)
        self.assertNotIn("<script src", text)
        self.assertNotIn("<link", text)
        self.assertNotIn("@import", text)

    def test_ocr_guess_is_labelled_a_guess(self):
        _, _, text = self._render()
        self.assertIn("OCR guess (not verified, never a key)", text)
        self.assertIn("Which service stores keys?", text)

    def test_options_are_clickable_radios(self):
        _, _, text = self._render()
        self.assertIn('name="ans-q001" value="a"', text)
        self.assertIn('name="ans-q001" value="b"', text)
        self.assertIn("Vault", text)
        self.assertIn("Notes", text)

    def test_yes_no_for_text_right(self):
        _, _, text = self._render()
        self.assertIn('name="ans-q001" value="yes"', text)
        self.assertIn('name="ans-q001" value="no"', text)

    def test_download_button_present(self):
        _, _, text = self._render()
        self.assertIn('id="dl"', text)
        self.assertIn("Download answers.json", text)

    def test_missing_image_gets_a_note_not_a_crash(self):
        _, _, text = self._render()
        self.assertIn("No page image in the pack.", text)

    def test_large_pack_splits_by_question_kind(self):
        # 60 items across three kinds: split into sections.
        for i in range(4, 61):
            kind = "text_right" if i % 2 else "which_answer"
            item = _item("q%03d" % i, kind, "Is this text right?")
            with open(self.pack / "items" / (item["qid"] + ".json"),
                      "w", encoding="utf-8") as fh:
                json.dump(item, fh)
        with open(self.pack / "manifest.json", "w",
                  encoding="utf-8") as fh:
            json.dump({"exam": "SYN-100", "run": "run1", "held": 60,
                       "owner_queue": 30, "research_queue": 30}, fh)
        count, groups, text = self._render()
        self.assertEqual(count, 60)
        self.assertEqual(groups, 3)
        self.assertIn("Sections:", text)
        self.assertIn('id="sec-text-right"', text)
        self.assertIn('id="sec-which-answer"', text)
        self.assertIn('id="sec-type-it"', text)


if __name__ == "__main__":
    unittest.main()
