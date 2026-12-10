"""Tests for t52u P1-3 (p081): a conflicting-key duplicate pair holds both sides.

SLACK-ADMN-201 q012 (key [0]) and q151 (key [1]) share stem and
choices but have different keys. The old validator held only the
second question (q151) and kept the first (q012), guessing the
first key is right. A key conflict means one of the two keys is
wrong and nothing in the file says which, so both sides must be
held. When the keys agree (an exact duplicate) only the second
is held, as before. A missing key on either side is not a
conflict: the keyless question fails its own schema check.

Type-aware comparison (t60u): list keys compare according to
question type. For the order-sensitive `ordering` type the list
order matters, so a reordered key conflicts; for selection types
(multiple_select, single_choice) only the set matters, so a
reordered key agrees. A genuine conflict holds every member of
the affected duplicate group, not just the pair. A shared stem
with genuinely different choices is not a duplicate at all:
question_plain_text covers stem, choices, interaction and
content blocks, so different choices give a different
duplicate key and both questions are preserved.

Failing runs: SLACK-ADMN-201 run 47697620837 and
SLACK-ADMN-201-ALT-QNUTQSS run 47697665378 (both failed at
validate_site on this pair). No rerun is dispatched from this
chat; the expected rerun result is now 175 questions in the site
file (177 minus both sides of the pair), not 176.

All fixtures here are synthetic; no real exam text, keys or holds.
Skipped unless a patched upstream checkout is available
(CERTPASSLY_UPSTREAM or skill/vendor/certpassly-exam-pipeline).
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


UP = _upstream_dir()


def _load(name):
    if UP is None:
        return None
    sys.path.insert(0, str(UP / "scripts"))
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        name, UP / "scripts" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


VAL = _load("validate_question_v2") if UP is not None else None


def _para(text):
    return [{"type": "paragraph", "content": [{"text": text}]}]


CHOICES = ["The official vendor exam guide", "An unsourced blog",
           "The official skills outline", "A social media post"]


def _question(key, stem, answer_key, typ="single_choice", choices=None):
    return {"question_key": key, "version": 1, "type": typ,
            "domain": "Format examples",
            "learner": {"stem": _para(stem),
                        "choices": [_para(c) for c in (choices or CHOICES)]},
            "answer": {"answer_key": answer_key, "status": "owner_key",
                       "scoring_excluded": False,
                       "reviewer_needed": False}}


def _doc(*questions):
    return {
        "exam": {"vendor": "Example Vendor",
                 "certification": "Example Certification",
                 "exam_code": "EX-P081", "name": "p081 repro (synthetic)",
                 "question_count": len(questions),
                 "domains": [{"name": "Format examples", "weight": 100}]},
        "questions": list(questions),
    }


STEM = ("Which option names the official source for the exam "
        "passing score?")


@unittest.skipUnless(VAL is not None, "no upstream checkout")
class ConflictingKeyHoldsBothTests(unittest.TestCase):
    """p081: a conflicting-key pair holds both questions."""

    def setUp(self):
        self.schemas = VAL.load_type_schemas()
        self.main_schema = VAL.load_schema(
            ROOT / "docs" / "musi" / "site-types" / "04ff67b84"
            / "question.schema.json")
        self.registry = VAL.load_registry()

    def test_conflicting_keys_hold_both_sides(self):
        qs = [_question("EX-P081-q012", STEM, [0]),
              _question("EX-P081-q151", STEM, [1])]
        errs = VAL.check_duplicates(qs, "$")
        self.assertEqual(len(errs), 2)
        self.assertIn("$.questions[1]: duplicate question text of "
                      "EX-P081-q012 (conflicting key)", errs)
        self.assertIn("$.questions[0]: duplicate question text of "
                      "EX-P081-q151 (conflicting key)", errs)
        holds, remaining = VAL.split_validation_holds(
            errs, qs)
        self.assertEqual(remaining, [])
        self.assertEqual(sorted(h["id"] for h in holds),
                         ["EX-P081-q012", "EX-P081-q151"])

    def test_agreeing_keys_hold_only_the_second(self):
        qs = [_question("EX-P081-q012", STEM, [0]),
              _question("EX-P081-q151", STEM, [0])]
        errs = VAL.check_duplicates(qs, "$")
        self.assertEqual(errs, [
            "$.questions[1]: duplicate question text of EX-P081-q012"])
        holds, remaining = VAL.split_validation_holds(errs, qs)
        self.assertEqual(remaining, [])
        self.assertEqual([h["id"] for h in holds], ["EX-P081-q151"])

    def test_empty_key_is_not_a_conflict(self):
        qs = [_question("EX-P081-q012", STEM, [0]),
              _question("EX-P081-q151", STEM, [])]
        errs = VAL.check_duplicates(qs, "$")
        self.assertEqual(errs, [
            "$.questions[1]: duplicate question text of EX-P081-q012"])

    def test_validate_doc_names_both_sides_of_a_conflict(self):
        doc = _doc(_question("EX-P081-q012", STEM, [0]),
                   _question("EX-P081-q151", STEM, [1]))
        errs = VAL.validate_doc(doc, self.main_schema, self.registry,
                                None, use_jsonschema=True,
                                type_schemas=self.schemas)
        self.assertTrue(any("$.questions[1]" in e and "conflicting" in e
                            for e in errs), errs)
        self.assertTrue(any("$.questions[0]" in e and "conflicting" in e
                            for e in errs), errs)

    def test_keys_conflict_predicate(self):
        self.assertTrue(VAL._keys_conflict([0], [1]))
        self.assertFalse(VAL._keys_conflict([0], [0]))
        self.assertFalse(VAL._keys_conflict([0, 1], [1, 0]))
        self.assertTrue(VAL._keys_conflict([0, 1], [0, 2]))
        self.assertFalse(VAL._keys_conflict([0], []))
        self.assertFalse(VAL._keys_conflict([], [1]))
        self.assertFalse(VAL._keys_conflict(None, [1]))
        self.assertTrue(VAL._keys_conflict({"a": 1}, {"a": 2}))
        self.assertFalse(VAL._keys_conflict({"a": 1}, {"a": 1}))
        self.assertFalse(VAL._keys_conflict(0, ""))
        self.assertTrue(VAL._keys_conflict(0, 1))
        # t60u: type-aware list comparison.
        self.assertTrue(VAL._keys_conflict(
            ["a", "b", "c"], ["c", "b", "a"], "ordering", "ordering"))
        self.assertFalse(VAL._keys_conflict(
            ["a", "b", "c"], ["a", "b", "c"], "ordering", "ordering"))
        self.assertFalse(VAL._keys_conflict(
            [0, 1], [1, 0], "multiple_select", "multiple_select"))
        self.assertTrue(VAL._keys_conflict(
            ["a", "b"], ["b", "a"], "ordering", None))

    def test_group_of_three_with_a_conflict_holds_all(self):
        # Keys [0], [1], [0]: the first two conflict, the third
        # agrees with the first but the group has a genuine
        # conflict, so every member is held. Each held item gets
        # its own reason: the error names the partners THIS item
        # conflicts with, not the first item of the group. The
        # third item conflicts with the second, so its reason
        # names the second, not the first.
        qs = [_question("EX-P081-q001", STEM, [0]),
              _question("EX-P081-q002", STEM, [1]),
              _question("EX-P081-q003", STEM, [0])]
        errs = VAL.check_duplicates(qs, "$")
        self.assertEqual(errs, [
            "$.questions[0]: duplicate question text of EX-P081-q002 "
            "(conflicting key)",
            "$.questions[1]: duplicate question text of EX-P081-q001, "
            "EX-P081-q003 (conflicting key)",
            "$.questions[2]: duplicate question text of EX-P081-q002 "
            "(conflicting key)"])
        holds, remaining = VAL.split_validation_holds(errs, qs)
        self.assertEqual(remaining, [])
        self.assertEqual(sorted(h["id"] for h in holds),
                         ["EX-P081-q001", "EX-P081-q002", "EX-P081-q003"])

    def test_empty_first_key_conflict_between_later_two(self):
        # t73u B03: keys [], [0], [1]. The old code compared
        # every later item only with the first, so it never
        # compared the two nonempty keys with each other and
        # missed the conflict entirely. Every pair is compared
        # now: [0] and [1] conflict, so each gets a conflicting
        # error naming the other. The empty-key first item gets
        # no conflict error: its missing key fails its own
        # schema check, not the duplicate rule.
        qs = [_question("EX-P081-q001", STEM, []),
              _question("EX-P081-q002", STEM, [0]),
              _question("EX-P081-q003", STEM, [1])]
        errs = VAL.check_duplicates(qs, "$")
        self.assertEqual(errs, [
            "$.questions[1]: duplicate question text of EX-P081-q003 "
            "(conflicting key)",
            "$.questions[2]: duplicate question text of EX-P081-q002 "
            "(conflicting key)"])
        holds, remaining = VAL.split_validation_holds(errs, qs)
        self.assertEqual(remaining, [])
        self.assertEqual(sorted(h["id"] for h in holds),
                         ["EX-P081-q002", "EX-P081-q003"])

    def test_public_error_names_conflicting_key(self):
        # t73u B03: the public form of a conflicting duplicate
        # carries its own reason code, so a committed hold detail
        # says conflicting key instead of a plain duplicate.
        doc = _doc(_question("EX-P081-q001", STEM, [0]),
                   _question("EX-P081-q002", STEM, [1]))
        self.assertEqual(
            VAL.public_error(
                "$.questions[1]: duplicate question text of "
                "EX-P081-q001 (conflicting key)", doc),
            "EX-P081-q002: duplicate_question_conflicting_key "
            "at $.questions[1]")
        self.assertEqual(
            VAL.public_error(
                "$.questions[1]: duplicate question text of "
                "EX-P081-q001", doc),
            "EX-P081-q002: duplicate_question at $.questions[1]")

    def test_group_of_three_all_agreeing_holds_only_later_ones(self):
        qs = [_question("EX-P081-q001", STEM, [0]),
              _question("EX-P081-q002", STEM, [0]),
              _question("EX-P081-q003", STEM, [0])]
        errs = VAL.check_duplicates(qs, "$")
        self.assertEqual(errs, [
            "$.questions[1]: duplicate question text of EX-P081-q001",
            "$.questions[2]: duplicate question text of EX-P081-q001"])
        holds, remaining = VAL.split_validation_holds(errs, qs)
        self.assertEqual(remaining, [])
        self.assertEqual([h["id"] for h in holds],
                         ["EX-P081-q002", "EX-P081-q003"])

    def test_order_change_equivalent_for_multiple_select(self):
        # Same set in a different order: the keys agree, so only
        # the second question is held, as before.
        qs = [_question("EX-P081-q001", STEM, [0, 1], "multiple_select"),
              _question("EX-P081-q002", STEM, [1, 0], "multiple_select")]
        errs = VAL.check_duplicates(qs, "$")
        self.assertEqual(errs, [
            "$.questions[1]: duplicate question text of EX-P081-q001"])
        holds, _remaining = VAL.split_validation_holds(errs, qs)
        self.assertEqual([h["id"] for h in holds], ["EX-P081-q002"])

    def test_order_change_matters_for_ordering(self):
        # Same items in a different order: for an ordering
        # question the order is the answer, so this conflicts
        # and both sides are held.
        qs = [_question("EX-P081-q001", STEM, ["a", "b", "c"], "ordering"),
              _question("EX-P081-q002", STEM, ["c", "b", "a"], "ordering")]
        errs = VAL.check_duplicates(qs, "$")
        self.assertEqual(len(errs), 2)
        holds, remaining = VAL.split_validation_holds(errs, qs)
        self.assertEqual(remaining, [])
        self.assertEqual(sorted(h["id"] for h in holds),
                         ["EX-P081-q001", "EX-P081-q002"])

    def test_same_stem_with_different_choices_is_not_a_duplicate(self):
        other_choices = ["The official vendor exam guide",
                         "An unsourced blog",
                         "The official skills outline",
                         "A community wiki page"]
        qs = [_question("EX-P081-q001", STEM, [0]),
              _question("EX-P081-q002", STEM, [0],
                        choices=other_choices)]
        errs = VAL.check_duplicates(qs, "$")
        self.assertEqual(errs, [])

    def test_mixed_type_conflicting_keys_hold_both(self):
        qs = [_question("EX-P081-q001", STEM, [0], "single_choice"),
              _question("EX-P081-q002", STEM, [0, 1], "multiple_select")]
        errs = VAL.check_duplicates(qs, "$")
        self.assertEqual(len(errs), 2)
        holds, remaining = VAL.split_validation_holds(errs, qs)
        self.assertEqual(remaining, [])
        self.assertEqual(sorted(h["id"] for h in holds),
                         ["EX-P081-q001", "EX-P081-q002"])


if __name__ == "__main__":
    unittest.main()
