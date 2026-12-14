"""Retain a held duplicate candidate, without leaking prose into its code."""
from pathlib import Path
import re
import ast
import unittest

ROOT = Path(__file__).resolve().parents[1]
FILE = ROOT / "scripts/run_three_phase.py"
NODE = next(node for node in ast.parse(FILE.read_text()).body
            if isinstance(node, ast.FunctionDef) and node.name == "_receipt_hold_reason")
NS = {"re": re}
exec(compile(ast.Module(body=[NODE], type_ignores=[]), str(FILE), "exec"), NS)
reason = NS["_receipt_hold_reason"]


class HeldDuplicateReceiptTests(unittest.TestCase):
    def test_real_shape_keeps_review_and_related_id(self):
        entry = {"id":"DP-750-q035","reason":"duplicate_of DP-750-q034","stage":"export"}
        original = entry.copy()
        self.assertEqual(reason(entry,"DP-750",{"DP-750-q035"},{"DP-750-q034"}),
                         {"reason":"duplicate_candidate_held","stage":"export","related_id":"DP-750-q034"})
        self.assertEqual(entry, original)

    def test_foreign_missing_or_removed_target_is_not_promoted_to_valid_reason(self):
        for target, kept, held in (("DP-750-q099",set(),{"DP-750-q035"}),
            ("OTHER-q034",{"OTHER-q034"},{"DP-750-q035"}),
            ("DP-750-q034",{"DP-750-q034"},set()),
            ("DP-750-q035",{"DP-750-q035"},{"DP-750-q035"})):
            with self.subTest(target=target):
                original = "duplicate_of " + target
                self.assertEqual(reason({"id":"DP-750-q035","reason":original,"stage":"export"}, "DP-750", held, kept),
                                 {"reason":original,"stage":"export"})

    def test_legacy_reason_with_extra_text_is_not_normalized(self):
        entry = {"id":"DP-750-q035","reason":"duplicate_of DP-750-q034 unrelated prose","stage":"export"}
        self.assertEqual(reason(entry,"DP-750",{"DP-750-q035"},{"DP-750-q034"})["reason"],entry["reason"])


if __name__ == "__main__":
    unittest.main()
