"""Tests for P10 cross-exam duplicates (scripts/cross_exam_dupes.py).

Synthetic fixtures only, using the fictional vendor Acme Cloud
(exams ACM-100 and ACM-200, certification "Acme Cloud Associate").
No real exam content.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import cross_exam_dupes  # noqa: E402

OPTIONS_A = ["Acme Vault", "Acme Buckets", "Acme Queue", "Acme Ledger"]
OPTIONS_B = ["Acme Vault", "Acme Buckets", "Acme Queue", "Acme Ledger"]
STEM = "Which Acme Cloud service stores object data in buckets for later retrieval?"


def write_exam(root: Path, code: str, questions: list[dict]) -> Path:
    exam_dir = root / code
    exam_dir.mkdir(parents=True, exist_ok=True)
    (exam_dir / "questions.json").write_text(
        json.dumps(questions, indent=2) + "\n", encoding="utf-8")
    return exam_dir


def q(key: str, stem: str, options: list[str], answer: str = "B") -> dict:
    return {"question_key": key, "stem": stem, "options": options,
            "answer_raw": answer}


class CrossExamDupesTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = self.root / "cross_exam_dupes.yaml"
        self.config.write_text("near_match_threshold: 0.85\n", encoding="utf-8")
        self.out = self.root / "report.json"

    def tearDown(self):
        self.tmp.cleanup()

    def run_cli(self, exam_dirs, cert="Acme Cloud Associate"):
        return cross_exam_dupes.main([
            "--exams"] + [str(d) for d in exam_dirs] +
            ["--cert", cert, "--out", str(self.out),
             "--config", str(self.config)])

    def read_report(self):
        return json.loads(self.out.read_text(encoding="utf-8"))

    def test_exact_match_same_stem_and_options(self):
        a = write_exam(self.root, "ACM-100",
                       [q("q001", STEM, OPTIONS_A),
                        q("q002", "Which Acme Cloud region hosts the primary data store for backups?",
                         ["North", "South", "East", "West"])])
        b = write_exam(self.root, "ACM-200",
                       [q("q007", STEM, OPTIONS_B),
                        q("q008", "Which Acme Cloud tool watches service health and sends alerts?",
                         ["Acme Watch", "Acme Chart", "Acme Mail", "Acme Desk"])])
        code = self.run_cli([a, b])
        self.assertEqual(code, 0)
        report = self.read_report()
        self.assertEqual(report["counts"]["pairs"], 1)
        self.assertEqual(report["counts"]["exact"], 1)
        self.assertEqual(report["counts"]["near"], 0)
        pair = report["pairs"][0]
        self.assertEqual(pair["match_type"], "exact")
        self.assertEqual(pair["score"], 1.0)
        self.assertEqual(pair["exam_a"], "ACM-100")
        self.assertEqual(pair["exam_b"], "ACM-200")
        self.assertEqual(pair["question_a"], "q001")
        self.assertEqual(pair["question_b"], "q007")
        self.assertEqual(len(pair["fingerprint"]), 64)
        self.assertEqual(pair["review_action"], "list_only")
        self.assertEqual(report["per_exam"]["ACM-100"], [pair])
        self.assertEqual(report["per_exam"]["ACM-200"], [pair])

    def test_exact_match_ignores_option_order_and_answer_key(self):
        a = write_exam(self.root, "ACM-100", [q("q001", STEM, OPTIONS_A, "B")])
        shuffled = ["Acme Ledger", "Acme Queue", "Acme Buckets", "Acme Vault"]
        b = write_exam(self.root, "ACM-200", [q("q007", STEM, shuffled, "C")])
        code = self.run_cli([a, b])
        self.assertEqual(code, 0)
        report = self.read_report()
        self.assertEqual(report["counts"]["exact"], 1)
        self.assertEqual(report["pairs"][0]["match_type"], "exact")

    def test_near_match_above_threshold(self):
        near_stem = ("Which Acme Cloud service stores object data in buckets "
                     "for later use?")
        near_options = ["Acme Vault", "Acme Buckets", "Acme Queue", "Acme Ledger"]
        a = write_exam(self.root, "ACM-100", [q("q001", STEM, OPTIONS_A)])
        b = write_exam(self.root, "ACM-200", [q("q007", near_stem, near_options)])
        code = self.run_cli([a, b])
        self.assertEqual(code, 0)
        report = self.read_report()
        self.assertEqual(report["counts"]["pairs"], 1)
        self.assertEqual(report["counts"]["near"], 1)
        pair = report["pairs"][0]
        self.assertEqual(pair["match_type"], "near")
        self.assertGreaterEqual(pair["score"], 0.85)
        self.assertEqual(pair["review_action"], "pick_one")
        self.assertEqual(pair["pick_one_options"],
                         ["keep_in_both", "keep_in_one_exam", "mark_as_variant"])

    def test_no_match_for_different_questions(self):
        a = write_exam(self.root, "ACM-100",
                       [q("q001", STEM, OPTIONS_A)])
        b = write_exam(self.root, "ACM-200",
                       [q("q007", "Which Acme Cloud tool watches service health and sends alerts?",
                         ["Acme Watch", "Acme Chart", "Acme Mail", "Acme Desk"])])
        code = self.run_cli([a, b])
        self.assertEqual(code, 0)
        report = self.read_report()
        self.assertEqual(report["counts"]["pairs"], 0)
        self.assertEqual(report["pairs"], [])
        self.assertEqual(report["per_exam"]["ACM-100"], [])

    def test_same_exam_pairs_are_not_compared(self):
        a = write_exam(self.root, "ACM-100",
                       [q("q001", STEM, OPTIONS_A), q("q002", STEM, OPTIONS_B)])
        b = write_exam(self.root, "ACM-200",
                       [q("q007", "Which Acme Cloud tool watches service health and sends alerts?",
                         ["Acme Watch", "Acme Chart", "Acme Mail", "Acme Desk"])])
        code = self.run_cli([a, b])
        self.assertEqual(code, 0)
        self.assertEqual(self.read_report()["counts"]["pairs"], 0)

    def test_short_stem_and_no_choices_are_skipped(self):
        a = write_exam(self.root, "ACM-100",
                       [q("q001", "Pick one.", OPTIONS_A),
                        {"question_key": "q002", "stem": STEM, "options": [],
                         "answer_raw": "B"}])
        b = write_exam(self.root, "ACM-200",
                       [q("q007", "Pick one.", OPTIONS_B),
                        {"question_key": "q008", "stem": STEM, "options": [],
                         "answer_raw": "B"}])
        code = self.run_cli([a, b])
        self.assertEqual(code, 0)
        report = self.read_report()
        self.assertEqual(report["counts"]["pairs"], 0)
        self.assertEqual(report["counts"]["skipped_no_choices_or_short_stem"], 4)

    def test_certification_with_two_exams_reports_cert(self):
        a = write_exam(self.root, "ACM-100", [q("q001", STEM, OPTIONS_A)])
        b = write_exam(self.root, "ACM-200", [q("q007", STEM, OPTIONS_B)])
        code = self.run_cli([a, b], cert="Acme Cloud Associate")
        self.assertEqual(code, 0)
        report = self.read_report()
        self.assertEqual(report["cert"], "Acme Cloud Associate")
        self.assertEqual(report["counts"]["exams"], 2)
        self.assertEqual(report["counts"]["questions"], 2)
        self.assertEqual(report["threshold"], 0.85)
        self.assertEqual(report["pairs"][0]["cert"], "Acme Cloud Associate")

    def test_threshold_from_config(self):
        self.config.write_text("near_match_threshold: 0.99\n", encoding="utf-8")
        near_stem = ("Which Acme Cloud service stores object data in buckets "
                     "for later use?")
        near_options = ["Acme Vault", "Acme Buckets", "Acme Queue", "Acme Store"]
        a = write_exam(self.root, "ACM-100", [q("q001", STEM, OPTIONS_A)])
        b = write_exam(self.root, "ACM-200", [q("q007", near_stem, near_options)])
        code = self.run_cli([a, b])
        self.assertEqual(code, 0)
        report = self.read_report()
        self.assertEqual(report["threshold"], 0.99)
        self.assertEqual(report["counts"]["pairs"], 0)

    def test_fewer_than_two_exams_is_an_error(self):
        a = write_exam(self.root, "ACM-100", [q("q001", STEM, OPTIONS_A)])
        code = self.run_cli([a])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
