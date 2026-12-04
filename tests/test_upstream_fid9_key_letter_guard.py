"""Tests for upstream patch v1.3.1-fid-9-key-letter-guard.

The fidelity gate mined [A-H] letters out of whatever answer_raw held, and
mapped them positionally, so it agreed with the builder's wrong keys:

- A section header filed as the answer ("A Section: Security Operations")
  mined A and C out of the prose and exported a multiple_select key [0, 2].
- Option A's text filed as the stem left options b/c/d only; positional
  mapping then pointed the key at the wrong option (letter B at index 1
  when it is the first choice at index 0).

The guard requires answer_raw to be a clean letter list, and maps each
letter to its position among the listed option ids (the order
build_learner uses for choices). A letter naming no option is held, not
mapped. All fixtures here are synthetic; no real exam text is used.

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


def _question(key, n_choices):
    return {"type": "single_choice",
            "answer": {"answer_key": key},
            "learner": {"choices": ["choice %d" % i for i in range(n_choices)]}}


def _item(raw, options):
    item = {"question_key": "qtest", "answer_raw": raw}
    if options is not None:
        item["options"] = options
    return item


@unittest.skipUnless(FID is not None, "needs a patched upstream checkout")
class AnswerLettersTests(unittest.TestCase):
    def test_section_header_is_not_a_key(self):
        self.assertEqual(FID._answer_letters("A Section: Security Operations"), [])
        self.assertEqual(FID._answer_letters("D Section: Security Assessment and Testing"), [])
        self.assertEqual(FID._answer_letters("C Section: Security Operations"), [])

    def test_option_text_is_not_a_key(self):
        self.assertEqual(FID._answer_letters("B Discovery"), [])
        self.assertEqual(FID._answer_letters("A. Attack"), [])

    def test_clean_letter_lists(self):
        self.assertEqual(FID._answer_letters("A"), ["A"])
        self.assertEqual(FID._answer_letters("B"), ["B"])
        self.assertEqual(FID._answer_letters("A, C"), ["A", "C"])
        self.assertEqual(FID._answer_letters("A and B"), ["A", "B"])
        self.assertEqual(FID._answer_letters("ABD"), ["A", "B", "D"])
        self.assertEqual(FID._answer_letters(""), [])


@unittest.skipUnless(FID is not None, "needs a patched upstream checkout")
class KeyLetterGuardTests(unittest.TestCase):
    def test_section_header_key_is_held(self):
        out = FID.key_certainty(
            _item("A Section: Security Operations",
                  {"a": "one", "b": "two", "c": "three", "d": "four"}),
            "multiple_select", _question([0, 2], 4), None, _cfg())
        self.assertFalse(out["ok"])
        self.assertEqual(out["source"], "text_unmapped")

    def test_letter_with_no_option_is_held(self):
        # Option A's text sits in the stem; options b/c/d only.
        out = FID.key_certainty(
            _item("A", {"b": "two", "c": "three", "d": "four"}),
            "single_choice", _question([0], 3), None, _cfg())
        self.assertFalse(out["ok"])
        self.assertEqual(out["source"], "text_unmapped")
        self.assertIn("no matching option", out["reason"])

    def test_letter_maps_to_listed_position_not_alphabet(self):
        # Options b/c/d only: letter B is the first choice, not the second.
        # The old positional mapping shipped key [1] for the first choice.
        out = FID.key_certainty(
            _item("B", {"b": "two", "c": "three", "d": "four"}),
            "single_choice", _question([1], 3), None, _cfg())
        self.assertFalse(out["ok"])
        self.assertEqual(out["source"], "text_mismatch")
        out = FID.key_certainty(
            _item("B", {"b": "two", "c": "three", "d": "four"}),
            "single_choice", _question([0], 3), None, _cfg())
        self.assertTrue(out["ok"])
        self.assertEqual(out["source"], "text")

    def test_normal_items_still_pass(self):
        out = FID.key_certainty(
            _item("B", {"a": "one", "b": "two", "c": "three", "d": "four"}),
            "single_choice", _question([1], 4), None, _cfg())
        self.assertTrue(out["ok"])
        self.assertEqual(out["source"], "text")

    def test_multiple_select_letter_list_still_passes(self):
        out = FID.key_certainty(
            _item("A, C", {"a": "one", "b": "two", "c": "three", "d": "four"}),
            "multiple_select", _question([0, 2], 4), None, _cfg())
        self.assertTrue(out["ok"])
        out = FID.key_certainty(
            _item("ABD", {"a": "one", "b": "two", "c": "three", "d": "four"}),
            "multiple_select", _question([0, 1, 3], 4), None, _cfg())
        self.assertTrue(out["ok"])

    def test_no_options_keeps_positional_path(self):
        # Options from the visual draft: the split lists none, so the old
        # positional mapping still applies.
        out = FID.key_certainty(
            _item("B", None),
            "single_choice", _question([1], 4), None, _cfg())
        self.assertTrue(out["ok"])
        self.assertEqual(out["source"], "text")


if __name__ == "__main__":
    unittest.main()
