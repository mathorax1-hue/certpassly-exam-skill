import unittest

from scripts.codex_t84_exact_id_join import (
    QuestionIds, disposition_difference, split_flag_membership,
)


class ExactIdJoinTests(unittest.TestCase):
    def test_flags_on_both_sides_of_suffix_collision(self):
        shipped, held = "TEST-SHIP-q004", "TEST-SHIP-ALT-q004"
        ids = QuestionIds([shipped, held], exam="TEST-SHIP")
        rows = ids.join([held, shipped, "q004", "OTHER-q004"])
        on_site, quarantine = split_flag_membership(rows, [shipped])
        self.assertEqual([row.question_id for row in on_site], [shipped])
        self.assertEqual(
            {row.source_id: row.status for row in quarantine},
            {held: "exact", "q004": "ambiguous", "OTHER-q004": "unknown"},
        )

    def test_alt_is_its_own_scope(self):
        ids = QuestionIds(["TEST-ALT-q904"], exam="TEST-ALT")
        self.assertEqual(ids.resolve("q904").question_id, "TEST-ALT-q904")
        wrong_scope = QuestionIds(["TEST-ALT-q904"], exam="TEST")
        self.assertIsNone(wrong_scope.resolve("q904").question_id)

    def test_duplicate_and_pending_rows_keep_multiplicity(self):
        ids = QuestionIds(["CISSP-q004", "CISSP-q904"], exam="CISSP")
        raw = ["q904", "q004", "q004"]
        rows = ids.join(raw)
        self.assertEqual(rows, ids.join(reversed(raw)))
        self.assertEqual([row.question_id for row in rows],
                         ["CISSP-q004", "CISSP-q004", "CISSP-q904"])

    def test_same_count_wrong_ids_are_detected(self):
        self.assertEqual(disposition_difference(["q004", "q904"], ["q004", "q004"]),
                         (("q904",), ("q004",)))

    def test_bare_only_trusted_id_stays_exact(self):
        self.assertEqual(QuestionIds(["q160"], exam="TEST").resolve("q160").status,
                         "exact")
