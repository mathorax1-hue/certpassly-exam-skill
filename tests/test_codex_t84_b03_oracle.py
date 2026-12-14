from itertools import permutations
import unittest

from scripts.codex_t84_group_conflict import group_conflicts


def item(question_id, key, typ="single_choice", choices=("A", "B")):
    return {
        "question_key": question_id, "type": typ,
        "learner": {"stem": "An identical learner question?", "choices": choices},
        "answer": {"answer_key": key},
    }


class GroupConflictTests(unittest.TestCase):
    def test_empty_first_cannot_mask_conflict(self):
        group = [item("a", []), item("b", [0]), item("c", [1])]
        for order in permutations(group):
            self.assertEqual([row.question_id for row in group_conflicts(order)],
                             ["b", "c"])

    def test_each_usable_member_gets_specific_reason(self):
        group = [item("a", [0]), item("b", [1]), item("c", [0])]
        for order in permutations(group):
            rows = group_conflicts(order)
            self.assertEqual([(r.question_id, r.reason, r.conflicting_ids) for r in rows],
                             [("a", "conflicting_key", ("b",)),
                              ("b", "conflicting_key", ("a", "c")),
                              ("c", "conflicting_key", ("b",))])

    def test_ordered_and_unordered(self):
        for typ, count in [("ordering", 2), ("multiple_select", 0), ("match", 0)]:
            self.assertEqual(len(group_conflicts(
                [item("a", [0, 1], typ), item("b", [1, 0], typ)])), count)

    def test_structured_answers_keep_types_and_dictionary_order(self):
        first = item("a", {"left": [1], "right": {"id": 2}}, "match")
        equivalent = item("b", {"right": {"id": 2}, "left": [1]}, "match")
        different = item("b", {"right": {"id": "2"}, "left": [1]}, "match")
        self.assertFalse(group_conflicts([first, equivalent]))
        self.assertEqual(len(group_conflicts([first, different])), 2)

    def test_different_choices_and_empty_keys(self):
        self.assertFalse(group_conflicts([
            item("a", [0]), item("b", [1], choices=("C", "D")), item("c", []),
        ]))
