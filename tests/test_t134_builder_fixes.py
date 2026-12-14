"""t134 Track A builder fixes: intake gate, reporting, honest
status, failure diagnostics. Synthetic fixtures only."""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
_SPEC = importlib.util.spec_from_file_location(
    "run_three_phase", SCRIPTS / "run_three_phase.py")
rtp = importlib.util.module_from_spec(_SPEC)
_SPEC.loader.exec_module(rtp)

EXAM = "TEST-T134"


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _summary(base, site_keys, cannot, sidecar=None, split=None,
             worklist_exported=None, header_count=None):
    out = base / "out" / EXAM
    reports = out / "phase-reports"
    _write(reports / "research-worklist.json", {
        "exported_question_count": (
            len(site_keys) if worklist_exported is None
            else worklist_exported)})
    _write(out / "export" / "cannot-convert.json", cannot)
    _write(out / "export" / "fidelity.json", {"items": [
        {"question_key": k, "status": "exported",
         "flags": ["domain_unmapped"]} for k in site_keys]})
    _write(out / "validate-site.json",
           {"pass": True, "held": [], "questions": len(site_keys)})
    if split is not None:
        _write(out / "extracted" / "split_report.json", split)
    site = {"exam": {"exam_code": EXAM,
                     "question_count": (
                         len(site_keys) if header_count is None
                         else header_count)},
            "questions": [{"question_key": k} for k in site_keys]}
    _write(out / (EXAM + ".site-format.v2.json"), site)
    with contextlib.redirect_stdout(io.StringIO()):
        summary = rtp._write_public_summary(
            reports, EXAM, {}, "ok", 0, "", ready_flags=sidecar)
    site_after = json.loads(
        (out / (EXAM + ".site-format.v2.json")).read_text())
    return summary, site_after


class IntakeGateTests(unittest.TestCase):
    def test_balanced_passes_and_unaccounted_fails_named(self):
        held = [{"id": EXAM + "-q003", "reason": "ocr_low",
                 "stage": "export"}]
        ok = rtp._intake_reconciliation(
            dispatched=3, exported_ids=[EXAM + "-q001", EXAM + "-q002"],
            held_items=held, duplicate_items=[])
        self.assertEqual(ok["status"], "pass", ok)
        self.assertEqual(ok["unaccounted_count"], 0)
        bad = rtp._intake_reconciliation(
            dispatched=4, exported_ids=[EXAM + "-q001", EXAM + "-q002"],
            held_items=held, duplicate_items=[],
            dispatched_ids=[EXAM + "-q001", EXAM + "-q002",
                            EXAM + "-q003", EXAM + "-q004"])
        self.assertEqual(bad["status"], "fail", bad)
        self.assertEqual(bad["unaccounted_ids"], [EXAM + "-q004"])

    def test_held_without_reason_and_duplicate_identity_fail(self):
        bad = rtp._intake_reconciliation(
            dispatched=2, exported_ids=[EXAM + "-q001"],
            held_items=[{"id": EXAM + "-q002", "reason": "",
                         "stage": "export"}],
            duplicate_items=[])
        self.assertEqual(bad["status"], "fail", bad)
        self.assertTrue(any("q002" in f and "reason" in f
                            for f in bad["failures"]), bad)
        dup = rtp._intake_reconciliation(
            dispatched=2,
            exported_ids=[EXAM + "-q001", EXAM + "-q001"],
            held_items=[], duplicate_items=[])
        self.assertEqual(dup["status"], "fail", dup)

    def test_summary_carries_intake_block_from_split_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            summary, _ = _summary(
                Path(tmp), [EXAM + "-q001"],
                [{"question_key": EXAM + "-q002",
                  "reason": "ocr_low"}],
                split={"question_starts_found": 3, "items": 2,
                       "mismatch": True})
            intake = summary["intake_reconciliation"]
            self.assertEqual(intake["dispatched"], 3)
            self.assertEqual(intake["accounted"], 2)
            self.assertEqual(intake["unaccounted_count"], 1)
            self.assertEqual(intake["status"], "fail")


class ReportingTests(unittest.TestCase):
    def test_export_held_flagged_in_held_and_flag_definitions(self):
        sidecar = {"items": [
            {"question_key": EXAM + "-q002",
             "flags": ["answer_count_mismatch"],
             "flag_reason": "key count", "confidence_pct": 30}]}
        with tempfile.TemporaryDirectory() as tmp:
            summary, site = _summary(
                Path(tmp), [EXAM + "-q001"],
                [{"question_key": EXAM + "-q002",
                  "reason": "answer_count_mismatch"}],
                sidecar=sidecar, worklist_exported=99,
                header_count=99)
            held_ids = [e["id"] for e in summary["held_items"]]
            self.assertIn(EXAM + "-q002", held_ids)
            # Definitions: shipped = flagged in site file (q001
            # fidelity flag); total = shipped + held flagged (q002).
            self.assertEqual(summary["flagged_shipped_count"], 1)
            self.assertEqual(summary["flagged_total_count"], 2)
            self.assertEqual(summary["flagged_count"],
                             summary["flagged_shipped_count"])
            self.assertEqual(summary["exported_question_count"], 1)
            self.assertEqual(site["exam"]["question_count"], 1)
            self.assertEqual(len(site["questions"]), 1)


class HonestStatusTests(unittest.TestCase):
    def test_validated_export_with_holds_exits_zero(self):
        status, code = rtp._resolve_run_status(
            pipeline_exit=1, validate_pass=True, exported_count=5,
            held_count=2, script_fault=False)
        self.assertEqual((status, code), ("ok", 0))
        status, code = rtp._resolve_run_status(
            pipeline_exit=1, validate_pass=True, exported_count=5,
            held_count=2, script_fault=True)
        self.assertEqual(status, "failed")
        self.assertNotEqual(code, 0)
        status, code = rtp._resolve_run_status(
            pipeline_exit=1, validate_pass=False, exported_count=5,
            held_count=2, script_fault=False)
        self.assertEqual((status, code), ("failed", 1))


class DiagnosticsTests(unittest.TestCase):
    def test_failure_writes_diagnostics_with_cause(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            out = base / "out" / EXAM
            reports = out / "phase-reports"
            reports.mkdir(parents=True)
            _write(out / "extracted" / "split.json",
                   {"items": [{"id": "q001"}, {"id": "q002"}]})
            path = rtp._write_run_diagnostics(
                reports, EXAM, stage="run_pipeline.py",
                exit_code=1, error_type="SystemExit",
                error_message="stage dedupe failed",
                run_id="run-1", raw_commit="abc123")
            data = json.loads(Path(path).read_text())
            self.assertEqual(data["stage"], "run_pipeline.py")
            self.assertEqual(data["exit_code"], 1)
            self.assertIn("dedupe", data["error_message"])
            self.assertEqual(data["counts"]["split_items"], 2)
            self.assertEqual(data["last_completed_stage"], "split")
            self.assertEqual(data["run_id"], "run-1")

    def test_missing_pipeline_main_writes_diagnostics(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ws = base / "ws"
            upstream = base / "upstream"
            upstream.mkdir()
            with contextlib.redirect_stdout(io.StringIO()):
                code = rtp.main(["--exam", EXAM, "--workspace",
                                 str(ws), "--upstream", str(upstream)])
            self.assertEqual(code, 2)
            diag = (ws / "out" / EXAM / "phase-reports"
                    / "run-diagnostics.json")
            self.assertTrue(diag.is_file())
            data = json.loads(diag.read_text())
            self.assertEqual(data["exit_code"], 2)
            self.assertIn("upstream", data["error_message"])


if __name__ == "__main__":
    unittest.main()
