#!/usr/bin/env python3
"""Queue generation tests (ORDER-026 P22).

Synthetic fixtures only. The fictional vendor is Acme Cloud, exam
ACM-100. No real exam text, no real answer keys, no real receipts.
"""
from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import write_next_queue as WNQ

ROOT = Path(__file__).resolve().parents[1]
RULES_DIR = ROOT / "config" / "worker_rules"
GENERATED_AT = "2026-12-06T12:00:00Z"

HELD_ITEMS = [
    {"id": "q001", "reason": "answer_not_found", "detail": "no key in the source for q001"},
    {"id": "q001", "reason": "explanation_missing", "detail": "q001 has no explanation yet"},
    {"id": "q002", "reason": "domain_uncertain", "detail": "q002 domain is unclear"},
    {"id": "q003", "reason": "spot_check_failed", "detail": "q003 spot check found a mismatch"},
    {"id": "q004", "reason": "owner_decision_needed", "detail": "q004 needs the owner pick-one", "owner": True},
    {"id": "q005", "reason": "page_prose_missing", "detail": "overview page prose is missing"},
    {"id": "q006", "reason": "packaging_incomplete", "detail": "package manifest is missing a file"},
    {"id": "q007", "reason": "final_checks_failed", "detail": "final checks failed on the package"},
]

GATES = [
    {"gate": "domain_research", "status": "failed", "reason": "Acme Cloud Basics has no receipt"},
    {"gate": "key_verification", "status": "passed", "reason": ""},
]

REQUIRED_FIELDS = ["id", "type", "question_id", "reason", "priority",
                   "dependencies", "status", "input_files", "output_file",
                   "output_schema", "guideline_section", "self_check",
                   "done_criteria", "owner"]

STEP_IDS = ["research", "domain_research", "key_verification", "domain_mapping",
            "explanation_writing", "review_suggestions", "spot_checks",
            "page_prose", "packaging", "final_checks"]


def make_run_dir(base: Path, held=None, gates=None) -> Path:
    run_dir = base / "exams" / "ACM-100" / "runs" / "run-1"
    run_dir.mkdir(parents=True, exist_ok=True)
    (run_dir / "held_items.json").write_text(
        json.dumps({"held_items": held if held is not None else HELD_ITEMS}), encoding="utf-8")
    (run_dir / "gates.json").write_text(
        json.dumps({"gates": gates if gates is not None else GATES}), encoding="utf-8")
    return run_dir


class NextQueueTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="next-queue-"))

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def build(self, held=None, gates=None, rules_dir=RULES_DIR):
        run_dir = make_run_dir(self.tmp, held, gates)
        out_dir = self.tmp / "exams" / "ACM-100"
        data = WNQ.write_queue("ACM-100", run_dir, out_dir, rules_dir, GENERATED_AT)
        return data, run_dir, out_dir

    def test_queue_covers_whole_pipeline_with_fields_deps_status(self):
        data, run_dir, out_dir = self.build()
        self.assertEqual(data["exam_code"], "ACM-100")
        self.assertEqual(data["run_id"], "run-1")
        self.assertEqual(data["generated_at"], GENERATED_AT)
        self.assertEqual([s["id"] for s in data["steps"]], STEP_IDS)
        for step in data["steps"]:
            self.assertIn(step["status"], ("not_started", "blocked", "claimed", "done", "failed"))
        types = {t["type"] for t in data["tasks"]}
        for expected in ("answer_key_to_verify", "explanation_missing",
                         "domain_mapping_uncertain", "spot_check_to_fill",
                         "owner_decision_needed", "page_prose_to_write",
                         "packaging_to_complete", "final_checks",
                         "domain_research_missing"):
            self.assertIn(expected, types)
        for task in data["tasks"]:
            for field in REQUIRED_FIELDS:
                self.assertIn(field, task, "task %s missing %s" % (task["id"], field))
            self.assertIn(task["priority"], (1, 2, 3, 4, 5))
            self.assertIn(task["status"], ("not_started", "blocked", "claimed", "done", "failed"))
            self.assertIsInstance(task["dependencies"], list)
            self.assertTrue(task["output_file"])
            self.assertTrue(task["self_check"])
            self.assertTrue(task["done_criteria"])
        # The explanation task for q001 depends on the key task for q001,
        # so it is blocked until key verification is done.
        key_task = next(t for t in data["tasks"] if t["type"] == "answer_key_to_verify")
        expl_task = next(t for t in data["tasks"]
                         if t["type"] == "explanation_missing" and t["question_id"] == "q001")
        self.assertIn(key_task["id"], expl_task["dependencies"])
        self.assertEqual(expl_task["status"], "blocked")
        self.assertEqual(key_task["status"], "not_started")

    def test_owner_items_marked_owner_and_absent_from_worker_list(self):
        data, run_dir, out_dir = self.build()
        owner_tasks = [t for t in data["tasks"] if t["owner"]]
        self.assertEqual(len(owner_tasks), 1)
        self.assertEqual(owner_tasks[0]["question_id"], "q004")
        self.assertEqual(owner_tasks[0]["type"], "owner_decision_needed")
        self.assertEqual(data["owner_tasks"], [owner_tasks[0]["id"]])
        self.assertNotIn(owner_tasks[0]["id"], data["worker_tasks"])
        for task_id in data["worker_tasks"]:
            task = next(t for t in data["tasks"] if t["id"] == task_id)
            self.assertFalse(task["owner"])

    def test_clean_exam_lists_no_open_tasks_but_all_steps(self):
        data, run_dir, out_dir = self.build(held=[], gates=[])
        self.assertEqual(data["tasks"], [])
        self.assertEqual(data["worker_tasks"], [])
        self.assertEqual(data["owner_tasks"], [])
        self.assertEqual([s["id"] for s in data["steps"]], STEP_IDS)
        for step in data["steps"]:
            self.assertEqual(step["status"], "done")
        next_md = (out_dir / "NEXT.md").read_text(encoding="utf-8")
        self.assertIn("No open worker tasks.", next_md)
        self.assertIn("Research", next_md)

    def test_outputs_written_to_out_dir_and_run_dir(self):
        data, run_dir, out_dir = self.build()
        for path in (out_dir / "NEXT.json", out_dir / "NEXT.md",
                     run_dir / "NEXT.json", run_dir / "NEXT.md"):
            self.assertTrue(path.exists(), "missing %s" % path)
        for task in data["tasks"]:
            self.assertTrue((out_dir / "next" / ("%s.md" % task["id"])).exists())
            self.assertTrue((run_dir / "next" / ("%s.md" % task["id"])).exists())
        stored = json.loads((run_dir / "NEXT.json").read_text(encoding="utf-8"))
        self.assertEqual(stored, data)

    def test_brief_contains_all_required_rule_sections(self):
        data, run_dir, out_dir = self.build()
        for task in data["tasks"]:
            brief = (out_dir / "next" / ("%s.md" % task["id"])).read_text(encoding="utf-8")
            for heading in ("## Step-by-step instructions", "## Research rules",
                            "## Confidence rubric (Z7)", "## Domain rules (P21)",
                            "## Output schema", "## Self-check",
                            "## Done criteria", "## Push rules and never-do list",
                            "## Claims"):
                self.assertIn(heading, brief, "task %s missing %s" % (task["id"], heading))
            # Text taken from the config source of truth, not rewritten.
            self.assertIn("Official sources only", brief)
            self.assertIn("never reaches 100", brief)
            self.assertIn("Never invent a weight", brief)
            self.assertIn("Never dispatch a GitHub Actions run", brief)
            self.assertIn("No double-claim", brief)
            self.assertIn(task["self_check"], brief)
            self.assertIn(task["output_schema"], brief)
        # Writing tasks carry the full writing rules; other tasks do not.
        expl = next(t for t in data["tasks"] if t["type"] == "explanation_missing")
        expl_brief = (out_dir / "next" / ("%s.md" % expl["id"])).read_text(encoding="utf-8")
        self.assertIn("## Writing rules", expl_brief)
        self.assertIn("No templates.", expl_brief)
        pack = next(t for t in data["tasks"] if t["type"] == "packaging_to_complete")
        pack_brief = (out_dir / "next" / ("%s.md" % pack["id"])).read_text(encoding="utf-8")
        self.assertNotIn("## Writing rules", pack_brief)

    def test_config_rule_change_regenerates_briefs(self):
        data, run_dir, out_dir = self.build()
        brief_path = out_dir / "next" / ("%s.md" % data["tasks"][0]["id"])
        self.assertNotIn("MARKER-RULE-CHANGE-7", brief_path.read_text(encoding="utf-8"))
        changed_rules = self.tmp / "changed-rules"
        shutil.copytree(RULES_DIR, changed_rules)
        research = changed_rules / "research-rules.md"
        research.write_text(research.read_text(encoding="utf-8")
                            + "\nMARKER-RULE-CHANGE-7\n", encoding="utf-8")
        data2, _, _ = self.build(rules_dir=changed_rules)
        brief_path2 = out_dir / "next" / ("%s.md" % data2["tasks"][0]["id"])
        self.assertIn("MARKER-RULE-CHANGE-7", brief_path2.read_text(encoding="utf-8"))

    def test_unknown_held_reason_goes_to_owner(self):
        data, run_dir, out_dir = self.build(
            held=[{"id": "q009", "reason": "something_strange", "detail": "unknown reason"}],
            gates=[])
        self.assertEqual(len(data["tasks"]), 1)
        self.assertTrue(data["tasks"][0]["owner"])
        self.assertEqual(data["tasks"][0]["type"], "owner_decision_needed")


if __name__ == "__main__":
    unittest.main()
