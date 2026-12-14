"""Exercise the t114 MM-15 reviewed repair input gate in
run_three_phase.main: the --repair-overlay file is validated
before export, and a malformed file fails loudly (exit 2)
without running the pipeline.

Synthetic fixtures only; exam TEST-REPAIR. No real exam content.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import run_three_phase as r3p

DIGEST = "a" * 64


def _good_overlay(exam="TEST-REPAIR"):
    return {"version": 1, "exam": exam, "decisions": [
        {"id": "TEST-REPAIR-q001", "source_digest": DIGEST,
         "option_bindings": {"A": "One", "B": "Two"},
         "decision": "approved"},
        {"id": "TEST-REPAIR-q002", "source_digest": DIGEST,
         "option_bindings": {"A": "One", "B": "Two"},
         "decision": "pending"}]}


class LoadRepairOverlayTests(unittest.TestCase):
    """_load_repair_overlay accepts a good file, rejects bad ones."""

    def _write(self, doc):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        path = Path(tmp.name) / "repair-overlay.json"
        if isinstance(doc, str):
            path.write_text(doc, encoding="utf-8")
        else:
            path.write_text(json.dumps(doc), encoding="utf-8")
        return path

    def test_good_file_loads(self):
        doc, error = r3p._load_repair_overlay(
            self._write(_good_overlay()))
        self.assertIsNone(error)
        self.assertEqual(doc["version"], 1)
        self.assertEqual(len(doc["decisions"]), 2)

    def test_missing_file_fails(self):
        _, error = r3p._load_repair_overlay(
            Path("/nonexistent/repair-overlay.json"))
        self.assertIn("missing", error)

    def test_non_json_fails(self):
        _, error = r3p._load_repair_overlay(self._write("{not json"))
        self.assertIn("not valid JSON", error)

    def test_wrong_version_fails(self):
        doc = _good_overlay()
        doc["version"] = 2
        _, error = r3p._load_repair_overlay(self._write(doc))
        self.assertIn("version 2", error)

    def test_no_decisions_list_fails(self):
        _, error = r3p._load_repair_overlay(
            self._write({"version": 1}))
        self.assertIn("no decisions list", error)

    def test_duplicate_id_fails(self):
        doc = _good_overlay()
        doc["decisions"].append(dict(doc["decisions"][0]))
        _, error = r3p._load_repair_overlay(self._write(doc))
        self.assertIn("repeats id", error)

    def test_short_digest_fails(self):
        doc = _good_overlay()
        doc["decisions"][0]["source_digest"] = "abc"
        _, error = r3p._load_repair_overlay(self._write(doc))
        self.assertIn("sha256 source_digest", error)

    def test_empty_bindings_fail(self):
        doc = _good_overlay()
        doc["decisions"][0]["option_bindings"] = {}
        _, error = r3p._load_repair_overlay(self._write(doc))
        self.assertIn("no option_bindings", error)

    def test_bad_option_letter_fails(self):
        doc = _good_overlay()
        doc["decisions"][0]["option_bindings"] = {"Z": "One"}
        _, error = r3p._load_repair_overlay(self._write(doc))
        self.assertIn("bad option", error)

    def test_missing_decision_fails(self):
        doc = _good_overlay()
        del doc["decisions"][0]["decision"]
        _, error = r3p._load_repair_overlay(self._write(doc))
        self.assertIn("no approved, pending or rejected decision", error)

    def test_no_overlay_is_not_an_error(self):
        doc, error = r3p._load_repair_overlay(None)
        self.assertIsNone(doc)
        self.assertIsNone(error)


class MainRepairGateTests(unittest.TestCase):
    """main() rejects a malformed overlay before the pipeline."""

    def test_malformed_overlay_exits_two_before_pipeline(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        overlay = root / "repair-overlay.json"
        overlay.write_text("{not json", encoding="utf-8")
        calls = []

        def _recording_run_cmd(cmd, **kwargs):
            calls.append(cmd)
            return 0

        real = r3p.run_cmd
        r3p.run_cmd = _recording_run_cmd
        self.addCleanup(setattr, r3p, "run_cmd", real)
        with self.assertRaises(SystemExit) as ctx:
            r3p.main(["--exam", "TEST-REPAIR", "--root", str(root),
                      "--repair-overlay", str(overlay)])
        self.assertEqual(ctx.exception.code, 2)
        self.assertEqual(calls, [])

    def test_overlay_for_another_exam_exits_two(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        overlay = root / "repair-overlay.json"
        overlay.write_text(json.dumps(_good_overlay("OTHER-EXAM")),
                           encoding="utf-8")
        with self.assertRaises(SystemExit) as ctx:
            r3p.main(["--exam", "TEST-REPAIR", "--root", str(root),
                      "--repair-overlay", str(overlay)])
        self.assertEqual(ctx.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
