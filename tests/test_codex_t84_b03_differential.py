"""Compare an importable patched vendor validator against the oracle.

Set T84_VALIDATOR to its local file path and T84_QUESTIONS to a JSON file
containing validator-shaped question rows. Execute separately for each SHA.
"""

import importlib.util
import json
import os
from pathlib import Path
import re
import sys
import unittest

from scripts.codex_t84_group_conflict import group_conflicts


class ValidatorDifferential(unittest.TestCase):
    @unittest.skipUnless(os.getenv("T84_VALIDATOR") and os.getenv("T84_QUESTIONS"),
                         "set the validator and question snapshot paths")
    def test_all_conflicting_ids_match(self):
        path = Path(os.environ["T84_VALIDATOR"])
        sys.path.insert(0, str(path.parent))
        try:
            spec = importlib.util.spec_from_file_location("t84_validator", path)
            validator = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(validator)
        finally:
            sys.path.remove(str(path.parent))
        questions = json.loads(Path(os.environ["T84_QUESTIONS"]).read_bytes())
        if isinstance(questions, dict):
            questions = questions["questions"]
        expected = {row.question_id for row in group_conflicts(questions)}
        actual = set()
        for error in validator.check_duplicates(questions, "$"):
            index = re.search(r"\.questions\[(\d+)\]", error)
            if index and "conflicting key" in error:
                actual.add(questions[int(index[1])]["question_key"])
        self.assertEqual(expected, actual,
                         f"missing={sorted(expected - actual)} extra={sorted(actual - expected)}")
