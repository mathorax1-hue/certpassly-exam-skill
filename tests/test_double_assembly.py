"""Tests for the MM-14 deterministic double assembly wrapper.

Synthetic fixtures only: one invented exam, T-EXAM, with two
invented questions. No real exam data is used here.

The fixture helper make_inputs builds the whole inputs tree in
one place: the normalized inputs dir, the pins file, and the
reference dir. It also stages the evidence files the generator
requires fail-closed (a sidecars/ dir and a receipt ledger in
receipts.json).
"""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import double_assembly
from content_digest import content_digest


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def _blob_sha(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _choice(text):
    return [{"type": "paragraph", "content": [{"text": text}]}]


def _question(qid):
    """One synthetic question in the learner-block shape the
    content digest reads: a stem block list plus one block list
    per choice, matching the real site file shape."""
    return {
        "question_key": qid,
        "type": "single_choice",
        "learner": {
            "stem": _choice("Which synthetic choice completes %s?" % qid),
            "choices": [_choice("First synthetic choice"),
                        _choice("Second synthetic choice")],
        },
    }


def _site_bytes():
    """Small valid site JSON: two synthetic questions with a
    learner stem and choices only. No real exam content."""
    questions = [dict(_question("T-EXAM-q001"), version=1, domain="Basics"),
                 dict(_question("T-EXAM-q002"), version=1, domain="Basics")]
    return json.dumps({"exam": dict(vendor="Fixture", certification="Demo", name="Demo", exam_code="T-EXAM"),
                       "questions": questions},
                      indent=2, sort_keys=True).encode("utf-8")


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n",
                    encoding="utf-8")


class _Fixture:
    """One small synthetic package in a temp directory."""

    def __init__(self, root):
        self.root = Path(root)
        self.exam = "T-EXAM"
        self.exported = ["T-EXAM-q001", "T-EXAM-q002"]
        self.held = ["T-EXAM-q003"]
        self.site_bytes = _site_bytes()
        self.inputs = self.root / "inputs"
        self.reference_dir = self.root / "reference"
        self._build()

    def _build(self):
        current = self.inputs / self.exam / "current"
        _write(current / "index.json", {
            "exported": self.exported, "held": self.held,
            "incoming": len(self.exported) + len(self.held)})
        (current / "site.json").write_bytes(self.site_bytes)
        # The inputs manifest is the stored run artifact under
        # correction; the generator does not read it. The
        # manifest mutation case targets the reference corrected
        # manifest instead.
        _write(current / "manifest.json", {
            "exam_id": self.exam,
            "held_items": list(self.held),
            "pending_items": [{"question_id": "T-EXAM-q002",
                               "reason": "no explanation staged"}]})
        # One of two exported questions has an explanation;
        # q002 is pending.
        _write(current / "explanations.json", ["T-EXAM-q001"])
        _write(current / "flags.json", {
            "input_version": "legacy-v1",
            "flags": [
                {"question_key": "T-EXAM-q001", "flags": ["verified"]},
                {"question_key": "T-EXAM-q003",
                 "flags": ["held_no_official_source"]},
            ]})
        _write(current / "duplicates.json", {})
        # Receipt ledger: the manifest claims one receipt file
        # and one is actually present, so the claim reconciles.
        _write(current / "receipts.json", {
            "manifest_count": 1,
            "manifest_files": ["receipt-001.md"],
            "actual_files": ["receipt-001.md"],
            "last_verified": None,
            "manifest_claimed": {"count": 1, "location": None}})
        _write(current / "researched-keys.json", {
            "keys": [{"question_id": "T-EXAM-q001"}],
            "not_applied_ids": []})
        _write(current / "aliases.json", {})
        _write(current / "content_hash.json", {
            "total": 2, "with_hash": 2, "without_hash": 0})
        # Sidecar evidence: the generator reads this and refuses
        # when the declared digest does not match the recomputed
        # digest, so the sidecar carries the real digest.
        _, digest = content_digest(_question("T-EXAM-q001"))
        _write(current / "sidecars" / "T-EXAM-q001.json", {
            "question_key": "T-EXAM-q001",
            "content_hash": digest,
            "source": "synthetic sidecar"})
        _write(self.inputs / self.exam / "provenance.json",
               {"exam": self.exam})
        self.pins = {
            "exam": self.exam, "run_id": "1",
            "site_sha256": _sha256(self.site_bytes),
            "site_blob": _blob_sha(self.site_bytes),
            "site_bytes": len(self.site_bytes),
            "ready_exams_pin": "deadbeef",
        }
        ref_dir = self.reference_dir / self.exam
        _write(ref_dir / "manifest-v2.json", {
            "exam_id": self.exam,
            "package_location": "ready-exams/" + self.exam,
            "held_items": list(self.held),
            "pending_items": [{"question_id": "T-EXAM-q002",
                               "reason": "no explanation staged"}],
            "researched_keys": {"applied_shipped": 1},
            "site_file": {"sha256": _sha256(self.site_bytes),
                          "git_blob": _blob_sha(self.site_bytes)},
        })

    def pins_file(self, exams=None, wrong_site_sha=False):
        """Write the pins file. exams=None means the one exam;
        wrong_site_sha pins a hash the site bytes do not match."""
        if exams is None:
            entries = [dict(self.pins)]
            if wrong_site_sha:
                entries[0]["site_sha256"] = "0" * 64
        else:
            entries = exams
        path = self.root / "pins.json"
        path.write_text(json.dumps({
            "ready_exams_pin": "deadbeef", "exams": entries}),
            encoding="utf-8")
        return path


