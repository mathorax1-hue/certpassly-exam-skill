"""t44u P2-6: a validate-site-held item does not count as flagged.

Batch 9 flagged_count (651) overstated the actual site-file
questions (646) by the 5 validate-site-held items: AP-214 q011,
q023, q093 and Marketing Email q123, q229 passed the fidelity
gate flagged, then validate_site removed them from the site
file, but the public summary still moved them from held_items
to flagged_items because the ready-flags sidecar names them.
A flagged item that did not ship is held, not flagged: the
summary keeps validate-site-held items in held_items, so
flagged_count counts only items that shipped with a flag.
Export-held items the sidecar names still move to flagged, as
t436u requires.

All fixtures are synthetic; no real exam text, keys or holds.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"

_RTP_SPEC = importlib.util.spec_from_file_location(
    "run_three_phase", SCRIPTS / "run_three_phase.py")
rtp = importlib.util.module_from_spec(_RTP_SPEC)
_RTP_SPEC.loader.exec_module(rtp)

EXAM = "TEST-VS6"


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _run_dir(base):
    """A synthetic run dir shaped like the Marketing Email batch 9 run.

    q001 shipped flagged domain_unmapped. q002 and q003 passed
    the fidelity gate flagged answer_count_mismatch, then
    validate_site held and removed them.
    """
    out = base / "out" / EXAM
    reports = out / "phase-reports"
    _write(reports / "research-worklist.json",
           {"exported_question_count": 1})
    _write(reports / "domain-mapping.json", {
        "status": "mapped", "unmapped_count": 0,
        "mapped": [], "unmapped": [], "errors": [],
        "promotion_blocker": False})
    _write(out / "export" / "fidelity.json",
           {"exam": EXAM, "total": 3, "exported": 1, "held": 2,
            "items": [
                {"question_key": EXAM + "-q001", "status": "exported",
                 "coverage_percent": 100.0, "reason": "",
                 "flags": ["domain_unmapped"]},
                {"question_key": EXAM + "-q002", "status": "exported",
                 "coverage_percent": 100.0, "reason": "",
                 "flags": ["answer_count_mismatch", "domain_unmapped"]},
                {"question_key": EXAM + "-q003", "status": "exported",
                 "coverage_percent": 100.0, "reason": "",
                 "flags": ["answer_count_mismatch", "domain_unmapped"]},
            ]})
    _write(out / "export" / "cannot-convert.json", [])
    _write(out / "validate-site.json",
           {"exam": EXAM, "pass": True, "failures": [], "questions": 1,
            "held": [
                {"id": EXAM + "-q002", "reason": "held_validate_site",
                 "stage": "validate_site",
                 "fix_hint": "Fix the validation failure for that "
                             "question, then rebuild"},
                {"id": EXAM + "-q003", "reason": "held_validate_site",
                 "stage": "validate_site",
                 "fix_hint": "Fix the validation failure for that "
                             "question, then rebuild"},
            ]})
    _write(out / (EXAM + ".site-format.v2.json"),
           {"exam": {"exam_code": EXAM, "question_count": 1},
            "questions": [{"question_key": EXAM + "-q001"}]})
    sidecar = {"schema_version": 1, "exam": EXAM, "items": [
        {"question_key": EXAM + "-q001",
         "flags": ["domain_unmapped"],
         "flag_reason": "No official domain list was found.",
         "confidence_pct": 50, "confidence_source": "c4_fallback",
         "reviewer_needed": True},
        {"question_key": EXAM + "-q002",
         "flags": ["answer_count_mismatch", "domain_unmapped"],
         "flag_reason": "The stem says choose 2 but the key has 1.",
         "confidence_pct": 30, "confidence_source": "fallback",
         "reviewer_needed": True},
        {"question_key": EXAM + "-q003",
         "flags": ["answer_count_mismatch", "domain_unmapped"],
         "flag_reason": "The stem says choose 3 but the key has 1.",
         "confidence_pct": 30, "confidence_source": "fallback",
         "reviewer_needed": True},
    ]}
    return reports, sidecar


class ValidateSiteHeldNotFlaggedTests(unittest.TestCase):
    """flagged_count counts only items that shipped with a flag."""

    def test_validate_site_held_items_stay_held(self):
        with tempfile.TemporaryDirectory() as tmp:
            reports, sidecar = _run_dir(Path(tmp))
            summary = rtp._write_public_summary(
                reports, EXAM, {}, "ok", 0, "",
                ready_flags=sidecar)
            self.assertEqual(summary["exported_question_count"], 1)
            self.assertEqual(summary["flagged_count"], 1)
            self.assertEqual(
                [e["id"] for e in summary["flagged_items"]],
                [EXAM + "-q001"])
            self.assertEqual(summary["held_count"], 2)
            self.assertEqual(
                [e["id"] for e in summary["held_items"]],
                [EXAM + "-q002", EXAM + "-q003"])
            self.assertEqual(
                [e["reason"] for e in summary["held_items"]],
                ["held_validate_site", "held_validate_site"])
            self.assertEqual(
                [e["stage"] for e in summary["held_items"]],
                ["validate_site", "validate_site"])
            # The domain count is a union over held, flagged and
            # fidelity rows, so the two held items still count as
            # unmapped; only the flagged count changes.
            self.assertEqual(summary["domain_unmapped_count"], 3)


if __name__ == "__main__":
    unittest.main()
