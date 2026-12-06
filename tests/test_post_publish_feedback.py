"""Synthetic tests for scripts/post_publish_feedback.py (P32).

All content is invented. No real exam content, no real answer keys,
no real receipts. The fictional vendor is Acme Cloud, exam ACM-100.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "post_publish_feedback.py"
spec = importlib.util.spec_from_file_location("post_publish_feedback", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


def _write(path: Path, data: dict) -> Path:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


REPORT = {
    "exam": "ACM-100",
    "question_id": "ACM-100-q001",
    "reported_key": "B",
    "reason": "The official guide says the traffic router is the load balancer.",
}

RECEIPT_WRONG = {
    "question_id": "ACM-100-q001",
    "stored_key": "A",
    "verified_key": "B",
    "source_url": "https://docs.acme.example/guide/traffic",
    "quote": "The load balancer routes traffic to the servers.",
    "receipt_id": "ACM-100-R-001",
}

RECEIPT_RIGHT = dict(RECEIPT_WRONG, stored_key="B")


class PostPublishFeedbackTests(unittest.TestCase):
    def test_report_creates_queue_task_with_required_fields(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            exam_dir = root / "ACM-100"
            exam_dir.mkdir()
            report = _write(root / "report.json", REPORT)
            out = root / "task.json"
            code = tool.main(["--report", str(report),
                              "--exam-dir", str(exam_dir),
                              "--out", str(out)])
            self.assertEqual(code, 0)
            task = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(task["id"], "ACM-100-task-001")
            self.assertEqual(task["type"], "correction_to_verify")
            self.assertEqual(task["question_id"], "ACM-100-q001")
            self.assertEqual(task["reported_key"], "B")
            self.assertEqual(task["reason"], REPORT["reason"])
            self.assertEqual(task["priority"], 2)
            self.assertEqual(task["dependencies"], [])
            self.assertEqual(task["status"], "not_started")
            self.assertEqual(task["owner"], False)
            for field in ("input_files", "output_file", "output_schema",
                          "guideline_section", "self_check", "done_criteria"):
                self.assertIn(field, task)
            queue = json.loads((exam_dir / "NEXT.json").read_text(
                encoding="utf-8"))
            self.assertEqual(queue["exam"], "ACM-100")
            self.assertEqual(len(queue["tasks"]), 1)
            self.assertEqual(queue["tasks"][0]["id"], "ACM-100-task-001")

    def test_verified_wrong_key_goes_to_owner_queue(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            exam_dir = root / "ACM-100"
            exam_dir.mkdir()
            report = _write(root / "report.json", REPORT)
            receipt = _write(root / "receipt.json", RECEIPT_WRONG)
            out = root / "task.json"
            code = tool.main(["--report", str(report),
                              "--exam-dir", str(exam_dir),
                              "--receipt", str(receipt),
                              "--out", str(out)])
            self.assertEqual(code, 0)
            task = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(task["owner"], True)
            self.assertEqual(task["outcome"], "stored_key_wrong_owner_queue")
            self.assertEqual(task["status"], "not_started")
            self.assertEqual(task["receipt"]["receipt_id"], "ACM-100-R-001")
            self.assertEqual(task["receipt"]["stored_key"], "A")
            self.assertEqual(task["receipt"]["verified_key"], "B")
            queue = json.loads((exam_dir / "NEXT.json").read_text(
                encoding="utf-8"))
            self.assertTrue(queue["tasks"][0]["owner"])

    def test_correct_stored_key_closes_task_with_receipt(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            exam_dir = root / "ACM-100"
            exam_dir.mkdir()
            report = _write(root / "report.json", REPORT)
            receipt = _write(root / "receipt.json", RECEIPT_RIGHT)
            out = root / "task.json"
            code = tool.main(["--report", str(report),
                              "--exam-dir", str(exam_dir),
                              "--receipt", str(receipt),
                              "--out", str(out)])
            self.assertEqual(code, 0)
            task = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(task["status"], "done")
            self.assertEqual(task["outcome"], "stored_key_correct")
            self.assertEqual(task["owner"], False)
            self.assertEqual(task["receipt"]["receipt_id"], "ACM-100-R-001")
            self.assertEqual(task["receipt"]["stored_key"], "B")
            self.assertEqual(task["receipt"]["verified_key"], "B")

    def test_receipt_for_another_question_is_an_error(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            exam_dir = root / "ACM-100"
            exam_dir.mkdir()
            report = _write(root / "report.json", REPORT)
            receipt = _write(root / "receipt.json",
                             dict(RECEIPT_WRONG, question_id="ACM-100-q002"))
            out = root / "task.json"
            code = tool.main(["--report", str(report),
                              "--exam-dir", str(exam_dir),
                              "--receipt", str(receipt),
                              "--out", str(out)])
            self.assertEqual(code, 2)
            self.assertFalse(out.is_file())
            self.assertFalse((exam_dir / "NEXT.json").is_file())


if __name__ == "__main__":
    unittest.main()
