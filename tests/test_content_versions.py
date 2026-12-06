"""Synthetic tests for scripts/content_versions.py (P34).

All content is invented. No real exam content, no real answer keys,
no real shas. The fictional vendor is Acme Cloud, exam ACM-100.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "content_versions.py"
spec = importlib.util.spec_from_file_location("content_versions", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

SKILL_SHA_V1 = "a" * 40
SKILL_SHA_V2 = "b" * 40
RAW_HEAD_V1 = "c" * 40
RAW_HEAD_V2 = "d" * 40


def _exam_dir(root: Path) -> Path:
    exam_dir = root / "ACM-100"
    (exam_dir / "content").mkdir(parents=True)
    (exam_dir / "content" / "questions.txt").write_text(
        "version one content\n", encoding="utf-8")
    return exam_dir


def _changes(root: Path, items: list[str]) -> Path:
    path = root / "changes.json"
    path.write_text(json.dumps(items), encoding="utf-8")
    return path


class ContentVersionsTests(unittest.TestCase):
    def test_two_versions_roll_back_to_first_in_one_step(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            exam_dir = _exam_dir(root)
            code = tool.main(["record", "--exam-dir", str(exam_dir),
                              "--version", "1", "--skill-sha", SKILL_SHA_V1,
                              "--raw-head", RAW_HEAD_V1,
                              "--changes", str(_changes(root, ["first release"]))])
            self.assertEqual(code, 0)
            (exam_dir / "content" / "questions.txt").write_text(
                "version two content\n", encoding="utf-8")
            code = tool.main(["record", "--exam-dir", str(exam_dir),
                              "--version", "2", "--skill-sha", SKILL_SHA_V2,
                              "--raw-head", RAW_HEAD_V2,
                              "--changes", str(_changes(root, ["second release"]))])
            self.assertEqual(code, 0)
            code = tool.main(["rollback", "--exam-dir", str(exam_dir),
                              "--to", "1"])
            self.assertEqual(code, 0)
            self.assertEqual(
                (exam_dir / "content" / "questions.txt").read_text(
                    encoding="utf-8"),
                "version one content\n")

    def test_changelog_records_the_rollback(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            exam_dir = _exam_dir(root)
            tool.main(["record", "--exam-dir", str(exam_dir),
                       "--version", "1", "--skill-sha", SKILL_SHA_V1,
                       "--raw-head", RAW_HEAD_V1,
                       "--changes", str(_changes(root, ["first release"]))])
            (exam_dir / "content" / "questions.txt").write_text(
                "version two content\n", encoding="utf-8")
            tool.main(["record", "--exam-dir", str(exam_dir),
                       "--version", "2", "--skill-sha", SKILL_SHA_V2,
                       "--raw-head", RAW_HEAD_V2,
                       "--changes", str(_changes(root, ["second release"]))])
            tool.main(["rollback", "--exam-dir", str(exam_dir), "--to", "1"])
            changelog = json.loads(
                (exam_dir / "versions" / "changelog.json").read_text(
                    encoding="utf-8"))
            kinds = [e["kind"] for e in changelog["entries"]]
            self.assertEqual(kinds, ["version", "version", "rollback"])
            first = changelog["entries"][0]
            self.assertEqual(first["version"], "1")
            self.assertEqual(first["skill_sha"], SKILL_SHA_V1)
            self.assertEqual(first["raw_head"], RAW_HEAD_V1)
            self.assertEqual(first["changes"], ["first release"])
            self.assertIn("date", first)
            last = changelog["entries"][-1]
            self.assertEqual(last["from_version"], "2")
            self.assertEqual(last["to_version"], "1")
            self.assertIn("date", last)

    def test_newer_version_stays_in_history_after_rollback(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            exam_dir = _exam_dir(root)
            tool.main(["record", "--exam-dir", str(exam_dir),
                       "--version", "1", "--skill-sha", SKILL_SHA_V1,
                       "--raw-head", RAW_HEAD_V1,
                       "--changes", str(_changes(root, ["first release"]))])
            (exam_dir / "content" / "questions.txt").write_text(
                "version two content\n", encoding="utf-8")
            tool.main(["record", "--exam-dir", str(exam_dir),
                       "--version", "2", "--skill-sha", SKILL_SHA_V2,
                       "--raw-head", RAW_HEAD_V2,
                       "--changes", str(_changes(root, ["second release"]))])
            tool.main(["rollback", "--exam-dir", str(exam_dir), "--to", "1"])
            self.assertTrue((exam_dir / "versions" / "2").is_dir())
            self.assertEqual(
                (exam_dir / "versions" / "2" / "questions.txt").read_text(
                    encoding="utf-8"),
                "version two content\n")
            changelog = json.loads(
                (exam_dir / "versions" / "changelog.json").read_text(
                    encoding="utf-8"))
            versions = [e["version"] for e in changelog["entries"]
                        if e["kind"] == "version"]
            self.assertEqual(versions, ["1", "2"])

    def test_rollback_to_unknown_version_is_an_error(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            exam_dir = _exam_dir(root)
            tool.main(["record", "--exam-dir", str(exam_dir),
                       "--version", "1", "--skill-sha", SKILL_SHA_V1,
                       "--raw-head", RAW_HEAD_V1,
                       "--changes", str(_changes(root, ["first release"]))])
            code = tool.main(["rollback", "--exam-dir", str(exam_dir),
                              "--to", "9"])
            self.assertEqual(code, 2)
            self.assertEqual(
                (exam_dir / "content" / "questions.txt").read_text(
                    encoding="utf-8"),
                "version one content\n")


if __name__ == "__main__":
    unittest.main()
