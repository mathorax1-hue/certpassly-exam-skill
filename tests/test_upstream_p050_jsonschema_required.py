"""Regression test for ORDER-017 T1 (patch p050): jsonschema is required
on the runner.

Run C (public run 47500037401, skill 0.2.62) held 8 OCR items
(q029 q097 q098 q099 q100 q101 q102 q107) and rejected all 8
owner-corrections rows, each with the reason "schema:
$.questions[0]: type schema check needs the jsonschema package".
The runner installs only "pip install -q -e ./upstream", and the
upstream install did not declare jsonschema, so the package was
missing there. The type-schema validator and the owner-correction
path then degraded silently to a per-question hold.

The fix declares jsonschema>=4.25 in the upstream requirements.txt
and pyproject.toml dependencies, and makes run_pipeline.py preflight
fail loudly (exit 2) when jsonschema cannot be imported, instead of
holding questions one by one.

All fixtures are synthetic; no real exam text or key is used.
"""
from __future__ import annotations

import subprocess
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor" / "certpassly-exam-pipeline"


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class JsonschemaRequiredTests(unittest.TestCase):
    def test_requirements_declares_jsonschema(self):
        text = _read_text(VENDOR / "requirements.txt")
        self.assertIn("jsonschema>=4.25", text)

    def test_pyproject_declares_jsonschema(self):
        text = _read_text(VENDOR / "pyproject.toml")
        self.assertIn("jsonschema>=4.25", text)

    def _preflight_script(self, block: bool) -> str:
        return (
            "import sys\n"
            "sys.path.insert(0, %r)\n"
            "%s\n"
            "import run_pipeline\n"
            "cfg = {'site_format_version': 'v1', 'brand': 'Test',\n"
            "       'disclaimer': 'Test', 'brand_denylist': ['x']}\n"
            "try:\n"
            "    run_pipeline.preflight(cfg, 'TEST-P050', None, ['export'])\n"
            "    print('PREFLIGHT OK')\n"
            "except SystemExit as e:\n"
            "    print('PREFLIGHT EXIT', e.code)\n"
            % (str(VENDOR / "scripts"),
               "sys.modules['jsonschema'] = None  # block the import\n" if block else "")
        )

    def test_preflight_fails_without_jsonschema(self):
        proc = subprocess.run(
            [sys.executable, "-c", self._preflight_script(block=True)],
            capture_output=True, text=True, timeout=120)
        self.assertIn("PREFLIGHT EXIT 2", proc.stdout)
        self.assertIn("jsonschema is required", proc.stdout)

    def test_preflight_passes_with_jsonschema(self):
        proc = subprocess.run(
            [sys.executable, "-c", self._preflight_script(block=False)],
            capture_output=True, text=True, timeout=120)
        self.assertIn("PREFLIGHT OK", proc.stdout)
        self.assertNotIn("PREFLIGHT EXIT", proc.stdout)


if __name__ == "__main__":
    unittest.main()
