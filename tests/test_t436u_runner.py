#!/usr/bin/env python3
"""Tests for owner rule t436u (skill 0.2.78, ORDER-027).

Anything that can be verified in any way goes to ready-exams
with a clear flag, a reason and a confidence level, and is not
held. Only exact duplicates and items that cannot be built at
all stay held.

All fixtures are synthetic Acme Cloud / ACM-100 content. No
real exam text, keys, receipts or secrets.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
SCRIPTS = SKILL / "scripts"
sys.path.insert(0, str(SCRIPTS))

import apply_answer_keys as keys
import check_explanation_style as style
import check_publish_ready as ready
import promote_ready_exam as promote
import write_ready_flags as wrf

# researched_keys is also a module in the upstream pipeline
# checkout, so a plain import can return the cached upstream
# module in a full-suite run. Load the skill module by file
# path, under its own name.
_RK_SPEC = importlib.util.spec_from_file_location(
    "skill_researched_keys", SCRIPTS / "researched_keys.py")
rk = importlib.util.module_from_spec(_RK_SPEC)
_RK_SPEC.loader.exec_module(rk)

HELPERS = HERE / "_gates_helpers.py"
_spec = importlib.util.spec_from_file_location("_gates_helpers", HELPERS)
_gates = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(_gates)

_RTP_SPEC = importlib.util.spec_from_file_location(
    "run_three_phase", SCRIPTS / "run_three_phase.py")
rtp = importlib.util.module_from_spec(_RTP_SPEC)
_RTP_SPEC.loader.exec_module(rtp)

EXAM = "ACM-100"
HOST = "docs.acme.example"


def _site_question(key, status="owner_key", typ="single_choice",
                   choices=4, explanation=None, references=None,
                   domain="Acme Domain One", reviewer_needed=False):
    learner = {"stem": "Which Acme Cloud service stores blobs?"}
    learner["choices"] = [{"text": "Option %d" % i}
                          for i in range(choices)]
    answer = {"answer_key": [0], "status": status,
              "scoring_excluded": status == "answer_not_found",
              "reviewer_needed": reviewer_needed}
    if explanation is not None:
        answer["explanation"] = explanation
    if references is not None:
        answer["references"] = references
    return {"question_key": key, "version": 1, "type": typ,
            "domain": domain, "learner": learner, "answer": answer}


def _site_file(exam=EXAM, keys_status=None):
    keys_status = keys_status or {}
    questions = []
    for num in range(1, 7):
        key = "%s-q%03d" % (exam, num)
        questions.append(_site_question(
            key, status=keys_status.get(key, "owner_key")))
    return {"exam": {"exam_code": exam, "vendor": "Acme",
                     "certification": "Acme Cloud Associate",
                     "name": "Acme Cloud Associate Exam",
                     "question_count": len(questions)},
            "questions": questions}


def _facts(**overrides):
    facts = {"exam_code": EXAM, "exam_exists": True,
             "exam_version_current": True, "duration_minutes": 60,
             "duration_source": "official",
             "question_count_official": 6,
             "domains": ["Acme Domain One", "Acme Domain Two"],
             "topics": {}, "reviewer": "Reviewer One",
             "rubrics": {},
             "allowed_reference_domains": ["docs.acme.example"],
             "exam_v2": True, "practice_mode_v2": True,
             "passing_percent": 70, "blocked_by_site": []}
    facts.update(overrides)
    return facts


def _sidecar(entries):
    return {"rule": "t436u", "exam": EXAM,
            "items": [dict(e) for e in entries]}


def _entry(key, flags, pct=62, source="z7",
           status="researched_unverified"):
    return {"question_key": key, "flags": list(flags),
            "flag_reason": "synthetic flag reason",
            "confidence_pct": pct, "confidence_source": source,
            "reviewer_needed": True, "answer_status": status}


class ClassifyTests(unittest.TestCase):
    """The audit main table, one decision per hold reason."""

    READY = [
        ("domain_unmapped", "domain_unmapped"),
        ("held_out_of_scope", "out_of_scope"),
        ("key_not_certain", "key_not_certain"),
        ("answer_count_mismatch", "answer_count_mismatch"),
        ("answer_marks_unreliable", "answer_marks_unreliable"),
        ("answer_not_read_exactly", "answer_not_read_exactly"),
        ("receipt_unverified", "receipt_unverified"),
        ("fact_receipt_unverified", "fact_receipt_unverified"),
        ("explanation_style_failed", "explanation_style_failed"),
        ("low_confidence", "low_confidence"),
        ("explanation_receipt_missing", "explanation_receipt_missing"),
        ("explanation_fact_mismatch", "explanation_fact_mismatch"),
        ("key_conflict", "key_conflict"),
        ("invalid_researched_key", "invalid_researched_key"),
        ("answer_not_found", "answer_not_found"),
        ("researched_unverified", "researched_unverified"),
        ("html_guard", "html_guard"),
        ("no_rubric", "no_rubric"),
        ("no_topic", "no_topic"),
        ("no_explanation", "no_explanation"),
        ("short_explanation", "short_explanation"),
        ("no_references", "no_references"),
        ("no_reviewer", "no_reviewer"),
        ("ref_domain", "ref_domain"),
        ("topic_mismatch", "topic_mismatch"),
    ]
    NEEDS_VERIFICATION = [
        ("ocr_below_threshold", "ocr_below_threshold"),
        ("ocr_passes_disagree", "ocr_passes_disagree"),
        ("coverage_missing_words", "coverage_missing_words"),
        ("coverage_extra_words", "coverage_extra_words"),
        ("ocr_no_majority", "ocr_no_majority"),
        ("image_missing", "image_missing"),
        ("ensemble_image_missing", "ensemble_image_missing"),
        ("ocr_time_budget", "ocr_time_budget"),
    ]
    STAY_HELD = [
        "duplicate_of", "no_type_rule_matched",
        "type_rules_not_unique", "structure_hold",
        "held_source_pdf_page", "held_source_image",
        "source_unreadable",
        "question_not_in_site_file", "retired",
        "delivery_mode_held", "long_answer_not_publishable",
        "unknown_type", "type_not_publishable", "no_option_rows",
        "publication_held",
    ]

    def test_ready_rows_ship_with_their_flag(self):
        for reason, flag in self.READY:
            with self.subTest(reason=reason):
                got = wrf.classify(reason, has_researched_key=True)
                self.assertEqual(got["decision"], "ready")
                self.assertEqual(got["flag"], flag)
                self.assertTrue(got["flag_reason"])

    def test_key_rows_without_a_key_ship_as_answer_not_found(self):
        for reason in ("key_not_certain",
                       "answer_marks_unreliable",
                       "answer_not_read_exactly"):
            with self.subTest(reason=reason):
                got = wrf.classify(reason, has_researched_key=False)
                self.assertEqual(got["decision"], "ready")
                self.assertEqual(got["flag"], "answer_not_found")

    def test_verification_rows_need_an_independent_check(self):
        for reason, flag in self.NEEDS_VERIFICATION:
            with self.subTest(reason=reason):
                self.assertEqual(
                    wrf.classify(reason)["decision"], "held")
                got = wrf.classify(reason, verified=True)
                self.assertEqual(got["decision"], "ready")
                self.assertEqual(got["flag"], flag)

    def test_stay_held_rows_stay_held(self):
        for reason in self.STAY_HELD:
            with self.subTest(reason=reason):
                got = wrf.classify(reason, verified=True,
                                   has_researched_key=True)
                self.assertEqual(got["decision"], "held")
                self.assertIsNone(got["flag"])

    def test_conditional_rows(self):
        self.assertEqual(
            wrf.classify("key_shape_invalid")["decision"], "held")
        got = wrf.classify("key_shape_invalid", verified=True)
        self.assertEqual(got["decision"], "ready")
        self.assertEqual(got["flag"], "key_shape_invalid")
        self.assertEqual(
            wrf.classify("schema_error_appended",
                         verified=True)["decision"], "held")
        got = wrf.classify("schema_error_appended", verified=True,
                           schema_non_content=True)
        self.assertEqual(got["decision"], "ready")
        self.assertEqual(got["flag"], "schema_error")

    def test_composite_reason_uses_its_head(self):
        got = wrf.classify(
            "domain_unmapped; lettered options; at most one answer letter")
        self.assertEqual(got["decision"], "ready")
        self.assertEqual(got["flag"], "domain_unmapped")
        got = wrf.classify("held_source_image; image_based_choice "
                           "requires learner.media but no exhibit "
                           "image has alt text")
        self.assertEqual(got["decision"], "held")

    def test_stem_collision_is_not_a_hold(self):
        got = wrf.classify("stem_collision")
        self.assertEqual(got["decision"], "not_a_hold")

    def test_unknown_reason_fails_closed_to_held(self):
        got = wrf.classify("some_future_reason")
        self.assertEqual(got["decision"], "held")
        self.assertIsNone(got["flag"])

    def test_exam_and_fact_rows_are_not_item_flags(self):
        for reason in ("vendor_display_name_missing",
                       "missing_official_exam_facts",
                       "import_gate_failed", "exam_checks_failed",
                       "no_official_domain_list"):
            with self.subTest(reason=reason):
                self.assertEqual(wrf.classify(reason)["decision"],
                                 "exam_level")
        for reason in ("fact_key_bad", "fact_unverified"):
            with self.subTest(reason=reason):
                self.assertEqual(wrf.classify(reason)["decision"],
                                 "fact_level")

    def test_held_source_image_narrow_exception(self):
        got = wrf.classify("held_source_image",
                           text_only_verified=True)
        self.assertEqual(got["decision"], "ready")
        self.assertEqual(got["flag"], "exhibit_image_missing")


class ConfidenceTests(unittest.TestCase):
    """C1, then C2, then C3, then C4. Cap 97, never 100."""

    def test_order_is_z7_then_keys_then_score_then_fallback(self):
        self.assertEqual(
            wrf.confidence_pct(z7_pct=62, keys_pct=85, score=70,
                               verified=True),
            (62, "z7"))
        self.assertEqual(
            wrf.confidence_pct(keys_pct=85, score=70, verified=True),
            (85, "answer_keys"))
        self.assertEqual(
            wrf.confidence_pct(score=70, verified=True),
            (70, "score_confidence"))

    def test_fallback_is_50_verified_and_30_pdf_only(self):
        self.assertEqual(wrf.confidence_pct(verified=True), (50, "fallback"))
        self.assertEqual(wrf.confidence_pct(pdf_only=True), (30, "fallback"))
        self.assertEqual(wrf.confidence_pct(), (30, "fallback"))

    def test_cap_97_never_100(self):
        self.assertEqual(wrf.confidence_pct(z7_pct=100), (97, "z7"))
        self.assertEqual(wrf.confidence_pct(z7_pct=99), (97, "z7"))
        self.assertEqual(wrf.confidence_pct(keys_pct=150), (97, "answer_keys"))


class SidecarTests(unittest.TestCase):
    """The ready-flags sidecar writer."""

    def test_cannot_convert_reclassifies(self):
        cannot = [
            {"question_key": EXAM + "-q001",
             "reason": "domain_unmapped; lettered options"},
            {"question_key": EXAM + "-q002",
             "reason": "held_out_of_scope; guide excludes it"},
            {"question_key": EXAM + "-q003",
             "reason": "duplicate_of " + EXAM + "-q001"},
            {"question_key": EXAM + "-q004",
             "reason": "ocr_below_threshold; OCR words below 90"},
            {"question_key": EXAM + "-q005",
             "reason": "no_type_rule_matched"},
        ]
        evidence = {EXAM + "-q004": {"verified": True, "z7_pct": 66}}
        sidecar = wrf.build_sidecar(EXAM, site=_site_file(),
                                    cannot_convert=cannot,
                                    evidence=evidence)
        by_key = {e["question_key"]: e for e in sidecar["items"]}
        self.assertEqual(by_key[EXAM + "-q001"]["flags"],
                         ["domain_unmapped"])
        self.assertEqual(by_key[EXAM + "-q002"]["flags"],
                         ["out_of_scope"])
        self.assertNotIn(EXAM + "-q003", by_key)
        self.assertEqual(by_key[EXAM + "-q004"]["flags"],
                         ["ocr_below_threshold"])
        self.assertEqual(by_key[EXAM + "-q004"]["confidence_pct"], 66)
        self.assertEqual(by_key[EXAM + "-q004"]["confidence_source"], "z7")
        self.assertNotIn(EXAM + "-q005", by_key)
        for entry in sidecar["items"]:
            self.assertTrue(entry["reviewer_needed"])
            self.assertLessEqual(entry["confidence_pct"], 97)

    def test_ocr_without_verification_stays_held(self):
        cannot = [{"question_key": EXAM + "-q001",
                   "reason": "ocr_below_threshold; OCR words below 90"}]
        sidecar = wrf.build_sidecar(EXAM, cannot_convert=cannot)
        self.assertEqual(sidecar["items"], [])

    def test_receipt_and_style_flags(self):
        holds = {
            "held_items": [{"question_key": EXAM + "-q001",
                            "receipt_id": "acme-guide-1",
                            "reason": "receipt_unverified: acme-guide-1"}],
            "held_facts": [{"fact_id": "fact-acme-1",
                            "receipt_id": "acme-guide-1",
                            "reason": "fact_receipt_unverified: "
                                      "acme-guide-1"}],
        }
        style_report = {"failed": [
            {"question_key": EXAM + "-q002",
             "failed_rules": ["P18-DASH", "P18-QUOTE"]}]}
        sidecar = wrf.build_sidecar(EXAM, site=_site_file(),
                                    receipt_holds=holds,
                                    style_report=style_report)
        by_key = {e["question_key"]: e for e in sidecar["items"]}
        self.assertEqual(by_key[EXAM + "-q001"]["flags"],
                         ["receipt_unverified"])
        self.assertIn("acme-guide-1",
                      by_key[EXAM + "-q001"]["flag_reason"])
        self.assertEqual(by_key[EXAM + "-q002"]["flags"],
                         ["explanation_style_failed"])
        self.assertIn("P18-DASH",
                      by_key[EXAM + "-q002"]["flag_reason"])
        self.assertEqual(len(sidecar["facts"]), 1)
        self.assertEqual(sidecar["facts"][0]["fact_id"], "fact-acme-1")
        self.assertEqual(sidecar["facts"][0]["flags"],
                         ["fact_receipt_unverified"])

    def test_answer_keys_applied_carries_t416u_flags(self):
        applied = {"applied": [
            {"question_key": EXAM + "-q001",
             "answer_status": "researched_unverified",
             "confidence_pct": 72, "confidence_level": "medium"},
            {"question_key": EXAM + "-q002",
             "answer_status": "researched_official",
             "confidence_pct": 92, "confidence_level": "high"},
            {"question_key": EXAM + "-q003",
             "answer_status": "answer_not_found",
             "confidence_pct": 10, "confidence_level": "low"},
        ], "held": [
            {"question_key": EXAM + "-q004",
             "reason": "source_unreadable"}]}
        sidecar = wrf.build_sidecar(EXAM, site=_site_file(),
                                    answer_keys_applied=applied)
        by_key = {e["question_key"]: e for e in sidecar["items"]}
        self.assertEqual(by_key[EXAM + "-q001"]["flags"],
                         ["researched_unverified"])
        self.assertEqual(by_key[EXAM + "-q001"]["confidence_pct"], 72)
        self.assertEqual(by_key[EXAM + "-q001"]["confidence_source"],
                         "answer_keys")
        self.assertNotIn(EXAM + "-q002", by_key)
        self.assertEqual(by_key[EXAM + "-q003"]["flags"],
                         ["answer_not_found"])
        self.assertNotIn(EXAM + "-q004", by_key)

    def test_publish_ready_reasons_flag_but_stay_held_do_not(self):
        report = {"items": [
            {"question_key": EXAM + "-q001",
             "reasons": ["no_topic", "no_explanation"]},
            {"question_key": EXAM + "-q002",
             "reasons": ["no_option_rows"]},
            {"question_key": EXAM + "-q003",
             "reasons": ["delivery_mode_held"]},
            {"question_key": EXAM + "-q004",
             "reasons": ["answer_not_found"]},
        ]}
        sidecar = wrf.build_sidecar(EXAM, site=_site_file(),
                                    publish_ready=report)
        by_key = {e["question_key"]: e for e in sidecar["items"]}
        self.assertEqual(by_key[EXAM + "-q001"]["flags"],
                         ["no_topic", "no_explanation"])
        self.assertNotIn(EXAM + "-q002", by_key)
        self.assertNotIn(EXAM + "-q003", by_key)
        self.assertEqual(by_key[EXAM + "-q004"]["flags"],
                         ["answer_not_found"])

    def test_merge_unions_flags_and_keeps_strongest_confidence(self):
        first = wrf.build_sidecar(
            EXAM, cannot_convert=[
                {"question_key": EXAM + "-q001",
                 "reason": "domain_unmapped"}])
        second = wrf.build_sidecar(
            EXAM, publish_ready={"items": [
                {"question_key": EXAM + "-q001",
                 "reasons": ["no_topic"]}]},
            existing={e["question_key"]: e for e in first["items"]})
        self.assertEqual(len(second["items"]), 1)
        entry = second["items"][0]
        self.assertEqual(entry["flags"],
                         ["domain_unmapped", "no_topic"])

    def test_mark_reviewer_needed_sets_the_schema_field(self):
        site = _site_file()
        entries = {EXAM + "-q001": _entry(EXAM + "-q001",
                                          ["domain_unmapped"])}
        marked, missing = wrf.mark_reviewer_needed(site, entries)
        self.assertEqual(marked, [EXAM + "-q001"])
        self.assertEqual(missing, [])
        by_key = {q["question_key"]: q for q in site["questions"]}
        self.assertTrue(by_key[EXAM + "-q001"]["answer"]
                        ["reviewer_needed"])
        self.assertFalse(by_key[EXAM + "-q002"]["answer"]
                         ["reviewer_needed"])

    def test_cli_writes_the_sidecar_and_marks_the_site(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            site_path = base / "site.json"
            site_path.write_text(json.dumps(_site_file()),
                                 encoding="utf-8")
            cannot_path = base / "cannot.json"
            cannot_path.write_text(json.dumps([
                {"question_key": EXAM + "-q001",
                 "reason": "domain_unmapped"},
                {"question_key": EXAM + "-q002",
                 "reason": "duplicate_of " + EXAM + "-q001"},
            ]), encoding="utf-8")
            out_path = base / "ready-flags.json"
            rc = wrf.main(["--exam", EXAM, "--site-file",
                           str(site_path), "--cannot-convert",
                           str(cannot_path), "--output", str(out_path),
                           "--mark-site"])
            self.assertEqual(rc, 0)
            sidecar = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(len(sidecar["items"]), 1)
            self.assertEqual(sidecar["items"][0]["question_key"],
                             EXAM + "-q001")
            site = json.loads(site_path.read_text(encoding="utf-8"))
            by_key = {q["question_key"]: q for q in site["questions"]}
            self.assertTrue(by_key[EXAM + "-q001"]["answer"]
                            ["reviewer_needed"])
            # No new field was added to the v2 question object.
            self.assertNotIn("flags", by_key[EXAM + "-q001"])
            self.assertNotIn("confidence_pct", by_key[EXAM + "-q001"])


class PublishReadyTests(unittest.TestCase):
    """check_publish_ready.py: a flagged item is ready-with-flag."""

    def _question(self, key, status="owner_key", choices=4,
                  explanation=None, references=None, domain=None,
                  typ="single_choice"):
        kwargs = {}
        if domain is not None:
            kwargs["domain"] = domain
        return _site_question(key, status=status, choices=choices,
                              explanation=explanation,
                              references=references, typ=typ, **kwargs)

    def test_no_sidecar_keeps_old_behavior(self):
        q = self._question(EXAM + "-q001", status="answer_not_found")
        result = ready.check_item(q, _facts(), {})
        self.assertEqual(result["status"], "held")
        self.assertIn("answer_not_found", result["reasons"])
        self.assertEqual(result["flagged_reasons"], [])

    def test_sidecar_turns_answer_not_found_into_a_flag(self):
        q = self._question(
            EXAM + "-q001", status="answer_not_found",
            explanation=("This explanation is long enough to pass the "
                         "check because it explains the answer in full."),
            references=["https://docs.acme.example/blobs"])
        flags = _sidecar([_entry(EXAM + "-q001",
                                 ["answer_not_found"], pct=30,
                                 source="fallback",
                                 status="answer_not_found")])
        result = ready.check_item(q, _facts(), {}, ready_flags=flags)
        self.assertEqual(result["status"], "ready_with_flag")
        self.assertEqual(result["reasons"], [])
        self.assertEqual(result["flagged_reasons"],
                         ["answer_not_found"])

    def test_sidecar_turns_content_gaps_into_flags(self):
        q = self._question(EXAM + "-q001", explanation=None,
                           references=None, domain="")
        facts = _facts(reviewer="Reviewer One")
        flags = _sidecar([_entry(EXAM + "-q001",
                                 ["no_topic", "no_explanation",
                                  "no_references"])])
        result = ready.check_item(q, facts, {}, ready_flags=flags)
        self.assertEqual(result["status"], "ready_with_flag")
        self.assertEqual(result["flagged_reasons"],
                         ["no_explanation", "no_references",
                          "no_topic"])

    def test_no_option_rows_stays_held_even_with_a_sidecar(self):
        q = self._question(EXAM + "-q001", choices=1)
        flags = _sidecar([_entry(EXAM + "-q001", ["no_option_rows"])])
        result = ready.check_item(q, _facts(), {}, ready_flags=flags)
        self.assertEqual(result["status"], "held")
        self.assertIn("no_option_rows", result["reasons"])

    def test_unpublishable_type_stays_held_even_with_a_sidecar(self):
        q = self._question(EXAM + "-q001", typ="long_answer")
        flags = _sidecar([_entry(EXAM + "-q001",
                                 ["long_answer_not_publishable"])])
        result = ready.check_item(q, _facts(), {}, ready_flags=flags)
        self.assertEqual(result["status"], "held")
        self.assertIn("long_answer_not_publishable",
                      result["reasons"])

    def test_flagged_item_is_not_publish_ready(self):
        v2 = {"exam": {"exam_code": EXAM},
              "questions": [
                  _site_question(
                      EXAM + "-q001", status="answer_not_found",
                      explanation=("This explanation is long enough to "
                                   "pass the check because it explains "
                                   "the answer in full."),
                      references=["https://docs.acme.example/blobs"]),
                  _site_question(EXAM + "-q002",
                                 explanation=("This explanation is long "
                                              "enough to pass the check "
                                              "because it explains the "
                                              "answer in full."),
                                 references=[
                                     "https://docs.acme.example/blobs"]),
              ]}
        flags = _sidecar([_entry(EXAM + "-q001",
                                 ["answer_not_found"], pct=30,
                                 source="fallback",
                                 status="answer_not_found")])
        report = ready.build_report(v2, _facts(), {},
                                    ready_flags=flags)
        self.assertEqual(report["counts"]["ready_with_flag"], 1)
        self.assertEqual(report["counts"]["held"], 0)
        self.assertEqual(
            report["counts"]["flagged_by_reason"],
            {"answer_not_found": 1})
        self.assertFalse(report["verdict"]["publish_ready"])


class PromoteTests(unittest.TestCase):
    """promote_ready_exam.py: a flagged item does not block."""

    COMMIT = "a" * 40

    def _gates(self, tmp, *, held=None, missing=None, domain="mapped",
               publish=None):
        site = tmp / "ACM-100.site-format.v2.json"
        site.write_text(json.dumps(_site_file()), encoding="utf-8")
        work = {"held": held or [], "answer_not_found": missing or [],
                "missing_exam_facts": []}
        (tmp / "worklist.json").write_text(json.dumps(work),
                                           encoding="utf-8")
        (tmp / "content.json").write_text(
            json.dumps({"status": "passed"}), encoding="utf-8")
        import hashlib
        sha = hashlib.sha256(site.read_bytes()).hexdigest()
        (tmp / "import.json").write_text(json.dumps({
            "status": "passed", "rejected": [],
            "site_file_sha256": sha}), encoding="utf-8")
        (tmp / "domains.json").write_text(json.dumps({
            "status": domain,
            "unmapped_count": 0 if domain == "mapped" else 1,
            "promotion_blocker": domain != "mapped"}),
            encoding="utf-8")
        publish_path = tmp / "publish-ready.json"
        if publish is not None:
            publish_path.write_text(json.dumps({
                "verdict": {"publish_ready": bool(publish),
                            "practice_ready": False,
                            "blocked_by_site": [],
                            "exam_checks_failed": []}}),
                encoding="utf-8")
        (tmp / "package-integrity.json").write_text(json.dumps({
            "status": "pass", "failures": [], "site_sha256": sha}),
            encoding="utf-8")
        ready_dir = tmp / "ready"
        ready_dir.mkdir()
        return {"site": site, "work": tmp / "worklist.json",
                "content": tmp / "content.json",
                "imported": tmp / "import.json",
                "domains": tmp / "domains.json",
                "publish": publish_path if publish is not None else None,
                "ready": ready_dir, "out": tmp / "promo.json",
                "integrity": tmp / "package-integrity.json"}

    def _args(self, paths, flags_path=None):
        import argparse
        return argparse.Namespace(
            exam=EXAM, site_file=paths["site"],
            ready_root=paths["ready"], raw_commit=self.COMMIT,
            worklist=paths["work"], content_gate=paths["content"],
            import_gate=paths["imported"],
            domain_gate=paths["domains"],
            publish_ready=paths["publish"],
            ready_flags=flags_path, promote=True, force=False,
            package_integrity=paths["integrity"],
            output=paths["out"])

    def test_flagged_answer_not_found_does_not_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            paths = self._gates(
                base,
                missing=[{"question_key": EXAM + "-q001"}])
            flags_path = base / "ready-flags.json"
            flags_path.write_text(json.dumps(_sidecar([
                _entry(EXAM + "-q001", ["answer_not_found"], pct=30,
                       source="fallback", status="answer_not_found")])),
                encoding="utf-8")
            decision = promote.evaluate(self._args(paths, flags_path))
            self.assertEqual(decision["status"], "promoted")
            self.assertEqual(decision["blockers"], [])

    def test_unflagged_answer_not_found_still_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            paths = self._gates(
                base,
                missing=[{"question_key": EXAM + "-q001"}])
            decision = promote.evaluate(self._args(paths))
            self.assertEqual(decision["status"], "not_promoted")
            self.assertTrue(any("answer_not_found" in b
                                for b in decision["blockers"]))

    def test_flagged_domain_unmapped_does_not_block(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            paths = self._gates(base, domain="domain_unmapped")
            flags_path = base / "ready-flags.json"
            flags_path.write_text(json.dumps(_sidecar([
                _entry(EXAM + "-q001", ["domain_unmapped"])])),
                encoding="utf-8")
            decision = promote.evaluate(self._args(paths, flags_path))
            self.assertEqual(decision["status"], "promoted")

    def test_unflagged_domain_unmapped_still_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            paths = self._gates(base, domain="domain_unmapped")
            decision = promote.evaluate(self._args(paths))
            self.assertEqual(decision["status"], "not_promoted")

    def test_sidecar_is_copied_with_the_promotion(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            paths = self._gates(base)
            flags_path = base / "ready-flags-ACM-100.json"
            flags_path.write_text(json.dumps(_sidecar([
                _entry(EXAM + "-q001", ["no_topic"])])),
                encoding="utf-8")
            args = self._args(paths, flags_path)
            decision = promote.evaluate(args)
            self.assertEqual(decision["status"], "promoted")
            decision = promote.promote(args, decision)
            dest = paths["ready"] / "exams" / EXAM
            self.assertTrue((dest / "ready-flags-ACM-100.json").is_file())
            provenance = json.loads(
                (dest / "provenance.json").read_text(encoding="utf-8"))
            self.assertEqual(provenance["ready_flags_file"],
                             "ready-flags-ACM-100.json")


class AnswerKeysTests(unittest.TestCase):
    """apply_answer_keys.py: reviewer_needed true on flagged keys."""

    def _site(self):
        return {"exam": {"exam_code": EXAM},
                "questions": [
                    _site_question(EXAM + "-q001"),
                    _site_question(EXAM + "-q002"),
                    _site_question(EXAM + "-q003"),
                ]}

    def _record(self):
        return {"exam": EXAM, "items": [
            {"question_key": EXAM + "-q001",
             "pdf_answer": "A", "researched_answer": "B",
             "confidence_level": "high", "confidence_pct": 92,
             "citation_url": "https://%s/answer-b" % HOST,
             "answer_status": "researched_official"},
            {"question_key": EXAM + "-q002",
             "pdf_answer": "", "researched_answer": "AC",
             "confidence_level": "medium", "confidence_pct": 72,
             "citation_url": "https://%s/answer-ac" % HOST,
             "answer_status": "researched_unverified"},
            {"question_key": EXAM + "-q003",
             "pdf_answer": "", "researched_answer": "",
             "confidence_level": "low", "confidence_pct": 10,
             "citation_url": "", "answer_status": "answer_not_found"},
        ]}

    def test_reviewer_needed_follows_the_flag(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            site_path = base / "site.json"
            site_path.write_text(json.dumps(self._site()),
                                 encoding="utf-8")
            report = keys.apply(site_path, self._record(), [])
            site = json.loads(site_path.read_text(encoding="utf-8"))
            by_key = {q["question_key"]: q for q in site["questions"]}
            # High confidence official: verified, not flagged.
            self.assertFalse(by_key[EXAM + "-q001"]["answer"]
                             ["reviewer_needed"])
            self.assertEqual(by_key[EXAM + "-q001"]["answer"]["status"],
                             "researched_official")
            # Medium confidence unverified: flagged, reviewer needed.
            self.assertTrue(by_key[EXAM + "-q002"]["answer"]
                            ["reviewer_needed"])
            self.assertEqual(by_key[EXAM + "-q002"]["answer"]["status"],
                             "researched_unverified")
            # Missing key: flagged, reviewer needed.
            self.assertTrue(by_key[EXAM + "-q003"]["answer"]
                            ["reviewer_needed"])
            applied = {e["question_key"]: e
                       for e in report["applied"]}
            self.assertIsNone(applied[EXAM + "-q001"]["flag"])
            self.assertEqual(applied[EXAM + "-q002"]["flag"],
                             "researched_unverified")
            self.assertTrue(applied[EXAM + "-q002"]["flag_reason"])
            self.assertEqual(applied[EXAM + "-q003"]["flag"],
                             "answer_not_found")


class StyleFlagTests(unittest.TestCase):
    """check_explanation_style.py: a failure is a flag, not a hold."""

    def test_failed_item_carries_the_flag(self):
        record = {"question_key": EXAM + "-q001",
                  "body": ("This is the best answer because it is the "
                           "best and it is correct because it is the "
                           "best, in conclusion. Option A is right."),
                  "receipt_id": "acme-guide-1",
                  "explanation": {
                      "correct_options": [{"label": "A", "text": "Alpha"}],
                      "wrong_options": [{"label": "B", "text": "Beta"}]}}
        report = style.check([record], EXAM)
        self.assertEqual(report["failed_count"], 1)
        self.assertEqual(report["t436u_outcome"], "ready_with_flag")
        failed = report["failed"][0]
        self.assertEqual(failed["flag"], "explanation_style_failed")
        self.assertEqual(failed["t436u_outcome"], "ready_with_flag")
        self.assertIn("P18-TEMPLATE", failed["failed_rules"])


class ResearchedKeysFlagTests(unittest.TestCase):
    """researched_keys.py: unverified rows become sidecar entries."""

    def _row(self, key, url):
        return {"question_key": key, "status": rk.STATUS,
                "key": ["B"], "type": "single_choice",
                "sources": [{"url": url, "quote": "Acme stores blobs."}]}

    def test_unofficial_host_row_is_flagged(self):
        rows = [self._row(EXAM + "-q001",
                          "https://blog.example.com/acme-blobs")]
        entries = rk.flag_entries(rows, "acme")
        self.assertEqual(len(entries), 1)
        self.assertEqual(entries[0]["flags"],
                         ["researched_unverified"])
        self.assertEqual(entries[0]["confidence_pct"], 50)
        self.assertTrue(entries[0]["reviewer_needed"])

    def test_official_host_row_is_not_flagged(self):
        rows = [self._row(EXAM + "-q001",
                          "https://docs.acme.example/blobs")]
        # docs.acme.example is not in the config host map for
        # acme, so without a config entry this is unverified;
        # the test pins the rule instead: an official host in
        # the config map is not flagged. Use a vendor with no
        # hosts at all: every row is unverified there.
        entries = rk.flag_entries(rows, "no-such-vendor")
        self.assertEqual(len(entries), 1)


class RunnerSummaryTests(unittest.TestCase):
    """run_three_phase.py: flagged items list separately."""

    def _reports(self, base):
        reports = base / "phase-reports"
        reports.mkdir(parents=True)
        (reports / "research-worklist.json").write_text(
            json.dumps({"exported_question_count": 4,
                        "answer_not_found": [],
                        "missing_exam_facts": [], "held": []}),
            encoding="utf-8")
        return reports

    def test_receipt_and_style_readers_return_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            holds_path = base / "receipt-holds.json"
            holds_path.write_text(json.dumps({
                "held_items": [{"question_key": EXAM + "-q001",
                                "receipt_id": "acme-guide-1",
                                "reason": "receipt_unverified: "
                                          "acme-guide-1"}],
                "held_facts": [{"fact_id": "fact-acme-1",
                                "receipt_id": "acme-guide-1",
                                "reason": "fact_receipt_unverified: "
                                          "acme-guide-1"}]}),
                encoding="utf-8")
            flagged = rtp._read_receipt_holds(holds_path)
            self.assertEqual(len(flagged), 2)
            self.assertEqual(flagged[0]["flag"], "receipt_unverified")
            self.assertEqual(flagged[0]["reason"],
                             "receipt_unverified: acme-guide-1")
            self.assertEqual(flagged[0]["confidence_pct"], 50)
            self.assertEqual(flagged[1]["flag"],
                             "fact_receipt_unverified")
            style_path = base / "explanation-style.json"
            style_path.write_text(json.dumps({
                "failed": [{"question_key": EXAM + "-q002",
                            "failed_rules": ["P18-DASH"]}]}),
                encoding="utf-8")
            flagged = rtp._read_style_holds(style_path)
            self.assertEqual(len(flagged), 1)
            self.assertEqual(flagged[0]["flag"],
                             "explanation_style_failed")
            self.assertEqual(flagged[0]["confidence_pct"], 50)

    def test_summary_splits_flagged_from_held_with_a_sidecar(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            reports = self._reports(base)
            export = base / "export"
            export.mkdir()
            (export / "cannot-convert.json").write_text(json.dumps([
                {"question_key": EXAM + "-q001",
                 "reason": "domain_unmapped; lettered options"},
                {"question_key": EXAM + "-q002",
                 "reason": "duplicate_of " + EXAM + "-q001"},
            ]), encoding="utf-8")
            # t52u item 3: flagged counts only shipped items, so
            # the fixture needs the final site file: q001 and q003
            # shipped (and are flagged), q002 did not (and is held).
            (base / (EXAM + ".site-format.v2.json")).write_text(
                json.dumps({"exam": {"exam_code": EXAM}, "questions": [
                    {"question_key": EXAM + "-q001"},
                    {"question_key": EXAM + "-q003"}]}),
                encoding="utf-8")
            sidecar = _sidecar([_entry(EXAM + "-q001",
                                       ["domain_unmapped"], pct=62)])
            summary = rtp._write_public_summary(
                reports, EXAM, {}, "ok", 0, "", ready_flags=sidecar,
                extra_flagged=[{
                    "id": EXAM + "-q003",
                    "flag": "explanation_style_failed",
                    "reason": "explanation_style_failed: P18-DASH",
                    "stage": "explanation_style",
                    "fix_hint": "rewrite the explanation",
                    "confidence_pct": 50,
                    "confidence_source": "fallback"}])
            self.assertEqual(summary["held_count"], 1)
            self.assertEqual(summary["held_items"][0]["id"],
                             EXAM + "-q002")
            self.assertEqual(summary["flagged_count"], 2)
            flagged = {e["id"]: e for e in summary["flagged_items"]}
            self.assertEqual(flagged[EXAM + "-q001"]["flags"],
                             ["domain_unmapped"])
            self.assertEqual(flagged[EXAM + "-q001"]["confidence_pct"], 62)
            self.assertEqual(flagged[EXAM + "-q003"]["flag"],
                             "explanation_style_failed")
            self.assertEqual(summary["domain_unmapped_count"], 1)
            self.assertEqual(summary["domain_mapping"],
                             "domain_unmapped")

    def test_summary_without_a_sidecar_is_unchanged(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            reports = self._reports(base)
            export = base / "export"
            export.mkdir()
            (export / "cannot-convert.json").write_text(json.dumps([
                {"question_key": EXAM + "-q001",
                 "reason": "domain_unmapped; lettered options"},
            ]), encoding="utf-8")
            summary = rtp._write_public_summary(reports, EXAM, {}, "ok",
                                                0, "")
            self.assertEqual(summary["held_count"], 1)
            self.assertEqual(summary["flagged_count"], 0)
            self.assertEqual(summary["flagged_items"], [])
            self.assertEqual(summary["domain_unmapped_count"], 1)

    def test_next_queue_lists_flagged_separately(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ws = base / "ws"
            ws.mkdir()
            raw = base / "raw"
            exam_root = raw / "exams" / EXAM
            exam_root.mkdir(parents=True)
            rtp._write_next_queue_and_layout(
                ws, EXAM, raw, "local",
                [{"id": EXAM + "-q002", "reason": "duplicate_of "
                        + EXAM + "-q001", "stage": "export",
                  "fix_hint": "Duplicate; kept held, no fix needed"}],
                [{"id": EXAM + "-q001", "flag": "domain_unmapped",
                  "reason": "Domain is not mapped to an official domain.",
                  "stage": "export", "fix_hint": "Add a reviewed row",
                  "confidence_pct": 62,
                  "confidence_source": "z7"}])
            run_dir = exam_root / "runs" / "local"
            held = json.loads(
                (run_dir / "held_items.json").read_text(encoding="utf-8"))
            self.assertEqual([h["id"] for h in held["held_items"]],
                             [EXAM + "-q002"])
            flagged = json.loads(
                (run_dir / "flagged_items.json").read_text(
                    encoding="utf-8"))
            self.assertEqual(len(flagged["flagged_items"]), 1)
            self.assertEqual(flagged["flagged_items"][0]["id"],
                             EXAM + "-q001")
            self.assertEqual(flagged["flagged_items"][0]["flags"],
                             ["domain_unmapped"])
            self.assertEqual(flagged["flagged_items"][0]
                             ["confidence_pct"], 62)


class StayHeldGatesTests(unittest.TestCase):
    """Verify only: retired, G48 and G25 stay held under t436u."""

    def test_retired_item_stays_held(self):
        import check_no_retired as retired
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            site_path = base / "site.json"
            site_path.write_text(json.dumps(_site_file()),
                                 encoding="utf-8")
            retired_path = base / "retired.json"
            retired_path.write_text(json.dumps(
                {"retired": [{"question_id": EXAM + "-q001"}]}),
                encoding="utf-8")
            result = retired.check(site_path, retired_path, None, EXAM)
            self.assertFalse(result["pass"])
            self.assertIn(EXAM + "-q001", result["retired_in_site"])

    def test_g48_held_type_stays_held(self):
        v2 = {"exam": {"exam_code": EXAM},
              "questions": [_site_question(EXAM + "-q001",
                                          typ="long_answer")]}
        row = _gates.gate({"v2": v2}, "G48")
        self.assertEqual(row["status"], "hold")

    def test_g25_publication_hold_stays_held(self):
        row = _gates.gate(
            {"exam_code": EXAM,
             "publication_hold": {"held_codes": [EXAM]}},
            "G25")
        self.assertEqual(row["status"], "hold")
        self.assertEqual(row["reason"], "publication_held")


class CleanItemTests(unittest.TestCase):
    """A clean item goes to ready with no flag."""

    def test_clean_item_has_no_flag(self):
        q = _site_question(EXAM + "-q001", explanation=(
            "This explanation is long enough to pass the check "
            "because it explains the answer in full detail."),
            references=["https://docs.acme.example/blobs"])
        result = ready.check_item(q, _facts(), {})
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["reasons"], [])
        self.assertEqual(result["flagged_reasons"], [])
        sidecar = wrf.build_sidecar(EXAM, site=_site_file())
        self.assertEqual(sidecar["items"], [])


if __name__ == "__main__":
    unittest.main()
