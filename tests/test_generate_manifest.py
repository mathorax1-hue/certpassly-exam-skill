"""Tests for the MM-10 manifest generator (synthetic fixtures only).

No real exam data is used here. Every fixture is built in a
temporary directory from invented question IDs.
"""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import generate_manifest
import double_assembly


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def _blob_sha(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _site_bytes(ids):
    return json.dumps(
        {"questions": [{"question_key": qid} for qid in ids]},
        indent=2, sort_keys=True).encode("utf-8")


class _Fixture:
    """One small synthetic package in a temp directory."""

    def __init__(self, root):
        self.root = Path(root)
        self.exam = "SYNTH-EXAM"
        self.exported = ["SYNTH-EXAM-q%03d" % n for n in range(1, 6)]
        self.held = ["SYNTH-EXAM-q006"]
        self.site_ids = list(self.exported)
        self.site_bytes = _site_bytes(self.site_ids)
        self.inputs = self.root / "inputs"
        self.reference_dir = self.root / "reference"
        self.out = self.root / "out"
        self._build()

    def _build(self):
        current = self.inputs / self.exam / "current"
        current.mkdir(parents=True)
        (current / "index.json").write_text(json.dumps({
            "exported": self.exported, "held": self.held,
            "incoming": len(self.exported) + len(self.held)}), encoding="utf-8")
        (current / "site.json").write_bytes(self.site_bytes)
        # Four of five exported questions have an explanation;
        # q005 is pending.
        (current / "explanations.json").write_text(
            json.dumps(self.exported[:4]), encoding="utf-8")
        (current / "flags.json").write_text(json.dumps({
            "SYNTH-EXAM-q001": ["verified"],
            "SYNTH-EXAM-q006": ["held_no_official_source"],
        }), encoding="utf-8")
        (current / "duplicates.json").write_text(json.dumps({}), encoding="utf-8")
        (current / "receipts.json").write_text(json.dumps({
            "manifest_count": None, "manifest_files": None,
            "actual_files": ["r1.md"], "last_verified": None,
            "manifest_claimed": {"count": None, "location": None},
        }), encoding="utf-8")
        (current / "researched-keys.json").write_text(json.dumps({
            "keys": [{"question_id": "SYNTH-EXAM-q001"},
                     {"question_id": "SYNTH-EXAM-q002"}],
            "not_applied_ids": [],
        }), encoding="utf-8")
        (current / "location.json").write_text(json.dumps({
            "package_location": "ready-exams/" + self.exam}), encoding="utf-8")
        (self.inputs / self.exam / "provenance.json").write_text(
            json.dumps({"exam": self.exam}), encoding="utf-8")
        self.pins = {
            "exam": self.exam, "run_id": "1",
            "site_sha256": _sha256(self.site_bytes),
            "site_blob": _blob_sha(self.site_bytes),
            "site_bytes": len(self.site_bytes),
            "ready_exams_pin": "deadbeef",
        }
        ref_dir = self.reference_dir / self.exam
        ref_dir.mkdir(parents=True)
        (ref_dir / "manifest-v2.json").write_text(json.dumps({
            "exam_id": self.exam,
            "package_location": "ready-exams/" + self.exam,
            "held_items": list(self.held),
            "pending_items": [{"question_id": "SYNTH-EXAM-q005",
                               "reason": "no explanation staged"}],
            "researched_keys": {"applied_shipped": 2},
            "site_file": {"sha256": _sha256(self.site_bytes),
                          "git_blob": _blob_sha(self.site_bytes)},
        }), encoding="utf-8")

    def pins_file(self):
        path = self.root / "pins.json"
        path.write_text(json.dumps({
            "ready_exams_pin": "deadbeef", "exams": [self.pins]}),
            encoding="utf-8")
        return path


class GenerateManifestTests(unittest.TestCase):
    def test_generates_correct_manifest_and_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            report = generate_manifest.generate_one(
                fx.exam, fx.pins, fx.inputs, fx.reference_dir, fx.out,
                {}, "test-sha")
            self.assertEqual(report["outcome"], "assembled")
            self.assertEqual(report["verification"]["verdict"], "PASS")
            self.assertEqual(report["verification"]["failures"], [])
            staged = fx.out / fx.exam / "generated"
            manifest = json.loads((staged / "manifest.json").read_text())
            self.assertEqual(manifest["held_items"], fx.held)
            self.assertEqual(
                [e["question_id"] for e in manifest["pending_items"]],
                ["SYNTH-EXAM-q005"])
            self.assertEqual(
                manifest["pending_items"][0]["reason"], "no explanation staged")
            self.assertEqual(manifest["in_count"], 6)
            self.assertEqual(manifest["incoming_count"], 6)
            self.assertEqual(manifest["site_file"]["sha256"],
                             _sha256(fx.site_bytes))
            self.assertEqual(manifest["site_file"]["git_blob"],
                             _blob_sha(fx.site_bytes))
            self.assertEqual(
                manifest["researched_keys"]["applied_shipped"], 2)
            self.assertEqual(manifest["package_location"],
                             "ready-exams/" + fx.exam)
            # The reference declares no in_count, so the generator
            # records adding it; that is an addition, not a conflict.
            self.assertEqual(report["reference_differences"],
                             ["in_count added by the generator: 6 "
                              "(reference declares none)"])
            # The staged site file is byte for byte the input bytes.
            self.assertEqual((staged / "site.json").read_bytes(), fx.site_bytes)

    def test_same_count_wrong_held_id_is_reported_not_adopted(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            # Same count, wrong ID: the reference holds an exported
            # question instead of the true held question.
            ref_path = fx.reference_dir / fx.exam / "manifest-v2.json"
            ref = json.loads(ref_path.read_text())
            ref["held_items"] = ["SYNTH-EXAM-q001"]
            ref_path.write_text(json.dumps(ref), encoding="utf-8")
            report = generate_manifest.generate_one(
                fx.exam, fx.pins, fx.inputs, fx.reference_dir, fx.out,
                {}, "test-sha")
            self.assertEqual(report["outcome"], "assembled")
            staged = fx.out / fx.exam / "generated"
            manifest = json.loads((staged / "manifest.json").read_text())
            # The generator keeps the derived held set, not the
            # reference's wrong ID.
            self.assertEqual(manifest["held_items"], fx.held)
            self.assertTrue(
                any("held set differs" in d
                    for d in report["reference_differences"]),
                report["reference_differences"])
            # The verifier still passes the generated manifest,
            # because the generated held set is correct.
            self.assertEqual(report["verification"]["verdict"], "PASS")

    def test_reformatted_site_file_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            # Reformat the site file: same questions, different bytes.
            reformatted = json.dumps(
                {"questions": [{"question_key": qid} for qid in fx.site_ids]},
                sort_keys=True).encode("utf-8")
            (fx.inputs / fx.exam / "current" / "site.json").write_bytes(
                reformatted)
            report = generate_manifest.generate_one(
                fx.exam, fx.pins, fx.inputs, fx.reference_dir, fx.out,
                {}, "test-sha")
            self.assertEqual(report["outcome"], "refused")
            self.assertIn("does not match the pinned SHA-256",
                          report["refusal"])
            self.assertIsNone(report["verification"])
            self.assertFalse((fx.out / fx.exam / "generated").exists())

    def test_two_runs_are_byte_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            out_a = fx.root / "out-a"
            out_b = fx.root / "out-b"
            ra = generate_manifest.generate_one(
                fx.exam, fx.pins, fx.inputs, fx.reference_dir, out_a,
                {}, "test-sha")
            rb = generate_manifest.generate_one(
                fx.exam, fx.pins, fx.inputs, fx.reference_dir, out_b,
                {}, "test-sha")
            self.assertEqual(ra["outcome"], "assembled")
            self.assertEqual(rb["outcome"], "assembled")
            files_a = {p.name: _sha256(p.read_bytes())
                       for p in (out_a / fx.exam / "generated").iterdir()}
            files_b = {p.name: _sha256(p.read_bytes())
                       for p in (out_b / fx.exam / "generated").iterdir()}
            self.assertEqual(files_a, files_b)
            report_a = json.loads(
                (out_a / fx.exam / "generation-report.json").read_text())
            report_b = json.loads(
                (out_b / fx.exam / "generation-report.json").read_text())
            self.assertEqual(report_a, report_b)
            # No timestamp in any staged file.
            for name in files_a:
                text = (out_a / fx.exam / "generated" / name).read_text(
                    encoding="utf-8", errors="ignore")
                self.assertNotIn("generated_at", text)

    def test_missing_reference_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            empty_ref = fx.root / "no-reference"
            empty_ref.mkdir()
            report = generate_manifest.generate_one(
                fx.exam, fx.pins, fx.inputs, empty_ref, fx.out,
                {}, "test-sha")
            self.assertEqual(report["outcome"], "assembled")
            self.assertEqual(report["reference_differences"],
                             ["no reference corrected manifest found"])
            # Pending reason falls back to the factual default.
            staged = fx.out / fx.exam / "generated"
            manifest = json.loads((staged / "manifest.json").read_text())
            self.assertEqual(
                manifest["pending_items"][0]["reason"],
                generate_manifest.PENDING_FALLBACK_REASON)


class DoubleAssemblyTests(unittest.TestCase):
    def test_two_runs_identical_and_stale_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            out = Path(tmp) / "double"
            code = double_assembly.main([
                "--inputs-dir", str(fx.inputs),
                "--pins", str(fx.pins_file()),
                "--reference-dir", str(fx.reference_dir),
                "--out-dir", str(out),
                "--builder-sha", "test-sha"])
            self.assertEqual(code, 0)
            report = json.loads(
                (out / "determinism-report.json").read_text())
            self.assertTrue(report["identical"])
            self.assertEqual(report["differing"], [])
            self.assertTrue(report["stale_test"]["refused"])
            self.assertIn("does not match the pinned SHA-256",
                          report["stale_test"]["reason"])


if __name__ == "__main__":
    unittest.main()
