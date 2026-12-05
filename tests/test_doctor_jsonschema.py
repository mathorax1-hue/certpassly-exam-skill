"""Regression test for ORDER-017 T1 (doctor): a missing jsonschema is a
loud doctor failure, not a silent per-question hold.

Without jsonschema the type-schema validator and the owner-correction
path degrade silently: schema_errors_for_question returns a
per-question error, owner corrections are rejected, and the run holds
items it should export (Run C 47500037401 held 8 OCR items for
exactly this reason). The doctor now reports jsonschema as a required
package, and the CLI exits 2 when it is missing.

All fixtures are synthetic; no real exam text or key is used.
"""
from __future__ import annotations

import builtins
import unittest
from unittest import mock

from certpassly.doctor import _package_status, inspect


class DoctorJsonschemaTests(unittest.TestCase):
    def test_inspect_reports_jsonschema_installed(self):
        report = inspect()
        entry = report["packages"]["jsonschema"]
        self.assertTrue(entry["installed"])
        self.assertTrue(entry["ready"])
        self.assertTrue(entry["version"])

    def test_package_status_ready_false_when_import_blocked(self):
        real_import = builtins.__import__

        def blocked(name, *args, **kwargs):
            if name == "jsonschema":
                raise ImportError("blocked for test")
            return real_import(name, *args, **kwargs)

        with mock.patch("builtins.__import__", side_effect=blocked):
            entry = _package_status("jsonschema")
        self.assertFalse(entry["installed"])
        self.assertFalse(entry["ready"])
        self.assertEqual(entry["version"], "")

    def test_doctor_json_lists_jsonschema(self):
        import contextlib
        import io

        from certpassly.cli import main

        with contextlib.redirect_stdout(io.StringIO()) as out:
            code = main(["doctor", "--json"])
        self.assertEqual(code, 0)
        self.assertIn('"jsonschema"', out.getvalue())
        self.assertIn('"ready": true', out.getvalue())


if __name__ == "__main__":
    unittest.main()
