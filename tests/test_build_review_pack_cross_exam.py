"""Tests for cross-exam pick-one cards in the review pack
(ORDER-028 item A, P10).

Synthetic fixtures only, using the fictional vendor Acme Cloud
(exams ACM-100 and ACM-200). No real exam content.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_review_pack as brp  # noqa: E402
import cross_exam_decisions as ced  # noqa: E402
import cross_exam_dupes  # noqa: E402

OPTIONS = ["Acme Vault", "Acme Buckets", "Acme Queue", "Acme Ledger"]
STEM = "Which Acme Cloud service stores object data in buckets for later retrieval?"


def write_exam(root: Path, code: str, questions: list[dict]) -> Path:
    exam_dir = root / code
    exam_dir.mkdir(parents=True, exist_ok=True)
    (exam_dir / "questions.json").write_text(
        json.dumps(questions, indent=2) + "\n", encoding="utf-8")
    return exam_dir


def q(key: str, stem: str, options: list[str]) -> dict:
    return {"question_key": key, "stem": stem, "options": options,
            "answer_raw": "B"}


def make_run_dir(root: Path, exam_code: str, run_id: str = "run1") -> Path:
    run_dir = root / "exams" / exam_code / "runs" / run_id
    (run_dir / "extracted").mkdir(parents=True)
    (run_dir / "export").mkdir(parents=True)
    (run_dir / "media" / "src").mkdir(parents=True)
    split = {"q001": {"stem": STEM,
                      "options": {"a": "Acme Vault", "b": "Acme Buckets",
                                  "c": "Acme Queue", "d": "Acme Ledger"},
                      "answer_raw": "B", "pages": [1],
                      "question_images": [], "answer_images": []},
             "q007": {"stem": STEM,
                      "options": {"a": "Acme Vault", "b": "Acme Buckets",
                                  "c": "Acme Queue", "d": "Acme Ledger"},
                      "answer_raw": "B", "pages": [1],
                      "question_images": [], "answer_images": []}}
    (run_dir / "extracted" / "split.json").write_text(
        json.dumps(split), encoding="utf-8")
    (run_dir / "export" / "fidelity.json").write_text(
        json.dumps({"items": []}), encoding="utf-8")
    return run_dir


class CrossExamPackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        exam_a = write_exam(
            self.root, "ACM-100", [q("q001", STEM, OPTIONS)])
        exam_b = write_exam(
            self.root, "ACM-200", [q("q007", STEM, OPTIONS)])
        self.report_path = self.root / "report.json"
        code = cross_exam_dupes.main([
            "--exams", str(exam_a), str(exam_b),
            "--cert", "Acme Cloud Associate",
            "--out", str(self.report_path),
            "--config", str(ROOT / "config" / "cross_exam_dupes.yaml")])
        self.assertEqual(code, 0)
        self.report = json.loads(self.report_path.read_text())
        self.pair = self.report["pairs"][0]
        self.run_a = make_run_dir(self.root, "ACM-100")
        self.out_a = self.root / "review" / "run1"

    def tearDown(self):
        self.tmp.cleanup()

    def _build(self, exam_code="ACM-100", run_dir=None, out=None):
        run_dir = run_dir or self.run_a
        out = out or self.out_a
        return brp.build_pack(
            run_dir, exam_code, "run1", out,
            root=str(self.root),
            cross_exam_report_path=str(self.report_path))

    def test_pair_lists_as_pick_one_card(self):
        manifest = self._build()
        self.assertEqual(manifest["cross_exam_queue"], 1)
        self.assertEqual(manifest["held"], 0)
        self.assertEqual(len(manifest["cross_exam_items"]), 1)
        entry = manifest["cross_exam_items"][0]
        self.assertEqual(entry["qid"], "ACM-100-q001-vs-ACM-200")
        self.assertEqual(entry["queue"], "cross_exam")
        self.assertEqual(entry["status"], "awaiting_decision")
        self.assertIsNone(entry["decision"])
        item = json.loads(
            (self.out_a / "items" / "ACM-100-q001-vs-ACM-200.json")
            .read_text())
        self.assertEqual(item["queue"], "cross_exam")
        self.assertEqual(item["question_kind"],
                         brp.QUESTION_PICK_ONE_CROSS_EXAM)
        self.assertEqual(item["question"],
                         "Which exam keeps this question?")
        self.assertEqual(item["exam_a"], "ACM-100")
        self.assertEqual(item["exam_b"], "ACM-200")
        self.assertEqual(item["question_a"], "q001")
        self.assertEqual(item["question_b"], "q007")
        self.assertEqual(item["match_type"], "exact")
        self.assertEqual(item["score"], 1.0)
        self.assertEqual(item["fingerprint"], self.pair["fingerprint"])
        self.assertEqual(
            item["pick_one_choices"],
            ["keep_in_both", "keep_in_ACM-100", "keep_in_ACM-200",
             "mark_as_variant"])
        self.assertEqual(item["status"], "awaiting_decision")
        self.assertIsNone(item["decision"])
        self.assertEqual(item["stem"], STEM)
        self.assertEqual(item["options"]["a"], "Acme Vault")
        self.assertEqual(item["marked_answer"], "B")

    def test_pair_not_touching_the_exam_is_skipped(self):
        run_c = make_run_dir(self.root, "ACM-300")
        out_c = self.root / "review" / "run-c"
        manifest = self._build(exam_code="ACM-300", run_dir=run_c,
                               out=out_c)
        self.assertEqual(manifest["cross_exam_queue"], 0)
        self.assertEqual(manifest["cross_exam_items"], [])

    def test_decided_pair_shows_the_decision(self):
        row = ced.decision_row(self.pair, "keep_in_ACM-100",
                               exam_code="ACM-100", run_id="run1",
                               corrected_at="2026-12-06")
        path = self.root / "exams" / "ACM-200" / "review" \
            / "owner-corrections.json"
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(json.dumps({"corrections": [row]}, indent=2)
                        + "\n", encoding="utf-8")
        manifest = self._build()
        self.assertEqual(manifest["cross_exam_queue"], 1)
        entry = manifest["cross_exam_items"][0]
        self.assertEqual(entry["status"], "decided")
        self.assertEqual(entry["decision"], "keep_in_one_exam")
        item = json.loads(
            (self.out_a / "items" / "ACM-100-q001-vs-ACM-200.json")
            .read_text())
        self.assertEqual(item["status"], "decided")
        self.assertEqual(item["decision"], "keep_in_one_exam")
        self.assertEqual(item["keep_exam"], "ACM-100")
        self.assertEqual(item["keep_question"], "ACM-100-q001")
        self.assertEqual(item["drop_exam"], "ACM-200")
        self.assertEqual(item["drop_question"], "ACM-200-q007")
        self.assertEqual(item["decided_at"], "2026-12-06")

    def test_no_report_builds_the_pack_unchanged(self):
        manifest = brp.build_pack(
            self.run_a, "ACM-100", "run1", self.out_a,
            root=str(self.root))
        self.assertEqual(manifest["cross_exam_queue"], 0)
        self.assertEqual(manifest["cross_exam_items"], [])
        self.assertEqual(manifest["held"], 0)

    def test_build_cross_exam_items_unit(self):
        items, entries = brp.build_cross_exam_items(
            self.report, "ACM-200", "run1",
            {"q007": {"stem": STEM,
                      "options": {"a": "Acme Vault"},
                      "answer_raw": "A", "pages": [2]}},
            {})
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["qid"], "ACM-200-q007-vs-ACM-100")
        self.assertEqual(items[0]["pages"], [2])
        self.assertEqual(entries[0]["status"], "awaiting_decision")


if __name__ == "__main__":
    unittest.main()
