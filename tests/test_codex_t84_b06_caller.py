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
        "_pipeline_export_validated",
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
                report.unlink()
                held_file.unlink()
                if scenario == "interruption":
                    raise KeyboardInterrupt
                if scenario == "malformed":
                    report.write_text("not JSON")
                if scenario in {"success", "new holds"}:
                    entries = [new] if scenario == "new holds" else []
                    report.write_text(json.dumps({"pass": True, "held": entries}))
                    held_file.write_text(json.dumps(entries))
                    return 0
                return 2 if scenario == "hard error" else 1

            scope = dict(
                ws=ws, exam="SYNTHETIC", emitted_lab=["SYNTHETIC-q010"],
                args=SimpleNamespace(python="python", receipts_dir=None),
                pipeline=ws / "synthetic-pipeline", run_cmd=run_cmd,
                Path=Path, json=json,
            )
            blocked = False
            try:
                exec(load_revalidation(), scope)
            except (SystemExit, KeyboardInterrupt):
                blocked = True
            if scenario in {"success", "new holds"}:
                self.assertFalse(blocked)
                expected = [old, new] if scenario == "new holds" else [old]
                self.assertCountEqual(json.loads(report.read_text())["held"], expected)
                self.assertCountEqual(json.loads(held_file.read_text()), expected)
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
