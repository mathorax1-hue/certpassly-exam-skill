"""Release-policy tests for t60u P1-1 (p077): a one-entry multiple_select
key stays held.

Policy (t60u, site check t62u/t63u on Sami's site branch
fix/single-20261123 at b6e939ca6): the site importer requires at
least 2 answer_key entries (multiple_select.json line 76) and at
least 3 choices (line 43), and SiteFormatImporter.php rejects the
whole file when any question fails (lines 153 to 154);
QuestionPublishGateService.php line 244 also needs at least 2
correct answers. So a one-entry multiple_select key stays held
with answer_count_mismatch and its key evidence is preserved; it
does not ship. The t52u waiver (p077 as written: waive the
minItems error when the mismatch is verified) is DEFERRED: the
p077 patch file now carries only a comment recording the
deferral, and p080 stays deferred until the site importer and
grader accept a one-entry key. Before the waiver is proposed
again, actual importer and grader acceptance must be shown.

Failing runs that set the policy: Marketing Email
SF-SALESFORCE-MARKETING-EMAIL-CBMYCNN run 47700164772, q123 (stem
asks for 3 choices but the key has 1) and q229 (stem asks for 4,
key has 1). Same pattern: UX Designer q047 and q058, B2C Solution
Architect q003 (stem asks 2, key has 1).

Root cause (unchanged): the vendored site type file
multiple_select.json requires answer_key minItems 2, so the p018
type-schema gate in validate_question_v2.py fails the question
with "$.questions[N].answer.answer_key: [0] is too short", and
p073 turns that per-question error into a held_validate_site hold.
A single_choice question with one key passes (its type file is
minItems 1, maxItems 1). A two-entry multiple_select key passes.

The held item's key evidence is preserved by the fidelity record
and the ready-flags sidecar (ORDER-029 items 7 and 13), covered
by test_answer_count_mismatch_sidecar.py; this file proves the
gate itself holds the item.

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
    """p077 release policy: the one-entry key stays held."""

    def setUp(self):
        self.schemas = VAL.load_type_schemas()
        self.main_schema = VAL.load_schema(
            ROOT / "docs" / "musi" / "site-types" / "04ff67b84"
            / "question.schema.json")
        self.registry = VAL.load_registry()

    def _type_errors(self, question):
        return VAL.check_type_schema(
            question, "$.questions[0]", self.schemas, self.main_schema)

    def _assert_key_too_short(self, errs):
        self.assertTrue(any("answer_key" in e and "too short" in e
                            for e in errs), errs)

    def test_one_entry_key_with_choose_three_stem_stays_held(self):
        # Stated count 3, one-entry key: a verified mismatch, but
        # the release policy holds it anyway until the site
        # importer and grader accept a one-entry key.
        q = _question("ex-ms-mismatch", "multiple_select",
                      "Select three official sources of exam facts. "
                      "Choose three.", CHOICES, [0], choose_n=3)
        self._assert_key_too_short(self._type_errors(q))

    def test_one_entry_key_without_stated_count_stays_held(self):
        q = _question("ex-ms-one", "multiple_select",
                      "Select every option that applies.",
                      CHOICES, [2])
        self._assert_key_too_short(self._type_errors(q))

    def test_one_entry_key_with_select_all_that_apply_stays_held(self):
        q = _question("ex-ms-all", "multiple_select",
                      "Select all that apply.",
                      CHOICES, [1])
        self._assert_key_too_short(self._type_errors(q))

    def test_one_entry_key_with_choose_one_stays_held(self):
        q = _question("ex-ms-one-n", "multiple_select",
                      "Choose one official source of exam facts.",
                      CHOICES, [0], choose_n=1)
        self._assert_key_too_short(self._type_errors(q))

    def test_one_entry_key_with_stem_count_but_no_choose_n_stays_held(self):
        # The stem states the count even when the exporter did not
        # write choose_n. The mismatch is verified, the policy
        # still holds the item.
        q = _question("ex-ms-text", "multiple_select",
                      "Select three official sources of exam facts. "
                      "Choose three.", CHOICES, [0])
        self._assert_key_too_short(self._type_errors(q))

    def test_one_entry_key_with_digit_count_stays_held(self):
        q = _question("ex-ms-digit", "multiple_select",
                      "Choose 2 options from the list.",
                      CHOICES, [3])
        self._assert_key_too_short(self._type_errors(q))

    def test_empty_key_still_fails(self):
        q = _question("ex-ms-empty", "multiple_select",
                      "Select two official sources of exam facts. "
                      "Choose two.", CHOICES, [], choose_n=2)
        self._assert_key_too_short(self._type_errors(q))

    def test_one_entry_key_with_another_error_reports_both_errors(self):
        # Only 2 choices (the type file needs at least 3) and a
        # one-entry key: both errors are reported, neither waived.
        q = _question("ex-ms-short", "multiple_select",
                      "Select three official sources of exam facts. "
                      "Choose three.", CHOICES[:2], [0], choose_n=3)
        errs = self._type_errors(q)
        self.assertTrue(any("choices" in e for e in errs), errs)
        self._assert_key_too_short(errs)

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

    def test_validate_doc_holds_the_mismatch_question(self):
        # The mismatch question fails validation and p073 holds
        # exactly that question with reason held_validate_site;
        # the valid single_choice control is not held.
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
        self._assert_key_too_short(errs)
        holds, remaining = VAL.split_validation_holds(
            errs, doc["questions"])
        self.assertEqual([h["id"] for h in holds], ["ex-ms-mismatch"])
        self.assertEqual(holds[0]["reason"], "held_validate_site")
        self.assertEqual(holds[0]["stage"], "validate_site")
        self.assertEqual(remaining, [])

    def test_generated_choose_and_key_count_cases(self):
        # t114 MM-07: generated boundary cases. The strict
        # gate holds every one-entry multiple_select key
        # whatever the stated count is, and passes every
        # key with two or more entries: the type file's
        # minItems 2 is the gate, not the stated count. A
        # choose-three/key-two item therefore passes the
        # type gate (its stated-count mismatch is a
        # fidelity matter, not a type-gate hold); a
        # choose-two/key-one or choose-three/key-one item
        # is held. Each case is generated from the table,
        # not hand-written.
        cases = [
            # (choose_n, key, expect_too_short, label)
            (2, [0], True, "choose-two/key-one"),
            (3, [0], True, "choose-three/key-one"),
            (3, [0, 2], False, "choose-three/key-two"),
            (2, [0, 2], False, "choose-two/key-two valid"),
            (3, [0, 1, 2], False, "choose-three/key-three valid"),
            (1, [0], True, "choose-one/key-one"),
            (4, [0, 1], False, "choose-four/key-two"),
            (4, [3], True, "choose-four/key-one"),
        ]
        for choose_n, key, expect_short, label in cases:
            with self.subTest(label=label):
                q = _question(
                    "ex-ms-gen", "multiple_select",
                    "Select %d official sources of exam facts. "
                    "Choose %d." % (choose_n, choose_n),
                    CHOICES, key, choose_n=choose_n)
                errs = self._type_errors(q)
                if expect_short:
                    self._assert_key_too_short(errs)
                else:
                    self.assertEqual(errs, [], label)

    def test_mixed_file_holds_only_the_one_entry_keys(self):
        # t114 MM-07: a mixed file. Two one-entry keys are
        # held, the choose-three/key-two item and the valid
        # select and single_choice controls are not. The
        # CAN-02 hash and maintainer import proof for this
        # shape are OD-11: prepared here, not run (no
        # importer is run under this order).
        doc = _doc(
            _question("ex-ms-two-one", "multiple_select",
                      "Select two official sources of exam facts. "
                      "Choose two.", CHOICES, [0], choose_n=2),
            _question("ex-ms-three-two", "multiple_select",
                      "Select three official skills outlines. "
                      "Choose three.", CHOICES, [0, 2], choose_n=3),
            _question("ex-ms-three-one", "multiple_select",
                      "Select three official training pages. "
                      "Choose three.", CHOICES, [1], choose_n=3),
            _question("ex-ms-valid", "multiple_select",
                      "Select two official certification guides. "
                      "Choose two.", CHOICES, [0, 2], choose_n=2),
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
        self._assert_key_too_short(errs)
        holds, remaining = VAL.split_validation_holds(
            errs, doc["questions"])
        self.assertEqual([h["id"] for h in holds],
                         ["ex-ms-two-one", "ex-ms-three-one"])
        for hold in holds:
            self.assertEqual(hold["reason"], "held_validate_site")
            self.assertEqual(hold["stage"], "validate_site")
        self.assertEqual(remaining, [])

    def test_no_waiver_in_the_validator(self):
        # The t52u waiver helpers are gone: there is no code path
        # that can pass a one-entry multiple_select key.
        self.assertFalse(hasattr(VAL, "_waived_mismatch_key_error"))
        self.assertFalse(hasattr(VAL, "_stated_selection_count"))


if __name__ == "__main__":
    unittest.main()
