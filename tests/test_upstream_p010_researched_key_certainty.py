"""Tests for upstream patch v1.3.1-p010-researched-key-certainty.

An accepted researched key (official sources, marked "researched, not
owner-confirmed") is a certain key when it matches the exported key.
The researched key is a list in row order; it maps to the visual rows.
This only settles the key; the fidelity gate still checks coverage
and confidence. A researched key that does not match the exported key,
or does not match the row count, is rejected, never guessed. All
fixtures here are synthetic; no real exam text is used.

Skipped unless a patched upstream checkout is available (CERTPASSLY_UPSTREAM
or skill/vendor/certpassly-exam-pipeline).
"""
import importlib.util
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "fidelity.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "fidelity.py").is_file():
        return vend
    return None


def _load_fidelity():
    up = _upstream_dir()
    if up is None:
        return None
    os.environ["CERTPASSLY_SKILL_ROOT"] = str(up)
    sys.path.insert(0, str(up / "scripts"))
    spec = importlib.util.spec_from_file_location("fidelity", up / "scripts" / "fidelity.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["fidelity"] = mod
    spec.loader.exec_module(mod)
    return mod, up


_LOADED = _load_fidelity()
FID, UP = _LOADED if _LOADED else (None, None)


def _cfg():
    return FID.load_fidelity_config(str(UP))


ROWS = [{"id": "r1", "text": "First statement is true."},
        {"id": "r2", "text": "Second statement is false."},
        {"id": "r3", "text": "Third statement is true."}]


def _question(key):
    return {"type": "yes_no_matrix",
            "answer": {"answer_key": key}}


def _item(researched):
    item = {"question_key": "qtest"}
    if researched is not None:
        item["_researched_key"] = researched
    return item


def _rk(vals):
    return {"question_key": "qtest", "key": vals,
            "status": "researched, not owner-confirmed",
            "source_path": "review/researched-keys.json"}


@unittest.skipUnless(FID is not None, "needs a patched upstream checkout")
class ResearchedKeyTests(unittest.TestCase):
    def test_matching_researched_key_is_certain(self):
        key = {"r1": "yes", "r2": "no", "r3": "yes"}
        out = FID.key_certainty(_item(_rk(["yes", "no", "yes"])),
                                "yes_no_matrix", _question(key),
                                {"rows": ROWS}, _cfg())
        self.assertTrue(out["ok"], out)
        self.assertEqual(out["source"], "researched", out)

    def test_mismatched_researched_key_is_rejected(self):
        key = {"r1": "yes", "r2": "yes", "r3": "yes"}
        out = FID.key_certainty(_item(_rk(["yes", "no", "yes"])),
                                "yes_no_matrix", _question(key),
                                {"rows": ROWS}, _cfg())
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["source"], "researched_mismatch", out)

    def test_researched_key_with_wrong_row_count_is_rejected(self):
        # The researched key has 2 values but the item has 3 rows.
        # It is never forced onto the item.
        key = {"r1": "yes", "r2": "no", "r3": "yes"}
        out = FID.key_certainty(_item(_rk(["yes", "no"])),
                                "yes_no_matrix", _question(key),
                                {"rows": ROWS}, _cfg())
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["source"], "researched_mismatch", out)

    def test_no_researched_key_falls_through_to_pixel_methods(self):
        # Without a researched key the gate still needs two agreeing
        # pixel methods; an empty key_by_method stays uncertain.
        key = {"r1": "yes", "r2": "no", "r3": "yes"}
        out = FID.key_certainty(_item(None), "yes_no_matrix",
                                _question(key), {"rows": ROWS,
                                                 "key_by_method": {}},
                                _cfg())
        self.assertFalse(out["ok"], out)
        self.assertEqual(out["source"], "missing", out)

    def test_researched_key_ignored_for_other_types(self):
        # A researched key only settles a yes/no matrix, never a
        # single-choice item.
        key = [0]
        out = FID.key_certainty(
            {"question_key": "qtest", "answer_raw": "a",
             "_researched_key": _rk(["yes", "no", "yes"])},
            "single_choice",
            {"type": "single_choice", "answer": {"answer_key": key},
             "learner": {"choices": [[{"text": "A"}], [{"text": "B"}]]}},
            {"rows": ROWS, "key_by_method": {}}, _cfg())
        self.assertNotEqual(out.get("source"), "researched", out)


if __name__ == "__main__":
    unittest.main()
