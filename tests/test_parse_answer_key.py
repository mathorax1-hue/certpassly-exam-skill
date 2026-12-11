"""CISA Answer line parsing tests (t84u MM-15).

All fixtures are synthetic: a fictional vendor (Acme Cloud) and a
fictional exam (ACM-100). No real exam text or key is used here.
The pilot counts (566 recoverable, 5 with no Answer line, 1 letter
naming no option) come from the stored CISA run and are recorded in
the MM-15 review file.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from parse_answer_key import (
    check_no_key_change,
    confirm_recovered_key,
    derive_option_letters,
    parse_answer_key,
)

OPTIONS = {"A", "B", "C", "D"}
OPTIONS_NO_B = {"A", "C", "D"}

ONE_ANSWER = """Which Acme service stores objects?
A. Acme Object Store
B. Acme Compute Service
C. Acme Network Service
D. Acme Database Service
Answer: C
"""

NO_ANSWER = """Which Acme service stores objects?
A. Acme Object Store
B. Acme Compute Service
C. Acme Network Service
D. Acme Database Service
"""

TWO_ANSWERS = """Which Acme service stores objects?
A. Acme Object Store
B. Acme Compute Service
C. Acme Network Service
D. Acme Database Service
Answer: B
Answer: C
"""

ANSWER_WITH_TEXT = """Which Acme service stores objects?
A. Acme Object Store
B. Acme Compute Service
C. Acme Network Service
D. Acme Database Service
Answer: C is correct because it stores objects
"""

ANSWER_WITH_PERIOD = """Which Acme service stores objects?
A. Acme Object Store
B. Acme Compute Service
C. Acme Network Service
D. Acme Database Service
Answer: C.
"""

ANSWER_LOWERCASE = """Which Acme service stores objects?
A. Acme Object Store
B. Acme Compute Service
C. Acme Network Service
D. Acme Database Service
answer: c
"""

ANSWER_LETTER_NOT_AN_OPTION = """Which Acme service stores objects?
A. Acme Object Store
C. Acme Network Service
D. Acme Database Service
Answer: B
"""

# t114 MM-15 regression: the CISA-q1357 shape. Seven printed
# options A-G with Answer F. The old classification capped the
# valid letters at E and wrongly held F as "not an option".
# Synthetic Acme text; only the shape (seven options, Answer F)
# comes from the stored item.
SEVEN_OPTIONS_ANSWER_F = """Which Acme method bypasses normal authentication?
A. Acme Virus Shield
B. Acme Worm Guard
C. Acme Trojan Scanner
D. Acme Spyware Blocker
E. Acme Rootkit Detector
F. Acme Backdoor Probe
G. None of the choices.
Answer: F
"""
SEVEN_OPTIONS = {"A", "B", "C", "D", "E", "F", "G"}
TRUNCATED_AT_E = {"A", "B", "C", "D", "E"}

# The Answer line carries no letter; the letter sits on the next
# line. That is ambiguous: the letter is not on the Answer line.
ANSWER_LETTER_ON_NEXT_LINE = """Which Acme service stores objects?
A. Acme Object Store
B. Acme Compute Service
C. Acme Network Service
D. Acme Database Service
Answer:
C
"""


class ParseAnswerKeyTests(unittest.TestCase):
    def test_one_answer_line_recovers_pending_verification(self):
        result = parse_answer_key(ONE_ANSWER, OPTIONS)
        self.assertEqual(result["status"], "recovered_pending_verification")
        self.assertEqual(result["letter"], "C")
        self.assertTrue(result["verification_required"])
        self.assertIsNone(result["hold_reason"])

    def test_no_answer_line_stays_held(self):
        result = parse_answer_key(NO_ANSWER, OPTIONS)
        self.assertEqual(result["status"], "held_no_answer_line")
        self.assertEqual(result["hold_reason"], "held_no_answer_line")
        self.assertIsNone(result["letter"])
        self.assertFalse(result["verification_required"])

    def test_two_answer_lines_stay_held(self):
        result = parse_answer_key(TWO_ANSWERS, OPTIONS)
        self.assertEqual(result["status"], "held_multiple_answer_lines")
        self.assertEqual(result["hold_reason"], "held_multiple_answer_lines")

    def test_answer_line_with_trailing_text_stays_held(self):
        result = parse_answer_key(ANSWER_WITH_TEXT, OPTIONS)
        self.assertEqual(result["status"], "held_answer_line_unparseable")
        self.assertEqual(result["hold_reason"],
                         "held_answer_line_unparseable")

    def test_answer_line_with_period_recovers(self):
        result = parse_answer_key(ANSWER_WITH_PERIOD, OPTIONS)
        self.assertEqual(result["status"], "recovered_pending_verification")
        self.assertEqual(result["letter"], "C")

    def test_lowercase_answer_recovers(self):
        result = parse_answer_key(ANSWER_LOWERCASE, OPTIONS)
        self.assertEqual(result["status"], "recovered_pending_verification")
        self.assertEqual(result["letter"], "C")

    def test_letter_naming_no_option_stays_held(self):
        result = parse_answer_key(ANSWER_LETTER_NOT_AN_OPTION, OPTIONS_NO_B)
        self.assertEqual(result["status"],
                         "held_answer_letter_not_an_option")
        self.assertEqual(result["letter"], "B")
        self.assertEqual(result["hold_reason"],
                         "held_answer_letter_not_an_option")

    def test_derive_option_letters_reads_full_source_set(self):
        self.assertEqual(derive_option_letters(SEVEN_OPTIONS_ANSWER_F),
                         SEVEN_OPTIONS)
        self.assertEqual(derive_option_letters(ONE_ANSWER), OPTIONS)

    def test_q1357_shape_recovers_with_full_option_set(self):
        # The stored item has options A-G and Answer F. Deriving
        # the letters from the text must recover it.
        result = parse_answer_key(SEVEN_OPTIONS_ANSWER_F)
        self.assertEqual(result["status"], "recovered_pending_verification")
        self.assertEqual(result["letter"], "F")
        self.assertTrue(result["verification_required"])
        self.assertIsNotNone(result["source_span_sha256"])
        result = parse_answer_key(SEVEN_OPTIONS_ANSWER_F, SEVEN_OPTIONS)
        self.assertEqual(result["status"], "recovered_pending_verification")
        self.assertEqual(result["letter"], "F")

    def test_truncated_caller_set_fails_closed_not_misclassified(self):
        # The t114 bug: a caller set capped at E made F look like
        # it named no option. A set contradicting the printed
        # options now holds as a mismatch instead.
        result = parse_answer_key(SEVEN_OPTIONS_ANSWER_F, TRUNCATED_AT_E)
        self.assertEqual(result["status"], "held_option_set_mismatch")
        self.assertEqual(result["hold_reason"], "held_option_set_mismatch")
        self.assertIsNone(result["letter"])

    def test_q1357_stays_provisional_until_second_read(self):
        # One read alone never accepts a key: recovered is
        # provisional until an independent read agrees.
        first = parse_answer_key(
            SEVEN_OPTIONS_ANSWER_F, SEVEN_OPTIONS,
            source_origin="run-48307616456/items/q1357.json")
        self.assertEqual(first["status"], "recovered_pending_verification")
        self.assertEqual(confirm_recovered_key(first, None)["status"], "held")
        self.assertEqual(
            confirm_recovered_key(first, None)["hold_reason"],
            "held_second_read_missing")

    def test_two_agreeing_reads_accept(self):
        first = parse_answer_key(
            SEVEN_OPTIONS_ANSWER_F, SEVEN_OPTIONS,
            source_origin="run-48307616456/items/q1357.json")
        second = {"letter": "F",
                  "source_span_sha256": first["source_span_sha256"],
                  "source_origin": "run-48307616456/items/q1357.json",
                  "reader": "independent-ocr-read"}
        result = confirm_recovered_key(first, second)
        self.assertEqual(result["status"], "accepted")
        self.assertEqual(result["letter"], "F")

    def test_disagreeing_second_read_stays_held(self):
        first = parse_answer_key(SEVEN_OPTIONS_ANSWER_F, SEVEN_OPTIONS,
                                 source_origin="run/items/q1357.json")
        second = {"letter": "E",
                  "source_span_sha256": first["source_span_sha256"],
                  "source_origin": "run/items/q1357.json",
                  "reader": "independent-ocr-read"}
        result = confirm_recovered_key(first, second)
        self.assertEqual(result["status"], "held")
        self.assertEqual(result["hold_reason"], "held_reads_disagree")

    def test_span_mismatch_and_missing_origin_stay_held(self):
        first = parse_answer_key(SEVEN_OPTIONS_ANSWER_F, SEVEN_OPTIONS,
                                 source_origin="run/items/q1357.json")
        wrong_span = {"letter": "F", "source_span_sha256": "0" * 64,
                      "source_origin": "run/items/q1357.json",
                      "reader": "independent-ocr-read"}
        self.assertEqual(
            confirm_recovered_key(first, wrong_span)["hold_reason"],
            "held_source_span_mismatch")
        no_origin = {"letter": "F",
                     "source_span_sha256": first["source_span_sha256"],
                     "source_origin": "", "reader": "independent-ocr-read"}
        self.assertEqual(
            confirm_recovered_key(first, no_origin)["hold_reason"],
            "held_no_independent_origin")

    def test_answer_letter_on_next_line_stays_held(self):
        result = parse_answer_key(ANSWER_LETTER_ON_NEXT_LINE, OPTIONS)
        self.assertEqual(result["status"], "held_answer_line_unparseable")
        self.assertEqual(result["hold_reason"],
                         "held_answer_line_unparseable")

    def test_no_key_change_check_passes_on_identical_maps(self):
        before = {"ACM-100-q001": "C", "ACM-100-q002": "B"}
        self.assertTrue(check_no_key_change(before, dict(before))["passed"])

    def test_no_key_change_check_names_changed_and_missing_keys(self):
        before = {"ACM-100-q001": "C", "ACM-100-q002": "B"}
        after = {"ACM-100-q001": "B", "ACM-100-q003": "A"}
        result = check_no_key_change(before, after)
        self.assertFalse(result["passed"])
        self.assertEqual(result["changed_count"], 3)
        self.assertEqual(
            {row["question_id"] for row in result["changed"]},
            {"ACM-100-q001", "ACM-100-q002", "ACM-100-q003"})


if __name__ == "__main__":
    unittest.main()
