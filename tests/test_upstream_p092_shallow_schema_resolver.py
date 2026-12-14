"""Run the genuine patched resolver function with synthetic filesystem fixtures."""
import ast
import os
import sys
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
RUNTIME = ROOT / "vendor/certpassly-exam-pipeline/scripts/run_pipeline.py"


def resolve_with(here, log):
    tree = ast.parse(RUNTIME.read_text(encoding="utf-8"))
    fn = next(node for node in tree.body if isinstance(node, ast.FunctionDef)
              and node.name == "_resolve_site_schema")
    ns = dict(HERE=str(here), os=os, sys=sys, Path=Path, log=lambda _, msg: log.append(msg))
    exec(compile(ast.Module(body=[fn], type_ignores=[]), str(RUNTIME), "exec"), ns)
    return ns["_resolve_site_schema"](None)


def resolver(root, *, reject=False):
    target=root/"scripts/site_schema.py"
    target.parent.mkdir(parents=True)
    target.write_text("class SiteSchemaMissing(ValueError): pass\n"
                      "def resolve_04ff_schema():\n    " +
                      ("raise SiteSchemaMissing('synthetic schema pin mismatch')\n" if reject
                       else "return '/fixture/verified-schema.json'\n"))
    return root


class ShallowSchemaTests(unittest.TestCase):
    def test_explicit_resolver_works_on_shallow_mount(self):
        with TemporaryDirectory() as temp:
            explicit=resolver(Path(temp))
            with patch.dict(os.environ, {"CERTPASSLY_RECEIPT_SKILL_ROOT":str(explicit)}, clear=True):
                self.assertEqual(resolve_with("/upstream/scripts", []), "/fixture/verified-schema.json")

    def test_missing_shallow_resolver_exits_with_policy_message(self):
        with patch.dict(os.environ, {}, clear=True):
            logs=[]
            with self.assertRaises(SystemExit) as exc:
                resolve_with("/upstream/scripts", logs)
            self.assertEqual(exc.exception.code, 2)
            self.assertTrue(any("refuses to validate" in msg for msg in logs))

    def test_deep_checkout_fallback_still_works(self):
        with TemporaryDirectory() as temp:
            root=resolver(Path(temp))
            with patch.dict(os.environ, {}, clear=True):
                self.assertEqual(resolve_with(root/"one/two/scripts", []), "/fixture/verified-schema.json")

    def test_unverified_schema_is_not_accepted(self):
        with TemporaryDirectory() as temp:
            explicit=resolver(Path(temp), reject=True)
            with patch.dict(os.environ, {"CERTPASSLY_RECEIPT_SKILL_ROOT":str(explicit)}, clear=True):
                logs=[]
                with self.assertRaises(SystemExit) as exc:
                    resolve_with("/upstream/scripts", logs)
                self.assertEqual(exc.exception.code, 2)
                self.assertTrue(any("pin mismatch" in msg for msg in logs))


if __name__ == "__main__":
    unittest.main()
