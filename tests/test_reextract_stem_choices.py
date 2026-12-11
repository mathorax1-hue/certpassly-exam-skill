"""Stem and choice re-extraction tests (t84u MM-15).

All fixtures are synthetic: a fictional vendor (Acme Cloud) and a
fictional exam (ACM-100). No real exam text or key is used here.
The six real CISM shapes are proved separately, in a local run
against the stored run text, and the result is recorded in the
MM-15 review file as counts and IDs only.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from parse_answer_key import check_no_key_change
from reextract_stem_choices import (
    LABEL_RE,
    accept_repaired,
    bind_repaired_options,
    reextract,
)


STEM_LINE_FRAGMENT = """When setting up Acme governance, which of the following is the MAIN
impact of missing senior sign-off? Accountability for risk treatment is not clearly defined.
A. Responsibilities are not communicated effectively.
B. Resource requirements are not adequately considered.
C. Plans do not support business requirements.
"""

STEM_OWN_LINE_FRAGMENT = """When Acme and its hosting provider agree a contract, it is MOST
important that the contract includes:
details of expected service metrics.
A. Each party's responsibilities.
B. Penalties for noncompliance.
C. Recovery time objectives.
"""

JOINED_OPTIONS = """Which of the following is the MOST effective way to ensure Acme units
follow the governance framework?
A. Integrating security requirements with processes
Performing security assessments and gap analysis
B. Conducting a business impact analysis
C. Conducting awareness training
"""

SHUFFLED_LABELS = """Which Acme service stores objects?
B. Acme Object Store
A. Acme Compute Service
Performing nightly backups
C. Acme Network Service
"""

DROPPED_OPTION = """Which Acme service stores objects?
A. Acme Object Store
B. Acme Compute Service
C. Acme Network Service
"""

REPEATED_OPTION = """Which Acme service stores objects?
A. Acme Object Store
Acme Object Store
B. Acme Compute Service
C. Acme Network Service
"""

AMBIGUOUS_FRAGMENTS = """Which Acme service stores objects?
A. Acme Object Store
Performing nightly backups
Checking daily usage
B. Acme Compute Service
C. Acme Network Service
"""

FOUR_OPTIONS = """Which Acme service stores objects?
A. Acme Object Store
B. Acme Compute Service
C. Acme Network Service
D. Acme Database Service
"""

INSTRUCTION_TAIL = """Which Acme service stores objects? Choose one.
A. Acme Object Store
B. Acme Compute Service
C. Acme Network Service
"""

# t114 MM-15: fourth-choice wrap fixture. The fourth option's text
# wraps onto a second line after its label. The item already has
# four labeled options, so the repair leaves it unchanged and the
# key is unchanged; the wrapped continuation line is not treated
# as a missing option.
FOURTH_CHOICE_WRAP = """Which Acme service stores objects?
A. Acme Object Store
B. Acme Compute Service
C. Acme Network Service
D. Acme Database Service
with regional replication
"""


def _stem_swallowed(frag, b, c, d):
    return (
        "When Acme governance is reviewed, which of the following is the MAIN\n"
        "impact of missing senior sign-off? %s\n"
        "A. %s\nB. %s\nC. %s\n" % (frag, b, c, d))


def _stem_own_line(frag, b, c, d):
    return (
        "When Acme and its hosting provider agree a contract, it is MOST\n"
        "important that the contract includes:\n"
        "%s\nA. %s\nB. %s\nC. %s\n" % (frag, b, c, d))


def _joined(a, frag, c, d):
    return (
        "Which of the following is the MOST effective way to ensure Acme units\n"
        "follow the governance framework?\n"
        "A. %s\n%s\nB. %s\nC. %s\n" % (a, frag, c, d))


def _trailing_unlabeled(a, b, c, frag):
    return (
        "Which Acme service stores objects?\n"
        "A. %s\nB. %s\nC. %s\n%s\n" % (a, b, c, frag))


def _site_options(source_text):
    """The labeled options as the site file would carry them."""
    options = []
    for line in source_text.splitlines():
        match = LABEL_RE.match(line.strip())
        if match:
            options.append(match.group(4).strip())
    return options


# The 36 CISM three-choice shapes (t114 MM-15, Codex section 13):
# 6 SHIFT-ONLY, 12 AGREE, 4 LETTER-AGREE, 8 DISPUTED, 6 NO-EXPL.
# Shapes come from the local run against the 36 stored CISM source
# rows (run 47668602710): every row repairs with its key unchanged;
# the categories are the M2-08 breakdown (6/12/4/8/6). All fixture
# text is synthetic Acme text; only the shape and the category
# counts come from the stored rows.
_SHIFT = [
    ("ACM-100-s01", _stem_swallowed(
        "Accountability for risk treatment is not clearly defined.",
        "Responsibilities are not communicated effectively.",
        "Resource requirements are not adequately considered.",
        "Plans do not support business requirements."), "C"),
    ("ACM-100-s02", _stem_swallowed(
        "Accountability for risk treatment is not clearly defined.",
        "Responsibilities are not communicated effectively.",
        "Resource requirements are not adequately considered.",
        "Plans do not support business requirements."), "D"),
    ("ACM-100-s03", _stem_own_line(
        "details of expected service metrics.",
        "Each party's responsibilities.",
        "Penalties for noncompliance.",
        "Recovery time objectives."), "B"),
    ("ACM-100-s04", _stem_own_line(
        "details of expected service metrics.",
        "Each party's responsibilities.",
        "Penalties for noncompliance.",
        "Recovery time objectives."), "A"),
    ("ACM-100-s05", _joined(
        "Integrating security requirements with processes",
        "Performing security assessments and gap analysis",
        "Conducting a business impact analysis",
        "Conducting awareness training"), "B"),
    ("ACM-100-s06", _joined(
        "Integrating security requirements with processes",
        "Performing security assessments and gap analysis",
        "Conducting a business impact analysis",
        "Conducting awareness training"), "C"),
]

_AGREE_TEXTS = [
    ("Acme Object Store", "Acme Compute Service",
     "Acme Network Service", "Acme Database Service"),
    ("Acme Queue Service", "Acme Cache Service",
     "Acme Search Service", "Acme Archive Service"),
    ("Acme Identity Service", "Acme Audit Service",
     "Acme Billing Service", "Acme Support Service"),
    ("Acme Edge Service", "Acme Stream Service",
     "Acme Batch Service", "Acme Ledger Service"),
]
_AGREE = []
for _n, (_a, _b, _c, _d) in enumerate(_AGREE_TEXTS):
    for _key in ("A", "B", "C"):
        _AGREE.append(("ACM-100-a%02d%s" % (_n + 1, _key.lower()),
                       _trailing_unlabeled(_a, _b, _c, _d), _key))

_LETTER_AGREE = [
    ("ACM-100-l01", _joined(
        "a defined security framework",
        "identified business drivers",
        "established security strategies",
        "a process improvement model"), "B"),
    ("ACM-100-l02", _joined(
        "review access rights on a schedule",
        "remove access that is no longer needed",
        "record every access decision",
        "report exceptions to the owner"), "B"),
    ("ACM-100-l03", _joined(
        "meet information security compliance requirements.",
        "ensure appropriate information security governance.",
        "quantity reputational risks.",
        "re-evaluate the risk appetite."), "B"),
    ("ACM-100-l04", _joined(
        "classify data by sensitivity",
        "apply handling rules to each class",
        "review classifications yearly",
        "retire data that is no longer needed"), "B"),
]

_DISPUTED = [
    ("ACM-100-d01", _stem_swallowed(
        "Accountability for risk treatment is not clearly defined.",
        "Responsibilities are not communicated effectively.",
        "Resource requirements are not adequately considered.",
        "Plans do not support business requirements."), "A"),
    ("ACM-100-d02", _stem_own_line(
        "details of expected service metrics.",
        "Each party's responsibilities.",
        "Penalties for noncompliance.",
        "Recovery time objectives."), "C"),
    ("ACM-100-d03", _joined(
        "Integrating security requirements with processes",
        "Performing security assessments and gap analysis",
        "Conducting a business impact analysis",
        "Conducting awareness training"), "A"),
    ("ACM-100-d04", _trailing_unlabeled(
        "Acme Object Store", "Acme Compute Service",
        "Acme Network Service", "Acme Database Service"), "B"),
    ("ACM-100-d05", _stem_swallowed(
        "Accountability for risk treatment is not clearly defined.",
        "Responsibilities are not communicated effectively.",
        "Resource requirements are not adequately considered.",
        "Plans do not support business requirements."), "B"),
    ("ACM-100-d06", _stem_own_line(
        "details of expected service metrics.",
        "Each party's responsibilities.",
        "Penalties for noncompliance.",
        "Recovery time objectives."), "D"),
    ("ACM-100-d07", _joined(
        "a defined security framework",
        "identified business drivers",
        "established security strategies",
        "a process improvement model"), "A"),
    ("ACM-100-d08", _trailing_unlabeled(
        "Acme Queue Service", "Acme Cache Service",
        "Acme Search Service", "Acme Archive Service"), "C"),
]

_NO_EXPL = [
    ("ACM-100-n01", _stem_swallowed(
        "Accountability for risk treatment is not clearly defined.",
        "Responsibilities are not communicated effectively.",
        "Resource requirements are not adequately considered.",
        "Plans do not support business requirements."), "C"),
    ("ACM-100-n02", _stem_own_line(
        "details of expected service metrics.",
        "Each party's responsibilities.",
        "Penalties for noncompliance.",
        "Recovery time objectives."), "B"),
    ("ACM-100-n03", _joined(
        "Integrating security requirements with processes",
        "Performing security assessments and gap analysis",
        "Conducting a business impact analysis",
        "Conducting awareness training"), "B"),
    ("ACM-100-n04", _trailing_unlabeled(
        "Acme Object Store", "Acme Compute Service",
        "Acme Network Service", "Acme Database Service"), "A"),
    ("ACM-100-n05", _trailing_unlabeled(
        "Acme Queue Service", "Acme Cache Service",
        "Acme Search Service", "Acme Archive Service"), "B"),
    ("ACM-100-n06", _stem_swallowed(
        "Accountability for risk treatment is not clearly defined.",
        "Responsibilities are not communicated effectively.",
        "Resource requirements are not adequately considered.",
        "Plans do not support business requirements."), "A"),
]

CISM_36 = (
    [("SHIFT-ONLY", qid, text, key) for qid, text, key in _SHIFT]
    + [("AGREE", qid, text, key) for qid, text, key in _AGREE]
    + [("LETTER-AGREE", qid, text, key) for qid, text, key in _LETTER_AGREE]
    + [("DISPUTED", qid, text, key) for qid, text, key in _DISPUTED]
    + [("NO-EXPL", qid, text, key) for qid, text, key in _NO_EXPL])


class ReextractStemChoicesTests(unittest.TestCase):
    def test_stem_line_fragment_repairs_to_four_choices(self):
        result = reextract(STEM_LINE_FRAGMENT, "C")
        self.assertEqual(result["status"], "repaired")
        self.assertEqual(result["stem"], "When setting up Acme governance, "
                         "which of the following is the MAIN impact of "
                         "missing senior sign-off?")
        self.assertEqual(result["options"], [
            "Accountability for risk treatment is not clearly defined.",
            "Responsibilities are not communicated effectively.",
            "Resource requirements are not adequately considered.",
            "Plans do not support business requirements."])
        self.assertEqual(result["key"], "C")
        self.assertEqual(result["options"][2],
                         "Resource requirements are not adequately considered.")
        self.assertTrue(result["needs_verification"])

    def test_stem_own_line_fragment_repairs_to_four_choices(self):
        result = reextract(STEM_OWN_LINE_FRAGMENT, "B")
        self.assertEqual(result["status"], "repaired")
        self.assertEqual(result["stem"], "When Acme and its hosting provider "
                         "agree a contract, it is MOST important that the "
                         "contract includes:")
        self.assertEqual(result["options"], [
            "details of expected service metrics.",
            "Each party's responsibilities.",
            "Penalties for noncompliance.",
            "Recovery time objectives."])
        self.assertEqual(result["key"], "B")
        self.assertTrue(result["needs_verification"])

    def test_joined_options_fragment_repairs_to_four_choices(self):
        result = reextract(JOINED_OPTIONS, "B")
        self.assertEqual(result["status"], "repaired")
        self.assertEqual(result["options"], [
            "Integrating security requirements with processes",
            "Performing security assessments and gap analysis",
            "Conducting a business impact analysis",
            "Conducting awareness training"])
        self.assertEqual(result["key"], "B")
        self.assertEqual(result["options"][1],
                         "Performing security assessments and gap analysis")
        self.assertTrue(result["needs_verification"])

    def test_shuffled_labels_order_by_reading_position(self):
        result = reextract(SHUFFLED_LABELS, "C")
        self.assertEqual(result["status"], "repaired")
        self.assertEqual(result["options"], [
            "Acme Object Store",
            "Acme Compute Service",
            "Performing nightly backups",
            "Acme Network Service"])
        self.assertEqual(result["key"], "C")

    def test_dropped_option_stays_held(self):
        result = reextract(DROPPED_OPTION, "B")
        self.assertEqual(result["status"], "held")
        self.assertEqual(result["hold_reason"],
                         "held_missing_option_no_fragment")
        self.assertEqual(result["options"], [])

    def test_repeated_option_text_stays_held(self):
        result = reextract(REPEATED_OPTION, "B")
        self.assertEqual(result["status"], "held")
        self.assertEqual(result["hold_reason"],
                         "held_fragment_duplicates_option")

    def test_ambiguous_fragment_count_stays_held(self):
        result = reextract(AMBIGUOUS_FRAGMENTS, "B")
        self.assertEqual(result["status"], "held")
        self.assertEqual(result["hold_reason"],
                         "held_ambiguous_fragment_count")

    def test_four_labeled_options_unchanged(self):
        result = reextract(FOUR_OPTIONS, "D")
        self.assertEqual(result["status"], "unchanged")
        self.assertEqual(len(result["options"]), 4)
        self.assertEqual(result["key"], "D")
        self.assertFalse(result["needs_verification"])

    def test_instruction_tail_is_not_a_fragment(self):
        result = reextract(INSTRUCTION_TAIL, "B")
        self.assertEqual(result["status"], "held")
        self.assertEqual(result["hold_reason"],
                         "held_missing_option_no_fragment")

    def test_no_labeled_options_stays_held(self):
        result = reextract("Which Acme service stores objects?\n", "A")
        self.assertEqual(result["status"], "held")
        self.assertEqual(result["hold_reason"], "held_no_labeled_options")

    def test_key_out_of_range_stays_held(self):
        result = reextract(JOINED_OPTIONS, "E")
        self.assertEqual(result["status"], "held")
        self.assertEqual(result["hold_reason"], "held_key_out_of_range")

    def test_fourth_choice_wrap_leaves_key_unchanged(self):
        result = reextract(FOURTH_CHOICE_WRAP, "B")
        self.assertEqual(result["status"], "unchanged")
        self.assertEqual(result["key"], "B")
        self.assertEqual(len(result["options"]), 4)
        self.assertFalse(result["needs_verification"])

    def test_result_pins_source_span_and_origin(self):
        origin = "run-47668602710/items/q153.json"
        result = reextract(STEM_LINE_FRAGMENT, "C", source_origin=origin)
        self.assertEqual(result["source_origin"], origin)
        import hashlib
        self.assertEqual(
            result["source_span_sha256"],
            hashlib.sha256(STEM_LINE_FRAGMENT.encode("utf-8")).hexdigest())

    def test_cism_36_shape_regressions(self):
        # All 36 stored CISM three-choice shapes, as synthetic
        # fixtures: every row repairs with its key unchanged.
        self.assertEqual(len(CISM_36), 36)
        from collections import Counter
        counts = Counter(cat for cat, _, _, _ in CISM_36)
        self.assertEqual(counts["SHIFT-ONLY"], 6)
        self.assertEqual(counts["AGREE"], 12)
        self.assertEqual(counts["LETTER-AGREE"], 4)
        self.assertEqual(counts["DISPUTED"], 8)
        self.assertEqual(counts["NO-EXPL"], 6)
        for category, qid, text, key in CISM_36:
            with self.subTest(qid=qid, category=category):
                result = reextract(text, key, question_id=qid)
                if category == "DISPUTED":
                    # Disputed items stay held when the caller
                    # passes them in held_ids, and repair as
                    # provisional candidates otherwise.
                    held = reextract(text, key, question_id=qid,
                                     held_ids={qid})
                    self.assertEqual(held["status"], "held")
                    self.assertEqual(held["hold_reason"], "held_disputed")
                    self.assertEqual(result["status"], "repaired")
                else:
                    self.assertEqual(result["status"], "repaired",
                                     result)
                self.assertEqual(result["key"], key)
                self.assertTrue(result["needs_verification"])
                self.assertEqual(len(result["options"]), 4)
                key_index = ord(key) - ord("A")
                site = _site_options(text)
                if category == "SHIFT-ONLY":
                    # The site letter points at the wrong text, or
                    # the site has no option at the key at all.
                    if key_index < len(site):
                        self.assertNotEqual(
                            site[key_index], result["options"][key_index])
                    else:
                        self.assertEqual(len(site), 3)
                elif category == "AGREE":
                    # The merge sits after the keyed option, so the
                    # site letter still points at the right text.
                    self.assertEqual(
                        site[key_index], result["options"][key_index])
                elif category == "LETTER-AGREE":
                    # The letter agrees, but the text the explanation
                    # cites is the merged form: the repaired option
                    # at the key is the unlabeled fragment line the
                    # extractor had folded into the previous option,
                    # while the site option at the key is a different
                    # option's text.
                    self.assertNotEqual(
                        site[key_index], result["options"][key_index])
                    unlabeled = [line.strip() for line in text.splitlines()
                                 if line.strip()
                                 and not LABEL_RE.match(line.strip())]
                    self.assertIn(result["options"][key_index], unlabeled)

    def test_cism_36_zero_unintended_key_changes(self):
        before = {}
        after = {}
        for _category, qid, text, key in CISM_36:
            before[qid] = key
            result = reextract(text, key, question_id=qid)
            after[qid] = result["key"]
        check = check_no_key_change(before, after)
        self.assertTrue(check["passed"], check)
        self.assertEqual(check["changed_count"], 0)

    def test_no_expl_repairs_stay_provisional_without_verification(self):
        for _category, qid, text, key in CISM_36:
            if not qid.startswith("ACM-100-n"):
                continue
            result = reextract(text, key, question_id=qid)
            self.assertEqual(result["status"], "repaired")
            accepted = accept_repaired(result, None)
            self.assertEqual(accepted["status"], "provisional")
            self.assertEqual(accepted["hold_reason"],
                             "held_no_independent_verification")

    def test_accept_repaired_requires_agreeing_span_and_verifier(self):
        result = reextract(STEM_LINE_FRAGMENT, "C",
                           source_origin="run/items/q149.json")
        self.assertEqual(result["status"], "repaired")
        good = {"independent_read_agrees": True,
                "source_span_sha256": result["source_span_sha256"],
                "verified_by": "second-reader"}
        accepted = accept_repaired(result, good)
        self.assertEqual(accepted["status"], "accepted")
        self.assertEqual(accepted["key"], "C")
        bad_span = dict(good, source_span_sha256="0" * 64)
        self.assertEqual(
            accept_repaired(result, bad_span)["hold_reason"],
            "held_source_span_mismatch")
        disagree = dict(good, independent_read_agrees=False)
        self.assertEqual(
            accept_repaired(result, disagree)["hold_reason"],
            "held_verification_disagrees")
        no_verifier = dict(good, verified_by="")
        self.assertEqual(
            accept_repaired(result, no_verifier)["status"], "provisional")

    def test_bind_repaired_options_to_exact_graded_ids(self):
        result = reextract(STEM_LINE_FRAGMENT, "C",
                           source_origin="run/items/q149.json")
        graded = [
            {"id": "opt-a",
             "text": "Accountability for risk treatment is not clearly defined."},
            {"id": "opt-b",
             "text": "Responsibilities are not communicated effectively."},
            {"id": "opt-c",
             "text": "Resource requirements are not adequately considered."},
            {"id": "opt-d",
             "text": "Plans do not support business requirements."},
        ]
        bound = bind_repaired_options(result, graded)
        self.assertEqual(bound["status"], "bound")
        self.assertEqual(bound["key_graded_option_id"], "opt-c")
        self.assertEqual(
            [row["graded_option_id"] for row in bound["bindings"]],
            ["opt-a", "opt-b", "opt-c", "opt-d"])

    def test_bind_fails_on_missing_and_competing_graded_options(self):
        result = reextract(STEM_LINE_FRAGMENT, "C")
        missing = [
            {"id": "opt-a",
             "text": "Accountability for risk treatment is not clearly defined."},
            {"id": "opt-b",
             "text": "Responsibilities are not communicated effectively."},
        ]
        bound = bind_repaired_options(result, missing)
        self.assertEqual(bound["status"], "held")
        self.assertEqual(bound["hold_reason"], "held_missing_graded_option")
        competing = [
            {"id": "opt-a",
             "text": "Accountability for risk treatment is not clearly defined."},
            {"id": "opt-a2",
             "text": "Accountability for risk treatment is not clearly defined."},
            {"id": "opt-b",
             "text": "Responsibilities are not communicated effectively."},
            {"id": "opt-c",
             "text": "Resource requirements are not adequately considered."},
            {"id": "opt-d",
             "text": "Plans do not support business requirements."},
        ]
        bound = bind_repaired_options(result, competing)
        self.assertEqual(bound["status"], "held")
        self.assertEqual(bound["hold_reason"],
                         "held_competing_graded_option")
        self.assertEqual(
            bind_repaired_options({"status": "held"}, [])["hold_reason"],
            "held_not_repaired")


if __name__ == "__main__":
    unittest.main()
