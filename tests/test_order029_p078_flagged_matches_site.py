"""ORDER-029 item 12 follow-up (p078) regression tests: the public
summary flagged_count no longer counts validate-site-held items.

Before p078, flagged_count overstated the site file. The sidecar
names mismatch items that should ship flagged per t435u, and the
fidelity rows add shipped items, but validate_site holds some of
those items (answer key too short) and removes them from the site
file. The summary still counted them as flagged even though they
are absent from the site file. p078 moves a flagged item named by
the validate-site report back to held_items, restoring its
original held entry. Design difference, documented in
run_three_phase.py: an item held only at export (never in the
site file) stays flagged when the sidecar names it, per t436u: a
verified out-of-scope item goes to ready with a flag, not held.
So flagged_count counts items going to ready flagged, which is a
superset of the flagged items in the site file; only the
validate-site-held items are the overstatement this fix removes.

The same patch fixes the exam-block question_count: run_pipeline.py
now sets doc['exam']['question_count'] to the number of questions
left in the site file after the held questions are removed. That
half is covered end to end by
test_order029_item14_validate_site_holds.ValidateSiteHoldEndToEndTests
(the fake pipeline writes question_count 3, one question is held,
and the site file must read question_count 2).

All fixtures are synthetic; Acme Cloud, exam ACM-100, no real
exam text is used.
"""
from __future__ import annotations

import importlib.util
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RTP = ROOT / "scripts" / "run_three_phase.py"


def _load_rtp():
    spec = importlib.util.spec_from_file_location("run_three_phase", RTP)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["run_three_phase"] = mod
    spec.loader.exec_module(mod)
    return mod


RTP_MOD = _load_rtp()


def _question(key):
    return {"question_key": key, "version": 1, "type": "single_choice",
            "domain": "Acme Basics",
            "learner": {"stem": [{"type": "paragraph",
                                  "content": [{"text": "Synthetic stem."}]}],
                        "choices": [{"type": "paragraph",
                                     "content": [{"text": "First option"}]},
                                    {"type": "paragraph",
                                     "content": [{"text": "Second option"}]}]},
            "answer": {"answer_key": [0], "status": "owner_key"}}


