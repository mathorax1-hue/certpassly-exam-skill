"""Regression test for ORDER-016 S3 (patch p048): a reviewer correction
never counts as an owner confirmation.

Run B (public run 47494569939) carried 8 owner-corrections rows with
corrected_by "musi_review" and owner_decision "approved". The build
only avoided counting them as owner confirmations by accident: the
jsonschema package was missing on the runner, so the schema check
rejected all 8. The code had no corrected_by check anywhere:
build_record set owner_checked True unconditionally, mark_question
always added the owner_checked tag, and the fidelity row set
owner_checked True whenever a correction was applied. If jsonschema
had been present, the musi_review rows would have counted as owner
confirmations.

The fix gates owner_checked on the correction being from the owner
(corrected_by empty or "owner"). A reviewer row still fixes the item
text and clears the OCR hold, but its record says owner_checked False,
its question carries no owner_checked tag, and the fidelity row does
not mark it owner_checked.

All fixtures are synthetic; no real exam text or key is used.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor" / "certpassly-exam-pipeline"
sys.path.insert(0, str(VENDOR / "scripts"))

import owner_corrections as OC


def _correction(by):
    return {
        "question_key": "TEST-P048-q001",
        "owner_decision": "approved",
        "corrected_by": by,
        "corrected_at": "2026-12-05",
        "stem": "Synthetic stem text for the test item.",
        "image_sha256": "abc123",
    }


class OwnerCorrectionReviewerTests(unittest.TestCase):
    def test_musi_review_is_not_an_owner_correction(self):
        self.assertFalse(OC.is_owner_correction(_correction("musi_review")))

    def test_other_reviewer_is_not_an_owner_correction(self):
        self.assertFalse(OC.is_owner_correction(_correction("reviewer")))

    def test_owner_is_an_owner_correction(self):
        self.assertTrue(OC.is_owner_correction(_correction("owner")))

    def test_empty_corrected_by_is_an_owner_correction(self):
        self.assertTrue(OC.is_owner_correction(_correction("")))

    def test_missing_corrected_by_is_an_owner_correction(self):
        row = _correction("owner")
        del row["corrected_by"]
        self.assertTrue(OC.is_owner_correction(row))

    def test_none_is_not_an_owner_correction(self):
        self.assertFalse(OC.is_owner_correction(None))

    def test_build_record_musi_review_is_not_owner_checked(self):
        rec = OC.build_record({"question_key": "TEST-P048-q001"},
                              _correction("musi_review"), "/tmp")
        self.assertFalse(rec["owner_checked"])
        self.assertEqual(rec["corrected_by"], "musi_review")

    def test_build_record_owner_is_owner_checked(self):
        rec = OC.build_record({"question_key": "TEST-P048-q001"},
                              _correction("owner"), "/tmp")
        self.assertTrue(rec["owner_checked"])

    def test_mark_question_musi_review_adds_no_owner_checked_tag(self):
        rec = OC.build_record({"question_key": "TEST-P048-q001"},
                              _correction("musi_review"), "/tmp")
        q = OC.mark_question(
            {"question_key": "TEST-P048-q001",
             "answer": {"source": "researched"}},
            rec)
        self.assertNotIn("owner_checked", q.get("tags") or [])
        self.assertNotIn("owner_checked", q["answer"]["source"])
        # Provenance is kept, without claiming an owner check.
        self.assertIn("by=musi_review", q["answer"]["source"])

    def test_mark_question_owner_adds_owner_checked_tag(self):
        rec = OC.build_record({"question_key": "TEST-P048-q001"},
                              _correction("owner"), "/tmp")
        q = OC.mark_question(
            {"question_key": "TEST-P048-q001",
             "answer": {"source": "researched"}},
            rec)
        self.assertIn("owner_checked", q.get("tags") or [])
        self.assertIn("owner_checked", q["answer"]["source"])


if __name__ == "__main__":
    unittest.main()
