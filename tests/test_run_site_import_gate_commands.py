"""Synthetic tests for the site-side release commands in
scripts/run_site_import_gate.py (G43, G81, G98, G120).

The commands run only in a throwaway sandbox. A command that cannot
run is recorded as not run, never as passed. All fixtures are
invented for these tests.
"""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "run_site_import_gate.py"
spec = importlib.util.spec_from_file_location("run_site_import_gate", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


class SiteCommandsTest(unittest.TestCase):
    def _sandbox(self, tmp: Path, artisan: bool = True) -> Path:
        sandbox = tmp / "sandbox"
        sandbox.mkdir()
        if artisan:
            script = sandbox / "artisan"
            script.write_text("#!/bin/sh\necho \"ran: $@\"\n",
                              encoding="utf-8")
            script.chmod(0o755)
        return sandbox

    def test_release_commands_list(self):
        self.assertIn("certpassly:publication-preflight",
                      tool.RELEASE_COMMANDS)
        self.assertIn("seo:launch-check", tool.RELEASE_COMMANDS)
        self.assertIn("certpassly:export-entity-release-matrix",
                      tool.RELEASE_COMMANDS)
        self.assertEqual(len(tool.RELEASE_COMMANDS), 7)

    def test_command_runs_in_sandbox(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            sandbox = self._sandbox(Path(tmp))
            record = tool.run_site_command(sandbox, "sh",
                                           "seo:launch-check")
            self.assertTrue(record["ran"])
            self.assertEqual(record["exit_code"], 0)
            self.assertIn("seo:launch-check", record["output"])

    def test_command_without_artisan_is_not_run(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            sandbox = self._sandbox(Path(tmp), artisan=False)
            record = tool.run_site_command(sandbox, "sh",
                                           "seo:launch-check")
            self.assertFalse(record["ran"])
            self.assertIsNone(record["exit_code"])

    def test_template_validate_command_name(self):
        self.assertEqual(tool.TEMPLATE_VALIDATE_COMMAND,
                         "exam:template validate")
        self.assertEqual(tool.WORKBOOK_DRY_RUN_COMMAND,
                         "certpassly:catalog-workbook-import --mode=dry_run")
        self.assertEqual(tool.SEO_LAUNCH_CHECK_COMMAND, "seo:launch-check")


if __name__ == "__main__":
    unittest.main()