class FlaggedMatchesSiteFileTests(unittest.TestCase):
    """A flagged item that did not ship is held, not flagged."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="p078-"))
        self.out = self.tmp / "out" / "ACM-100"
        self.reports = self.out / "phase-reports"
        (self.out / "export").mkdir(parents=True)
        self.reports.mkdir(parents=True)
        # The site file after validate_site: q001 and q003 shipped,
        # q002 held (answer key too short) and removed.
        site = {"exam": {"vendor": "Acme Cloud",
                         "certification": "Acme Cloud Associate",
                         "exam_code": "ACM-100",
                         "name": "Acme Cloud Associate",
                         "question_count": 2},
                "questions": [_question("ACM-100-q001"),
                              _question("ACM-100-q003")]}
        (self.out / "ACM-100.site-format.v2.json").write_text(
            json.dumps(site), encoding="utf-8")
        # validate-site held q002.
        (self.out / "validate-site.json").write_text(json.dumps({
            "pass": True, "questions": 2,
            "held": [{"id": "ACM-100-q002",
                      "reason": "held_validate_site",
                      "stage": "validate_site",
                      "fix_hint": "Fix the validation failure for that "
                                  "question, then rebuild",
                      "detail": ["ACM-100-q002: answer_key_too_short at "
                                 "$.questions[1].answer.answer_key"]}],
        }), encoding="utf-8")
        # Fidelity rows (written at export, before validate_site):
        # q002 flagged answer_count_mismatch, q003 domain_unmapped.
        (self.out / "export" / "fidelity.json").write_text(json.dumps({
            "items": [
                {"question_key": "ACM-100-q001", "status": "ok",
                 "flags": []},
                {"question_key": "ACM-100-q002", "status": "flagged",
                 "flags": ["answer_count_mismatch"]},
                {"question_key": "ACM-100-q003", "status": "flagged",
                 "flags": ["domain_unmapped"]},
            ]}), encoding="utf-8")
        # The ready-flags sidecar names q002 (the mismatch item)
        # and q003 (a shipped item) as flagged.
        self.sidecar = {"items": [
            {"question_key": "ACM-100-q002",
             "flags": ["answer_count_mismatch"],
             "flag_reason": "answer_count_mismatch",
             "confidence_pct": 80,
             "confidence_source": "researched_official"},
            {"question_key": "ACM-100-q003",
             "flags": ["domain_unmapped"],
             "flag_reason": "domain_unmapped",
             "confidence_pct": None,
             "confidence_source": None},
        ]}

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def _write_summary(self):
        RTP_MOD._write_public_summary(
            self.reports, "ACM-100", {}, "ok", 0, "",
            ready_flags=self.sidecar)
        return json.loads(
            (self.reports / "public-summary.json").read_text(
                encoding="utf-8"))

    def test_flagged_count_matches_the_site_file(self):
        summary = self._write_summary()
        flagged = summary["flagged_items"]
        self.assertEqual([e["id"] for e in flagged], ["ACM-100-q003"])
        self.assertEqual(summary["flagged_count"], 1)

    def test_validate_site_held_flagged_item_moves_back_to_held(self):
        summary = self._write_summary()
        held = summary["held_items"]
        self.assertEqual([e["id"] for e in held], ["ACM-100-q002"])
        self.assertEqual(held[0]["reason"], "held_validate_site")
        self.assertEqual(held[0]["stage"], "validate_site")
        self.assertEqual(summary["held_count"], 1)

    def test_shipped_flagged_item_stays_flagged(self):
        summary = self._write_summary()
        flagged = summary["flagged_items"]
        self.assertEqual(len(flagged), 1)
        self.assertEqual(flagged[0]["id"], "ACM-100-q003")
        self.assertEqual(flagged[0]["flag"], "domain_unmapped")

    def test_no_flagged_item_is_also_held(self):
        summary = self._write_summary()
        flagged_ids = {e["id"] for e in summary["flagged_items"]}
        held_ids = {e["id"] for e in summary["held_items"]}
        self.assertFalse(flagged_ids & held_ids)

    def test_validate_site_held_item_is_never_flagged(self):
        # The mismatch item q002 is in the sidecar and in the
        # fidelity rows, but validate_site held it and removed
        # it from the site file. It must not appear in
        # flagged_items at all.
        summary = self._write_summary()
        flagged_ids = {e["id"] for e in summary["flagged_items"]}
        self.assertNotIn("ACM-100-q002", flagged_ids)

    def test_export_held_item_stays_flagged_per_t436u(self):
        # Design difference, documented in run_three_phase.py:
        # an item held only at export (never in the site file)
        # stays flagged when the sidecar names it, per t436u: a
        # verified out-of-scope item goes to ready with a flag,
        # not held. Only a validate-site-held item moves back.
        # q004 is held at export (out of scope) and named by
        # the sidecar, but it is NOT in the validate-site held
        # list, so it stays flagged.
        (self.out / "export" / "cannot-convert.json").write_text(
            json.dumps([{"question_key": "ACM-100-q004",
                         "reason": "held_out_of_scope; excluded by "
                                   "the current guide",
                         "ocr_confidence": None}]), encoding="utf-8")
        self.sidecar["items"].append({
            "question_key": "ACM-100-q004",
            "flags": ["out_of_scope"],
            "flag_reason": "Topic is excluded by the current "
                           "official guide.",
            "confidence_pct": 30,
            "confidence_source": "fallback"})
        summary = self._write_summary()
        flagged_ids = {e["id"] for e in summary["flagged_items"]}
        held_ids = {e["id"] for e in summary["held_items"]}
        self.assertIn("ACM-100-q004", flagged_ids)
        self.assertNotIn("ACM-100-q004", held_ids)
        # The mismatch item q002 still moves back to held.
        self.assertIn("ACM-100-q002", held_ids)
        self.assertNotIn("ACM-100-q002", flagged_ids)


if __name__ == "__main__":
    unittest.main()
