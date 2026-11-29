"""Tests for scripts/apply_review_answers.py (step 8b Phase 3).

Synthetic fixtures only; no real exam content, no network.
The tests check validation per question kind, the research
citation requirement, the merge into an existing corrections
file, and the dry run.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import apply_review_answers as ara


def _item(qid, kind, queue="owner", options=None, stem="A stem.",
          marked=None, reasons=None):
    return {
        "qid": qid,
        "exam": "SYN-100",
        "run": "run1",
        "queue": queue,
        "hold_reasons": reasons or ["OCR overall confidence 70.6"],
        "question_kind": kind,
        "question": "Is this text right?",
        "stem": stem,
        "options": options or {},
        "marked_answer": marked,
        "key_source": None,
        "pages": [1],
        "image_paths": [],
        "ocr_best_guess": None,
    }


class ApplyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.pack = self.root / "review" / "run1"
        (self.pack / "items").mkdir(parents=True)
        self.items = [
            _item("q001", "text_right", options={"a": "Vault"}),
            _item("q002", "which_answer",
                  options={"a": "hot", "b": "cool"}),
            _item("q003", "type_it"),
            _item("q004", "which_answer", queue="research",
                  options={"a": "Field-level security on positions",
                           "b": "Page Layouts"}),
        ]
        for item in self.items:
            with open(self.pack / "items" / (item["qid"] + ".json"),
                      "w", encoding="utf-8") as fh:
                json.dump(item, fh)
        self.corrections = self.root / "owner-corrections.json"

    def tearDown(self):
        self.tmp.cleanup()

    def _answers(self, answers):
        path = self.root / "answers.json"
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"exam": "SYN-100", "run": "run1",
                       "answers": answers}, fh)
        return path

    def _read_corrections(self):
        data = json.loads(self.corrections.read_text())
        return {r["question_key"]: r for r in data["corrections"]}

    def test_yes_answer_is_accepted(self):
        path = self._answers([{"qid": "q001", "answer": "yes"}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(rejected, [])
        self.assertEqual([a["qid"] for a in accepted], ["q001"])
        rows = self._read_corrections()
        self.assertEqual(rows["q001"]["owner_decision"], "approved")
        self.assertEqual(rows["q001"]["corrected_by"], "owner")

    def test_no_answer_without_note_is_rejected(self):
        path = self._answers([{"qid": "q001", "answer": "no"}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(accepted, [])
        self.assertEqual(len(rejected), 1)
        self.assertIn("needs a note", rejected[0])
        self.assertFalse(self.corrections.is_file())

    def test_no_answer_with_note_corrects_the_stem(self):
        path = self._answers([{"qid": "q001", "answer": "no",
                               "note": "Fixed stem text."}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(rejected, [])
        rows = self._read_corrections()
        self.assertEqual(rows["q001"]["owner_decision"], "corrected")
        self.assertEqual(rows["q001"]["stem"], "Fixed stem text.")

    def test_which_answer_must_be_a_real_option(self):
        path = self._answers([{"qid": "q002", "answer": "z"}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(accepted, [])
        self.assertIn("must be one of", rejected[0])

    def test_which_answer_sets_the_key(self):
        path = self._answers([{"qid": "q002", "answer": "b"}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(rejected, [])
        rows = self._read_corrections()
        self.assertEqual(rows["q002"]["answer_raw"], "B")

    def test_type_it_needs_structured_fields(self):
        path = self._answers([{"qid": "q003", "answer": "typed"}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(accepted, [])
        self.assertIn("needs a stem", rejected[0])

    def test_type_it_writes_stem_options_and_key(self):
        path = self._answers([{"qid": "q003", "answer": "typed",
                               "stem": "What is the capital?",
                               "options": {"a": "Paris", "b": "Rome"},
                               "answer_raw": "a"}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(rejected, [])
        rows = self._read_corrections()
        self.assertEqual(rows["q003"]["stem"], "What is the capital?")
        self.assertEqual(rows["q003"]["options"],
                         {"a": "Paris", "b": "Rome"})
        self.assertEqual(rows["q003"]["answer_raw"], "A")

    def test_unknown_qid_is_rejected(self):
        path = self._answers([{"qid": "q999", "answer": "yes"}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(accepted, [])
        self.assertIn("no item for qid q999", rejected[0])

    def test_research_answer_without_citation_is_rejected(self):
        path = self._answers([{"qid": "q004", "answer": "a"}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(accepted, [])
        self.assertIn("no source_url", rejected[0])

    def test_which_answer_with_no_built_options_accepts_a_letter(self):
        # Screenshot questions have no built options; the options
        # live only on the page image, so one letter is accepted.
        item = _item("q005", "which_answer", queue="research",
                     options={})
        with open(self.pack / "items" / "q005.json", "w",
                  encoding="utf-8") as fh:
            json.dump(item, fh)
        path = self._answers([{"qid": "q005", "answer": "c",
                               "source_url": "https://example.test/docs",
                               "quote": "A quote.",
                               "confidence": "High"}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(rejected, [])
        self.assertEqual([a["qid"] for a in accepted], ["q005"])

    def test_which_answer_with_no_built_options_rejects_a_word(self):
        item = _item("q005", "which_answer", queue="research",
                     options={})
        with open(self.pack / "items" / "q005.json", "w",
                  encoding="utf-8") as fh:
            json.dump(item, fh)
        path = self._answers([{"qid": "q005", "answer": "banana",
                               "source_url": "https://example.test/docs",
                               "quote": "A quote.",
                               "confidence": "High"}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(accepted, [])
        self.assertIn("must be one letter", rejected[0])

    def test_research_answer_with_citation_is_accepted(self):
        path = self._answers([{"qid": "q004", "answer": "a",
                               "source_url": "https://example.test/docs",
                               "quote": "Field permissions control "
                                        "whether a user can see a field.",
                               "confidence": "High"}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(rejected, [])
        rows = self._read_corrections()
        self.assertEqual(rows["q004"]["answer_raw"], "A")
        self.assertEqual(rows["q004"]["key_source"], "researched")
        self.assertEqual(rows["q004"]["corrected_by"], "research")
        self.assertEqual(rows["q004"]["confidence"], "High")

    def test_merge_keeps_other_rows(self):
        with open(self.corrections, "w", encoding="utf-8") as fh:
            json.dump({"exam": "SYN-100", "corrections": [
                {"question_key": "q000", "owner_decision": "approved",
                 "stem": "Old.", "options": {}, "answer_raw": "A"}]},
                fh)
        path = self._answers([{"qid": "q001", "answer": "yes"}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(rejected, [])
        rows = self._read_corrections()
        self.assertIn("q000", rows)
        self.assertIn("q001", rows)

    def test_new_answer_replaces_old_row_for_same_qid(self):
        with open(self.corrections, "w", encoding="utf-8") as fh:
            json.dump({"exam": "SYN-100", "corrections": [
                {"question_key": "q001", "owner_decision": "approved",
                 "stem": "Old stem.", "options": {}, "answer_raw": "A"}]},
                fh)
        path = self._answers([{"qid": "q001", "answer": "no",
                               "note": "New stem."}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(rejected, [])
        rows = self._read_corrections()
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows["q001"]["stem"], "New stem.")

    def test_dry_run_validates_and_writes_nothing(self):
        path = self._answers([{"qid": "q001", "answer": "yes"},
                              {"qid": "q002", "answer": "z"}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections, dry_run=True)
        self.assertEqual([a["qid"] for a in accepted], ["q001"])
        self.assertEqual(len(rejected), 1)
        self.assertFalse(self.corrections.is_file())


if __name__ == "__main__":
    unittest.main()