def make_inputs(tmp_path):
    """Build a minimal inputs dir, pins file and reference dir.

    Returns the fixture. One helper builds every fixture so
    the integrator can add a sidecars/ dir or receipt ledger
    files here once and every test sees them.
    """
    return _Fixture(tmp_path)


def _run_double(fx, out, pins_path):
    return double_assembly.main([
        "--inputs-dir", str(fx.inputs),
        "--pins", str(pins_path),
        "--reference-dir", str(fx.reference_dir),
        "--out-dir", str(out),
        "--builder-sha", "test-sha"])


def _report(out):
    return json.loads((out / "determinism-report.json").read_text(
        encoding="utf-8"))


class DoubleAssemblyTests(unittest.TestCase):
    def test_two_identical_failed_assemblies_exit_1(self):
        # Both children refuse: the pins name a site hash the
        # stored bytes do not match. The two assemblies are
        # byte-identical (both empty), but verification fails,
        # so the wrapper must exit 1. Before this change the
        # wrapper could PASS on two identical failed runs.
        with tempfile.TemporaryDirectory() as tmp:
            fx = make_inputs(tmp)
            out = Path(tmp) / "double"
            code = _run_double(fx, out, fx.pins_file(wrong_site_sha=True))
            self.assertEqual(code, 1)
            report = _report(out)
            self.assertEqual(report["run_a_exit"], 1)
            self.assertEqual(report["run_b_exit"], 1)
            self.assertFalse(report["verification_pass"])
            self.assertEqual(report["files_compared"], 0)

    def test_two_identical_empty_assemblies_exit_1(self):
        # Both children are refused before producing anything:
        # zero exams in the pins file is not a valid all-nine
        # run, so the generator exits nonzero and stages no
        # expected outputs. The wrapper must exit 1, not PASS
        # on two identical empty runs.
        with tempfile.TemporaryDirectory() as tmp:
            fx = make_inputs(tmp)
            out = Path(tmp) / "double"
            code = _run_double(fx, out, fx.pins_file(exams=[]))
            self.assertEqual(code, 1)
            report = _report(out)
            self.assertEqual(report["run_a_exit"], 1)
            self.assertEqual(report["run_b_exit"], 1)
            self.assertFalse(report["verification_pass"])
            self.assertEqual(report["files_compared"], 0)
            self.assertEqual(report["mutation_tests"], [])

    def test_two_complete_valid_identical_assemblies_exit_0(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = make_inputs(tmp)
            out = Path(tmp) / "double"
            code = _run_double(fx, out, fx.pins_file())
            self.assertEqual(code, 0)
            report = _report(out)
            self.assertTrue(report["reproducible"])
            self.assertTrue(report["verification_pass"])
            self.assertTrue(report["identical"])
            self.assertEqual(report["differing"], [])
            self.assertTrue(
                all(case["refused"] for case in report["mutation_tests"]),
                report["mutation_tests"])
            self.assertTrue(report["stale_test"]["refused"])

    def test_each_changed_input_is_refused(self):
        # Four independent mutation cases, each against the
        # same pins. Each must be refused by the generator.
        with tempfile.TemporaryDirectory() as tmp:
            fx = make_inputs(tmp)
            out = Path(tmp) / "double"
            _run_double(fx, out, fx.pins_file())
            report = _report(out)
            by_kind = {case["kind"]: case
                       for case in report["mutation_tests"]}
            for kind in ("site", "sidecar", "receipts", "manifest"):
                self.assertIn(kind, by_kind)
                case = by_kind[kind]
                self.assertTrue(
                    case["refused"],
                    "%s mutation was not refused: %s"
                    % (kind, case["reason"]))

    def test_existing_scratch_sentinel_untouched(self):
        # A pre-created run-a dir must be refused, never
        # deleted: the sentinel file inside it stays byte
        # identical and run-b is never created.
        with tempfile.TemporaryDirectory() as tmp:
            fx = make_inputs(tmp)
            out = Path(tmp) / "double"
            run_a = out / "run-a"
            run_a.mkdir(parents=True)
            sentinel = run_a / "sentinel.txt"
            sentinel.write_bytes(b"sentinel bytes do not delete")
            code = _run_double(fx, out, fx.pins_file())
            self.assertEqual(code, 1)
            self.assertEqual(sentinel.read_bytes(),
                             b"sentinel bytes do not delete")
            self.assertFalse((out / "run-b").exists())
            self.assertFalse((out / "determinism-report.json").exists())

    def test_existing_report_is_not_overwritten(self):
        # A determinism report from a previous run must be
        # refused, never overwritten.
        with tempfile.TemporaryDirectory() as tmp:
            fx = make_inputs(tmp)
            out = Path(tmp) / "double"
            out.mkdir(parents=True)
            report_path = out / "determinism-report.json"
            report_path.write_bytes(b"previous report do not overwrite")
            code = _run_double(fx, out, fx.pins_file())
            self.assertEqual(code, 1)
            self.assertEqual(report_path.read_bytes(),
                             b"previous report do not overwrite")
            self.assertFalse((out / "run-a").exists())
            self.assertFalse((out / "run-b").exists())


if __name__ == "__main__":
    unittest.main()
