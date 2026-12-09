"""t52u item 3: shipped flags are counted from the final shipped IDs.

A question that was not exported must not be counted as shipped.
AP-204 run 48280509511: the index says 65 exported and 8 held,
but the public summary said 7 held and 66 flagged, because q022
(empty PDF key, held at export) was counted flagged. CISSP showed
the same shape (37 public holds against 38 indexed holds). The
summary now intersects flagged_items with the final site file:
a flagged item absent from the file moves back to held_items
with its original held entry. The sidecar is untouched (it still
names the flag for the ready set); only the public summary counts
what shipped.

Also covered here: a validator hold keeps its safe reason code
(the public-safe 'detail' list, "<key>: <reason_code> at
<json_path>", no question text) through the summary, and the
emission's revalidation merges earlier validate_site holds back
into the final report instead of losing them.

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

EXAM = "TEST-SHIP"


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data), encoding="utf-8")


def _run_dir(base, site_keys, cannot, validate_held, fidelity_items,
             sidecar):
    """A synthetic run dir shaped like a stored run folder."""
    out = base / "out" / EXAM
    reports = out / "phase-reports"
    _write(reports / "research-worklist.json",
           {"exported_question_count": len(site_keys)})
    _write(reports / "domain-mapping.json", {
        "status": "mapped", "unmapped_count": 0,
        "mapped": [], "unmapped": [], "errors": [],
        "promotion_blocker": False})
    _write(out / "export" / "fidelity.json",
           {"exam": EXAM, "total": len(fidelity_items),
            "exported": len(site_keys),
            "held": len(cannot),
            "items": fidelity_items})
    _write(out / "export" / "cannot-convert.json", cannot)
    _write(out / "validate-site.json", {
        "exam": EXAM, "site_file": EXAM + ".site-format.v2.json",
        "questions": len(site_keys), "pass": True, "failures": [],
        "held": validate_held, "import_ready": None, "note": ""})
    site = {"exam": {"exam_code": EXAM},
            "questions": [{"question_key": k} for k in site_keys]}
    _write(out / (EXAM + ".site-format.v2.json"), site)
    return reports


def _fid(key, status, flags):
    return {"question_key": key, "status": status,
            "coverage_percent": 100.0, "reason": "", "flags": flags}


class ShippedFlagsTests(unittest.TestCase):
    """flagged_count counts only items in the final site file."""

    def test_export_held_item_not_counted_as_shipped(self):
        # AP-204 shape, shrunk: q001 and q003 shipped (q001
        # flagged domain_unmapped in fidelity), q022 held at
        # export with an empty key but named by the sidecar,
        # q042 held at export and not named, q050 held at
        # validate_site with a detail list and named by the
        # sidecar (as if flagged before validation).
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            site_keys = [EXAM + "-q001", EXAM + "-q003"]
            cannot = [
                {"question_key": EXAM + "-q022",
                 "reason": "answer_count_mismatch: stem asks for 2 "
                           "choices but the key has 0; multiple_select "
                           "key is empty"},
                {"question_key": EXAM + "-q042",
                 "reason": "duplicate_of " + EXAM + "-q040"},
            ]
            validate_held = [{
                "id": EXAM + "-q050",
                "reason": "held_validate_site",
                "stage": "validate_site",
                "fix_hint": "fix the question in the source file",
                "detail": [EXAM + "-q050: duplicate_question_text "
                           "at $.questions[49]"],
            }]
            sidecar = {"schema_version": 1, "exam": EXAM, "items": [
                {"question_key": EXAM + "-q022",
                 "flags": ["answer_count_mismatch"],
                 "flag_reason": "The stem says choose 2 but the key "
                                "has 0.",
                 "confidence_pct": 30, "confidence_source": "fallback",
                 "reviewer_needed": True},
                {"question_key": EXAM + "-q050",
                 "flags": ["answer_count_mismatch"],
                 "flag_reason": "The stem says choose 2 but the key "
                                "has 1.",
                 "confidence_pct": 30, "confidence_source": "fallback",
                 "reviewer_needed": True},
            ]}
            reports = _run_dir(base, site_keys, cannot, validate_held, [
                _fid(EXAM + "-q001", "exported", ["domain_unmapped"]),
                _fid(EXAM + "-q003", "exported", []),
                _fid(EXAM + "-q022", "held", []),
                _fid(EXAM + "-q042", "held", []),
                _fid(EXAM + "-q050", "held", []),
            ], sidecar)
            summary = rtp._write_public_summary(
                reports, EXAM, {}, "ok", 0, "", ready_flags=sidecar)
            self.assertEqual(summary["flagged_count"], 1)
            self.assertEqual([e["id"] for e in summary["flagged_items"]],
                             [EXAM + "-q001"])
            self.assertEqual(summary["held_count"], 3)
            self.assertEqual(
                [e["id"] for e in summary["held_items"]],
                [EXAM + "-q022", EXAM + "-q042", EXAM + "-q050"])
            q022 = [e for e in summary["held_items"]
                    if e["id"] == EXAM + "-q022"][0]
            self.assertEqual(q022["reason"], "answer_count_mismatch")
            self.assertEqual(q022["stage"], "export")
            q050 = [e for e in summary["held_items"]
                    if e["id"] == EXAM + "-q050"][0]
            self.assertEqual(q050["reason"], "held_validate_site")
            self.assertEqual(q050["stage"], "validate_site")
            # The safe reason code survives into the summary.
            self.assertEqual(q050.get("detail"),
                             [EXAM + "-q050: duplicate_question_text "
                              "at $.questions[49]"])
            self.assertEqual(summary["domain_unmapped_count"], 1)

    def test_fidelity_flagged_item_absent_from_site_file_becomes_held(self):
        # A fidelity row that says exported but whose question is
        # absent from the file (validate_site removed it after
        # fidelity was written) must not stay flagged: it becomes
        # held with its flag as the reason code.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            reports = _run_dir(
                base, [EXAM + "-q001"], [], [], [
                    _fid(EXAM + "-q001", "exported", []),
                    _fid(EXAM + "-q009", "exported",
                         ["domain_unmapped"]),
                ], None)
            summary = rtp._write_public_summary(
                reports, EXAM, {}, "ok", 0, "")
            self.assertEqual(summary["flagged_count"], 0)
            self.assertEqual(summary["held_count"], 1)
            self.assertEqual(summary["held_items"][0]["id"],
                             EXAM + "-q009")
            self.assertEqual(summary["held_items"][0]["reason"],
                             "domain_unmapped")


class MergeEarlierValidateHoldsTests(unittest.TestCase):
    """The emission revalidation keeps earlier validation holds."""

    def test_earlier_holds_merged_back_verbatim(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            _write(out_dir / "validate-site.json", {
                "exam": EXAM, "questions": 2, "pass": True,
                "failures": [], "validate_site_only_failure": False,
                "held": [{"id": EXAM + "-q201",
                          "reason": "held_validate_site",
                          "stage": "validate_site",
                          "fix_hint": "fix the question"}],
                "import_ready": None})
            _write(out_dir / "validate-site-held.json", [
                {"id": EXAM + "-q201", "reason": "held_validate_site",
                 "stage": "validate_site", "fix_hint": "fix the question"}])
            saved = [{"id": EXAM + "-q150",
                      "reason": "held_validate_site",
                      "stage": "validate_site",
                      "fix_hint": "fix the question",
                      "detail": [EXAM + "-q150: duplicate_question_text "
                                 "at $.questions[149]"]}]
            merged = rtp._merge_earlier_validate_holds(
                out_dir, saved, saved)
            self.assertEqual([e["id"] for e in merged],
                             [EXAM + "-q150", EXAM + "-q201"])
            old = [e for e in merged if e["id"] == EXAM + "-q150"][0]
            self.assertEqual(old.get("detail"),
                             [EXAM + "-q150: duplicate_question_text "
                              "at $.questions[149]"])
            report = json.loads(
                (out_dir / "validate-site.json").read_text(
                    encoding="utf-8"))
            self.assertTrue(report["pass"])
            self.assertEqual(report["failures"], [])
            self.assertEqual([e["id"] for e in report["held"]],
                             [EXAM + "-q150", EXAM + "-q201"])
            held_file = json.loads(
                (out_dir / "validate-site-held.json").read_text(
                    encoding="utf-8"))
            self.assertEqual([e["id"] for e in held_file],
                             [EXAM + "-q150", EXAM + "-q201"])

    def test_no_new_report_means_no_merge(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            saved = [{"id": EXAM + "-q150",
                      "reason": "held_validate_site",
                      "stage": "validate_site",
                      "fix_hint": "fix the question"}]
            self.assertIsNone(rtp._merge_earlier_validate_holds(
                out_dir, saved, saved))
            self.assertFalse((out_dir / "validate-site.json").is_file())


if __name__ == "__main__":
    unittest.main()
