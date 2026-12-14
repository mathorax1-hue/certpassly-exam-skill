"""Contract tests for reviewed domain aliases in both application paths."""

import ast
import os
from pathlib import Path
import unittest


def load_function(path, name):
    tree = ast.parse(path.read_text(encoding="utf-8"))
    function, = [item for item in tree.body
                 if isinstance(item, ast.FunctionDef) and item.name == name]
    scope = {}
    exec(compile(ast.Module(body=[function], type_ignores=[]), str(path), "exec"), scope)
    return scope[name]


EXAM = "SYNTHETIC"
BARE = "q001"
FULL = f"{EXAM}-{BARE}"
MAPPING = {BARE: "Domain A", FULL: "Domain B"}


class DomainAliasContract(unittest.TestCase):
    @unittest.skipUnless(os.getenv("T84_MAPPER"), "set the runner mapper path")
    def test_runner_rejects_conflicting_aliases(self):
        mapper = load_function(Path(os.environ["T84_MAPPER"]), "apply_mapping")
        report, questions = mapper([{"question_key": FULL}], MAPPING,
                                   {"Domain A", "Domain B"}, exam=EXAM)
        self.assertEqual(report["status"], "error")
        self.assertTrue(report["promotion_blocker"])
        self.assertNotIn(questions[0].get("domain"), MAPPING.values())

    @unittest.skipUnless(os.getenv("T84_VENDOR_EXPORT"), "set the patched vendor export path")
    def test_vendor_rejects_conflicting_aliases(self):
        get_domain = load_function(Path(os.environ["T84_VENDOR_EXPORT"]),
                                   "_reviewed_domain_for")
        with self.assertRaises(ValueError):
            get_domain(MAPPING, EXAM, BARE, "Unassigned")
