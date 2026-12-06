#!/usr/bin/env python3
"""Invalid researched key ships flagged, not held (ORDER-028
addendum A1 Ruling 2, t436u + t416u).

An item whose researched key is invalid (per ORDER-027 item 7)
ships to ready with flag invalid_researched_key, a reason naming
the invalidity, a confidence level, and an official citation. It
is not held. It ships with the owner key (the PDF answer letter)
recorded, or with a null key and status answer_not_found when
there is no owner key; the invalid researched key is never used
and no key is ever guessed. The record pct does not apply to an
invalid key, so the confidence is the C4 pdf_only floor of 30
when no Z7 pct exists, and never 100.

Two invalid shapes are covered: a letter naming no option ("Z"
past the last choice) and a wrong-shape key (prose, "A. Attack").
A clean researched key in the same fixture ships unflagged.

All fixtures are synthetic; no real exam text, keys, receipts or
secrets. The fixture vendor is a made-up example host, not a real
vendor.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import apply_answer_keys  # noqa: E402
import write_ready_flags as wrf  # noqa: E402

EXAM = "ACM-100"
HOST = "learn.vendor-official.example"
GUIDE = "https://%s/guide-topic" % HOST


def _site_file() -> dict:
    """A synthetic site file: three questions, four options each."""
    def q(qid, choices, key):
        return {
            "question_key": EXAM + "-" + qid,
            "version": 1,
            "type": "single_choice",
            "domain": "Unassigned",
            "learner": {
                "stem": [{"type": "paragraph",
                          "content": [{"text": "Synthetic question "
                                               + qid + "?"}]}],
                "choices": [[{"type": "paragraph",
                              "content": [{"text": c}]}]
                            for c in choices],
            },
            "answer": {"answer_key": key, "status": "owner_key"},
        }

    return {
        "exam": {"vendor": "Test", "certification": EXAM,
                 "exam_code": EXAM, "name": EXAM, "question_count": 3},
        "questions": [
            q("q001", ["North", "South", "East", "West"], [0]),
            q("q002", ["Red", "Blue", "Green", "Yellow"], [1]),
            q("q003", ["One", "Two", "Three", "Four"], [0]),
        ],
    }


def _record() -> dict:
    """The answer-keys record: two invalid keys, one clean key."""
    return {
        "exam": EXAM,
        "rule": "t416u",
        "items": [
            {
                "question_key": EXAM + "-q001",
                "pdf_answer": "Z",
                "researched_answer": "Z",
                "confidence_level": "high",
                "confidence_pct": 92,
                "citation_url": GUIDE,
                "answer_status": "researched_unverified",
            },
            {
                "question_key": EXAM + "-q002",
                "pdf_answer": "B",
                "researched_answer": "A. Attack",
                "confidence_level": "medium",
                "confidence_pct": 60,
                "citation_url": "",
                "answer_status": "researched_unverified",
            },
            {
                "question_key": EXAM + "-q003",
                "pdf_answer": "A",
                "researched_answer": "C",
                "confidence_level": "high",
                "confidence_pct": 90,
                "citation_url": GUIDE,
                "answer_status": "researched_official",
            },
        ],
    }


class ApplierTests(unittest.TestCase):
    """The applier flags an invalid researched key, never guesses."""

    def test_letter_past_last_option_ships_flagged_with_citation(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            site_path = base / (EXAM + ".site-format.v2.json")
            site_path.write_text(json.dumps(_site_file(), indent=2),
                                 encoding="utf-8")
            sidecar = base / "review" / ("ready-flags-%s.json" % EXAM)
            report = apply_answer_keys.apply(
                site_path, _record(), [], None, sidecar)
            self.assertEqual(report["held_count"], 0)
            self.assertEqual(report["flagged_count"], 2)
            site = json.loads(site_path.read_text(encoding="utf-8"))
            by_key = {q["question_key"]: q for q in site["questions"]}
            # q001: "Z" names no option. The item ships with a null
            # key, never the invalid key, never a guessed key.
            a1 = by_key[EXAM + "-q001"]["answer"]
            self.assertIsNone(a1["answer_key"])
            self.assertEqual(a1["status"], "answer_not_found")
            self.assertTrue(a1["scoring_excluded"])
            self.assertTrue(a1["reviewer_needed"])
            app1 = next(e for e in report["applied"]
                        if e["question_key"] == EXAM + "-q001")
            # The owner key (the PDF answer) is recorded, not used.
            self.assertEqual(app1["pdf_answer"], "Z")
            self.assertIsNone(app1["shipped_key"])
            self.assertEqual(app1["flag"], "invalid_researched_key")
            self.assertIn("Z", app1["flag_reason"])
            self.assertEqual(app1["flag_confidence_pct"], 30)
            self.assertEqual(app1["flag_confidence_source"],
                             "c4_pdf_only")
            self.assertEqual(app1["citation_url"], GUIDE)
            # The sidecar entry carries the flag, the reason, the
            # confidence and the official citation.
            data = json.loads(sidecar.read_text(encoding="utf-8"))
            entry = next(e for e in data["items"]
                         if e["question_key"] == EXAM + "-q001")
            self.assertEqual(entry["flags"], ["invalid_researched_key"])
            self.assertIn("Z", entry["flag_reason"])
            self.assertTrue(30 <= entry["confidence_pct"] <= 97)
            self.assertEqual(entry["confidence_pct"], 30)
            self.assertEqual(entry["confidence_source"], "c4_pdf_only")
            self.assertEqual(entry["citation"], GUIDE)
            self.assertEqual(entry["answer_status"], "answer_not_found")
            self.assertTrue(entry["reviewer_needed"])
            # q003: a clean researched key ships with its key and
            # no invalid-key flag.
            a3 = by_key[EXAM + "-q003"]["answer"]
            self.assertEqual(a3["answer_key"], [2])
            self.assertEqual(a3["status"], "researched_official")
            keys = [e["question_key"] for e in data["items"]]
            self.assertNotIn(EXAM + "-q003", keys)

    def test_wrong_shape_key_ships_flagged_without_citation(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            site_path = base / (EXAM + ".site-format.v2.json")
            site_path.write_text(json.dumps(_site_file(), indent=2),
                                 encoding="utf-8")
            sidecar = base / "review" / ("ready-flags-%s.json" % EXAM)
            report = apply_answer_keys.apply(
                site_path, _record(), [], None, sidecar)
            site = json.loads(site_path.read_text(encoding="utf-8"))
            by_key = {q["question_key"]: q for q in site["questions"]}
            # q002: prose ("A. Attack") is not a clean letter list.
            a2 = by_key[EXAM + "-q002"]["answer"]
            self.assertIsNone(a2["answer_key"])
            self.assertEqual(a2["status"], "answer_not_found")
            self.assertTrue(a2["scoring_excluded"])
            self.assertTrue(a2["reviewer_needed"])
            app2 = next(e for e in report["applied"]
                        if e["question_key"] == EXAM + "-q002")
            self.assertEqual(app2["pdf_answer"], "B")
            self.assertIsNone(app2["shipped_key"])
            self.assertEqual(app2["flag"], "invalid_researched_key")
            self.assertIn("A. Attack", app2["flag_reason"])
            # No source URL in the record: the entry still ships,
            # with an empty citation, and no URL is invented.
            data = json.loads(sidecar.read_text(encoding="utf-8"))
            entry = next(e for e in data["items"]
                         if e["question_key"] == EXAM + "-q002")
            self.assertEqual(entry["flags"], ["invalid_researched_key"])
            self.assertEqual(entry.get("citation", ""), "")
            self.assertTrue(30 <= entry["confidence_pct"] <= 97)


class WriterTests(unittest.TestCase):
    """The writer flags the item in the sidecar, never holds it."""

    def test_row_is_ready_not_held(self):
        self.assertNotIn("invalid_researched_key", wrf.STAY_HELD)
        row = wrf.READY_FLAGS["invalid_researched_key"]
        self.assertEqual(row["flag"], "invalid_researched_key")
        self.assertTrue(row["reason"])
        # The key is invalid, so no researched-key pct applies:
        # C1 (z7) when one exists, then the C4 fallback.
        self.assertEqual(row["confidence"], ("z7", "fallback"))
        self.assertFalse(row["needs_key"])
        got = wrf.classify("invalid_researched_key")
        self.assertEqual(got["decision"], "ready")
        self.assertEqual(got["flag"], "invalid_researched_key")
        self.assertTrue(got["flag_reason"])
        # A Z7 pct is used when one exists, capped below 100.
        pct, source = wrf._confidence_from(
            {"z7_pct": 62}, "invalid_researched_key",
            row["confidence"])
        self.assertEqual((pct, source), (62, "z7"))
        # With no pct at all, the C4 floor applies, never 100.
        pct, source = wrf._confidence_from(
            {}, "invalid_researched_key", row["confidence"])
        self.assertEqual((pct, source), (30, "fallback"))

    def test_applier_report_becomes_a_sidecar_entry(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            site_path = base / (EXAM + ".site-format.v2.json")
            site_path.write_text(json.dumps(_site_file(), indent=2),
                                 encoding="utf-8")
            report = apply_answer_keys.apply(
                site_path, _record(), [], None, None)
            site = json.loads(site_path.read_text(encoding="utf-8"))
            sidecar = wrf.build_sidecar(
                EXAM, site=site, answer_keys_applied=report)
            by_key = {e["question_key"]: e
                      for e in sidecar["items"]}
            # Both invalid items are flagged, not held: the writer
            # reads the applier flag instead of dropping it or
            # rewriting it as answer_not_found.
            for qid, citation in (("q001", GUIDE), ("q002", "")):
                entry = by_key[EXAM + "-" + qid]
                self.assertEqual(entry["flags"],
                                 ["invalid_researched_key"])
                self.assertTrue(entry["flag_reason"])
                self.assertTrue(30 <= entry["confidence_pct"] <= 97)
                self.assertEqual(entry.get("citation", ""), citation)
                self.assertEqual(entry["answer_status"],
                                 "answer_not_found")
                self.assertTrue(entry["reviewer_needed"])
            self.assertNotIn(EXAM + "-q003", by_key)

    def test_cannot_convert_reason_becomes_a_sidecar_entry(self):
        sidecar = wrf.build_sidecar(
            EXAM,
            cannot_convert=[{"question_key": EXAM + "-q001",
                             "reason": "invalid_researched_key"}])
        self.assertEqual(len(sidecar["items"]), 1)
        entry = sidecar["items"][0]
        self.assertEqual(entry["flags"], ["invalid_researched_key"])
        self.assertTrue(entry["flag_reason"])
        self.assertTrue(30 <= entry["confidence_pct"] <= 97)
        self.assertEqual(entry.get("citation", ""), "")

    def test_writer_cli_reads_the_applier_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            site_path = base / (EXAM + ".site-format.v2.json")
            site_path.write_text(json.dumps(_site_file(), indent=2),
                                 encoding="utf-8")
            report_path = base / "answer-keys-applied.json"
            report = apply_answer_keys.apply(
                site_path, _record(), [], None, None)
            report_path.write_text(json.dumps(report, indent=2),
                                   encoding="utf-8")
            out = base / ("ready-flags-%s.json" % EXAM)
            rc = wrf.main(["--exam", EXAM, "--site-file",
                           str(site_path), "--answer-keys-applied",
                           str(report_path), "--output", str(out)])
            self.assertEqual(rc, 0)
            data = json.loads(out.read_text(encoding="utf-8"))
            by_key = {e["question_key"]: e for e in data["items"]}
            entry = by_key[EXAM + "-q001"]
            self.assertEqual(entry["flags"], ["invalid_researched_key"])
            self.assertEqual(entry["citation"], GUIDE)
            self.assertTrue(30 <= entry["confidence_pct"] <= 97)
            self.assertEqual(by_key[EXAM + "-q002"].get("citation", ""),
                             "")


if __name__ == "__main__":
    unittest.main()
