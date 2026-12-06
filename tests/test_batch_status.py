"""Tests for ORDER-026 P19 (status page data).

A batch status JSON per run, and a combined JSON, with exam,
vendor, cert, state, counts, held items with reasons, last run
sha and time.

Synthetic fixtures only, for a fictional vendor (Acme Cloud,
exams ACM-100 and ACM-200). No real exam content, no network,
no paid AI.
"""
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import batch_status as bs

SCRIPT = ROOT / "scripts" / "batch_status.py"
VENV = sys.executable

SUMMARY = {
    "batch_id": "batch-001",
    "generated_at": "2026-12-06T13:00:00Z",
    "exams": [
        {"exam_code": "ACM-100", "exported": 107,
         "held": [{"id": "q001", "reason": "key not certain"},
                  {"id": "q002", "reason": "low OCR words"}],
         "validate_site": "pass", "gate_results": {"pass": 10,
         "hold": 2, "uncertain": 0, "fail": 0},
         "source": "runner"},
        {"exam_code": "ACM-200", "exported": 50, "held": [],
         "validate_site": "pass", "gate_results": {"pass": 10,
         "hold": 0, "uncertain": 0, "fail": 0},
         "source": "runner"},
    ],
    "combined_queue": [],
    "cross_exam_duplicates": [],
}


def _run_dir(root, name, metadata):
    path = root / name
    path.mkdir(parents=True)
    (path / "run.json").write_text(json.dumps(metadata),
                                   encoding="utf-8")
    return path


class BatchStatusTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.run1 = _run_dir(self.root, "run-001", {
            "exam": "ACM-100", "vendor": "Acme Cloud",
            "cert": "Acme Cloud Associate", "state": "held",
            "last_run_sha": "a" * 40,
            "last_run_time": "2026-12-06T12:00:00Z",
            "run_id": "run-001"})
        self.run2 = _run_dir(self.root, "run-002", {
            "exam": "ACM-200", "vendor": "Acme Cloud",
            "cert": "Acme Cloud Professional", "state": "ready",
            "last_run_sha": "b" * 40,
            "last_run_time": "2026-12-06T12:30:00Z",
            "run_id": "run-002"})

    def tearDown(self):
        self.tmp.cleanup()

    def test_per_run_json_has_the_required_fields(self):
        per_run, _combined = bs.build_statuses(
            [self.run1, self.run2], SUMMARY)
        self.assertEqual(len(per_run), 2)
        run_id, doc = per_run[0]
        self.assertEqual(run_id, "run-001")
        self.assertEqual(doc["batch_id"], "batch-001")
        self.assertEqual(doc["run_id"], "run-001")
        self.assertEqual(doc["generated_at"], "2026-12-06T13:00:00Z")
        entry = doc["exams"][0]
        self.assertEqual(entry["exam"], "ACM-100")
        self.assertEqual(entry["vendor"], "Acme Cloud")
        self.assertEqual(entry["cert"], "Acme Cloud Associate")
        self.assertEqual(entry["state"], "held")
        self.assertEqual(entry["counts"], {"exported": 107, "held": 2})
        self.assertEqual(entry["last_run_sha"], "a" * 40)
        self.assertEqual(entry["last_run_time"],
                         "2026-12-06T12:00:00Z")

    def test_held_item_appears_with_its_reason(self):
        per_run, _combined = bs.build_statuses(
            [self.run1, self.run2], SUMMARY)
        entry = per_run[0][1]["exams"][0]
        # ORDER-027 item 2: the public status carries the reason
        # code only, never the free-text reason. The full reasons
        # stay in the private run files.
        self.assertEqual(entry["held_items"],
                         [{"id": "q001", "reason": "held"},
                          {"id": "q002", "reason": "ocr_low"}])
        ready = per_run[1][1]["exams"][0]
        self.assertEqual(ready["exam"], "ACM-200")
        self.assertEqual(ready["held_items"], [])
        self.assertEqual(ready["counts"], {"exported": 50, "held": 0})

    def test_two_exams_combine_correctly(self):
        _per_run, combined = bs.build_statuses(
            [self.run1, self.run2], SUMMARY)
        self.assertEqual(combined["batch_id"], "combined")
        self.assertEqual(
            [e["exam"] for e in combined["exams"]],
            ["ACM-100", "ACM-200"])
        first, second = combined["exams"]
        self.assertEqual(first["counts"], {"exported": 107, "held": 2})
        self.assertEqual(second["counts"], {"exported": 50, "held": 0})
        self.assertEqual(second["cert"], "Acme Cloud Professional")

    def test_state_is_derived_when_metadata_has_none(self):
        # ORDER-027 t438u: held items alone never mark the whole
        # exam held. ACM-100 exported 107 with 2 held and a
        # passing validate step, so its derived state is ready
        # and the held items stay listed separately.
        plain = _run_dir(self.root, "run-003", {
            "exam": "ACM-100", "vendor": "Acme Cloud",
            "cert": "Acme Cloud Associate",
            "last_run_sha": "c" * 40,
            "last_run_time": "2026-12-06T12:00:00Z"})
        per_run, _combined = bs.build_statuses([plain], SUMMARY)
        entry = per_run[0][1]["exams"][0]
        self.assertEqual(entry["state"], "ready")
        self.assertEqual(entry["hold_scope"], "question_only")
        self.assertFalse(entry["nothing_exportable_yet"])
        plain2 = _run_dir(self.root, "run-004", {
            "exam": "ACM-200", "vendor": "Acme Cloud",
            "cert": "Acme Cloud Professional"})
        per_run, _combined = bs.build_statuses([plain2], SUMMARY)
        self.assertEqual(per_run[0][1]["exams"][0]["state"], "ready")

    def test_all_held_exam_is_held_with_nothing_exportable_yet(self):
        # ORDER-027 t438u, item 4: an exam with 0 exported and
        # held items is held, and the status says it has nothing
        # exportable yet.
        summary = dict(SUMMARY)
        summary["exams"] = [{
            "exam_code": "ACM-100", "exported": 0,
            "held": [{"id": "q001", "reason": "duplicate_of q002"}],
            "validate_site": "fail",
            "gate_results": {"pass": 0, "hold": 0,
                             "uncertain": 0, "fail": 0},
            "source": "runner"}]
        plain = _run_dir(self.root, "run-005", {
            "exam": "ACM-100", "vendor": "Acme Cloud",
            "cert": "Acme Cloud Associate"})
        per_run, _combined = bs.build_statuses([plain], summary)
        entry = per_run[0][1]["exams"][0]
        self.assertEqual(entry["state"], "held")
        self.assertTrue(entry["nothing_exportable_yet"])
        self.assertEqual(entry["hold_scope"], "question_only")

    def test_missing_run_fields_are_null_never_guessed(self):
        plain = _run_dir(self.root, "run-003", {"exam": "ACM-200"})
        per_run, _combined = bs.build_statuses([plain], SUMMARY)
        entry = per_run[0][1]["exams"][0]
        self.assertEqual(entry["vendor"], "unknown")
        self.assertEqual(entry["cert"], "unknown")
        self.assertIsNone(entry["last_run_sha"])
        self.assertIsNone(entry["last_run_time"])

    def test_summary_exam_with_no_run_dir_is_not_dropped(self):
        _per_run, combined = bs.build_statuses([self.run1], SUMMARY)
        self.assertEqual(
            [e["exam"] for e in combined["exams"]],
            ["ACM-100", "ACM-200"])
        missing = combined["exams"][1]
        self.assertEqual(missing["vendor"], "unknown")
        self.assertIsNone(missing["last_run_sha"])

    def test_bad_summary_fails_loudly(self):
        with self.assertRaises(bs.ValidationError):
            bs.build_statuses([self.run1], {"exams": []})
        with self.assertRaises(bs.ValidationError):
            bs.build_statuses([self.run1], {
                "batch_id": "batch-001",
                "exams": [{"exported": 1, "held": []}]})

    def test_cli_writes_per_run_and_combined_files(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            summary_path = root / "summary.json"
            summary_path.write_text(json.dumps(SUMMARY),
                                    encoding="utf-8")
            out_dir = root / "status"
            proc = subprocess.run(
                [str(VENV), str(SCRIPT), "--run-dirs",
                 str(self.run1), str(self.run2),
                 "--summary", str(summary_path),
                 "--out-dir", str(out_dir)],
                capture_output=True, text=True)
            self.assertEqual(proc.returncode, 0, proc.stderr)
            per_run = json.loads(
                (out_dir / "run-001.batch-status.json")
                .read_text(encoding="utf-8"))
            self.assertEqual(per_run["exams"][0]["exam"], "ACM-100")
            combined = json.loads(
                (out_dir / "combined.batch-status.json")
                .read_text(encoding="utf-8"))
            self.assertEqual(combined["batch_id"], "combined")
            self.assertEqual(len(combined["exams"]), 2)
            summary = json.loads(proc.stdout)
            self.assertEqual(summary["runs"], 2)
            self.assertEqual(summary["exams"], 2)


if __name__ == "__main__":
    unittest.main()
