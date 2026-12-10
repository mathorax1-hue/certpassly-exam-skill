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
from parse_answer_key import parse_answer_key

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


if __name__ == "__main__":
    unittest.main()
