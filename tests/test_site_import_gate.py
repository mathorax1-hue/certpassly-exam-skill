"""Tests for the site import gate wrapper. No live website and no port 3306.

ORDER-011 item 3: a question with an empty answer_key must stay draft or
held, never crash the gate and never pass as an import. All fixtures here
are synthetic placeholders (no real question text, no real answer keys).
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "run_site_import_gate.py"
PHP_SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "site_import_gate.php"
spec = importlib.util.spec_from_file_location("run_site_import_gate", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

PHP = shutil.which("php")


def _synthetic_site_doc() -> dict:
    """3 single_choice items with an empty answer_key, plus controls.

    Every stem/option is a synthetic placeholder, never real exam content.
    """
    choices = {str(i): "Synthetic option %d" % (i + 1) for i in range(4)}
    questions = []
    for n in (1, 2, 3):
        questions.append({
            "question_key": "SYN-EMPTY-%03d" % n,
            "type": "single_choice",
            "domain": "Synthetic domain",
            "learner": {"choices": dict(choices)},
            "answer": {"answer_key": [], "status": "answer_not_found"},
        })
    questions.append({  # control: a keyed question still grades normally
        "question_key": "SYN-KEYED-001",
        "type": "single_choice",
        "domain": "Synthetic domain",
        "learner": {"choices": dict(choices)},
        "answer": {"answer_key": [1], "status": "owner_key"},
    })
    questions.append({  # control: answer block with no answer_key at all
        "question_key": "SYN-MISSING-001",
        "type": "single_choice",
        "domain": "Synthetic domain",
        "learner": {"choices": dict(choices)},
        "answer": {"status": "answer_not_found"},
    })
    questions.append({  # multi_blank_dropdown, one blank, empty key (line ~525)
        "question_key": "SYN-MBD-001",
        "type": "multi_blank_dropdown",
        "domain": "Synthetic domain",
        "learner": {"interaction": {"cloze": {"blanks": [
            {"id": "blank1", "options": [{"id": "opt-a"}, {"id": "opt-b"}]},
        ]}}},
        "answer": {"answer_key": [], "status": "answer_not_found"},
    })
    questions.append({  # short_text with an empty accepted list
        "question_key": "SYN-SHORT-001",
        "type": "short_text",
        "domain": "Synthetic domain",
        "learner": {},
        "answer": {"answer_key": {"accepted": []}, "status": "answer_not_found"},
    })
    return {
        "exam": {
            "exam_code": "SYN-EMPTY",
            "vendor_slug": "synthetic-vendor",
            "vendor": "Synthetic Vendor",
            "name": "Synthetic empty-key exam",
        },
        "questions": questions,
    }


def _php_driver() -> str:
    """A driver running the VERBATIM gate functions from site_import_gate.php.

    The functions are extracted from the real file (from correctResponseFor
    to end of file) so the test exercises the shipped code, not a copy.
    A Laravel-style error handler is installed first: the sandboxed Laravel
    bootstrap turns PHP warnings into ErrorExceptions, which is how the
    empty-key read crashed there.
    """
    src = PHP_SCRIPT.read_text(encoding="utf-8")
    funcs = src[src.index("function correctResponseFor"):]
    return (
        "<?php\n"
        "error_reporting(E_ALL);\n"
        "set_error_handler(function (int $sev, string $msg, string $file, int $line): bool {\n"
        "    throw new ErrorException($msg, 0, $sev, $file, $line);\n"
        "});\n"
        + funcs
        + "\n$doc = json_decode(file_get_contents($argv[1]), true, 512, JSON_THROW_ON_ERROR);\n"
        "$out = [];\n"
        "foreach ($doc['questions'] as $q) {\n"
        "    $out[] = ['question_key' => $q['question_key'],\n"
        "              'correct_response' => correctResponseFor($q),\n"
        "              'semantic_errors' => keyReferenceErrors($q)];\n"
        "}\n"
        "echo json_encode($out);\n"
    )


def _fake_sandbox(tmp: Path, *, throwing_bootstrap: bool = False) -> Path:
    """Minimal fake sandbox: enough for the gate's own guards, no Laravel."""
    sb = tmp / "sandbox"
    (sb / "bootstrap").mkdir(parents=True)
    (sb / "vendor").mkdir()
    (sb / "artisan").write_text("<?php\n", encoding="utf-8")
    (sb / "SANDBOX-SOURCE.txt").write_text(
        "SANDBOX-SOURCE commit a3009daa5 (fake sandbox for tests only)\n",
        encoding="utf-8",
    )
    (sb / ".env").write_text(
        "DB_CONNECTION=sqlite\nDB_DATABASE=%s\n" % (tmp / "fake.sqlite"),
        encoding="utf-8",
    )
    (sb / "vendor" / "autoload.php").write_text("<?php\n", encoding="utf-8")
    if throwing_bootstrap:
        (sb / "bootstrap" / "app.php").write_text(
            "<?php throw new Exception('synthetic bootstrap failure');\n",
            encoding="utf-8",
        )
    return sb


