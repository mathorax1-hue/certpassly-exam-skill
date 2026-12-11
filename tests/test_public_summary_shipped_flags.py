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

    def test_cpq_q029_export_hold_returns_to_held(self):
        # t60u P2-6, CPQ run 48307435693 (exam
        # SF-SALESFORCE-INDUSTRIES-CPQ-I2G1A5U), verified from
        # the stored files: index incoming 84, exported 80, held
        # 4 (q014, q021, q029, q049); the site file has 80
        # questions and q029 is not in it; the stored summary
        # says held 3 and flagged 81 (the 80 shipped
        # domain_unmapped questions plus q029, flagged
        # ocr_below_threshold). Corrected: four summary holds
        # including q029 with its actual reason, and only the 80
        # shipped questions counted as shipped flags.
        # (IDs use the fixture exam code, as in the AP-204 test;
        # reasons and flags match the stored record.)
        held_reasons = {
            EXAM + "-q014": "OCR words below 90: Plan (79.6); "
                            "OCR overall confidence 58.7 is below 95",
            EXAM + "-q021": "key must be a single index; no text "
                            "key and no pixel marks",
            EXAM + "-q029": "OCR words below 90: ($0/month) (80.2); "
                            "OCR overall confidence 91.1 is below 95",
            EXAM + "-q049": "OCR words below 90: Viocity (31.3); "
                            "OCR overall confidence 89.1 is below 95",
        }
        held_ids = sorted(held_reasons)
        site_keys = [EXAM + "-q%03d" % n for n in range(1, 85)
                     if EXAM + "-q%03d" % n not in held_ids]
        self.assertEqual(len(site_keys), 80)
        cannot = [{"question_key": k, "reason": v}
                  for k, v in held_reasons.items()]
        sidecar_items = [
            {"question_key": k, "flags": ["domain_unmapped"],
             "flag_reason": "No official domain list for this exam.",
             "confidence_pct": 30, "confidence_source": "fallback",
             "reviewer_needed": False}
            for k in site_keys]
        sidecar_items.append(
            {"question_key": EXAM + "-q029",
             "flags": ["ocr_below_threshold"],
             "flag_reason": "OCR confidence is below the fidelity "
                            "bar. The text was confirmed by a second "
                            "read that agrees.",
             "confidence_pct": 88,
             "confidence_source": "second_read_agree",
             "reviewer_needed": True})
        sidecar = {"schema_version": 1, "exam": EXAM,
                   "items": sidecar_items}
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            reports = _run_dir(
                base, site_keys, cannot, [],
                [_fid(k, "exported", ["domain_unmapped"])
                 for k in site_keys]
                + [_fid(k, "held", []) for k in held_ids],
                sidecar)
            summary = rtp._write_public_summary(
                reports, EXAM, {}, "ok", 0, "", ready_flags=sidecar)
            self.assertEqual(summary["held_count"], 4)
            self.assertEqual([e["id"] for e in summary["held_items"]],
                             held_ids)
            q029 = [e for e in summary["held_items"]
                    if e["id"] == EXAM + "-q029"][0]
            self.assertEqual(q029["reason"], "ocr_low")
            self.assertEqual(q029["stage"], "export")
            self.assertEqual(summary["flagged_count"], 80)
            self.assertEqual([e["id"] for e in summary["flagged_items"]],
                             site_keys)

    def test_cissp_q004_shipped_flag_stays_flagged(self):
        # t60u P2-6, CISSP run 47709058619: q004 is exported and
        # flagged domain_unmapped, and it is in the site file, so
        # it stays flagged and is never moved to held. The 38
        # indexed holds (shrunk here to two) stay held. This is
        # the other direction of the intersection: shipped flagged
        # items stay flagged.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            site_keys = [EXAM + "-q001", EXAM + "-q004"]
            cannot = [
                {"question_key": EXAM + "-q110",
                 "reason": "cannot_convert: no type rule matched"},
                {"question_key": EXAM + "-q1166",
                 "reason": "duplicate_of " + EXAM + "-q110"},
            ]
            sidecar = {"schema_version": 1, "exam": EXAM, "items": [
                {"question_key": EXAM + "-q004",
                 "flags": ["domain_unmapped"],
                 "flag_reason": "No domains file exists for this exam.",
                 "confidence_pct": 30, "confidence_source": "fallback",
                 "reviewer_needed": False},
            ]}
            reports = _run_dir(
                base, site_keys, cannot, [], [
                    _fid(EXAM + "-q001", "exported", []),
                    _fid(EXAM + "-q004", "exported",
                         ["domain_unmapped"]),
                    _fid(EXAM + "-q110", "held", []),
                    _fid(EXAM + "-q1166", "held", []),
                ], sidecar)
            summary = rtp._write_public_summary(
                reports, EXAM, {}, "ok", 0, "", ready_flags=sidecar)
            self.assertEqual(summary["flagged_count"], 1)
            self.assertEqual([e["id"] for e in summary["flagged_items"]],
                             [EXAM + "-q004"])
            self.assertEqual(summary["held_count"], 2)
            self.assertEqual([e["id"] for e in summary["held_items"]],
                             [EXAM + "-q110", EXAM + "-q1166"])

    def test_suffix_collision_held_flagged_item_returns_to_held(self):
        # t69u B05: the old intersection kept any flagged item
        # whose bare suffix matched a shipped id. "TEST-SHIP-q004"
        # ships, but "TEST-SHIP-ALT-q004" is a different question,
        # held at export and named by the sidecar. The suffix
        # "q004" matches, so the old code kept the held question
        # flagged; the fix compares exact ids, so it moves back
        # to held with its original held entry.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            sidecar = {"schema_version": 1, "exam": EXAM, "items": [
                {"question_key": EXAM + "-ALT-q004",
                 "flags": ["domain_unmapped"],
                 "flag_reason": "No domains file exists for this exam.",
                 "confidence_pct": 30, "confidence_source": "fallback",
                 "reviewer_needed": False},
            ]}
            reports = _run_dir(
                base, [EXAM + "-q004"], [
                    {"question_key": EXAM + "-ALT-q004",
                     "reason": "duplicate_of " + EXAM + "-q003"},
                ], [], [
                    _fid(EXAM + "-q004", "exported",
                         ["domain_unmapped"]),
                    _fid(EXAM + "-ALT-q004", "held",
                         ["domain_unmapped"]),
                ], sidecar)
            summary = rtp._write_public_summary(
                reports, EXAM, {}, "ok", 0, "", ready_flags=sidecar)
            self.assertEqual(summary["flagged_count"], 1)
            self.assertEqual([e["id"] for e in summary["flagged_items"]],
                             [EXAM + "-q004"])
            self.assertEqual(summary["held_count"], 1)
            self.assertEqual([e["id"] for e in summary["held_items"]],
                             [EXAM + "-ALT-q004"])

    def test_bare_legacy_id_resolves_through_explicit_alias(self):
        # t114 CX-01: a bare legacy id resolves only through one
        # explicit alias naming the unique candidate in the full
        # trusted universe. The held bare "q004" named by the
        # sidecar is the shipped "TEST-SHIP-q004" by alias, so
        # it stays flagged. The old one-prefix inference is gone.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            sidecar = {"schema_version": 1, "exam": EXAM, "items": [
                {"question_key": "q004",
                 "flags": ["domain_unmapped"],
                 "flag_reason": "No domains file exists for this exam.",
                 "confidence_pct": 30, "confidence_source": "fallback",
                 "reviewer_needed": False},
            ]}
            reports = _run_dir(
                base, [EXAM + "-q004"], [
                    {"question_key": "q004",
                     "reason": "held: no official source"},
                ], [], [
                    _fid(EXAM + "-q004", "exported",
                         ["domain_unmapped"]),
                    _fid("q004", "held", ["domain_unmapped"]),
                ], sidecar)
            summary = rtp._write_public_summary(
                reports, EXAM, {}, "ok", 0, "", ready_flags=sidecar,
                aliases={"q004": EXAM + "-q004"})
            self.assertEqual(summary["flagged_count"], 2)
            self.assertEqual([e["id"] for e in summary["flagged_items"]],
                             [EXAM + "-q004", "q004"])
            self.assertEqual(summary["held_count"], 0)

    def _bare_single_candidate_run(self, base):
        sidecar = {"schema_version": 1, "exam": EXAM, "items": [
            {"question_key": "q004",
             "flags": ["domain_unmapped"],
             "flag_reason": "No domains file exists for this exam.",
             "confidence_pct": 30, "confidence_source": "fallback",
             "reviewer_needed": False},
        ]}
        reports = _run_dir(
            base, [EXAM + "-q004"], [
                {"question_key": "q004",
                 "reason": "held: no official source"},
            ], [], [
                _fid(EXAM + "-q004", "exported",
                     ["domain_unmapped"]),
                _fid("q004", "held", ["domain_unmapped"]),
            ], sidecar)
        return reports, sidecar

    def test_bare_single_candidate_no_alias_quarantines(self):
        # t128 canonical rule (verifier rule, now runner too):
        # a bare id with exactly one candidate in the full
        # trusted universe and no explicit alias quarantines
        # fail closed, even when the candidate shipped. It
        # moves back to held with the alias diagnostic.
        with tempfile.TemporaryDirectory() as tmp:
            reports, sidecar = self._bare_single_candidate_run(
                Path(tmp))
            summary = rtp._write_public_summary(
                reports, EXAM, {}, "ok", 0, "", ready_flags=sidecar)
            self.assertEqual(
                [e["id"] for e in summary["flagged_items"]],
                [EXAM + "-q004"])
            self.assertEqual(summary["held_count"], 1)
            held = summary["held_items"][0]
            self.assertEqual(held["id"], "q004")
            self.assertIn("ambiguous_bare_id: q004 has no explicit "
                          "alias", held.get("fix_hint") or "")

    def test_bare_single_candidate_with_alias_resolves(self):
        # The legitimate bare row is fixed at source: one
        # explicit alias naming the unique candidate resolves
        # it, and the flagged entry stays flagged.
        with tempfile.TemporaryDirectory() as tmp:
            reports, sidecar = self._bare_single_candidate_run(
                Path(tmp))
            summary = rtp._write_public_summary(
                reports, EXAM, {}, "ok", 0, "", ready_flags=sidecar,
                aliases={"q004": EXAM + "-q004"})
            self.assertEqual(summary["flagged_count"], 2)
            self.assertEqual([e["id"] for e in summary["flagged_items"]],
                             [EXAM + "-q004", "q004"])
            self.assertEqual(summary["held_count"], 0)

    def test_ambiguous_bare_id_returns_to_held(self):
        # t69u B05: a bare id is ambiguous when the site file
        # holds two different full ids with that suffix. The
        # held bare "q004" cannot be tied to one shipped
        # question, so it moves back to held instead of staying
        # flagged on a suffix match.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            sidecar = {"schema_version": 1, "exam": EXAM, "items": [
                {"question_key": "q004",
                 "flags": ["domain_unmapped"],
                 "flag_reason": "No domains file exists for this exam.",
                 "confidence_pct": 30, "confidence_source": "fallback",
                 "reviewer_needed": False},
            ]}
            reports = _run_dir(
                base, [EXAM + "-q004", EXAM + "-ALT-q004"], [
                    {"question_key": "q004",
                     "reason": "held: no official source"},
                ], [], [
                    _fid(EXAM + "-q004", "exported",
                         ["domain_unmapped"]),
                    _fid(EXAM + "-ALT-q004", "exported",
                         ["domain_unmapped"]),
                    _fid("q004", "held", ["domain_unmapped"]),
                ], sidecar)
            summary = rtp._write_public_summary(
                reports, EXAM, {}, "ok", 0, "", ready_flags=sidecar)
            self.assertEqual(summary["flagged_count"], 2)
            self.assertEqual([e["id"] for e in summary["flagged_items"]],
                             [EXAM + "-ALT-q004", EXAM + "-q004"])
            self.assertEqual(summary["held_count"], 1)
            self.assertEqual([e["id"] for e in summary["held_items"]],
                             ["q004"])

    def test_same_bare_suffix_ids_stay_distinct(self):
        # t60u P2-6: "TEST-SHIP-q004" and "TEST-SHIP-ALT-q004"
        # share the bare suffix "q004" but are different
        # questions. The summary compares full IDs, so the
        # exported flagged one stays flagged and the held one
        # stays held; neither is confused with the other.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            reports = _run_dir(
                base, [EXAM + "-q004"], [
                    {"question_key": EXAM + "-ALT-q004",
                     "reason": "duplicate_of " + EXAM + "-q003"},
                ], [], [
                    _fid(EXAM + "-q004", "exported",
                         ["domain_unmapped"]),
                    _fid(EXAM + "-ALT-q004", "held", []),
                ], None)
            summary = rtp._write_public_summary(
                reports, EXAM, {}, "ok", 0, "")
            self.assertEqual(summary["flagged_count"], 1)
            self.assertEqual([e["id"] for e in summary["flagged_items"]],
                             [EXAM + "-q004"])
            self.assertEqual(summary["held_count"], 1)
            self.assertEqual([e["id"] for e in summary["held_items"]],
                             [EXAM + "-ALT-q004"])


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

    def test_second_report_with_new_holds(self):
        # t69u B06: the re-run writes a report with a NEW hold
        # (q201) the earlier validation did not have. The earlier
        # hold (q150) is merged back, and on a shared id the
        # re-run's entry wins.
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            _write(out_dir / "validate-site.json", {
                "exam": EXAM, "questions": 2, "pass": True,
                "failures": [], "validate_site_only_failure": False,
                "held": [{"id": EXAM + "-q201",
                          "reason": "held_validate_site",
                          "stage": "validate_site",
                          "fix_hint": "fix the question"},
                         {"id": EXAM + "-q150",
                          "reason": "held_validate_site",
                          "stage": "validate_site",
                          "fix_hint": "re-run reason wins"}],
                "import_ready": None})
            _write(out_dir / "validate-site-held.json", [
                {"id": EXAM + "-q201", "reason": "held_validate_site",
                 "stage": "validate_site", "fix_hint": "fix the question"}])
            saved = [{"id": EXAM + "-q150",
                      "reason": "held_validate_site",
                      "stage": "validate_site",
                      "fix_hint": "earlier reason loses",
                      "detail": [EXAM + "-q150: duplicate_question_text "
                                 "at $.questions[149]"]}]
            merged = rtp._merge_earlier_validate_holds(
                out_dir, saved, saved)
            self.assertEqual([e["id"] for e in merged],
                             [EXAM + "-q150", EXAM + "-q201"])
            q150 = [e for e in merged
                    if e["id"] == EXAM + "-q150"][0]
            self.assertEqual(q150["fix_hint"], "re-run reason wins")
            self.assertFalse(
                (out_dir / "validate-site-revalidation-failure.json"
                 ).is_file())

    def test_no_new_report_preserves_holds_in_failure_record(self):
        # t69u B06: the re-run wrote NO report (hard failure or
        # crash after deleting the stale files). The earlier
        # holds must not vanish: their ids and reason details go
        # into a durable failure record, the held file is
        # restored, and the report is reconstructed as failed so
        # the amended export is never treated as validated.
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = Path(tmp)
            saved = [{"id": EXAM + "-q150",
                      "reason": "held_validate_site",
                      "stage": "validate_site",
                      "fix_hint": "fix the question",
                      "detail": [EXAM + "-q150: duplicate_question_text "
                                 "at $.questions[149]"]}]
            merged = rtp._merge_earlier_validate_holds(
                out_dir, saved, saved)
            self.assertEqual([e["id"] for e in merged],
                             [EXAM + "-q150"])
            record = json.loads(
                (out_dir / "validate-site-revalidation-failure.json"
                 ).read_text(encoding="utf-8"))
            self.assertEqual(record["status"], "revalidation_no_report")
            self.assertEqual(
                [e["id"] for e in record["saved_report_held"]],
                [EXAM + "-q150"])
            self.assertEqual(
                record["saved_report_held"][0].get("detail"),
                [EXAM + "-q150: duplicate_question_text "
                 "at $.questions[149]"])
            report = json.loads(
                (out_dir / "validate-site.json").read_text(
                    encoding="utf-8"))
            self.assertFalse(report["pass"])
            self.assertTrue(
                report["reconstructed_from_earlier_validation"])
            self.assertEqual([e["id"] for e in report["held"]],
                             [EXAM + "-q150"])
            held_file = json.loads(
                (out_dir / "validate-site-held.json").read_text(
                    encoding="utf-8"))
            self.assertEqual([e["id"] for e in held_file],
                             [EXAM + "-q150"])


if __name__ == "__main__":
    unittest.main()
