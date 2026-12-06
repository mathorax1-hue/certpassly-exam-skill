"""ORDER-029 item 13 (t435u): a shipped answer_count_mismatch item
carries its evidence in the ready-flags sidecar.

The 5 PLAT-ADMN-201 items (q050, q114, q161, q175, q232) ship
flagged to ready, not held. Each sidecar entry must carry the
flag, the reason with the mismatch detail, the PDF answer (the
shipped PDF key), a researched answer with confidence, and an
official citation. The researched answer, confidence and
citation come from the researched-keys overlay when a complete
row exists for the item; when no row exists the item still ships
flagged with the PDF answer and the reason, and the sidecar
records that the researched answer is absent so Track B
research can add it later. Nothing is invented: an incomplete
overlay row counts as absent, and a missing PDF key reads as "".

Item 13 extension (t435u, Track A batch 4 verification): the
fix covers EVERY answer_count_mismatch item in ANY exam, not
only PLAT-ADMN-201's 5. The same reporting gap affects
312-50V13 q077 and q207 (stem asks 2, key has 1) and BA-201
q097 (stem asks 3, key has 1). The fixtures below use two
synthetic exam codes (ACM-100 and GEN-200) and both mismatch
shapes, so the tests prove the fix is not exam-specific.

All fixtures are synthetic (Acme Cloud / ACM-100). No real exam
text, keys or holds.
"""
from __future__ import annotations

import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import write_ready_flags as wrf

_RTP_SPEC = importlib.util.spec_from_file_location(
    "run_three_phase", SCRIPTS / "run_three_phase.py")
rtp = importlib.util.module_from_spec(_RTP_SPEC)
_RTP_SPEC.loader.exec_module(rtp)

EXAM = "ACM-100"

REASON = ("answer_count_mismatch: stem asks for 2 choices "
          "but the key has 1")
CITATION = "https://learn.acme.example/guide/admin-topic"


def _site(key, answer_key, status="owner_key"):
    return {"questions": [
        {"question_key": key,
         "answer": {"answer_key": answer_key, "status": status}}]}


def _fidelity(key, reason=REASON, exam=EXAM):
    return {"exam": exam, "total": 1, "exported": 1, "held": 0,
            "items": [{"question_key": key, "status": "exported",
                       "flags": ["answer_count_mismatch"],
                       "reason": reason,
                       "type": "multiple_select"}]}


def _overlay_row(key, researched_key, confidence="High",
                 citation=CITATION, quote="The official page states "
                 "that both services store backups."):
    sources = [{"statement": 1, "url": citation, "quote": quote}]
    return {"question_key": key, "key": researched_key,
            "type": "multiple_select",
            "status": "researched, not owner-confirmed",
            "sources": sources, "confidence": confidence}


def _overlay(rows, exam=EXAM):
    return {"exam": exam, "keys": rows}


def _entries(sidecar):
    return {e["question_key"]: e for e in sidecar["items"]}


