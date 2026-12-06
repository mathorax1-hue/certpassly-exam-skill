"""ORDER-029 item 3: a lab_task item with its reviewer flag and a rubric
is reviewer graded, not a hold.

A reviewer-graded type has no machine key by design, so when the
ready-flags sidecar flags the item as reviewer graded
(lab_task_reviewer_graded, or the generic reviewer_graded flag),
the answer_not_found reason is a flag, not a hold. The rubric
itself is still required: without one the item stays held with
no_rubric, the same treatment as the other reviewer-graded types.

All fixtures are synthetic (Acme Cloud / ACM-100). No real exam
text, keys or images are used.
"""
import os
import sys
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "scripts"))
import check_publish_ready as ready


def _question(key, status="answer_not_found"):
    return {"question_key": key, "version": 1, "type": "lab_task",
            "domain": "Domain A",
            "learner": {"stem": "Complete the lab task."},
            "answer": {"answer_key": [], "status": status,
                       "reviewer_needed": True,
                       "scoring_excluded": True}}


def _facts(**overrides):
    facts = {"exam_code": "SYN-100", "exam_exists": True,
             "exam_version_current": True, "duration_minutes": 60,
             "duration_source": "official", "question_count_official": 10,
             "domains": ["Domain A", "Domain B"],
             "topics": {}, "reviewer": "Reviewer One",
             "rubrics": {}, "allowed_reference_domains": ["example.com"],
             "exam_v2": True, "practice_mode_v2": True,
             "passing_percent": 70, "blocked_by_site": []}
    facts.update(overrides)
    return facts


REGISTRY = {"types": {
    "single_choice": {"publishable": True},
    "multiple_select": {"publishable": True},
    "true_false": {"publishable": True},
    "lab_task": {"publishable": True},
    "simulation_ui": {"publishable": True},
}}


def _sidecar(key, flags):
    return {"items": [{"question_key": key, "flags": list(flags),
                       "flag_reason": "Reviewer graded lab task.",
                       "confidence_pct": 50,
                       "confidence_source": "c4_verified",
                       "reviewer_needed": True,
                       "answer_status": "answer_not_found"}]}


class LabTaskReviewerGradedTests(unittest.TestCase):
    """A flagged lab_task with a rubric is ready with a flag."""

    def test_flag_and_rubric_is_ready_with_flag(self):
        q = _question("q001")
        facts = _facts(rubrics={"lab_task": {"criteria": "Do it."}})
        out = ready.check_item(q, facts, REGISTRY,
                               ready_flags=_sidecar(
                                   "q001", ["lab_task_reviewer_graded"]))
        self.assertEqual(out["status"], "ready_with_flag")
        self.assertEqual(out["reasons"], [])
        self.assertIn("answer_not_found", out["flagged_reasons"])

    def test_generic_reviewer_graded_flag_works_too(self):
        q = _question("q001")
        facts = _facts(rubrics={"lab_task": {"criteria": "Do it."}})
        out = ready.check_item(q, facts, REGISTRY,
                               ready_flags=_sidecar(
                                   "q001", ["reviewer_graded"]))
        self.assertEqual(out["status"], "ready_with_flag")
        self.assertIn("answer_not_found", out["flagged_reasons"])

    def test_flag_without_rubric_stays_held(self):
        q = _question("q001")
        out = ready.check_item(q, _facts(), REGISTRY,
                               ready_flags=_sidecar(
                                   "q001", ["lab_task_reviewer_graded"]))
        self.assertEqual(out["status"], "held")
        self.assertIn("no_rubric", out["reasons"])

    def test_no_flag_stays_held(self):
        q = _question("q001")
        facts = _facts(rubrics={"lab_task": {"criteria": "Do it."}})
        out = ready.check_item(q, facts, REGISTRY)
        self.assertEqual(out["status"], "held")
        self.assertIn("answer_not_found", out["reasons"])

    def test_unrelated_flag_does_not_move_answer_not_found(self):
        q = _question("q001")
        facts = _facts(rubrics={"lab_task": {"criteria": "Do it."}})
        out = ready.check_item(q, facts, REGISTRY,
                               ready_flags=_sidecar(
                                   "q001", ["domain_unmapped"]))
        self.assertEqual(out["status"], "held")
        self.assertIn("answer_not_found", out["reasons"])


if __name__ == "__main__":
    unittest.main()
