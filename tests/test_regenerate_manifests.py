"""Tests for regenerate_manifests (synthetic fixtures only)."""

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

import regenerate_manifests
from test_generate_manifest import _Fixture


class RegenerateManifestsTests(unittest.TestCase):
    def _run(self, fx, out, exams=None):
        return regenerate_manifests.regenerate(
            fx.inputs, fx.pins_file(), fx.reference_dir, out,
            exams=exams or [fx.exam], builder_sha="test-sha")

    def test_double_run_byte_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            code, report = self._run(fx, Path(tmp) / "regen")
            self.assertEqual(code, 0, report)
            self.assertTrue(report["double_run_byte_identical"])
            self.assertIsNotNone(report["manifest_sha256"][fx.exam])
            manifest = json.loads(
                (Path(tmp) / "regen" / "run-a" / fx.exam / "generated"
                 / "manifest.json").read_text())
            self.assertEqual(manifest["held_items"], fx.held)
            self.assertEqual(manifest["site_file"]["sha256"],
                             fx.pins["site_sha256"])

    def test_mutated_pin_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            fx.pins["site_sha256"] = "0" * 64
            code, report = self._run(fx, Path(tmp) / "regen")
            self.assertNotEqual(code, 0)
            self.assertFalse(report["double_run_byte_identical"])

    def test_missing_pin_field_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            del fx.pins["site_blob"]
            code, report = self._run(fx, Path(tmp) / "regen")
            self.assertEqual(code, 2)
            self.assertIn("missing pin field site_blob", report["refusal"])

    def test_unknown_exam_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            code, report = self._run(fx, Path(tmp) / "regen",
                                     exams=["NOPE-EXAM"])
            self.assertEqual(code, 2)
            self.assertIn("unknown exams", report["refusal"])

    def test_ready_exams_output_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            code, report = self._run(
                fx, Path(tmp) / "ready-exams" / "regen")
            self.assertEqual(code, 2)
            self.assertIn("ready-exams", report["refusal"])


if __name__ == "__main__":
    unittest.main()