class MismatchSidecarEvidenceTests(unittest.TestCase):
    """A shipped mismatch item carries PDF and researched answers."""

    def test_researched_key_attaches_answer_confidence_citation(self):
        sidecar = wrf.build_sidecar(
            EXAM,
            site=_site(EXAM + "-q050", [1]),
            fidelity=_fidelity("q050"),
            researched_keys=_overlay(
                [_overlay_row("q050", ["B", "D"])]))
        entry = _entries(sidecar)["q050"]
        self.assertIn("answer_count_mismatch", entry["flags"])
        self.assertIn("stem asks for 2 choices but the key has 1",
                      entry["flag_reason"])
        self.assertEqual(entry["pdf_answer"], "B")
        self.assertEqual(entry["researched_answer"], "B D")
        self.assertEqual(entry["researched_confidence"], "High")
        self.assertEqual(entry["citation"], CITATION)
        self.assertIs(entry["researched_answer_absent"], False)
        self.assertTrue(entry["reviewer_needed"])

    def test_no_researched_key_still_ships_with_absence_recorded(self):
        sidecar = wrf.build_sidecar(
            EXAM,
            site=_site(EXAM + "-q050", [1]),
            fidelity=_fidelity("q050"))
        entry = _entries(sidecar)["q050"]
        self.assertEqual(entry["flags"], ["answer_count_mismatch"])
        self.assertIn("stem asks for 2 choices but the key has 1",
                      entry["flag_reason"])
        self.assertEqual(entry["pdf_answer"], "B")
        self.assertEqual(entry["researched_answer"], "")
        self.assertEqual(entry["researched_confidence"], "")
        self.assertEqual(entry["citation"], "")
        self.assertIs(entry["researched_answer_absent"], True)
        self.assertTrue(entry["reviewer_needed"])

    def test_empty_key_mismatch_ships_with_pdf_answer_absent(self):
        # ORDER-029 item 13 extension (Track A batch 6): OmniStudio
        # q066 and Platform App Builder q263 have an empty key (the
        # stem asks for 2 or 3 choices but the key has 0, no text key
        # and no pixel marks). The item still ships flagged: the PDF
        # answer reads as "" (a missing PDF key is never invented),
        # the reason names the empty key, and the absence of a
        # researched answer is recorded for Track B research.
        reason = ("answer_count_mismatch: stem asks for 3 choices "
                  "but the key has 0")
        sidecar = wrf.build_sidecar(
            EXAM,
            site=_site(EXAM + "-q066", []),
            fidelity=_fidelity("q066", reason=reason))
        entry = _entries(sidecar)["q066"]
        self.assertEqual(entry["flags"], ["answer_count_mismatch"])
        self.assertIn("stem asks for 3 choices but the key has 0",
                      entry["flag_reason"])
        self.assertEqual(entry["pdf_answer"], "")
        self.assertEqual(entry["researched_answer"], "")
        self.assertIs(entry["researched_answer_absent"], True)
        self.assertTrue(entry["reviewer_needed"])

    def test_empty_key_mismatch_with_researched_row_ships_evidence(self):
        # The same empty-key shape, with a complete overlay row:
        # the researched answer, confidence and citation land even
        # though the PDF answer is absent.
        reason = ("answer_count_mismatch: stem asks for 2 choices "
                  "but the key has 0")
        sidecar = wrf.build_sidecar(
            EXAM,
            site=_site(EXAM + "-q263", []),
            fidelity=_fidelity("q263", reason=reason),
            researched_keys=_overlay(
                [_overlay_row("q263", ["A", "C"])]))
        entry = _entries(sidecar)["q263"]
        self.assertEqual(entry["pdf_answer"], "")
        self.assertEqual(entry["researched_answer"], "A C")
        self.assertEqual(entry["researched_confidence"], "High")
        self.assertEqual(entry["citation"], CITATION)
        self.assertIs(entry["researched_answer_absent"], False)

    def test_incomplete_overlay_row_counts_as_absent(self):
        # A row with no quote is not complete, so it is skipped
        # and never guessed: the item ships with absence recorded.
        sidecar = wrf.build_sidecar(
            EXAM,
            site=_site(EXAM + "-q050", [1]),
            fidelity=_fidelity("q050"),
            researched_keys=_overlay(
                [_overlay_row("q050", ["B", "D"], quote="")]))
        entry = _entries(sidecar)["q050"]
        self.assertEqual(entry["pdf_answer"], "B")
        self.assertEqual(entry["researched_answer"], "")
        self.assertIs(entry["researched_answer_absent"], True)

    def test_pdf_answer_falls_back_to_the_bank(self):
        # No site file: the vendor bank record carries the same
        # shipped key as indexes, so the PDF answer still lands.
        bank = {"exam_code": EXAM, "questions": [
            {"question_key": "q050", "stem": "Which two services?",
             "question_type": "multiple_select",
             "answer_key": [0, 2]}]}
        sidecar = wrf.build_sidecar(
            EXAM, fidelity=_fidelity("q050"), questions=bank)
        entry = _entries(sidecar)["q050"]
        self.assertEqual(entry["pdf_answer"], "A C")
        self.assertIs(entry["researched_answer_absent"], True)

    def test_other_flags_carry_no_mismatch_fields(self):
        # The new fields belong to mismatch entries only; every
        # other flag keeps exactly the fields it already had.
        fidelity = {"exam": EXAM, "total": 1, "exported": 1,
                    "held": 0, "items": [
                        {"question_key": "q010", "status": "exported",
                         "flags": ["domain_unmapped"], "reason": "",
                         "type": "multiple_select"}]}
        sidecar = wrf.build_sidecar(
            EXAM,
            site=_site(EXAM + "-q010", [0]),
            fidelity=fidelity)
        entry = _entries(sidecar)["q010"]
        self.assertEqual(entry["flags"], ["domain_unmapped"])
        for field in ("pdf_answer", "researched_answer",
                      "researched_confidence",
                      "researched_answer_absent"):
            self.assertNotIn(field, entry)


class MismatchIsExamNeutralTests(unittest.TestCase):
    """The fix applies to any exam, not only PLAT-ADMN-201.

    Item 13 extension: 312-50V13 q077 and q207 (stem asks 2,
    key has 1) and BA-201 q097 (stem asks 3, key has 1) carry
    the same gap. These fixtures use a second synthetic exam
    code (GEN-200) and both mismatch shapes.
    """

    EXAM2 = "GEN-200"
    REASON_2_TO_1 = ("answer_count_mismatch: stem asks for 2 "
                     "choices but the key has 1")
    REASON_3_TO_1 = ("answer_count_mismatch: stem asks for 3 "
                     "choices but the key has 1")

    def test_second_exam_mismatch_ships_with_evidence(self):
        sidecar = wrf.build_sidecar(
            self.EXAM2,
            site=_site(self.EXAM2 + "-q077", [0]),
            fidelity=_fidelity("q077", self.REASON_2_TO_1,
                               exam=self.EXAM2),
            researched_keys=_overlay(
                [_overlay_row("q077", ["A", "C"],
                              confidence="Medium")],
                exam=self.EXAM2))
        entry = _entries(sidecar)["q077"]
        self.assertIn("answer_count_mismatch", entry["flags"])
        self.assertIn("stem asks for 2 choices but the key has 1",
                      entry["flag_reason"])
        self.assertEqual(entry["pdf_answer"], "A")
        self.assertEqual(entry["researched_answer"], "A C")
        self.assertEqual(entry["researched_confidence"], "Medium")
        self.assertEqual(entry["citation"], CITATION)
        self.assertIs(entry["researched_answer_absent"], False)

    def test_third_exam_mismatch_three_to_one_without_researched_key(self):
        sidecar = wrf.build_sidecar(
            self.EXAM2,
            site=_site(self.EXAM2 + "-q097", [2]),
            fidelity=_fidelity("q097", self.REASON_3_TO_1,
                               exam=self.EXAM2))
        entry = _entries(sidecar)["q097"]
        self.assertEqual(entry["flags"], ["answer_count_mismatch"])
        self.assertIn("stem asks for 3 choices but the key has 1",
                      entry["flag_reason"])
        self.assertEqual(entry["pdf_answer"], "C")
        self.assertEqual(entry["researched_answer"], "")
        self.assertIs(entry["researched_answer_absent"], True)