def _stub_php(path: Path, body: str) -> Path:
    path.write_text("#!%s\n%s\n" % (sys.executable, body), encoding="utf-8")
    path.chmod(0o755)
    return path


class SiteImportGateTests(unittest.TestCase):
    def test_refuses_missing_sandbox(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site.json"
            site.write_text("{}", encoding="utf-8")
            rc = tool.main([
                "--sandbox", str(Path(tmp) / "missing"),
                "--site-file", str(site),
                "--output", str(Path(tmp) / "out.json"),
            ])
            self.assertEqual(rc, 2)

    def test_php_command_uses_sandbox_and_report_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            sb = Path(tmp) / "sandbox"
            sb.mkdir()
            (sb / "artisan").write_text("<?php\n", encoding="utf-8")
            site = Path(tmp) / "site.json"
            site.write_text("{}", encoding="utf-8")
            out = Path(tmp) / "out.json"
            with patch("scripts.run_site_import_gate.subprocess.run" if False else "subprocess.run") as mock:
                # patch via the loaded module
                pass
            with patch.object(tool.subprocess, "run") as mock:
                mock.return_value = type("R", (), {"returncode": 2})()
                rc = tool.main(["--sandbox", str(sb), "--site-file", str(site), "--output", str(out), "--php", "php"])
            self.assertEqual(rc, 2)
            args = mock.call_args[0][0]
            self.assertEqual(args[0], "php")
            self.assertTrue(args[1].endswith("site_import_gate.php"))
            self.assertIn(f"--sandbox={sb}", args)
            self.assertIn(f"--file={site}", args)
            self.assertIn(f"--report={out}", args)


@unittest.skipUnless(PHP, "php is not installed")
class EmptyAnswerKeyPhpTests(unittest.TestCase):
    """(a) An empty answer_key stays draft/held with no crash.

    correctResponseFor() must return null (no invented answer) and
    keyReferenceErrors() must flag the missing key, even with a
    Laravel-style warning-to-exception handler installed.
    """

    def test_empty_answer_key_has_no_response_and_is_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site.json"
            site.write_text(json.dumps(_synthetic_site_doc()), encoding="utf-8")
            driver = Path(tmp) / "driver.php"
            driver.write_text(_php_driver(), encoding="utf-8")
            proc = subprocess.run(
                [PHP, str(driver), str(site)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            self.assertEqual(proc.stderr, "", "no PHP warning may leak")
            rows = {r["question_key"]: r for r in json.loads(proc.stdout)}
            for n in (1, 2, 3):
                row = rows["SYN-EMPTY-%03d" % n]
                self.assertIsNone(row["correct_response"])
                self.assertTrue(
                    any("empty" in e for e in row["semantic_errors"]),
                    row["semantic_errors"],
                )
            keyed = rows["SYN-KEYED-001"]
            self.assertEqual(keyed["correct_response"], {"value": "1"})
            self.assertEqual(keyed["semantic_errors"], [])
            missing = rows["SYN-MISSING-001"]
            self.assertIsNone(missing["correct_response"])
            self.assertTrue(missing["semantic_errors"])
            mbd = rows["SYN-MBD-001"]
            self.assertIsNone(mbd["correct_response"])
            self.assertTrue(mbd["semantic_errors"])
            short = rows["SYN-SHORT-001"]
            self.assertIsNone(short["correct_response"])
            self.assertTrue(short["semantic_errors"])

    def test_php_throw_exits_nonzero_and_writes_no_report(self):
        """(b) A PHP throw exits non-zero and writes no report."""
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            sb = _fake_sandbox(tmp_path, throwing_bootstrap=True)
            site = tmp_path / "site.json"
            site.write_text(json.dumps(_synthetic_site_doc()), encoding="utf-8")
            report = tmp_path / "report.json"
            proc = subprocess.run(
                [PHP, str(PHP_SCRIPT),
                 "--sandbox=%s" % sb, "--file=%s" % site, "--report=%s" % report],
                capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("Import gate failed: synthetic bootstrap failure", proc.stderr)
            self.assertFalse(report.exists())


@unittest.skipUnless(PHP, "php is not installed")
class LaravelBootstrapThrowPhpTests(unittest.TestCase):
    """ORDER-012 item 1: a throw AFTER the Laravel bootstrap must exit non-zero.

    Laravel's HandleExceptions::bootstrap (run inside $kernel->bootstrap())
    replaces the gate's top-level handlers, and its exception handler
    renders the exception and RETURNS, so PHP used to exit 0 after it.
    The fake kernel below installs handlers with exactly that behaviour.
    """

    _LARAVEL_APP = """<?php
// Minimal fake Laravel bootstrap for ORDER-012 item 1: the kernel
// bootstrap installs Laravel-style handlers that REPLACE the gate's
// own, and its exception handler renders and RETURNS without exiting
// (as Laravel's HandleExceptions does), so a throw after bootstrap
// used to exit 0.
class FakeLaravelKernel012 {
    public function bootstrap(): void {
        error_reporting(-1);
        set_error_handler(function (int $sev, string $msg, string $file, int $line): bool {
            if (error_reporting() & $sev) {
                throw new \\ErrorException($msg, 0, $sev, $file, $line);
            }
            return false;
        });
        set_exception_handler(function (\\Throwable $e): void {
            fwrite(STDERR, 'Laravel-style handler rendered: '.$e->getMessage()."\\n");
        });
    }
}
class FakeLaravelApp012 {
    public function make(string $class): mixed { return new FakeLaravelKernel012(); }
}
return new FakeLaravelApp012();
"""

    def _laravel_style_sandbox(self, tmp: Path) -> Path:
        sb = tmp / "sandbox"
        (sb / "bootstrap").mkdir(parents=True)
        (sb / "vendor").mkdir()
        (sb / "artisan").write_text("<?php\n", encoding="utf-8")
        (sb / "SANDBOX-SOURCE.txt").write_text(
            "SANDBOX-SOURCE commit a3009daa5 (fake sandbox for tests only)\n",
            encoding="utf-8",
        )
        (sb / ".env").write_text(
            "DB_CONNECTION=sqlite\nDB_DATABASE=%s\n" % (tmp / "fake.sqlite"),
            encoding="utf-8",
        )
        (sb / "vendor" / "autoload.php").write_text("<?php\n", encoding="utf-8")
        (sb / "bootstrap" / "app.php").write_text(self._LARAVEL_APP, encoding="utf-8")
        return sb

    def _run_gate(self, tmp: Path, site_text: str) -> tuple:
        sb = self._laravel_style_sandbox(tmp)
        site = tmp / "site.json"
        site.write_text(site_text, encoding="utf-8")
        report = tmp / "report.json"
        proc = subprocess.run(
            [PHP, str(PHP_SCRIPT),
             "--sandbox=%s" % sb, "--file=%s" % site, "--report=%s" % report],
            capture_output=True, text=True, check=False,
        )
        return proc, report

    def test_invalid_json_after_laravel_bootstrap_exits_nonzero(self):
        """JsonException at the json_decode after bootstrap: exit 1, no report."""
        with tempfile.TemporaryDirectory() as tmp:
            proc, report = self._run_gate(Path(tmp), "{ this is not json\n")
            self.assertNotEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("Import gate failed: Syntax error", proc.stderr)
            self.assertFalse(report.exists())

    def test_warning_after_laravel_bootstrap_exits_nonzero(self):
        """A warning after bootstrap (missing exam_code) becomes an
        ErrorException via the re-installed error handler: exit 1, no report."""
        with tempfile.TemporaryDirectory() as tmp:
            doc = {"exam": {"vendor_slug": "synthetic-vendor",
                            "vendor": "Synthetic Vendor", "name": "Synthetic"},
                   "questions": []}
            proc, report = self._run_gate(Path(tmp), json.dumps(doc))
            self.assertNotEqual(proc.returncode, 0, proc.stderr)
            self.assertIn("Import gate failed: Undefined array key", proc.stderr)
            self.assertFalse(report.exists())


class MissingReportRunnerTests(unittest.TestCase):
    """(c) A missing report file makes the runner return 2."""

    def _run(self, tmp: Path, stub_body: str) -> tuple[int, Path]:
        sb = tmp / "sandbox"
        sb.mkdir()
        (sb / "artisan").write_text("<?php\n", encoding="utf-8")
        site = tmp / "site.json"
        site.write_text(json.dumps(_synthetic_site_doc()), encoding="utf-8")
        stub = _stub_php(tmp / "stub_php.py", stub_body)
        out = tmp / "out.json"
        rc = tool.main([
            "--sandbox", str(sb), "--site-file", str(site),
            "--output", str(out), "--php", str(stub),
        ])
        return rc, out

    def test_missing_report_returns_2(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, out = self._run(Path(tmp), "import sys; sys.exit(0)")
            self.assertEqual(rc, 2)
            self.assertFalse(out.exists())

    def test_invalid_report_json_returns_2(self):
        body = (
            "import sys\n"
            "for a in sys.argv:\n"
            "    if a.startswith('--report='):\n"
            "        open(a[9:], 'w').write('not json')\n"
            "sys.exit(0)\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            rc, _ = self._run(Path(tmp), body)
            self.assertEqual(rc, 2)

    def test_report_written_and_php_ok_returns_0(self):
        body = (
            "import json, sys\n"
            "for a in sys.argv:\n"
            "    if a.startswith('--report='):\n"
            "        json.dump({'status': 'passed', 'exam_code': 'SYN-EMPTY',"
            " 'created_count': 0, 'draft_count': 0, 'rejected_count': 0,"
            " 'held_count': 0, 'grading_samples': []}, open(a[9:], 'w'))\n"
            "sys.exit(0)\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            rc, out = self._run(Path(tmp), body)
            self.assertEqual(rc, 0)
            self.assertIn("site_file_sha256", json.loads(out.read_text(encoding="utf-8")))

    def test_php_failure_with_report_returns_2(self):
        body = (
            "import json, sys\n"
            "for a in sys.argv:\n"
            "    if a.startswith('--report='):\n"
            "        json.dump({'status': 'failed', 'exam_code': 'SYN-EMPTY',"
            " 'created_count': 0, 'draft_count': 0, 'rejected_count': 0,"
            " 'held_count': 0, 'grading_samples': []}, open(a[9:], 'w'))\n"
            "sys.exit(3)\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            rc, _ = self._run(Path(tmp), body)
            self.assertEqual(rc, 2)


class StaleReportRunnerTests(unittest.TestCase):
    """ORDER-012 item 2: a stale report at --output must be deleted before
    PHP runs, and the wrapper must never return 0 when PHP threw. The stale
    fixture is a previous run's 'passed' report (created 3, draft 3)."""

    _STALE = {"status": "passed", "exam_code": "SYN-EMPTY", "created_count": 3,
              "draft_count": 3, "rejected_count": 0, "held_count": 0,
              "grading_samples": []}

    def _run_with_stale(self, tmp: Path, stub_body: str) -> tuple[int, Path]:
        sb = tmp / "sandbox"
        sb.mkdir()
        (sb / "artisan").write_text("<?php\n", encoding="utf-8")
        site = tmp / "site.json"
        site.write_text(json.dumps(_synthetic_site_doc()), encoding="utf-8")
        stub = _stub_php(tmp / "stub_php.py", stub_body)
        out = tmp / "out.json"
        out.write_text(json.dumps(self._STALE), encoding="utf-8")
        rc = tool.main([
            "--sandbox", str(sb), "--site-file", str(site),
            "--output", str(out), "--php", str(stub),
        ])
        return rc, out

    def test_stale_report_deleted_when_php_throws(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc, out = self._run_with_stale(Path(tmp), "import sys; sys.exit(3)")
            self.assertEqual(rc, 2)
            self.assertFalse(out.exists(), "stale counts must be gone after a throwing run")

    def test_stale_report_replaced_on_success(self):
        body = (
            "import json, sys\n"
            "for a in sys.argv:\n"
            "    if a.startswith('--report='):\n"
            "        json.dump({'status': 'passed', 'exam_code': 'SYN-FRESH',"
            " 'created_count': 1, 'draft_count': 1, 'rejected_count': 0,"
            " 'held_count': 0, 'grading_samples': []}, open(a[9:], 'w'))\n"
            "sys.exit(0)\n"
        )
        with tempfile.TemporaryDirectory() as tmp:
            rc, out = self._run_with_stale(Path(tmp), body)
            self.assertEqual(rc, 0)
            data = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(data["exam_code"], "SYN-FRESH")
            self.assertEqual(data["created_count"], 1)


@unittest.skipUnless(PHP, "php is not installed")
class DragDropStringSlotsPhpTests(unittest.TestCase):
    """ORDER-011 item 1: the gate accepts 04ff string drag_slots.

    The old code ran array_keys() on drag_slots, which yields 0, 1,
    ... for a list of plain strings, so every 04ff-shaped drag_drop
    key was reported as "slot is not offered" -- and item-<i> keys
    failed on the item side for the same reason. dragSlotIds() names
    a slot by its string, its slot-<j> id, or its index, and the
    branch accepts item-<i> as well as index item keys. A key naming
    a slot or item that does not exist still fails. All fixtures are
    synthetic placeholders.
    """

    def _doc(self, slots, key):
        return {
            "exam": {"exam_code": "SYN-DD", "vendor_slug": "synthetic-vendor",
                     "vendor": "Synthetic Vendor", "name": "Synthetic"},
            "questions": [{
                "question_key": "SYN-DD-001",
                "type": "drag_drop",
                "domain": "Synthetic domain",
                "learner": {
                    "choices": ["Synthetic tile one", "Synthetic tile two"],
                    "interaction": {"drag_slots": slots},
                },
                "answer": {"answer_key": key, "status": "owner_key"},
            }],
        }

    def _errors(self, slots, key):
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site.json"
            site.write_text(json.dumps(self._doc(slots, key)), encoding="utf-8")
            driver = Path(tmp) / "driver.php"
            driver.write_text(_php_driver(), encoding="utf-8")
            proc = subprocess.run(
                [PHP, str(driver), str(site)],
                capture_output=True, text=True, check=False,
            )
            self.assertEqual(proc.returncode, 0, proc.stderr)
            rows = json.loads(proc.stdout)
            return rows[0]["semantic_errors"]

    def test_string_slots_with_slot_id_keys_pass(self):
        self.assertEqual(
            self._errors(["Box one", "Box two"],
                         {"item-0": "slot-0", "item-1": "slot-1"}), [])

    def test_string_slots_with_label_keys_pass(self):
        self.assertEqual(
            self._errors(["Box one", "Box two"],
                         {"item-0": "Box one", "item-1": "Box two"}), [])

    def test_string_slots_with_index_keys_pass(self):
        self.assertEqual(
            self._errors(["Box one", "Box two"],
                         {"item-0": "0", "item-1": "1"}), [])

    def test_unknown_slot_still_fails(self):
        self.assertEqual(
            self._errors(["Box one", "Box two"],
                         {"item-0": "slot-9", "item-1": "slot-1"}),
            ["item item-0 slot slot-9 is not offered"])

    def test_unknown_item_still_fails(self):
        self.assertEqual(
            self._errors(["Box one", "Box two"],
                         {"item-9": "slot-0", "item-1": "slot-1"}),
            ["item item-9 slot slot-0 is not offered"])

    def test_object_slots_with_id_keys_still_pass(self):
        self.assertEqual(
            self._errors([{"id": "slot-0", "label": "Box one"},
                          {"id": "slot-1", "label": "Box two"}],
                         {"item-0": "slot-0", "item-1": "slot-1"}), [])

    def test_object_key_value_throws(self):
        # ORDER-013 Phase 2: a key value that is an object fails the
        # gate. keyReferenceErrors casts the value to a string
        # (site_import_gate.php line 569), and the Laravel-style
        # handler turns the "Array to string conversion" warning
        # into a throw, so the driver exits non-zero. The schema
        # alone accepts this form (test_site_schema.py
        # DragDropKeyFormTests.test_object_key_value_passes_schema_only),
        # so a schema PASS is not an import PASS.
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site.json"
            site.write_text(json.dumps(self._doc(
                ["Box one", "Box two"],
                {"item-0": {"id": "slot-0", "label": "Box one"},
                 "item-1": {"id": "slot-1", "label": "Box two"}})),
                encoding="utf-8")
            driver = Path(tmp) / "driver.php"
            driver.write_text(_php_driver(), encoding="utf-8")
            proc = subprocess.run(
                [PHP, str(driver), str(site)],
                capture_output=True, text=True, check=False,
            )
            self.assertNotEqual(proc.returncode, 0)
            self.assertIn("Array to string conversion", proc.stderr)


if __name__ == "__main__":
    unittest.main()
