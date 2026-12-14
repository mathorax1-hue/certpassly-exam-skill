"""Exercise the coordinator's real post-emission revalidation branch."""

import ast
import json
from pathlib import Path
import tempfile
from types import SimpleNamespace
import unittest


def load_revalidation():
    path = Path(__file__).resolve().parents[1] / "scripts/run_three_phase.py"
    tree = ast.parse(path.read_text(encoding="utf-8"))
    helper_names = {
        "_read_json_file", "_merge_earlier_validate_holds",
        "_preserve_no_report_holds", "_pipeline_validate_failed",
        "_read_first_pass_holds",
        "_pipeline_clean_validation", "_run_pipeline_export",
    }
    helpers = [node for node in tree.body
               if isinstance(node, ast.FunctionDef) and node.name in helper_names]
    branch, = [node for node in ast.walk(tree)
               if isinstance(node, ast.If) and isinstance(node.test, ast.Name)
               and node.test.id == "emitted_lab"]
    return compile(ast.Module(body=[*helpers, branch], type_ignores=[]),
                   str(path), "exec")


class CallerRevalidationContract(unittest.TestCase):
    def run_scenario(self, scenario):
        with tempfile.TemporaryDirectory() as temp:
            ws = Path(temp)
            out = ws / "out" / "SYNTHETIC"
            out.mkdir(parents=True)
            report = out / "validate-site.json"
            held_file = out / "validate-site-held.json"
            old = {"id": "SYNTHETIC-q001", "reason": "original_hold"}
            new = {"id": "SYNTHETIC-q002", "reason": "new_hold"}
            report.write_text(json.dumps({"pass": True, "held": [old]}))
            held_file.write_text(json.dumps([old]))

            def run_cmd(*args, **kwargs):
                self.assertFalse(report.exists(), "stale stage report was not cleared")
                held_file.unlink()
                if scenario == "interruption":
                    raise KeyboardInterrupt
                if scenario == "malformed":
                    report.write_text("not JSON")
                if scenario in {"success", "new holds", "trusted lab"}:
                    entries = [new] if scenario in {"new holds", "trusted lab"} else []
                    report.write_text(json.dumps({
                        "exam": "SYNTHETIC", "pass": True, "held": entries, "questions": 1,
                        "failures": [], "import_ready": None}))
                    held_file.write_text(json.dumps(entries))
                    return 0
                if scenario == "package despite schema pass":
                    report.write_text(json.dumps({"pass": True, "failed_stages": ["package"],
                                                  "validate_site_only_failure": False, "held": []}))
                    held_file.write_text("[]")
                if scenario == "contradictory clean exit":
                    report.write_text(json.dumps({
                        "exam": "SYNTHETIC", "pass": True, "held": [], "questions": 1,
                        "failures": [], "import_ready": None, "failed_stages": ["package"]}))
                    held_file.write_text("[]")
                    return 0
                if scenario == "missing zero exit":
                    return 0
                if scenario == "native validation only":
                    report.write_text(json.dumps({
                        "exam": "SYNTHETIC", "pass": False, "import_ready": False,
                        "failed_stages": ["validate_site"], "validate_site_only_failure": True,
                        "questions": 1, "failures": ["validate_question_v2.py exit 1"], "held": [new]}))
                    held_file.write_text(json.dumps([new]))
                if scenario == "hard error":
                    raise SystemExit(2)
                return 1

            trusted_call_count = []
            def trusted_run(cmd, where, exam_code):
                self.assertEqual((where, exam_code), (ws, "SYNTHETIC"))
                self.assertEqual(cmd[-4:], ["--stage", "validate_site", "--stage", "package"])
                trusted_call_count.append(1)
                return run_cmd(cmd, cwd=where, allowed=(0, 1))
            caller = SimpleNamespace(run_native=trusted_run) if scenario == "trusted lab" else None
            scope = dict(
                ws=ws, exam="SYNTHETIC", emitted_lab=["SYNTHETIC-q010"],
                args=SimpleNamespace(python="python", receipts_dir=None),
                pipeline=ws / "synthetic-pipeline", run_cmd=run_cmd,
                Path=Path, json=json, native_package_caller=caller,
            )
            blocked = False
            try:
                exec(load_revalidation(), scope)
            except (SystemExit, KeyboardInterrupt):
                blocked = True
            if scenario in {"success", "new holds", "trusted lab"}:
                self.assertEqual(len(trusted_call_count), int(scenario == "trusted lab"))
                self.assertFalse(blocked)
                expected = [old, new] if scenario in {"new holds", "trusted lab"} else [old]
                self.assertCountEqual(json.loads(report.read_text())["held"], expected)
                self.assertCountEqual(json.loads(held_file.read_text()), expected)
            elif scenario in {"native validation only", "package despite schema pass",
                              "contradictory clean exit"}:
                self.assertEqual(blocked, scenario != "native validation only")
                if not blocked:
                    self.assertTrue(scope["validate_failed"])
                self.assertIn(old, json.loads(held_file.read_text()))
            else:
                self.assertTrue(blocked or scope.get("validate_failed"),
                                "failed validation must block readiness")
                failure = out / "validate-site-revalidation-failure.json"
                self.assertTrue(failure.is_file(), "durable failure record missing")
                text = failure.read_text(encoding="utf-8")
                self.assertIn(old["id"], text)
                self.assertIn(old["reason"], text)
                json.loads(text)

    def test_success(self):
        self.run_scenario("success")

    def test_new_holds(self):
        self.run_scenario("new holds")

    def test_no_report(self):
        self.run_scenario("no report")

    def test_malformed_report(self):
        self.run_scenario("malformed")

    def test_hard_error(self):
        self.run_scenario("hard error")

    def test_interruption(self):
        self.run_scenario("interruption")

    def test_package_despite_schema_pass_preserves_holds_and_stops(self):
        self.run_scenario("package despite schema pass")

    def test_contradictory_zero_exit_does_not_mask_package(self):
        self.run_scenario("contradictory clean exit")

    def test_missing_zero_exit_report_still_preserves_holds_and_stops(self):
        self.run_scenario("missing zero exit")

    def test_trusted_injection_covers_actual_lab_revalidation_branch(self):
        self.run_scenario("trusted lab")

    def test_native_validation_only_keeps_earlier_and_new_holds(self):
        self.run_scenario("native validation only")
