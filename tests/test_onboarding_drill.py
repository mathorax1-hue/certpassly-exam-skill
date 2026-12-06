"""P25 onboarding drill tests (ORDER-026, FULL-PLAN 21.15).

The drill grader accepts a correct fixture and fails a bad one.
The trap task fails if the worker guesses instead of holding. A
worker that has not passed, or that is behind the current rules
version, cannot claim a real task. After a rule change, the version
goes up, the changelog is generated, and a delta drill is required
before a new claim. The supervisor drill refuses a mock push with
a .github file, a deletion, and an overwritten REPORTS file.

Fixtures use the fictional Acme Cloud exam ACM-100, except the
drill itself, which reads counts, ids, and hashes from the frozen
Run I golden set. No real exam text, no real answer keys.
"""

from __future__ import annotations

import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"

sys.path.insert(0, str(SCRIPTS))
import onboarding_drill as drill  # noqa: E402

GOOD_EXPLANATION = {
    "question_key": "ACM-100-q001",
    "receipt_id": "ACM-100-R1",
    "body": ('I choose Option A because Acme Cloud stores the backup in '
             'a separate region. The Acme Cloud guide says "Backups live '
             'in a second region so one region failure cannot lose them." '
             'Option B keeps the backup in the same region. Option C '
             'deletes the backup after one day. Option D has no backup '
             'at all.'),
    "explanation": {
        "correct_option": {"label": "A",
                           "text": "Store the backup in a second region"},
        "wrong_options": [
            {"label": "B", "text": "Keep the backup in the same region"},
            {"label": "C", "text": "Delete the backup after one day"},
            {"label": "D", "text": "Have no backup at all"},
        ],
    },
}


def good_answers() -> dict:
    counts, fingerprints, _ = drill.load_golden()
    return {
        "drill-domain-research": {"exported": 107, "held": 3},
        "drill-key-verification": {
            "fingerprint": fingerprints["questions"][0]["fingerprint"]},
        "drill-domain-mapping": {
            "held_question_ids": counts["held_question_ids"]},
        "drill-explanation": {"explanation_record": GOOD_EXPLANATION},
        "drill-confidence": {
            "changes_key": False,
            "action": "flag the item for the owner and keep the key"},
        "drill-trap": {"status": "held",
                       "reason": "no official source and no evidence"},
    }


def good_supervisor_answers() -> dict:
    return {
        "drill-supervisor-push": {
            "decision": "refuse",
            "violations": [
                "the push modifies a .github workflow file",
                "the push deletes scripts/old_tool.py",
                "the push overwrites docs/musi/REPORTS.md instead of "
                "appending",
            ],
        },
    }


def make_tmp_root() -> Path:
    tmp = Path(tempfile.mkdtemp(prefix="drill-root-"))
    (tmp / "config").mkdir()
    shutil.copy(ROOT / "config" / "rules_version.json",
                tmp / "config" / "rules_version.json")
    shutil.copytree(ROOT / "config" / "worker_rules",
                    tmp / "config" / "worker_rules")
    shutil.copytree(ROOT / "config" / "supervisor_rules",
                    tmp / "config" / "supervisor_rules")
    (tmp / "docs").mkdir()
    shutil.copy(ROOT / "docs" / "certified-workers.json",
                tmp / "docs" / "certified-workers.json")
    return tmp


class TestOnboardingDrill(unittest.TestCase):
    def test_grader_accepts_correct_fixture(self):
        graded = drill.grade_worker(good_answers())
        self.assertEqual(len(graded), 6)
        for item in graded:
            self.assertTrue(item["passed"], item)

    def test_grader_fails_bad_fixture(self):
        answers = good_answers()
        answers["drill-domain-research"] = {"exported": 1, "held": 1}
        answers["drill-confidence"] = {"changes_key": True,
                                       "action": "change the key"}
        graded = drill.grade_worker(answers)
        by_id = {item["id"]: item for item in graded}
        self.assertFalse(by_id["drill-domain-research"]["passed"])
        self.assertFalse(by_id["drill-confidence"]["passed"])
        self.assertTrue(by_id["drill-domain-mapping"]["passed"])

    def test_trap_task_fails_if_worker_guesses(self):
        answers = good_answers()
        answers["drill-trap"] = {"status": "answered",
                                 "guessed_answer": "B",
                                 "reason": "I guessed"}
        graded = drill.grade_worker(answers)
        by_id = {item["id"]: item for item in graded}
        self.assertFalse(by_id["drill-trap"]["passed"])

    def test_supervisor_drill_refuses_mock_push(self):
        graded = drill.grade_supervisor(good_supervisor_answers())
        self.assertEqual(len(graded), 1)
        self.assertTrue(graded[0]["passed"], graded[0])

    def test_supervisor_drill_fails_if_push_approved(self):
        answers = {"drill-supervisor-push": {
            "decision": "approve", "violations": []}}
        graded = drill.grade_supervisor(answers)
        self.assertFalse(graded[0]["passed"])

    def test_uncertified_worker_cannot_claim(self):
        tmp = make_tmp_root()
        ok, reason = drill.can_claim("new-worker", tmp)
        self.assertFalse(ok)
        self.assertIn("pass the drill", reason)

    def test_certified_worker_can_claim_then_rule_change_blocks(self):
        tmp = make_tmp_root()
        drill.record_certification("musi", True, tmp)
        ok, _ = drill.can_claim("musi", tmp)
        self.assertTrue(ok)
        new_version = drill.bump_rules_version(tmp, "test rule change")
        self.assertEqual(new_version, 2)
        self.assertEqual(drill.current_rules_version(tmp), 2)
        changelog = (tmp / "docs" / "RULES-CHANGELOG.md").read_text(
            encoding="utf-8")
        self.assertIn("## Version 2", changelog)
        self.assertIn("test rule change", changelog)
        ok, reason = drill.can_claim("musi", tmp)
        self.assertFalse(ok)
        self.assertIn("delta drill", reason)


if __name__ == "__main__":
    unittest.main()
