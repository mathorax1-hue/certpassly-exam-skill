"""Synthetic native-stage evidence: exercise normal and ensemble caller branches."""

import ast
import importlib.util
import json
from pathlib import Path
from types import SimpleNamespace
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/run_three_phase.py"
EXAM = "SYN-100"


def load_coordinator():
    spec = importlib.util.spec_from_file_location("native_gate_coordinator", SCRIPT)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def load_native_caller():
    tree = ast.parse(SCRIPT.read_text())
    main, = (node for node in tree.body
             if isinstance(node, ast.FunctionDef) and node.name == "main")
    branch, = (node for node in ast.walk(main)
               if isinstance(node, ast.If) and node.orelse
               and "args.ocr == 'ensemble'" == ast.unparse(node.test)
               and any(isinstance(n, ast.Call) and isinstance(n.func, ast.Name)
                       and n.func.id == "_run_pipeline_export" for n in ast.walk(node)))
    return compile(ast.Module(body=[branch], type_ignores=[]), str(SCRIPT), "exec")


def validation_report(**changes):
    report = dict(exam=EXAM, questions=1, held=[], failures=["validate_question_v2.py exit 1"],
                  **{"pass": False}, import_ready=False, validate_site_only_failure=True,
                  failed_stages=["validate_site"])
    return report | changes


