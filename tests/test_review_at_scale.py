"""Tests for ORDER-026 P14 (review at scale).

The owner review pack is sorted by the Z7 confidence percentage,
lowest first. Only items below the config threshold
(config/review_confidence.yaml, owner_queue_threshold, starts at
75) go in the owner queue. Items at or above the threshold go in
the batch summary for spot review only. Writing a suggestion
never changes a stored key.

Synthetic fixtures only, for a fictional vendor (Acme Cloud,
exam ACM-100). No real exam content, no network, no paid AI.
The four evidence sets lock the Z7 percentages: direct with no
deductions is 97, inference with four inference steps is 81,
partial with no deductions is 74, pdf_only with no deductions
is 49.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_review_pack as brp
import calc_review_confidence as crc

CONFIG = ROOT / "config" / "review_confidence.yaml"
EXAM = "ACM-100"


def _option(letter, verdict, cls, receipt_id, **flags):
    return {
        "letter": letter,
        "verdict": verdict,
        "class": cls,
        "reason": "reason for %s" % letter,
        "receipt_id": receipt_id,
        "version_mismatch": flags.get("version_mismatch", False),
        "inference": flags.get("inference", False),
        "conflicting": flags.get("conflicting", False),
    }


def _evidence(stored_key, correct_letter, cls, inference=False):
    letters = ["A", "B", "C", "D"]
    options = []
    receipts = {}
    for letter in letters:
        rid = "syn-%s-%s" % (cls, letter.lower())
        receipts[rid] = {"version": "8.0", "sha256": "0" * 64}
        verdict = "correct" if letter == correct_letter else "incorrect"
        options.append(_option(letter, verdict, cls, rid,
                               inference=inference))
    return {"exam_version": "8.0", "stored_key": stored_key,
            "options": options, "receipts": receipts}


# q001 direct, no deductions: 97. q002 partial: 74, and its
# suggested key (A) differs from its stored key (B), on purpose.
# q003 inference, four inference steps: 89 minus 8 is 81.
# q004 pdf_only: 49.
EVIDENCE = {
    "q001": _evidence("A", "A", "direct"),
    "q002": _evidence("B", "A", "partial"),
    "q003": _evidence("C", "C", "inference", inference=True),
    "q004": _evidence("D", "D", "pdf_only"),
}
EXPECTED_PCT = {"q001": 97, "q002": 74, "q003": 81, "q004": 49}


def _split_item(qid, answer_raw):
    return {
        "question_key": qid,
        "pages": [1],
        "stem": "A synthetic Acme Cloud question stem.",
        "options": {"a": "First", "b": "Second", "c": "Third",
                    "d": "Fourth"},
        "answer_raw": answer_raw,
        "question_images": [],
        "answer_images": [],
        "ocr_table": [],
    }


class ReviewAtScaleTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.run_dir = self.root / "run"
        (self.run_dir / "extracted").mkdir(parents=True)
        (self.run_dir / "export").mkdir(parents=True)
        self.out = self.root / "review" / "run1"
        self.evidence_dir = self.root / "evidence"
        self.evidence_dir.mkdir()
        for qid, ev in EVIDENCE.items():
            (self.evidence_dir / ("%s-%s.json" % (EXAM, qid))).write_text(
                json.dumps(ev), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _build(self, qids=("q001", "q002", "q003", "q004"),
               stored=None, confidence_config=None):
        stored = stored or {"q001": "A", "q002": "B",
                            "q003": "C", "q004": "D"}
        split = {qid: _split_item(qid, stored[qid]) for qid in qids}
        (self.run_dir / "extracted" / "split.json").write_text(
            json.dumps(split), encoding="utf-8")
        rows = [{
            "question_key": "%s-%s" % (EXAM, qid),
            "status": "held",
            "reason": "OCR overall confidence 70.6 is below 95",
            "key_source": "text",
            "coverage_percent": 100.0,
            "ocr_overall_confidence": None,
        } for qid in qids]
        (self.run_dir / "export" / "fidelity.json").write_text(
            json.dumps({"items": rows}), encoding="utf-8")
        return brp.build_pack(
            self.run_dir, EXAM, "run1", self.out,
            ai_suggestions_dir=str(self.evidence_dir),
            confidence_config=confidence_config)

    def _item(self, qid):
        return json.loads(
            (self.out / "items" / ("%s-%s.json" % (EXAM, qid)))
            .read_text(encoding="utf-8"))

    def test_pack_is_sorted_lowest_first(self):
        manifest = self._build()
        self.assertEqual(
            [i["qid"] for i in manifest["items"]],
            ["%s-q004" % EXAM, "%s-q002" % EXAM,
             "%s-q003" % EXAM, "%s-q001" % EXAM])
        for qid, pct in EXPECTED_PCT.items():
            self.assertEqual(
                self._item(qid)["ai_suggestion"]["confidence_pct"],
                pct)

    def test_items_below_threshold_are_in_the_owner_queue(self):
        manifest = self._build()
        self.assertEqual(manifest["owner_queue_threshold"], 75)
        self.assertEqual(manifest["owner_queue"], 2)
        owner_qids = [i["qid"] for i in manifest["items"]
                      if i["queue"] == "owner"]
        self.assertEqual(owner_qids,
                         ["%s-q004" % EXAM, "%s-q002" % EXAM])
        self.assertEqual(self._item("q002")["queue"], "owner")
        self.assertEqual(self._item("q004")["queue"], "owner")

    def test_items_at_or_above_threshold_are_in_batch_summary_only(self):
        manifest = self._build()
        self.assertEqual(manifest["batch_summary"],
                         [{"qid": "%s-q003" % EXAM,
                           "confidence_pct": 81},
                          {"qid": "%s-q001" % EXAM,
                           "confidence_pct": 97}])
        owner_qids = [i["qid"] for i in manifest["items"]
                      if i["queue"] == "owner"]
        self.assertNotIn("%s-q001" % EXAM, owner_qids)
        self.assertNotIn("%s-q003" % EXAM, owner_qids)
        self.assertEqual(self._item("q001")["queue"], "spot_review")
        self.assertEqual(self._item("q003")["queue"], "spot_review")

    def test_writing_a_suggestion_never_changes_stored_key(self):
        self._build()
        # q002 suggests A while the stored key is B.
        item = self._item("q002")
        self.assertEqual(item["ai_suggestion"]["suggested_key"], "A")
        self.assertEqual(item["stored_key"], "B")
        self.assertEqual(item["marked_answer"], "B")
        for qid, stored in (("q001", "A"), ("q003", "C"),
                            ("q004", "D")):
            self.assertEqual(self._item(qid)["stored_key"], stored)

    def test_item_without_a_suggestion_keeps_its_routed_queue(self):
        manifest = self._build(
            qids=("q001", "q002", "q003", "q004", "q005"),
            stored={"q001": "A", "q002": "B", "q003": "C",
                    "q004": "D", "q005": "A"})
        self.assertEqual(manifest["owner_queue"], 3)
        self.assertEqual(self._item("q005")["queue"], "owner")
        # No percentage, so it sorts last, after the scored items.
        self.assertEqual(manifest["items"][-1]["qid"],
                         "%s-q005" % EXAM)

    def test_threshold_loader_defaults_to_75(self):
        self.assertEqual(
            brp.load_owner_queue_threshold(CONFIG), 75)
        self.assertEqual(
            brp.load_owner_queue_threshold("/nonexistent.yaml"), 75)

    def test_threshold_loader_uses_config_value(self):
        text = CONFIG.read_text(encoding="utf-8")
        stripped = "\n".join(
            line for line in text.splitlines()
            if not line.startswith("owner_queue_threshold"))
        path = self.root / "no-threshold.yaml"
        path.write_text(stripped, encoding="utf-8")
        self.assertEqual(brp.load_owner_queue_threshold(path), 75)
        custom = self.root / "custom.yaml"
        custom.write_text(
            text.replace("owner_queue_threshold: 75",
                         "owner_queue_threshold: 50"),
            encoding="utf-8")
        self.assertEqual(brp.load_owner_queue_threshold(custom), 50)
        manifest = self._build(confidence_config=str(custom))
        # At threshold 50 only q004 (49) stays in the owner queue.
        self.assertEqual(manifest["owner_queue_threshold"], 50)
        self.assertEqual(manifest["owner_queue"], 1)
        self.assertEqual(
            [i["qid"] for i in manifest["items"]
             if i["queue"] == "owner"],
            ["%s-q004" % EXAM])

    def test_bad_threshold_fails_loudly(self):
        text = CONFIG.read_text(encoding="utf-8")
        bad = self.root / "bad.yaml"
        bad.write_text(
            text.replace("owner_queue_threshold: 75",
                         "owner_queue_threshold: 101"),
            encoding="utf-8")
        with self.assertRaises(ValueError):
            brp.load_owner_queue_threshold(bad)


if __name__ == "__main__":
    unittest.main()
