"""Regression test for ORDER-016 S1 reopened: public-summary.json must
report the real domain holds from export/cannot-convert.json.

Run B (public run 47494569939) exported 0 questions and held 101 items
domain_unmapped in cannot-convert.json, but public-summary.json said
domain_mapping "mapped" and domain_unmapped_count 0. Cause: the 0.2.61
fix read the research worklist and matched the reason with exact list
membership ("domain_unmapped" in reasons), but the real hold reasons
are composite strings ("domain_unmapped; <type detail>"), so the exact
match was False for all 101. The fixture did not match the real reason
shape, so the 0.2.61 test passed while the fix failed on the runner.

The fix reads the real holds in export/cannot-convert.json and matches
the reason head before the first ";". This test feeds the stored Run B
reason shapes (the three domain templates, one OCR composite reason and
one duplicate) with synthetic question keys and no real exam text, and
fails on 0.2.61 (count 0) and passes on 0.2.62 (count 3).
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import run_three_phase as rtp

EXAM = "TEST-S1RUNB"

# The three domain_unmapped reason templates from Run B
# cannot-convert.json (generic type detail, no question text).
REASON_SINGLE = "domain_unmapped; lettered options; at most one answer letter"
REASON_MULTI = ("domain_unmapped; more than one answer letter in the owner key, "
                "or the stem asks for more than one choice")
REASON_IMAGE = "domain_unmapped; lettered options with an exhibit image"
REASON_OCR = ("OCR words below 90: sample (50.0); OCR overall confidence 80.0 "
              "is below 95; OCR passes disagree on: item, p-1_1.jpg; "
              "schema: $.questions[0]: type schema check needs the jsonschema package")
REASON_DUP = "duplicate_of q032"


def _cannot_items():
    return [
        {"question_key": EXAM + "-q001", "reason": REASON_SINGLE},
        {"question_key": EXAM + "-q002", "reason": REASON_MULTI},
        {"question_key": EXAM + "-q003", "reason": REASON_IMAGE},
        {"question_key": EXAM + "-q004", "reason": REASON_OCR},
        {"question_key": EXAM + "-q005", "reason": REASON_DUP},
    ]


def _worklist_items():
    return [
        {"question_key": EXAM + "-q001", "reasons": [REASON_SINGLE]},
        {"question_key": EXAM + "-q002", "reasons": [REASON_MULTI]},
        {"question_key": EXAM + "-q003", "reasons": [REASON_IMAGE]},
        {"question_key": EXAM + "-q004", "reasons": [REASON_OCR]},
        {"question_key": EXAM + "-q005", "reasons": [REASON_DUP]},
    ]


class PublicSummaryDomainHoldsRunBTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.reports = self.base / "out" / EXAM / "phase-reports"
        self.reports.mkdir(parents=True)
        self.export = self.base / "out" / EXAM / "export"
        self.export.mkdir(parents=True)
        # The mapper sees only the empty site file, as in Run B.
        (self.reports / "domain-mapping.json").write_text(
            json.dumps({"status": "mapped", "question_count": 0,
                        "mapped_count": 0, "unmapped_count": 0,
                        "mapped": [], "unmapped": []}),
            encoding="utf-8")
        (self.reports / "research-worklist.json").write_text(
            json.dumps({"held": _worklist_items(),
                        "exported_question_count": 0}),
            encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _read_summary(self):
        return json.loads(
            (self.reports / "public-summary.json").read_text(encoding="utf-8"))

    def test_composite_domain_reasons_count_from_cannot_convert(self):
        (self.export / "cannot-convert.json").write_text(
            json.dumps(_cannot_items(), indent=2), encoding="utf-8")
        rtp._write_public_summary(self.reports, EXAM, {}, "failed", 1,
                                  "validate_site")
        summary = self._read_summary()
        # The three domain templates count; the OCR and duplicate
        # items do not.
        self.assertEqual(summary["domain_mapping"], "domain_unmapped")
        self.assertEqual(summary["domain_unmapped_count"], 3)

    def test_worklist_fallback_uses_the_same_head_match(self):
        # No cannot-convert.json (an early failure before export):
        # the worklist fallback must use the same head match, not an
        # exact match on the composite string.
        rtp._write_public_summary(self.reports, EXAM, {}, "failed", 1,
                                  "validate_site")
        summary = self._read_summary()
        self.assertEqual(summary["domain_mapping"], "domain_unmapped")
        self.assertEqual(summary["domain_unmapped_count"], 3)


if __name__ == "__main__":
    unittest.main()
