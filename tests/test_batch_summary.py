"""Tests for P7 batch summary (scripts/batch_summary.py).

Synthetic fixtures only, no real exam content. Fixture run dirs
mimic the stored layout exams/<code>/runs/<run_id>/ with a
summary.json, a site file, export/cannot-convert.json, gates.json
and a NEXT.json in the exam dir.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import batch_summary  # noqa: E402


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def site_file(code: str, count: int) -> dict:
    return {"exam_code": code,
            "questions": [{"question_key": "q%03d" % (i + 1)} for i in range(count)]}


def next_doc(code: str, run_id: str, tasks: list[dict]) -> dict:
    return {"exam_code": code, "generated_at": "2026-12-06T00:00:00Z",
            "run_id": run_id, "tasks": tasks}


def task(task_id: str, priority: int, owner: bool = False) -> dict:
    return {"id": task_id, "type": "research_key", "question_id": None,
            "reason": "synthetic fixture task", "priority": priority,
            "dependencies": [], "status": "not_started", "input_files": [],
            "output_file": "review/%s.json" % task_id,
            "output_schema": "research", "guideline_section": "1",
            "self_check": "check the stored file", "done_criteria": "file written",
            "owner": owner}


class BatchSummaryTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.out = self.root / "summary.json"
        self.table = self.root / "summary.md"

    def tearDown(self):
        self.tmp.cleanup()

    def make_run(self, code: str, run_id: str, exported: int, held: list[dict],
                 validate_site: str = "pass",
                 gates: dict | None = None, source: str = "runner",
                 status: str = "complete", tasks: list[dict] | None = None,
                 dupes: list[dict] | None = None) -> Path:
        exam_dir = self.root / "exams" / code
        run_dir = exam_dir / "runs" / run_id
        summary = {"exam_code": code, "run_id": run_id, "exported": exported,
                   "source": source, "status": status,
                   "validate_site": validate_site,
                   "gate_results": gates or {"pass": 10, "hold": 1,
                                             "uncertain": 0, "fail": 0}}
        write_json(run_dir / "summary.json", summary)
        write_json(run_dir / ("%s.site-format.v2.json" % code), site_file(code, exported))
        write_json(run_dir / "export" / "cannot-convert.json",
                   [{"question_key": h["id"], "reason": h["reason"]} for h in held])
        if tasks is not None:
            write_json(exam_dir / "NEXT.json", next_doc(code, run_id, tasks))
        if dupes is not None:
            write_json(run_dir / "cross_exam_duplicates.json",
                       {"cert": "Acme Cloud Associate", "pairs": dupes})
        return run_dir

    def run_cli(self, run_dirs, extra=None):
        args = ["--run-dirs"] + [str(d) for d in run_dirs] + ["--out", str(self.out)]
        if extra:
            args += extra
        return batch_summary.main(args)

    def read_summary(self):
        return json.loads(self.out.read_text(encoding="utf-8"))

    def test_summary_from_stored_fixtures_with_held_item(self):
        run = self.make_run("ACM-100", "run1", 107,
                            [{"id": "q042", "reason": "held_source_image"}],
                            tasks=[task("t1", 2)])
        code = self.run_cli([run], ["--table-out", str(self.table)])
        self.assertEqual(code, 0)
        payload = self.read_summary()
        self.assertEqual(len(payload["exams"]), 1)
        exam = payload["exams"][0]
        self.assertEqual(exam["exam_code"], "ACM-100")
        self.assertEqual(exam["exported"], 107)
        self.assertEqual(exam["held"], [{"id": "q042", "reason": "held_source_image"}])
        self.assertEqual(exam["validate_site"], "pass")
        self.assertEqual(exam["gate_results"],
                         {"pass": 10, "hold": 1, "uncertain": 0, "fail": 0})
        self.assertEqual(exam["source"], "runner")
        table = self.table.read_text(encoding="utf-8")
        self.assertIn("ACM-100", table)
        self.assertIn("q042", table)
        self.assertIn("held_source_image", table)
        self.assertIn("runner", table)

    def test_failed_exam_still_summarises_others(self):
        good = self.make_run("ACM-100", "run1", 107, [])
        bad = self.make_run("ACM-200", "run9", 0,
                            [{"id": "q001", "reason": "held_source_pdf_page"}],
                            validate_site="fail", status="failed",
                            gates={"pass": 0, "hold": 0, "uncertain": 0, "fail": 3})
        code = self.run_cli([good, bad])
        self.assertEqual(code, 0)
        payload = self.read_summary()
        self.assertEqual(len(payload["exams"]), 2)
        by_code = {e["exam_code"]: e for e in payload["exams"]}
        self.assertEqual(by_code["ACM-200"]["status"], "failed")
        self.assertEqual(by_code["ACM-200"]["exported"], 0)
        self.assertEqual(by_code["ACM-200"]["held"],
                         [{"id": "q001", "reason": "held_source_pdf_page"}])
        self.assertEqual(by_code["ACM-100"]["exported"], 107)

    def test_every_number_labelled_local_or_runner(self):
        local_run = self.make_run("ACM-100", "run1", 5, [], source="local")
        runner_run = self.make_run("ACM-200", "run2", 7, [], source="runner")
        code = self.run_cli([local_run, runner_run])
        self.assertEqual(code, 0)
        payload = self.read_summary()
        sources = {e["exam_code"]: e["source"] for e in payload["exams"]}
        self.assertEqual(sources, {"ACM-100": "local", "ACM-200": "runner"})

    def test_missing_source_defaults_to_local(self):
        run = self.make_run("ACM-100", "run1", 5, [], source="runner")
        summary_path = run / "summary.json"
        data = json.loads(summary_path.read_text(encoding="utf-8"))
        del data["source"]
        summary_path.write_text(json.dumps(data), encoding="utf-8")
        code = self.run_cli([run])
        self.assertEqual(code, 0)
        self.assertEqual(self.read_summary()["exams"][0]["source"], "local")

    def test_combined_queue_sorted_by_priority(self):
        run_a = self.make_run("ACM-100", "run1", 5, [],
                              tasks=[task("a-low", 4), task("a-high", 1)])
        run_b = self.make_run("ACM-200", "run2", 6, [],
                              tasks=[task("b-mid", 2), task("b-owner", 1, owner=True)])
        code = self.run_cli([run_a, run_b])
        self.assertEqual(code, 0)
        queue = self.read_summary()["combined_queue"]
        self.assertEqual([t["id"] for t in queue],
                         ["a-high", "b-owner", "b-mid", "a-low"])
        self.assertEqual([t["priority"] for t in queue], [1, 1, 2, 4])
        owner_task = [t for t in queue if t["id"] == "b-owner"][0]
        self.assertIs(owner_task["owner"], True)

    def test_cross_exam_duplicates_carried_into_summary(self):
        dupes = [{"cert": "Acme Cloud Associate", "exam_a": "ACM-100",
                  "exam_b": "ACM-200", "question_a": "q001",
                  "question_b": "q007", "match_type": "exact", "score": 1.0,
                  "fingerprint": "f" * 64}]
        run = self.make_run("ACM-100", "run1", 5, [], dupes=dupes)
        code = self.run_cli([run])
        self.assertEqual(code, 0)
        self.assertEqual(self.read_summary()["cross_exam_duplicates"], dupes)

    def test_missing_run_dir_is_an_error(self):
        code = self.run_cli([self.root / "exams" / "ACM-100" / "runs" / "nope"])
        self.assertEqual(code, 2)


if __name__ == "__main__":
    unittest.main()
