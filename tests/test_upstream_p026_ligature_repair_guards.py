"""Tests for upstream patch v1.3.1-p026-ligature-repair-guards.

The ligature repair joined tokens it should have left alone, and the
fidelity gate then judged the repaired text, so the corruption shipped:

- Gap merge: "so a" became "sofia" (the second token is already a word).
- Leading pass: "rs" became "firs" and "ee" became "flee" (a 2-letter
  token is not a word with a lost leading ligature).

The guards: never merge onto a token that already reads as a complete
word, and leave tokens shorter than 3 chars alone in the leading pass.
Real merges still work ("speci c" -> "specific", "rst" -> "first").
All fixtures here are synthetic; no real exam text is used.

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


def _load(name):
    up = _upstream_dir()
    if up is None:
        return None
    os.environ["CERTPASSLY_SKILL_ROOT"] = str(up)
    sys.path.insert(0, str(up / "scripts"))
    spec = importlib.util.spec_from_file_location(name, up / "scripts" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


UP = _upstream_dir()
REPAIR = _load("text_repair") if UP is not None else None


class LigatureRepairGuardTests(unittest.TestCase):
    def setUp(self):
        if REPAIR is None:
            self.skipTest("no upstream checkout")

    def test_gap_merge_does_not_swallow_a_word(self):
        fixed, changes = REPAIR.repair("so a reduced number of users")
        self.assertEqual(fixed, "so a reduced number of users")
        self.assertEqual(changes, [])

    def test_two_letter_tokens_are_left_alone(self):
        fixed, changes = REPAIR.repair("the rs of the files")
        self.assertEqual(fixed, "the rs of the files")
        self.assertEqual(changes, [])
        fixed, changes = REPAIR.repair("the ee of the nation")
        self.assertEqual(fixed, "the ee of the nation")
        self.assertEqual(changes, [])

    def test_real_gap_merges_still_work(self):
        fixed, changes = REPAIR.repair("speci c instructions")
        self.assertEqual(fixed, "specific instructions")
        self.assertEqual(changes, [("speci c", "specific")])
        fixed, changes = REPAIR.repair("De ne the term")
        self.assertEqual(fixed, "Define the term")
        self.assertEqual(changes, [("De ne", "Define")])

    def test_real_leading_repairs_still_work(self):
        fixed, changes = REPAIR.repair("the rst of the files")
        self.assertEqual(fixed, "the first of the files")
        self.assertEqual(changes, [("rst", "first")])
        fixed, changes = REPAIR.repair("les of the files")
        self.assertEqual(fixed, "files of the files")
        self.assertEqual(changes, [("les", "files")])
        fixed, changes = REPAIR.repair("ngerprint scanner")
        self.assertEqual(fixed, "fingerprint scanner")
        self.assertEqual(changes, [("ngerprint", "fingerprint")])


if __name__ == "__main__":
    unittest.main()
