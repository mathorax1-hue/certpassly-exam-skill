"""Tests for the cross-exam decision round-trip (ORDER-028 item A, P10).

Synthetic fixtures only, using the fictional vendor Acme Cloud
(exams ACM-100 and ACM-200, certification "Acme Cloud Associate").
No real exam content, no question text beyond the shared
synthetic stem, no answer keys.

The loop under test: cross_exam_dupes.py finds one colliding
question, the review pack lists it as a pick-one card, the owner
answers keep in one exam, apply_review_answers.py records the
decision in the corrections file, and the next build reads it
back through apply_cross_exam_decisions.py and holds the dropped
question with a reason naming the decision.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import apply_cross_exam_decisions as aced  # noqa: E402
import apply_review_answers as ara  # noqa: E402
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


def write_corrections(path: Path, rows: list[dict]) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"corrections": rows}, indent=2) + "\n",
                    encoding="utf-8")
    return path


def make_run_dir(root: Path, exam_code: str, run_id: str = "run1") -> Path:
    """A minimal run dir for the review pack: one split item, no holds."""
    run_dir = root / "exams" / exam_code / "runs" / run_id
    (run_dir / "extracted").mkdir(parents=True)
    (run_dir / "export").mkdir(parents=True)
    (run_dir / "media" / "src").mkdir(parents=True)
    split = {"q001": {"stem": STEM,
                      "options": {"a": "Acme Vault", "b": "Acme Buckets",
                                  "c": "Acme Queue", "d": "Acme Ledger"},
                      "answer_raw": "B", "pages": [1],
                      "question_images": [], "answer_images": []}}
    (run_dir / "extracted" / "split.json").write_text(
        json.dumps(split), encoding="utf-8")
    (run_dir / "export" / "fidelity.json").write_text(
        json.dumps({"items": []}), encoding="utf-8")
    return run_dir


class DecisionsTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.exam_a = write_exam(
            self.root, "ACM-100",
            [q("q001", STEM, OPTIONS),
             q("q002", "Which Acme Cloud region hosts the primary data store?",
              ["North", "South", "East", "West"])])
        self.exam_b = write_exam(
            self.root, "ACM-200",
            [q("q007", STEM, OPTIONS),
             q("q008", "Which Acme Cloud tool watches service health?",
              ["Acme Watch", "Acme Chart", "Acme Mail", "Acme Desk"])])
        self.report_path = self.root / "report.json"
        code = cross_exam_dupes.main([
            "--exams", str(self.exam_a), str(self.exam_b),
            "--cert", "Acme Cloud Associate",
            "--out", str(self.report_path),
            "--config", str(ROOT / "config" / "cross_exam_dupes.yaml")])
        self.assertEqual(code, 0)
        self.report = json.loads(self.report_path.read_text())
        self.assertEqual(self.report["counts"]["pairs"], 1)
        self.pair = self.report["pairs"][0]
        self.assertEqual(self.pair["match_type"], "exact")

    def tearDown(self):
        self.tmp.cleanup()

    def _decisions(self, answer, exam_code="ACM-100"):
        row = ced.decision_row(self.pair, answer, exam_code=exam_code,
                               run_id="run1", corrected_at="2026-12-06")
        self.assertIsNotNone(row, "decision_row rejected %s" % answer)
        path = write_corrections(
            self.root / "exams" / exam_code / "review"
            / "owner-corrections.json", [row])
        return ced.load_decisions([path])

    def test_pick_one_choices_name_both_exams(self):
        self.assertEqual(
            ced.pick_one_choices(self.pair),
            ["keep_in_both", "keep_in_ACM-100", "keep_in_ACM-200",
             "mark_as_variant"])

    def test_keep_in_one_exam_holds_the_dropped_question(self):
        decisions = self._decisions("keep_in_ACM-100")
        result = ced.apply_decisions([self.pair], decisions)
        self.assertEqual(result["decided"], 1)
        self.assertEqual(result["undecided"], 0)
        self.assertEqual(len(result["held"]), 1)
        hold = result["held"][0]
        self.assertEqual(hold["exam"], "ACM-200")
        self.assertEqual(hold["question_key"], "q007")
        self.assertIn("cross_exam_decision", hold["reason"])
        self.assertIn("ACM-100-q001", hold["reason"])
        self.assertIn("ACM-200-q007", hold["reason"])
        self.assertEqual(hold["decision"], "keep_in_one_exam")
        self.assertEqual(hold["keep_exam"], "ACM-100")
        kept = [k for k in result["kept"] if k["exam"] == "ACM-100"]
        self.assertEqual([(k["question_key"]) for k in kept], ["q001"])
        self.assertEqual(ced.holds_for_exam(result, "ACM-100"), [])
        self.assertEqual(len(ced.holds_for_exam(result, "ACM-200")), 1)

    def test_keep_in_both_holds_nothing(self):
        decisions = self._decisions("keep_in_both")
        result = ced.apply_decisions([self.pair], decisions)
        self.assertEqual(result["decided"], 1)
        self.assertEqual(result["held"], [])
        self.assertEqual(
            sorted(k["question_key"] for k in result["kept"]),
            ["q001", "q007"])

    def test_mark_as_variant_holds_nothing(self):
        decisions = self._decisions("mark_as_variant")
        result = ced.apply_decisions([self.pair], decisions)
        self.assertEqual(result["decided"], 1)
        self.assertEqual(result["held"], [])

    def test_no_decision_holds_nothing(self):
        # P10 flag-only rule: without a decision the collision is
        # reported, not held, and both questions stay.
        result = ced.apply_decisions([self.pair], {})
        self.assertEqual(result["decided"], 0)
        self.assertEqual(result["undecided"], 1)
        self.assertEqual(result["held"], [])
        self.assertEqual(len(result["kept"]), 2)

    def test_decision_for_a_different_exam_pair_is_ignored(self):
        # The same question colliding with a third exam shares
        # the fingerprint, but a decision is for one pair only.
        row = ced.decision_row(self.pair, "keep_in_ACM-100",
                               exam_code="ACM-100", run_id="run1")
        row["exam_b"] = "ACM-300"
        row["question_b"] = "ACM-300-q009"
        row["drop_exam"] = "ACM-300"
        row["drop_question"] = "ACM-300-q009"
        path = write_corrections(
            self.root / "owner-corrections.json", [row])
        decisions = ced.load_decisions([path])
        self.assertEqual(len(decisions), 1)
        result = ced.apply_decisions([self.pair], decisions)
        self.assertEqual(result["decided"], 0)
        self.assertEqual(result["undecided"], 1)
        self.assertEqual(result["held"], [])
        self.assertEqual(len(result["ignored"]), 1)
        self.assertEqual(result["ignored"][0]["reason"],
                         "decision names a different exam pair")

    def test_decision_naming_an_exam_outside_the_pair_is_not_loaded(self):
        row = ced.decision_row(self.pair, "keep_in_ACM-100",
                               exam_code="ACM-100", run_id="run1")
        row["keep_exam"] = "ACM-999"
        row["keep_question"] = "ACM-999-q001"
        path = write_corrections(
            self.root / "owner-corrections.json", [row])
        self.assertEqual(ced.load_decisions([path]), {})

    def test_bad_decision_value_is_not_loaded(self):
        row = ced.decision_row(self.pair, "keep_in_both",
                               exam_code="ACM-100", run_id="run1")
        row["cross_exam_decision"] = "delete_both"
        path = write_corrections(
            self.root / "owner-corrections.json", [row])
        self.assertEqual(ced.load_decisions([path]), {})

    def test_cli_writes_holds_for_the_dropped_exam(self):
        decisions = self._decisions("keep_in_ACM-100")
        corrections = self.root / "exams" / "ACM-100" / "review" \
            / "owner-corrections.json"
        self.assertTrue(decisions)
        out = self.root / "holds-ACM-200.json"
        code = aced.main([
            "--report", str(self.report_path),
            "--exam-code", "ACM-200",
            "--corrections", str(corrections),
            "--out", str(out)])
        self.assertEqual(code, 0)
        doc = json.loads(out.read_text())
        self.assertEqual(doc["counts"]["pairs"], 1)
        self.assertEqual(doc["counts"]["decided"], 1)
        self.assertEqual(doc["counts"]["held"], 1)
        self.assertEqual(doc["holds"][0]["question_key"], "q007")
        self.assertIn("cross_exam_decision", doc["holds"][0]["reason"])
        self.assertEqual(
            [k["question_key"] for k in doc["kept"]], [])

    def test_cli_for_the_kept_exam_holds_nothing(self):
        self._decisions("keep_in_ACM-100")
        corrections = self.root / "exams" / "ACM-100" / "review" \
            / "owner-corrections.json"
        out = self.root / "holds-ACM-100.json"
        code = aced.main([
            "--report", str(self.report_path),
            "--exam-code", "ACM-100",
            "--corrections", str(corrections),
            "--out", str(out)])
        self.assertEqual(code, 0)
        doc = json.loads(out.read_text())
        self.assertEqual(doc["counts"]["held"], 0)
        self.assertEqual(
            [k["question_key"] for k in doc["kept"]], ["q001"])

    def test_cli_without_a_decision_holds_nothing(self):
        out = self.root / "holds-none.json"
        code = aced.main([
            "--report", str(self.report_path),
            "--exam-code", "ACM-200",
            "--root", str(self.root),
            "--out", str(out)])
        self.assertEqual(code, 0)
        doc = json.loads(out.read_text())
        self.assertEqual(doc["counts"]["undecided"], 1)
        self.assertEqual(doc["counts"]["held"], 0)

    def test_cli_missing_report_fails(self):
        code = aced.main([
            "--report", str(self.root / "no-such-report.json"),
            "--exam-code", "ACM-200",
            "--out", str(self.root / "holds.json")])
        self.assertEqual(code, 2)


class FullLoopTest(unittest.TestCase):
    """Report -> pack card -> owner answer -> corrections -> rebuild."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.exam_a = write_exam(
            self.root, "ACM-100", [q("q001", STEM, OPTIONS)])
        self.exam_b = write_exam(
            self.root, "ACM-200", [q("q007", STEM, OPTIONS)])
        self.report_path = self.root / "report.json"
        code = cross_exam_dupes.main([
            "--exams", str(self.exam_a), str(self.exam_b),
            "--cert", "Acme Cloud Associate",
            "--out", str(self.report_path),
            "--config", str(ROOT / "config" / "cross_exam_dupes.yaml")])
        self.assertEqual(code, 0)
        self.run_a = make_run_dir(self.root, "ACM-100")
        self.pack_a = self.root / "review" / "run1"

    def tearDown(self):
        self.tmp.cleanup()

    def test_full_round_trip(self):
        # 1. The pack lists the pair as a pick-one card, undecided.
        manifest = brp.build_pack(
            self.run_a, "ACM-100", "run1", self.pack_a,
            root=str(self.root),
            cross_exam_report_path=str(self.report_path))
        self.assertEqual(manifest["cross_exam_queue"], 1)
        self.assertEqual(manifest["held"], 0)
        item_path = self.pack_a / "items" / "ACM-100-q001-vs-ACM-200.json"
        self.assertTrue(item_path.is_file())
        item = json.loads(item_path.read_text())
        self.assertEqual(item["status"], "awaiting_decision")
        self.assertIsNone(item["decision"])
        # 2. The owner answers keep in ACM-100; the decision is
        # recorded in ACM-100's corrections file.
        corrections = self.root / "exams" / "ACM-100" / "review" \
            / "owner-corrections.json"
        answers_path = self.root / "answers.json"
        answers_path.write_text(json.dumps({
            "exam": "ACM-100", "run": "run1",
            "answers": [{"qid": item["qid"],
                         "answer": "keep_in_ACM-100"}]}), encoding="utf-8")
        accepted, rejected = ara.apply_answers(
            str(self.pack_a), str(answers_path), str(corrections),
            exam_code="ACM-100")
        self.assertEqual(rejected, [])
        self.assertEqual([a["qid"] for a in accepted], [item["qid"]])
        rows = json.loads(corrections.read_text())["corrections"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["cross_exam_decision"],
                         "keep_in_one_exam")
        self.assertEqual(rows[0]["question_key"], "ACM-200-q007")
        self.assertEqual(rows[0]["keep_exam"], "ACM-100")
        # 3. The next build for ACM-200 reads the decision back
        # (from ACM-100's file) and holds the dropped question.
        out = self.root / "holds-ACM-200.json"
        code = aced.main([
            "--report", str(self.report_path),
            "--exam-code", "ACM-200",
            "--root", str(self.root),
            "--out", str(out)])
        self.assertEqual(code, 0)
        doc = json.loads(out.read_text())
        self.assertEqual(doc["counts"]["held"], 1)
        hold = doc["holds"][0]
        self.assertEqual(hold["question_key"], "q007")
        self.assertIn("cross_exam_decision", hold["reason"])
        self.assertIn("ACM-100-q001", hold["reason"])
        # 4. The kept exam's rebuild holds nothing.
        out_a = self.root / "holds-ACM-100.json"
        code = aced.main([
            "--report", str(self.report_path),
            "--exam-code", "ACM-100",
            "--root", str(self.root),
            "--out", str(out_a)])
        self.assertEqual(code, 0)
        self.assertEqual(
            json.loads(out_a.read_text())["counts"]["held"], 0)
        # 5. A rebuilt pack now shows the pair as decided.
        pack_b = self.root / "review" / "run2"
        run_b = make_run_dir(self.root, "ACM-200", run_id="run2")
        manifest_b = brp.build_pack(
            run_b, "ACM-200", "run2", pack_b,
            root=str(self.root),
            cross_exam_report_path=str(self.report_path))
        self.assertEqual(manifest_b["cross_exam_queue"], 1)
        item_b = json.loads(
            (pack_b / "items" / "ACM-200-q007-vs-ACM-100.json")
            .read_text())
        self.assertEqual(item_b["status"], "decided")
        self.assertEqual(item_b["decision"], "keep_in_one_exam")
        self.assertEqual(item_b["keep_exam"], "ACM-100")
        self.assertEqual(item_b["drop_question"], "ACM-200-q007")

    def test_keep_both_round_trip_holds_nothing(self):
        brp.build_pack(
            self.run_a, "ACM-100", "run1", self.pack_a,
            root=str(self.root),
            cross_exam_report_path=str(self.report_path))
        item = json.loads(
            (self.pack_a / "items" / "ACM-100-q001-vs-ACM-200.json")
            .read_text())
        corrections = self.root / "exams" / "ACM-100" / "review" \
            / "owner-corrections.json"
        answers_path = self.root / "answers.json"
        answers_path.write_text(json.dumps({
            "exam": "ACM-100", "run": "run1",
            "answers": [{"qid": item["qid"],
                         "answer": "keep_in_both"}]}), encoding="utf-8")
        accepted, rejected = ara.apply_answers(
            str(self.pack_a), str(answers_path), str(corrections),
            exam_code="ACM-100")
        self.assertEqual(rejected, [])
        self.assertEqual(len(accepted), 1)
        out = self.root / "holds-ACM-200.json"
        code = aced.main([
            "--report", str(self.report_path),
            "--exam-code", "ACM-200",
            "--root", str(self.root),
            "--out", str(out)])
        self.assertEqual(code, 0)
        self.assertEqual(
            json.loads(out.read_text())["counts"]["held"], 0)
