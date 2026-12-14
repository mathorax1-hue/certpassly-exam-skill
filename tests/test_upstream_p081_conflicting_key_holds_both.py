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
from itertools import permutations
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

    def test_malformed_nested_empty_key_holds_without_raising(self):
        # t114 CX-03: the reproduced failure. A match key
        # [[0], []] compared with [[1], [2]] raised TypeError
        # in _key_signature (None sorted against str). The
        # malformed question is now held with its own
        # validation reason, never paired as a conflict, and
        # the valid peer ships.
        qs = [_question("EX-P081-q001", STEM, [[0], []], "match"),
              _question("EX-P081-q002", STEM, [[1], [2]], "match")]
        errs = VAL.check_duplicates(qs, "$")
        self.assertEqual(errs, [
            "$.questions[0]: invalid answer key "
            "(nested empty value in answer key)"])
        holds, remaining = VAL.split_validation_holds(errs, qs)
        self.assertEqual(remaining, [])
        self.assertEqual([h["id"] for h in holds], ["EX-P081-q001"])
        # The predicate itself never raises and never calls a
        # malformed key a conflict.
        self.assertFalse(VAL._keys_conflict([[0], []], [[1], [2]],
                                            "match", "match"))
        self.assertFalse(VAL._keys_conflict([[], [0]], [[0], [1]],
                                            "match", "match"))
        self.assertEqual(VAL._key_validation_reason([[0], []]),
                         "nested empty value in answer key")
        self.assertIsNone(VAL._key_validation_reason([[0], [1]]))
        # An absent top-level key is still distinct from a
        # nested empty value: it is not malformed, it fails
        # its own schema check.
        self.assertIsNone(VAL._key_validation_reason([]))
        self.assertIsNone(VAL._key_validation_reason(None))
        self.assertEqual(
            VAL.public_error(
                "$.questions[0]: invalid answer key "
                "(nested empty value in answer key)", _doc(*qs)),
            "EX-P081-q001: invalid_answer_key at $.questions[0]")

    def test_distinct_valid_keys_caught_in_every_order(self):
        # t114 CX-03: distinct valid keys are still caught for
        # two peers sharing the same content, in every order.
        for first, second in permutations([
                _question("EX-P081-q001", STEM, [0]),
                _question("EX-P081-q002", STEM, [1])]):
            errs = VAL.check_duplicates([first, second], "$")
            self.assertEqual(len(errs), 2, errs)
            self.assertTrue(all("conflicting key" in e for e in errs),
                            errs)
        # Same for valid nested match keys, both orders.
        for first, second in permutations([
                _question("EX-P081-q001", STEM, [[0], [1]], "match"),
                _question("EX-P081-q002", STEM, [[0], [2]], "match")]):
            errs = VAL.check_duplicates([first, second], "$")
            self.assertEqual(len(errs), 2, errs)
            self.assertTrue(all("conflicting key" in e for e in errs),
                            errs)

    def test_numeric_key_distinct_from_string_key(self):
        # t114 CX-03 / Dot 12: numeric [0] stays distinct from
        # string ["0"]: types matter, so the pair conflicts
        # and both sides are held.
        qs = [_question("EX-P081-q001", STEM, [0]),
              _question("EX-P081-q002", STEM, ["0"])]
        errs = VAL.check_duplicates(qs, "$")
        self.assertEqual(len(errs), 2)
        self.assertTrue(all("conflicting key" in e for e in errs), errs)
        holds, remaining = VAL.split_validation_holds(errs, qs)
        self.assertEqual(remaining, [])
        self.assertEqual(sorted(h["id"] for h in holds),
                         ["EX-P081-q001", "EX-P081-q002"])
        self.assertTrue(VAL._keys_conflict([0], ["0"]))
        self.assertFalse(VAL._keys_conflict([0], [0]))
        self.assertFalse(VAL._keys_conflict(["0"], ["0"]))

    def test_third_member_conflict_when_first_key_is_malformed(self):
        # t114 CX-03 / Dot 12: a third-member conflict is
        # caught when the first key is empty. The first key
        # here is malformed (nested empty), so it is held with
        # its own validation reason while the later two still
        # conflict with each other.
        qs = [_question("EX-P081-q001", STEM, [[0], []], "match"),
              _question("EX-P081-q002", STEM, [0]),
              _question("EX-P081-q003", STEM, [1])]
        errs = VAL.check_duplicates(qs, "$")
        self.assertEqual(errs, [
            "$.questions[0]: invalid answer key "
            "(nested empty value in answer key)",
            "$.questions[1]: duplicate question text of EX-P081-q003 "
            "(conflicting key)",
            "$.questions[2]: duplicate question text of EX-P081-q002 "
            "(conflicting key)"])
        holds, remaining = VAL.split_validation_holds(errs, qs)
        self.assertEqual(remaining, [])
        self.assertEqual(sorted(h["id"] for h in holds),
                         ["EX-P081-q001", "EX-P081-q002", "EX-P081-q003"])

    def test_agreeing_valid_keys_anchor_on_first_valid_member(self):
        # t114 CX-03: when the first member's key is malformed,
        # the plain-duplicate anchor is the first VALID member,
        # so a valid question is never held as a duplicate of a
        # question that is itself held for an invalid key.
        qs = [_question("EX-P081-q001", STEM, [[0], []], "match"),
              _question("EX-P081-q002", STEM, [0]),
              _question("EX-P081-q003", STEM, [0])]
        errs = VAL.check_duplicates(qs, "$")
        self.assertEqual(errs, [
            "$.questions[0]: invalid answer key "
            "(nested empty value in answer key)",
            "$.questions[2]: duplicate question text of EX-P081-q002"])

    def test_same_stem_different_options_control(self):
        # t114 CX-03 / Dot 12: same stem, different options is
        # not a duplicate. The control question stays exported
        # even when its stem-mates conflict with each other.
        other_choices = ["The official vendor exam guide",
                         "An unsourced blog",
                         "The official skills outline",
                         "A community wiki page"]
        qs = [_question("EX-P081-q001", STEM, [0]),
              _question("EX-P081-q002", STEM, [1]),
              _question("EX-P081-q003", STEM, [0],
                        choices=other_choices)]
        errs = VAL.check_duplicates(qs, "$")
        self.assertEqual(errs, [
            "$.questions[0]: duplicate question text of EX-P081-q002 "
            "(conflicting key)",
            "$.questions[1]: duplicate question text of EX-P081-q001 "
            "(conflicting key)"])
        holds, remaining = VAL.split_validation_holds(errs, qs)
        self.assertEqual(remaining, [])
        self.assertEqual(sorted(h["id"] for h in holds),
                         ["EX-P081-q001", "EX-P081-q002"])

    def test_nested_empty_inside_dict_key_is_invalid(self):
        # t114 CX-03: a nested empty value inside a dict key is
        # malformed the same way as one inside a list key.
        qs = [_question("EX-P081-q001", STEM,
                        {"left": [1], "right": []}, "match"),
              _question("EX-P081-q002", STEM,
                        {"left": [1], "right": [2]}, "match")]
        errs = VAL.check_duplicates(qs, "$")
        self.assertEqual(errs, [
            "$.questions[0]: invalid answer key "
            "(nested empty value in answer key)"])
        # Structured keys keep types and dict order: reordered
        # dicts agree, a type change conflicts.
        self.assertFalse(VAL._keys_conflict(
            {"left": [1], "right": {"id": 2}},
            {"right": {"id": 2}, "left": [1]}, "match", "match"))
        self.assertTrue(VAL._keys_conflict(
            {"left": [1], "right": {"id": "2"}},
            {"left": [1], "right": {"id": 2}}, "match", "match"))

    def test_validate_doc_holds_malformed_key(self):
        # t114 CX-03: the malformed key is held through the
        # whole-document validation path, with no exception
        # and no conflicting-key error.
        doc = _doc(_question("EX-P081-q001", STEM, [[0], []], "match"),
                   _question("EX-P081-q002", STEM, [[1], [2]], "match"))
        errs = VAL.validate_doc(doc, self.main_schema, self.registry,
                                None, use_jsonschema=True,
                                type_schemas=self.schemas)
        self.assertTrue(any("$.questions[0]" in e
                            and "invalid answer key" in e
                            for e in errs), errs)
        self.assertFalse(any("conflicting key" in e for e in errs), errs)


if __name__ == "__main__":
    unittest.main()
