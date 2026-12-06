"""Child-script stdout routing tests (ORDER-028 item C, skill 0.2.79).

When the public runner does not pass --private-log, child-script
stdout used to inherit the runner stdout, which is the public log.
The runner now routes every child through run_cmd or
_run_captured, and child stdout goes to a private log by default
(the --private-log file when one is given, else a default private
log under the run workspace). Only the explicit
--allow-child-stdout-public flag lets child stdout reach the
public log, and the run records that choice in the public summary
as child_stdout_public.

All fixtures are synthetic Acme Cloud / ACM-100 text with
invented distinctive words (quarkonium, zephyrgate). No real
exam text, keys, receipts or secrets appear here.
"""
from __future__ import annotations

import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_public_safety as safety  # noqa: E402
import run_site_import_gate as gate  # noqa: E402
import run_three_phase as rtp  # noqa: E402

EXAM = "ACM-100"
STEM = "Which Acme Cloud service publishes only quarkonium facts for zephyrgate workloads?"
CHOICE = "Quarkonium relay for zephyrgate traffic"
EXAM_WORDS = ("quarkonium", "zephyrgate")


def assert_no_exam_words(test, blob: str, where: str) -> None:
    lowered = blob.lower()
    for word in EXAM_WORDS:
        test.assertNotIn(word, lowered, "%s leaked exam text: %s" % (where, word))


def assert_has_exam_words(test, blob: str, where: str) -> None:
    lowered = blob.lower()
    for word in EXAM_WORDS:
        test.assertIn(word, lowered, "%s should carry exam text: %s" % (where, word))


class _ChildScriptMixin:
    def _write_child(self, directory: Path, name: str = "child.py") -> Path:
        """A fake child script that prints exam text to stdout."""
        path = directory / name
        path.write_text(
            "import sys\n"
            "print(%r)\n"
            "print(%r, file=sys.stderr)\n"
            % (STEM, CHOICE), encoding="utf-8")
        return path

    def _child_cmd(self, child: Path) -> list[str]:
        return [sys.executable, str(child)]


class DefaultPrivateLogTests(unittest.TestCase):
    def test_default_path_is_under_run_workspace(self):
        ws = Path("/tmp/ws")
        got = rtp._default_private_log(ws, EXAM)
        self.assertEqual(
            got, ws / "out" / EXAM / "phase-reports"
            / "private-child-output.log")

    def test_resolve_explicit_private_log(self):
        ws = Path("/tmp/ws")
        path, mode = rtp._resolve_private_log(
            Path("/tmp/private.log"), "", False, ws, EXAM)
        self.assertEqual(path, Path("/tmp/private.log").resolve())
        self.assertEqual(mode, "explicit")

    def test_resolve_env_private_log(self):
        ws = Path("/tmp/ws")
        path, mode = rtp._resolve_private_log(
            None, "/tmp/env-private.log", False, ws, EXAM)
        self.assertEqual(path, Path("/tmp/env-private.log").resolve())
        self.assertEqual(mode, "explicit")

    def test_resolve_default_when_nothing_given(self):
        ws = Path("/tmp/ws")
        path, mode = rtp._resolve_private_log(None, "", False, ws, EXAM)
        self.assertEqual(path, rtp._default_private_log(ws, EXAM))
        self.assertEqual(mode, "default")

    def test_resolve_opt_out_has_no_private_log(self):
        ws = Path("/tmp/ws")
        path, mode = rtp._resolve_private_log(None, "", True, ws, EXAM)
        self.assertIsNone(path)
        self.assertIsNone(mode)

    def test_resolve_explicit_wins_over_opt_out(self):
        ws = Path("/tmp/ws")
        path, mode = rtp._resolve_private_log(
            Path("/tmp/private.log"), "", True, ws, EXAM)
        self.assertEqual(mode, "explicit")
        self.assertIsNotNone(path)


