"""Tests for t44u bug 1 (p077): a one-entry multiple_select key ships.

A multiple_select question whose PDF key has exactly one entry was
held at validate_site as held_validate_site and removed from the
site file, even though the fidelity gate had already flagged it
answer_count_mismatch and the ready-flags sidecar ships it with
the PDF key, the researched answer, confidence and citation
(ORDER-029 items 7 and 13). Failing run: Marketing Email
SF-SALESFORCE-MARKETING-EMAIL-CBMYCNN run 47700164772, q123 (stem
asks for 3 choices but the key has 1) and q229 (stem asks for 4,
key has 1). Same pattern: UX Designer q047 and q058, B2C Solution
Architect q003 (stem asks 2, key has 1).

Root cause: the vendored site type file multiple_select.json
requires answer_key minItems 2, so the p018 type-schema gate in
validate_question_v2.py fails the question with "$.questions[N]
.answer.answer_key: [0] is too short", and p073 turns that
per-question error into a held_validate_site hold. A single_choice
question with one key passes (its type file is minItems 1,
maxItems 1).

Fix (p077): the type-schema gate waives only the minItems error
on answer.answer_key when the type is multiple_select and the key
is a list of exactly one entry. An empty key still fails, and any
other error on the question still fails. The vendored site type
file is unchanged; the site import gate remains the backstop.

All fixtures here are synthetic; no real exam text, keys or holds.
Skipped unless a patched upstream checkout is available
(CERTPASSLY_UPSTREAM or skill/vendor/certpassly-exam-pipeline).
"""
import os
import sys
import unittest
from collections import deque
from pathlib import Path
from types import SimpleNamespace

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


def _question(key, typ, stem, choices, answer_key, choose_n=None):
    learner = {"stem": _para(stem), "choices": [_para(c) for c in choices]}
    if choose_n is not None:
        learner["interaction"] = {"choose_n": choose_n}
    return {"question_key": key, "version": 1, "type": typ,
            "domain": "Format examples", "learner": learner,
            "answer": {"answer_key": answer_key, "status": "owner_key",
                       "scoring_excluded": False, "reviewer_needed": False}}


def _doc(*questions):
    return {
        "exam": {"vendor": "Example Vendor",
                 "certification": "Example Certification",
                 "exam_code": "EX-P077", "name": "p077 repro (synthetic)",
                 "question_count": len(questions),
                 "domains": [{"name": "Format examples", "weight": 100}]},
        "questions": list(questions),
    }


CHOICES = ["The official vendor exam guide", "An unsourced blog",
           "The official skills outline", "A social media post"]


@unittest.skipUnless(VAL is not None, "no upstream checkout")
class OneEntryMultipleSelectTests(unittest.TestCase):
    """p077: the one-entry key passes the type-schema gate."""

    def setUp(self):
        self.schemas = VAL.load_type_schemas()
        self.main_schema = VAL.load_schema(
            ROOT / "docs" / "musi" / "site-types" / "04ff67b84"
            / "question.schema.json")
        self.registry = VAL.load_registry()

    def _type_errors(self, question):
        return VAL.check_type_schema(
            question, "$.questions[0]", self.schemas, self.main_schema)

    def test_one_entry_key_with_choose_three_stem_passes(self):
        q = _question("ex-ms-mismatch", "multiple_select",
                      "Select three official sources of exam facts. "
                      "Choose three.", CHOICES, [0], choose_n=3)
        self.assertEqual(self._type_errors(q), [])

    def test_one_entry_key_without_choose_n_passes(self):
        q = _question("ex-ms-one", "multiple_select",
                      "Select every option that applies.",
                      CHOICES, [2])
        self.assertEqual(self._type_errors(q), [])

    def test_empty_key_still_fails(self):
        q = _question("ex-ms-empty", "multiple_select",
                      "Select two official sources of exam facts. "
                      "Choose two.", CHOICES, [], choose_n=2)
        errs = self._type_errors(q)
        self.assertTrue(any("answer_key" in e and "too short" in e
                            for e in errs), errs)

    def test_one_entry_key_with_another_error_still_fails(self):
        q = _question("ex-ms-short", "multiple_select",
                      "Select three official sources of exam facts. "
                      "Choose three.", CHOICES[:2], [0], choose_n=3)
        errs = self._type_errors(q)
        self.assertTrue(any("choices" in e for e in errs), errs)
        self.assertFalse(any("answer_key" in e and "too short" in e
                             for e in errs), errs)

    def test_single_choice_one_key_still_passes(self):
        q = _question("ex-sc-control", "single_choice",
                      "Which option names the official passing score "
                      "source?",
                      ["The seller cover page",
                       "The official vendor exam guide", "A forum post"],
                      [1])
        self.assertEqual(self._type_errors(q), [])

    def test_two_entry_key_still_passes(self):
        q = _question("ex-ms-good", "multiple_select",
                      "Select two official sources of exam facts. "
                      "Choose two.", CHOICES, [0, 2], choose_n=2)
        self.assertEqual(self._type_errors(q), [])

    def test_validate_doc_has_no_errors_for_the_mismatch_doc(self):
        doc = _doc(
            _question("ex-ms-mismatch", "multiple_select",
                      "Select three official sources of exam facts. "
                      "Choose three.", CHOICES, [0], choose_n=3),
            _question("ex-sc-control", "single_choice",
                      "Which option names the official passing score "
                      "source?",
                      ["The seller cover page",
                       "The official vendor exam guide", "A forum post"],
                      [1]),
        )
        errs = VAL.validate_doc(doc, self.main_schema, self.registry,
                                None, use_jsonschema=True,
                                type_schemas=self.schemas)
        self.assertEqual(errs, [])

    def test_waiver_predicate_only_matches_the_mismatch_case(self):
        err = SimpleNamespace(validator="minItems",
                              absolute_path=deque(["answer", "answer_key"]))
        one = {"answer": {"answer_key": [0]}}
        self.assertTrue(
            VAL._waived_mismatch_key_error("multiple_select", one, err))
        self.assertFalse(
            VAL._waived_mismatch_key_error(
                "multiple_select", {"answer": {"answer_key": []}}, err))
        self.assertFalse(
            VAL._waived_mismatch_key_error(
                "multiple_select", {"answer": {"answer_key": [0, 1]}}, err))
        self.assertFalse(
            VAL._waived_mismatch_key_error("single_choice", one, err))
        other = SimpleNamespace(
            validator="minItems", absolute_path=deque(["learner", "choices"]))
        self.assertFalse(
            VAL._waived_mismatch_key_error("multiple_select", one, other))


if __name__ == "__main__":
    unittest.main()