class NativeCoordinatorGates(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self.tmp.cleanup)
        self.ws = Path(self.tmp.name)
        self.out = self.ws / "out" / EXAM
        self.out.mkdir(parents=True)
        self.report = self.out / "validate-site.json"

    def caller(self, ocr, exit_code, evidence, prior=None, trusted=False):
        mod = load_coordinator()
        mocked_native = []
        prep_calls = []
        if prior is not None:
            self.report.write_text(json.dumps(prior))
        def child(cmd, *, cwd, allowed):
            self.assertFalse(self.report.exists(), "a stale native report reached the child boundary")
            mocked_native.append((cmd, cwd, allowed))
            if evidence == "invalid JSON":
                self.report.write_text("{")
            elif evidence is not None:
                self.report.write_text(json.dumps(evidence))
            if exit_code not in allowed:
                raise SystemExit(exit_code)
            return exit_code
        mod.run_cmd = child
        def runner(cmd, ws, exam):
            self.assertEqual(exam, EXAM)
            self.assertEqual(len(prep_calls), int(ocr == "ensemble"))
            return child(cmd, cwd=ws, allowed=(0, 1))
        caller = (SimpleNamespace(prepare_ensemble=lambda *args: prep_calls.append(args),
                                  run_native=runner) if trusted else None)
        scope = dict(args=SimpleNamespace(ocr=ocr, python="python", ensemble_report="synthetic.json",
                                          upstream=self.ws, receipts_dir=None, repair_overlay=None),
                     pipeline=self.ws / "fake-native.py", ws=self.ws, exam=EXAM, site=None,
                     HERE=SCRIPT.parent, run=lambda *a, **k: None,
                     _run_pipeline_export=mod._run_pipeline_export, native_package_caller=caller)
        try:
            exec(load_native_caller(), scope)
            result = ("continued", scope["validate_failed"])
        except SystemExit as exc:
            result = ("blocked", exc.code)
        self.assertEqual(len(mocked_native), 1)
        self.assertEqual(mocked_native[0][1:], (self.ws, (0, 1)))
        if ocr == "ensemble":
            self.assertIn("package", mocked_native[0][0])
        return result

    def test_success_and_native_validation_only_are_distinct(self):
        for ocr in ("tesseract", "ensemble"):
            with self.subTest(ocr=ocr):
                positive = validation_report(**{"pass": True}, failures=[], import_ready=None,
                                             failed_stages=[], validate_site_only_failure=False)
                self.assertEqual(self.caller(ocr, 0, positive), ("continued", False))
                positive.pop("failed_stages")
                positive.pop("validate_site_only_failure")
                self.assertEqual(self.caller(ocr, 0, positive), ("continued", False))
                self.assertEqual(self.caller(ocr, 1, validation_report()), ("continued", True))

    def test_coordinator_uses_trusted_entry_when_programmatically_injected(self):
        positive = validation_report(**{"pass": True}, failures=[], import_ready=None,
                                      failed_stages=[], validate_site_only_failure=False)
        for ocr in ("tesseract", "ensemble"):
            with self.subTest(ocr=ocr):
                self.assertEqual(self.caller(ocr, 0, positive, trusted=True), ("continued", False))
                self.assertEqual(self.caller(ocr, 1, validation_report(
                    failed_stages=["package"]), trusted=True), ("blocked", 1))

    def test_nonzero_legacy_package_and_unknown_fail_closed(self):
        cases = [
            ("package despite passing schema", validation_report(**{"pass": True},
                 failed_stages=["package"], validate_site_only_failure=False)),
            ("package even though another marker lies", validation_report(failed_stages=["package"])),
            ("package and validation", validation_report(failed_stages=["package", "validate_site"])),
            ("intake", validation_report(failed_stages=["intake"])),
            ("unidentified stage", validation_report(failed_stages=["unknown"])),
            ("wrong report exam", validation_report(exam="OTHER-100")),
            ("no stages", validation_report(failed_stages=None)),
            ("legacy flag only", {"pass": False, "validate_site_only_failure": True}),
            ("stage evidence but no failure body", validation_report(failures=[])),
            ("not a report object", []),
            ("invalid native JSON", "invalid JSON"),
            ("no native report", None),
        ]
        for ocr in ("tesseract", "ensemble"):
            for name, report in cases:
                with self.subTest(ocr=ocr, name=name):
                    self.assertEqual(self.caller(ocr, 1, report), ("blocked", 1))

    def test_zero_exit_requires_current_consistent_positive_evidence(self):
        clean = dict(exam=EXAM, questions=1, held=[], failures=[], import_ready=None, **{"pass": True})
        negatives = (None, "invalid JSON", [], clean | {"exam": "OTHER"},
                     clean | {"failed_stages": ["package"]},
                     clean | {"failed_stages": ["validate_site"]},
                     clean | {"failed_stages": None},
                     clean | {"validate_site_only_failure": True},
                     clean | {"failures": ["unexpected"]},
                     clean | {"import_ready": True}, clean | {"questions": 0},
                     clean | {"questions": True}, clean | {"held": None})
        for ocr in ("tesseract", "ensemble"):
            for report in negatives:
                with self.subTest(ocr=ocr, result_type=type(report).__name__):
                    self.assertEqual(self.caller(ocr, 0, report), ("blocked", 1))

    def test_stale_report_and_other_aggregate_exit_fail_closed(self):
        for ocr in ("tesseract", "ensemble"):
            with self.subTest(ocr=ocr):
                self.assertEqual(self.caller(ocr, 1, None, prior=validation_report()),
                                 ("blocked", 1))
                self.assertEqual(self.caller(ocr, 2, validation_report()), ("blocked", 2))

    def test_zero_exit_cannot_masquerade_as_genuine_validation_only_failure(self):
        for ocr in ("tesseract", "ensemble"):
            with self.subTest(ocr=ocr):
                self.assertEqual(self.caller(ocr, 0, validation_report()), ("blocked", 1))
                self.assertEqual(self.caller(ocr, 1, validation_report()), ("continued", True))

    def test_all_held_requires_only_exact_empty_site_validator_detail(self):
        mod = load_coordinator()
        site = self.out / (EXAM + ".site-format.v2.json")
        site.write_text(json.dumps({"questions": [], "exam": {"exam_code": EXAM}}))
        export = self.out / "export"
        export.mkdir()
        (export / "cannot-convert.json").write_text(json.dumps([
            {"question_key": EXAM + "-q001", "reason": "held_source_image"}]))
        detail = self.out / "validate-site-errors.json"
        errors = ["[main schema] $.exam.question_count: 0 is less than the minimum of 1",
                  "[main schema] $.questions: [] should be non-empty"]
        def write_detail(items=errors, path=site):
            detail.write_text(json.dumps({"files": [
                {"file": str(path), "questions": 0, "errors": items}]}))
        positive = dict(exam=EXAM, questions=0, held=[], failures=[], import_ready=None,
                        **{"pass": True})
        self.report.write_text(json.dumps(positive))
        self.assertFalse(mod._pipeline_clean_validation(self.ws, EXAM),
                         "export holds must not substitute for rc=0 validator holds")
        self.report.write_text(json.dumps(positive | {"held": [{"reason": "held_source_image"}]}))
        self.assertFalse(mod._pipeline_clean_validation(self.ws, EXAM))
        self.report.write_text(json.dumps(positive | {"held": [
            {"id": EXAM + "-q002", "reason": "held_source_image"}]}))
        self.assertTrue(mod._pipeline_clean_validation(self.ws, EXAM))
        self.report.write_text(json.dumps(validation_report(questions=0)))
        self.assertFalse(mod._pipeline_empty_validation_only(self.ws, EXAM))
        write_detail()
        self.assertTrue(mod._pipeline_empty_validation_only(self.ws, EXAM))
        write_detail([*errors, "bad top-level schema"])
        self.assertFalse(mod._pipeline_empty_validation_only(self.ws, EXAM))
        write_detail(path=self.ws / "unrelated.json")
        self.assertFalse(mod._pipeline_empty_validation_only(self.ws, EXAM))
        write_detail()
        for report in (
                validation_report(questions=0, failed_stages=["package"]),
                validation_report(questions=0, failed_stages=["package", "validate_site"]),
                validation_report(questions=0, failures=["dedupe_stage.py check exit 1",
                                                         "validate_question_v2.py exit 1"])):
            self.report.write_text(json.dumps(report))
            self.assertFalse(mod._pipeline_empty_validation_only(self.ws, EXAM))