class RunCmdRoutingTests(_ChildScriptMixin, unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.child = self._write_child(self.dir)
        self.saved_log = rtp.PRIVATE_LOG
        self.saved_public = rtp.CHILD_STDOUT_PUBLIC

    def tearDown(self):
        rtp.PRIVATE_LOG = self.saved_log
        rtp.CHILD_STDOUT_PUBLIC = self.saved_public
        self.tmp.cleanup()

    def test_child_stdout_goes_to_private_log_not_public(self):
        log = self.dir / "private.log"
        rtp.PRIVATE_LOG = log
        rtp.CHILD_STDOUT_PUBLIC = False
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = rtp.run_cmd(self._child_cmd(self.child))
        self.assertEqual(code, 0)
        assert_no_exam_words(self, buf.getvalue(), "runner stdout")
        assert_has_exam_words(
            self, log.read_text(encoding="utf-8"), "private log")

    def test_child_stdout_is_dropped_without_private_log(self):
        # Fail closed: with no private log set and no opt-out, the
        # child output reaches neither the public log nor a file.
        rtp.PRIVATE_LOG = None
        rtp.CHILD_STDOUT_PUBLIC = False
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = rtp.run_cmd(self._child_cmd(self.child))
        self.assertEqual(code, 0)
        assert_no_exam_words(self, buf.getvalue(), "runner stdout")

    def test_opt_out_is_the_only_public_path(self):
        # A subprocess inherits the OS file descriptor, not the
        # Python-level sys.stdout, so redirect_stdout cannot see
        # it. Drive run_cmd from a child Python process and read
        # that process stdout through a pipe instead.
        driver = self.dir / "driver.py"
        scripts = str(ROOT / "scripts")
        driver.write_text(
            "import sys\n"
            "sys.path.insert(0, %r)\n"
            "import run_three_phase as rtp\n"
            "rtp.PRIVATE_LOG = None\n"
            "rtp.CHILD_STDOUT_PUBLIC = True\n"
            "rtp.run_cmd([sys.executable, %r])\n"
            % (scripts, str(self.child)), encoding="utf-8")
        import subprocess
        result = subprocess.run(
            [sys.executable, str(driver)],
            capture_output=True, text=True, check=False)
        self.assertEqual(result.returncode, 0)
        assert_has_exam_words(
            self, result.stdout, "runner stdout with opt-out")

    def test_run_cmd_still_fails_on_bad_exit(self):
        log = self.dir / "private.log"
        rtp.PRIVATE_LOG = log
        rtp.CHILD_STDOUT_PUBLIC = False
        with self.assertRaises(SystemExit):
            rtp.run_cmd([sys.executable, "-c", "raise SystemExit(3)"],
                        allowed=(0,))


class RunCapturedRoutingTests(_ChildScriptMixin, unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.child = self._write_child(self.dir)
        self.saved_log = rtp.PRIVATE_LOG
        self.saved_public = rtp.CHILD_STDOUT_PUBLIC

    def tearDown(self):
        rtp.PRIVATE_LOG = self.saved_log
        rtp.CHILD_STDOUT_PUBLIC = self.saved_public
        self.tmp.cleanup()

    def test_captured_output_stays_off_public_stdout(self):
        log = self.dir / "private.log"
        rtp.PRIVATE_LOG = log
        rtp.CHILD_STDOUT_PUBLIC = False
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code, out, _err = rtp._run_captured(self._child_cmd(self.child))
        self.assertEqual(code, 0)
        assert_no_exam_words(self, buf.getvalue(), "runner stdout")
        # The runner keeps the captured text for its own use.
        assert_has_exam_words(self, out, "captured stdout")
        # The private log carries the full child output.
        assert_has_exam_words(
            self, log.read_text(encoding="utf-8"), "private log")


class PublicSummaryRoutingTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.reports = self.base / "out" / EXAM / "phase-reports"
        self.reports.mkdir(parents=True)
        (self.reports / "research-worklist.json").write_text(
            json.dumps({"exported_question_count": 0, "held": []}),
            encoding="utf-8")
        (self.reports / "domain-mapping.json").write_text(
            json.dumps({"status": "mapped", "unmapped_count": 0}),
            encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _summary(self, **kwargs):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rtp._write_public_summary(
                self.reports, EXAM, {}, "ok", 0, "", **kwargs)
        return json.loads(
            (self.reports / "public-summary.json").read_text(
                encoding="utf-8"))

    def test_default_summary_records_private_routing(self):
        summary = self._summary(private_log_mode="default")
        self.assertFalse(summary["child_stdout_public"])
        self.assertEqual(summary["child_stdout_private_log"], "default")

    def test_explicit_summary_records_explicit_log(self):
        summary = self._summary(private_log_mode="explicit")
        self.assertFalse(summary["child_stdout_public"])
        self.assertEqual(summary["child_stdout_private_log"], "explicit")

    def test_opt_out_is_recorded_in_summary(self):
        summary = self._summary(child_stdout_public=True,
                                private_log_mode=None)
        self.assertTrue(summary["child_stdout_public"])
        self.assertIsNone(summary["child_stdout_private_log"])


class ImportGateCaptureTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.sandbox = self.dir / "sandbox"
        self.sandbox.mkdir()
        (self.sandbox / "artisan").write_text(
            "#!/bin/sh\necho \"ran: $@\"\n", encoding="utf-8")
        (self.sandbox / "artisan").chmod(0o755)
        self.site = self.dir / "site.json"
        self.site.write_text(json.dumps(
            {"exam": {"exam_code": EXAM}, "questions": []}),
            encoding="utf-8")
        self.report = self.dir / "import-gate.json"
        # Fake php: prints exam text to stdout, writes the passing
        # report from the --report= flag, exits 0.
        self.fake_php = self.dir / "fake-php"
        self.fake_php.write_text(
            "#!/usr/bin/env python3\n"
            "import json\n"
            "import sys\n"
            "from pathlib import Path\n"
            "print(%r)\n"
            "report = None\n"
            "for arg in sys.argv[1:]:\n"
            "    if arg.startswith('--report='):\n"
            "        report = arg.split('=', 1)[1]\n"
            "data = {'status': 'passed', 'exam_code': %r,\n"
            "        'created_count': 1, 'draft_count': 0,\n"
            "        'rejected_count': 0, 'held_count': 0,\n"
            "        'grading_samples': []}\n"
            "if report:\n"
            "    Path(report).write_text(json.dumps(data), encoding='utf-8')\n"
            % (STEM, EXAM), encoding="utf-8")
        self.fake_php.chmod(0o755)

    def tearDown(self):
        self.tmp.cleanup()

    def test_php_stdout_never_reaches_gate_stdout(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = gate.main([
                "--sandbox", str(self.sandbox),
                "--site-file", str(self.site),
                "--output", str(self.report),
                "--php", str(self.fake_php)])
        self.assertEqual(code, 0)
        assert_no_exam_words(self, buf.getvalue(), "gate stdout")
        data = json.loads(self.report.read_text(encoding="utf-8"))
        self.assertEqual(data["status"], "passed")
        self.assertEqual(data["created_count"], 1)


class SafetyRoutingCheckTests(unittest.TestCase):
    def test_routing_check_passes_on_fixed_tree(self):
        code, problems = safety._check_child_routing(ROOT)
        self.assertEqual(code, 0, "problems: %s" % problems)
        self.assertEqual(problems, [])

    def _mutant_root(self, runner_text=None, gate_text=None):
        root = Path(tempfile.mkdtemp())
        scripts = root / "scripts"
        scripts.mkdir()
        runner_src = (ROOT / "scripts" / "run_three_phase.py").read_text(
            encoding="utf-8")
        gate_src = (ROOT / "scripts" / "run_site_import_gate.py").read_text(
            encoding="utf-8")
        if runner_text is not None:
            runner_src = runner_text(runner_src)
        if gate_text is not None:
            gate_src = gate_text(gate_src)
        (scripts / "run_three_phase.py").write_text(
            runner_src, encoding="utf-8")
        (scripts / "run_site_import_gate.py").write_text(
            gate_src, encoding="utf-8")
        self.addCleanup(shutil.rmtree, root, True)
        return root

    def test_routing_check_fails_on_stray_child_call(self):
        def stray(src):
            return src + "\nsubprocess.run(['echo', 'hi'], check=False)\n"
        root = self._mutant_root(runner_text=stray)
        code, problems = safety._check_child_routing(root)
        self.assertEqual(code, 1)
        self.assertTrue(any("outside run_cmd" in p for p in problems),
                        "problems: %s" % problems)

    def test_routing_check_fails_without_default_log(self):
        def no_default(src):
            return src.replace(
                "return _default_private_log(ws, exam), \"default\"",
                "return None, None")
        root = self._mutant_root(runner_text=no_default)
        code, problems = safety._check_child_routing(root)
        self.assertEqual(code, 1)
        self.assertTrue(any("default private log" in p for p in problems),
                        "problems: %s" % problems)

    def test_routing_check_fails_without_opt_out_record(self):
        def no_record(src):
            return src.replace(
                "        \"child_stdout_public\": bool(child_stdout_public),\n",
                "")
        root = self._mutant_root(runner_text=no_record)
        code, problems = safety._check_child_routing(root)
        self.assertEqual(code, 1)
        self.assertTrue(any("not recorded" in p for p in problems),
                        "problems: %s" % problems)

    def test_routing_check_fails_on_uncaptured_gate_call(self):
        def no_capture(src):
            return src.replace(
                "capture_output=True, text=True)", ")")
        root = self._mutant_root(gate_text=no_capture)
        code, problems = safety._check_child_routing(root)
        self.assertEqual(code, 1)
        self.assertTrue(any("not captured" in p for p in problems),
                        "problems: %s" % problems)

    def test_safety_main_runs_routing_check(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = safety.main([])
        self.assertEqual(code, 0)
        self.assertIn("child-script stdout is routed to the private log",
                      buf.getvalue())


if __name__ == "__main__":
    unittest.main()
