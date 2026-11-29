"""Tests for upstream patch v1.3.1-p005-preserve-builder-structure.

with_structure used to pop the skill builder's _structure and re-derive
it from the item text on every item. For DRAG DROP items whose terms
live in the image, the text detector finds nothing (answer_raw is
empty), so the builder's pairs were discarded, no drag_drop rule
matched, and the item was held as "pairs were not read reliably".
The patch keeps the builder's _structure (and _structure_hold) when
the text detector finds nothing to replace it with; a text-derived
structure still wins when one is found. All fixtures here are
synthetic; no real exam text is used.

Skipped unless a patched upstream checkout is available (CERTPASSLY_UPSTREAM
or skill/vendor/certpassly-exam-pipeline).
"""
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "build_technical_export.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "build_technical_export.py").is_file():
        return vend
    return None


def _load_bte():
    up = _upstream_dir()
    if up is None:
        return None
    sys.path.insert(0, str(up / "scripts"))
    import build_technical_export as bte
    return bte


BTE = _load_bte()


def _builder_drag_drop():
    return {"type": "drag_drop",
            "items": ["Alpha", "Beta"],
            "slots": ["first definition", "second definition"],
            "pairs": [["Alpha", "first definition"],
                      ["Beta", "second definition"]],
            "key": {"0": "0", "1": "1"}}


@unittest.skipUnless(BTE is not None, "needs a patched upstream checkout")
class PreserveBuilderStructureTests(unittest.TestCase):
    def test_builder_drag_drop_kept_when_text_finds_nothing(self):
        # The run 46220187715 shape: the terms live in the image,
        # answer_raw is empty, so the text detector returns None.
        item = {"question_key": "qtest",
                "stem": "DRAG DROP Match the terms to the definitions.",
                "answer_raw": "",
                "_structure": _builder_drag_drop()}
        out = BTE.with_structure(item)
        self.assertEqual(out.get("_structure"), _builder_drag_drop())
        self.assertNotIn("_structure_hold", out)

    def test_builder_hold_kept_when_text_finds_nothing(self):
        item = {"question_key": "qtest",
                "stem": "DRAG DROP Match the terms to the definitions.",
                "answer_raw": "",
                "_structure_hold": "drag drop pairs could not be parsed: term not found"}
        out = BTE.with_structure(item)
        self.assertNotIn("_structure", out)
        self.assertEqual(out.get("_structure_hold"),
                         "drag drop pairs could not be parsed: term not found")

    def test_text_structure_still_wins_when_found(self):
        # The text detector reads an ordering from the answer line;
        # that structure replaces the builder's drag_drop one.
        item = {"question_key": "qtest",
                "stem": "Arrange the steps in the correct order.",
                "answer_raw": "B, A, C",
                "options": {"A": "First step", "B": "Second step",
                            "C": "Third step"},
                "_structure": _builder_drag_drop()}
        out = BTE.with_structure(item)
        self.assertEqual(out.get("_structure", {}).get("type"), "ordering")
        self.assertEqual(out.get("_structure", {}).get("key"), [1, 0, 2])
        self.assertNotIn("_structure_hold", out)

    def test_no_structure_and_no_text_is_unchanged(self):
        item = {"question_key": "qtest",
                "stem": "Which option is correct?",
                "answer_raw": ""}
        out = BTE.with_structure(item)
        self.assertNotIn("_structure", out)
        self.assertNotIn("_structure_hold", out)


if __name__ == "__main__":
    unittest.main()