class MismatchMergeTests(unittest.TestCase):
    """A merge never wipes the mismatch evidence."""

    def test_merge_keeps_pdf_answer_and_marks_answer_present(self):
        old = wrf.build_entry("ACM-100-q050", "answer_count_mismatch",
                              "The stem says choose 2 but the shipped "
                              "key has a different count.",
                              30, "fallback", "owner_key")
        old["pdf_answer"] = "B"
        old["researched_answer"] = ""
        old["researched_confidence"] = ""
        old["researched_answer_absent"] = True
        new = wrf.build_entry("ACM-100-q050", "answer_count_mismatch",
                              "The stem says choose 2 but the shipped "
                              "key has a different count.",
                              30, "fallback", "owner_key")
        new["pdf_answer"] = "B"
        new["researched_answer"] = "B D"
        new["researched_confidence"] = "High"
        new["researched_answer_absent"] = False
        new["citation"] = CITATION
        merged = wrf.merge_entry(old, new)
        self.assertEqual(merged["pdf_answer"], "B")
        self.assertEqual(merged["researched_answer"], "B D")
        self.assertEqual(merged["researched_confidence"], "High")
        self.assertIs(merged["researched_answer_absent"], False)
        self.assertEqual(merged["citation"], CITATION)

    def test_merge_keeps_absence_when_no_answer_arrives(self):
        old = wrf.build_entry("ACM-100-q050", "answer_count_mismatch",
                              "The stem says choose 2 but the shipped "
                              "key has a different count.",
                              30, "fallback", "owner_key")
        old["pdf_answer"] = "B"
        old["researched_answer_absent"] = True
        new = wrf.build_entry("ACM-100-q050", "domain_unmapped",
                              "Domain is not mapped.",
                              30, "fallback", "owner_key")
        merged = wrf.merge_entry(old, new)
        self.assertEqual(merged["pdf_answer"], "B")
        self.assertIs(merged["researched_answer_absent"], True)
        self.assertEqual(merged["flags"],
                         ["answer_count_mismatch", "domain_unmapped"])


class FindResearchedKeysPathTests(unittest.TestCase):
    """ORDER-029 item 13 runner wiring: run_three_phase.py finds
    the researched-keys overlay and passes it to the sidecar
    writer, so the item 13 enrichment runs in a real run instead
    of only when the writer is invoked by hand."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.ws = self.root / "ws"
        self.ws.mkdir()
        self.exam_dir = self.root / "exams" / EXAM
        self.exam_dir.mkdir(parents=True)

    def tearDown(self):
        self.tmp.cleanup()

    def _overlay(self, path):
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text('{"keys": []}', encoding="utf-8")
        return path

    def test_workspace_review_first(self):
        cand = self._overlay(self.ws / "review" / "researched-keys.json")
        self.assertEqual(rtp._find_researched_keys_path(
            self.ws, self.exam_dir, EXAM), cand)

    def test_exam_folder_review(self):
        cand = self._overlay(
            self.exam_dir / "review" / "researched-keys.json")
        self.assertEqual(rtp._find_researched_keys_path(
            self.ws, self.exam_dir, EXAM), cand)

    def test_repo_docs_location(self):
        cand = self._overlay(self.root / "docs" / "musi"
                             / "researched-keys" / (EXAM + ".json"))
        self.assertEqual(rtp._find_researched_keys_path(
            self.ws, self.exam_dir, EXAM), cand)

    def test_none_when_absent(self):
        self.assertIsNone(rtp._find_researched_keys_path(
            self.ws, self.exam_dir, EXAM))

    def test_workspace_beats_exam_folder(self):
        first = self._overlay(self.ws / "review" / "researched-keys.json")
        self._overlay(self.exam_dir / "review" / "researched-keys.json")
        self.assertEqual(rtp._find_researched_keys_path(
            self.ws, self.exam_dir, EXAM), first)


if __name__ == "__main__":
    unittest.main()
