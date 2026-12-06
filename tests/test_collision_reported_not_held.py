"""Tests for ORDER-027 item 8: collisions are reported, not held.

A stem collision (same stem, different options or key) and a
cross-exam near-duplicate collision are reported in the dedupe
report and the run summary, but neither question is held: both
go to ready (within one exam) or stay in their exams with a
pick-one card for the owner (across exams, P10). Only a true
duplicate (exact or near, same stem and options and key) is
held, with duplicate_of.

Synthetic fixtures only, using the fictional vendor Acme Cloud
(exams ACM-100 and ACM-200). No real exam content.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import cross_exam_dupes  # noqa: E402
import dedupe  # noqa: E402

ROOT = Path(__file__).resolve().parent.parent

# One stem, two different option sets and keys: a stem collision.
COLLISION_STEM = ("Which Acme Cloud service stores object data "
                  "for later retrieval?")
COLLISION_OPTIONS_A = ["Acme Vault", "Acme Buckets", "Acme Queue",
                       "Acme Ledger"]
COLLISION_OPTIONS_B = ["Acme Archive", "Acme Cache", "Acme Stream",
                       "Acme Relay"]
OTHER_STEM = ("Which Acme Cloud service runs short tasks without "
              "a server to manage?")
OTHER_OPTIONS = ["Acme Lambda", "Acme Runner", "Acme Timer",
                 "Acme Worker"]

# Cross-exam near pair: nearly the same stem and the same options,
# a different key. Score 0.6 * stem Jaccard + 0.4 * option match
# is above the 0.85 threshold, so it is a near match.
NEAR_STEM_A = ("Which Acme Cloud service stores object data in "
               "buckets for later retrieval?")
NEAR_STEM_B = ("Which Acme Cloud service stores object data in "
               "buckets for later use?")
NEAR_OPTIONS = ["Acme Vault", "Acme Buckets", "Acme Queue",
                "Acme Ledger"]


def q(key, stem, options, answer):
    return {"question_key": key, "stem": stem, "options": options,
            "answer_raw": answer, "question_images": []}


def load_run_three_phase():
    spec = importlib.util.spec_from_file_location(
        "run_three_phase", ROOT / "scripts" / "run_three_phase.py")
    mod = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(mod)
    return mod


class CollisionReportedNotHeldTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def questions(self):
        """q001/q002 collide on the stem; q003 is an exact copy
        of q001 (a true duplicate, held); q004 is unrelated."""
        return [
            q("q001", COLLISION_STEM, COLLISION_OPTIONS_A, "B"),
            q("q002", COLLISION_STEM, COLLISION_OPTIONS_B, "C"),
            q("q003", COLLISION_STEM, COLLISION_OPTIONS_A, "B"),
            q("q004", OTHER_STEM, OTHER_OPTIONS, "A"),
        ]

    def test_stem_collision_reported_and_not_held(self):
        items = [dedupe.normalize_question(row)
                 for row in self.questions()]
        report = dedupe.dedupe_exam(items, {}, "ACM-100")
        counts = report["counts"]
        # The collision is reported: one stem_collision, and the
        # pair is listed with both question ids.
        self.assertEqual(counts["stem_collision"], 1)
        self.assertEqual(len(report["stem_collisions"]), 1)
        pair = report["stem_collisions"][0]
        self.assertEqual(pair["kind"], "stem_collision")
        self.assertEqual({pair["question_a"], pair["question_b"]},
                         {"q001", "q002"})
        # Neither collision question is held: the only held key is
        # the exact duplicate q003.
        self.assertEqual(report["held_keys"], ["q003"])
        self.assertEqual(counts["duplicates_held"], 1)
        # Both collision questions are kept, so both go to ready.
        self.assertIn("q001", report["kept_keys"])
        self.assertIn("q002", report["kept_keys"])
        self.assertEqual(report["kept_keys"],
                         ["q001", "q002", "q004"])

    def test_dedupe_report_file_carries_collision_not_hold(self):
        path = self.root / "questions.json"
        path.write_text(json.dumps({"questions": self.questions()},
                                   indent=2) + "\n", encoding="utf-8")
        out = self.root / "dedupe-report.json"
        code = dedupe.main([str(path), "--exam", "ACM-100",
                            "--report", str(out)])
        self.assertEqual(code, 0)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["counts"]["stem_collision"], 1)
        self.assertEqual(report["held_keys"], ["q003"])
        self.assertIn("q001", report["kept_keys"])
        self.assertIn("q002", report["kept_keys"])

    def test_run_summary_reports_collision_and_holds_only_duplicate(self):
        # A run dir shaped like the runner output: the dedupe
        # report, the export held list (exact duplicate only) and
        # an empty validate-site held list.
        run = self.root / "out" / "ACM-100"
        reports = run / "phase-reports"
        (run / "export").mkdir(parents=True)
        reports.mkdir(parents=True)
        items = [dedupe.normalize_question(row)
                 for row in self.questions()]
        dedupe_report = dedupe.dedupe_exam(items, {}, "ACM-100")
        (reports / "dedupe-report.json").write_text(
            json.dumps(dedupe_report, indent=2) + "\n", encoding="utf-8")
        (reports / "research-worklist.json").write_text(
            json.dumps({"exported_question_count": 3}, indent=2) + "\n",
            encoding="utf-8")
        (run / "export" / "cannot-convert.json").write_text(
            json.dumps([{"question_key": "q003",
                         "reason": "duplicate_of q001"}],
                       indent=2) + "\n", encoding="utf-8")
        (run / "validate-site.json").write_text(
            json.dumps({"held": []}, indent=2) + "\n", encoding="utf-8")
        mod = load_run_three_phase()
        summary = mod._write_public_summary(
            reports, "ACM-100", {}, "complete", 0, "")
        # The summary reports the collision count...
        self.assertEqual(summary["dedupe_stem_collision"], 1)
        self.assertEqual(summary["duplicates_held"], 1)
        # ...but holds only the true duplicate. The two collision
        # questions are nowhere in the held list.
        held_ids = [e["id"] for e in summary["held_items"]]
        self.assertEqual(held_ids, ["q003"])
        self.assertNotIn("q001", held_ids)
        self.assertNotIn("q002", held_ids)

    def test_cross_exam_near_reported_not_held_with_pick_one(self):
        def write_exam(code, rows):
            exam_dir = self.root / code
            exam_dir.mkdir(parents=True, exist_ok=True)
            (exam_dir / "questions.json").write_text(
                json.dumps(rows, indent=2) + "\n", encoding="utf-8")
            return exam_dir

        exam_a = write_exam("ACM-100", [
            q("q001", NEAR_STEM_A, NEAR_OPTIONS, "B")])
        exam_b = write_exam("ACM-200", [
            q("q001", NEAR_STEM_B, NEAR_OPTIONS, "A")])
        config = self.root / "cross_exam_dupes.yaml"
        config.write_text("near_match_threshold: 0.85\n",
                          encoding="utf-8")
        out = self.root / "cross-exam-report.json"
        # The check never stops a build: exit 0 with pairs found.
        code = cross_exam_dupes.main(
            ["--exams", str(exam_a), str(exam_b),
             "--cert", "Acme Cloud Associate",
             "--out", str(out), "--config", str(config)])
        self.assertEqual(code, 0)
        report = json.loads(out.read_text(encoding="utf-8"))
        # The near pair is reported...
        self.assertEqual(report["counts"]["pairs"], 1)
        self.assertEqual(report["counts"]["near"], 1)
        self.assertEqual(report["counts"]["questions"], 2)
        pair = report["pairs"][0]
        self.assertEqual(pair["match_type"], "near")
        # ...with a pick-one card for the owner...
        self.assertEqual(pair["review_action"], "pick_one")
        self.assertEqual(pair["pick_one_options"],
                         ["keep_in_both", "keep_in_one_exam",
                          "mark_as_variant"])
        # ...and neither question is dropped: both exams still
        # hold their question in the report.
        self.assertEqual(pair["exam_a"], "ACM-100")
        self.assertEqual(pair["exam_b"], "ACM-200")
        self.assertEqual(len(report["per_exam"]["ACM-100"]), 1)
        self.assertEqual(len(report["per_exam"]["ACM-200"]), 1)


if __name__ == "__main__":
    unittest.main()
