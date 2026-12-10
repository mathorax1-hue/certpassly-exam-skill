"""ORDER-029 item 8: public-summary counts flags from fidelity rows.

Run 47668675343 (SF-ADM) reported flagged_count 0 and
domain_unmapped_count 0 while export/fidelity.json flagged all
264 exported items domain_unmapped: the summary counted flags
only from held items the sidecar named, and the domain-mapping
phase had errored, so the shipped flags were counted nowhere.
The writer now reads the fidelity rows, the same source the
export uses, so flagged_count and domain_unmapped_count match
what actually shipped.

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

EXAM = "TEST-FID8"


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _run_dir(base, fidelity_items, cannot=None, domain_report=None,
             sidecar=None, exported=3):
    """A synthetic run dir shaped like a stored run folder."""
    out = base / "out" / EXAM
    reports = out / "phase-reports"
    _write(reports / "research-worklist.json",
           {"exported_question_count": exported})
    _write(reports / "domain-mapping.json", domain_report or {
        "status": "error",
        "reason": "official domain list could not be read",
        "official_domain_count": 0, "unmapped_count": 0,
        "mapped": [], "unmapped": [], "errors": ["missing file"],
        "promotion_blocker": True})
    _write(out / "export" / "fidelity.json",
           {"exam": EXAM, "total": len(fidelity_items),
            "exported": exported, "held": 0,
            "items": fidelity_items})
    if cannot is not None:
        _write(out / "export" / "cannot-convert.json", cannot)
    site = {"exam": {"exam_code": EXAM},
            "questions": [{"question_key": f"{EXAM}-q{i:03d}"}
                          for i in range(1, exported + 1)]}
    _write(out / (EXAM + ".site-format.v2.json"), site)
    if sidecar is not None:
        _write(out / "review" / ("ready-flags-" + EXAM + ".json"), sidecar)
    return reports


def _fid(key, status, flags):
    return {"question_key": key, "status": status,
            "coverage_percent": 100.0, "reason": "", "flags": flags}


class PublicSummaryFidelityFlagsTests(unittest.TestCase):
    """flagged_count and domain_unmapped_count match fidelity."""

    def test_shipped_flags_counted_when_mapper_errored(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            reports = _run_dir(base, [
                _fid(EXAM + "-q001", "exported", ["domain_unmapped"]),
                _fid(EXAM + "-q002", "exported", ["domain_unmapped"]),
                _fid(EXAM + "-q003", "exported", []),
            ])
            summary = rtp._write_public_summary(
                reports, EXAM, {}, "ok", 0, "")
            self.assertEqual(summary["flagged_count"], 2)
            self.assertEqual(summary["domain_unmapped_count"], 2)
            self.assertEqual(
                [e["id"] for e in summary["flagged_items"]],
                [EXAM + "-q001", EXAM + "-q002"])
            self.assertEqual(
                summary["flagged_items"][0]["flags"],
                ["domain_unmapped"])
            self.assertEqual(summary["flagged_items"][0]["stage"],
                             "export")

    def test_export_held_sidecar_item_not_counted_as_shipped(self):
        # t52u item 3: the sidecar still names q004 (it is going
        # to ready flagged), but q004 was held at export and is
        # not in the site file, so the public summary must not
        # count it as shipped. It moves back to held_items with
        # its original held reason. The shipped flagged item
        # (q001, domain_unmapped in fidelity) still counts.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            cannot = [{"question_key": EXAM + "-q004",
                       "reason": "answer_count_mismatch: stem asks for "
                                 "2 choices but the key has 1"}]
            sidecar = {"schema_version": 1, "exam": EXAM, "items": [
                {"question_key": EXAM + "-q004",
                 "flags": ["answer_count_mismatch"],
                 "flag_reason": "The stem says choose 2 but the key "
                                "has 1.",
                 "confidence_pct": 30, "confidence_source": "fallback",
                 "reviewer_needed": True}]}
            reports = _run_dir(base, [
                _fid(EXAM + "-q001", "exported", ["domain_unmapped"]),
                _fid(EXAM + "-q004", "held", []),
            ], cannot=cannot, sidecar=sidecar)
            summary = rtp._write_public_summary(
                reports, EXAM, {}, "ok", 0, "",
                ready_flags=sidecar)
            self.assertEqual(summary["flagged_count"], 1)
            self.assertEqual(summary["domain_unmapped_count"], 1)
            self.assertEqual(
                [e["id"] for e in summary["flagged_items"]],
                [EXAM + "-q001"])
            self.assertEqual(summary["held_count"], 1)
            self.assertEqual(
                [e["id"] for e in summary["held_items"]],
                [EXAM + "-q004"])
            self.assertEqual(summary["held_items"][0]["reason"],
                             "answer_count_mismatch")
            self.assertEqual(summary["held_items"][0]["stage"], "export")

    def test_no_fidelity_file_keeps_the_old_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            out = base / "out" / EXAM
            reports = out / "phase-reports"
            _write(reports / "research-worklist.json",
                   {"exported_question_count": 1})
            _write(reports / "domain-mapping.json", {
                "status": "mapped", "unmapped_count": 0,
                "mapped": [], "unmapped": [], "errors": [],
                "promotion_blocker": False})
            _write(out / (EXAM + ".site-format.v2.json"),
                   {"exam": {"exam_code": EXAM},
                    "questions": [{"question_key": EXAM + "-q001"}]})
            summary = rtp._write_public_summary(
                reports, EXAM, {}, "ok", 0, "")
            self.assertEqual(summary["flagged_count"], 0)
            self.assertEqual(summary["domain_unmapped_count"], 0)


if __name__ == "__main__":
    unittest.main()
