"""ORDER-029 items 3, 4 and 7: the sidecar wiring for ship-flagged items.

build_sidecar() calls ship_flagged.decide() for each held item in
cannot-convert.json. The stem and the bank type come from
questions.json (the vendor technical bank); the OCR agreement comes
from the item's fidelity record. A ship decision adds the sidecar
entry, so the flag survives the rebuild. An unverified item stays
held with no entry. Fidelity rows for exported items carry their
flag into the sidecar too (item 7: an answer_count_mismatch item
exports, so its flag reaches the sidecar through its fidelity row,
not through cannot-convert.json). Held fidelity rows are skipped,
and an unknown fidelity flag is never guessed.

All fixtures are synthetic (Acme Cloud / ACM-100). No real exam
text, keys or holds.
"""
from __future__ import annotations

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SCRIPTS = HERE.parent / "scripts"
sys.path.insert(0, str(SCRIPTS))

import write_ready_flags as wrf

EXAM = "ACM-100"

LAB_STEM = ("Create a pod named myapp with the nginx image in the "
            "development namespace and check that it runs.")
PLAIN_STEM = ("Acme Cloud stores backups in Vault and Archive. "
              "Which two services store backups?")
GATE_CANNOT = "no type rule matched; answer key is not certain"
OCR_PROSE = "OCR overall confidence 91.9 is below 95"


def _cannot(key, reason, ocr_agree=False, ocr_conf=None):
    return {"question_key": key,
            "reason": reason,
            "ocr_confidence": ocr_conf,
            "fidelity": {"ocr_agree": ocr_agree,
                         "ocr_overall_confidence": ocr_conf}}


def _bank(records):
    return {"exam_code": EXAM, "questions": records,
            "cannot_convert": [], "counts": {}}


def _record(key, stem, qtype, held=True):
    return {"question_key": key, "stem": stem,
            "question_type": qtype, "held": held,
            "ocr_confidence": None}


def _entries(sidecar):
    return {e["question_key"]: e for e in sidecar["items"]}


class ShipFlaggedSidecarTests(unittest.TestCase):
    """A verified held item ships flagged through the sidecar."""

    def test_verified_lab_task_ships_flagged(self):
        sidecar = wrf.build_sidecar(
            EXAM,
            cannot_convert=[_cannot("q001", GATE_CANNOT,
                                    ocr_agree=True)],
            questions=_bank([_record("q001", LAB_STEM,
                                     "cannot_convert")]))
        entries = _entries(sidecar)
        self.assertIn("q001", entries)
        entry = entries["q001"]
        self.assertEqual(entry["flags"], ["lab_task_reviewer_graded"])
        self.assertEqual(entry["confidence_pct"], 50)
        self.assertEqual(entry["confidence_source"], "c4_verified")
        self.assertEqual(entry["answer_status"], "answer_not_found")
        self.assertTrue(entry["reviewer_needed"])

    def test_unverified_lab_task_stays_held(self):
        sidecar = wrf.build_sidecar(
            EXAM,
            cannot_convert=[_cannot("q001", GATE_CANNOT,
                                    ocr_agree=False, ocr_conf=88.0)],
            questions=_bank([_record("q001", LAB_STEM,
                                     "cannot_convert")]))
        self.assertNotIn("q001", _entries(sidecar))

    def test_lab_task_without_a_bank_stem_stays_held(self):
        sidecar = wrf.build_sidecar(
            EXAM,
            cannot_convert=[_cannot("q001", GATE_CANNOT,
                                    ocr_agree=True)])
        self.assertNotIn("q001", _entries(sidecar))

    def test_verified_low_ocr_ships_flagged(self):
        sidecar = wrf.build_sidecar(
            EXAM,
            cannot_convert=[_cannot("q002", OCR_PROSE,
                                    ocr_agree=True, ocr_conf=91.9)],
            questions=_bank([_record("q002", PLAIN_STEM,
                                     "multiple_select")]))
        entries = _entries(sidecar)
        self.assertIn("q002", entries)
        entry = entries["q002"]
        self.assertEqual(entry["flags"], ["ocr_below_threshold"])
        self.assertEqual(entry["confidence_pct"], 91)

    def test_unverified_low_ocr_stays_held(self):
        sidecar = wrf.build_sidecar(
            EXAM,
            cannot_convert=[_cannot("q002", OCR_PROSE,
                                    ocr_agree=False, ocr_conf=91.9)],
            questions=_bank([_record("q002", PLAIN_STEM,
                                     "multiple_select")]))
        self.assertNotIn("q002", _entries(sidecar))

    def test_duplicate_cannot_convert_stays_held(self):
        sidecar = wrf.build_sidecar(
            EXAM,
            cannot_convert=[_cannot("q003", "duplicate_of q001",
                                    ocr_agree=True)],
            questions=_bank([_record("q003", LAB_STEM,
                                     "cannot_convert")]))
        self.assertNotIn("q003", _entries(sidecar))


class FidelityFlagSidecarTests(unittest.TestCase):
    """An exported fidelity row carries its flag into the sidecar."""

    def _site(self):
        return {"questions": [
            {"question_key": "ACM-100-q010",
             "answer": {"status": "owner_key"}}]}

    def test_exported_mismatch_row_ships_flagged(self):
        fidelity = {"exam": EXAM, "total": 1, "exported": 1,
                    "held": 0, "items": [
                        {"question_key": "q010",
                         "status": "exported",
                         "flags": ["answer_count_mismatch"],
                         "reason": ("answer_count_mismatch: stem asks "
                                    "for 2 choices but the key has 1"),
                         "type": "multiple_select"}]}
        sidecar = wrf.build_sidecar(EXAM, site=self._site(),
                                    fidelity=fidelity)
        entries = _entries(sidecar)
        self.assertIn("q010", entries)
        entry = entries["q010"]
        self.assertEqual(entry["flags"], ["answer_count_mismatch"])
        self.assertIn("stem asks for 2 choices but the key has 1",
                      entry["flag_reason"])
        self.assertEqual(entry["answer_status"], "owner_key")

    def test_held_fidelity_row_is_skipped(self):
        fidelity = {"exam": EXAM, "total": 1, "exported": 0,
                    "held": 1, "items": [
                        {"question_key": "q011",
                         "status": "held",
                         "flags": ["answer_count_mismatch"],
                         "reason": ("answer_count_mismatch: stem asks "
                                    "for 2 choices but the key has 1"),
                         "type": "multiple_select"}]}
        sidecar = wrf.build_sidecar(EXAM, site=self._site(),
                                    fidelity=fidelity)
        self.assertNotIn("q011", _entries(sidecar))

    def test_unknown_fidelity_flag_is_never_guessed(self):
        fidelity = {"exam": EXAM, "total": 1, "exported": 1,
                    "held": 0, "items": [
                        {"question_key": "q010",
                         "status": "exported",
                         "flags": ["some_future_flag"],
                         "reason": "some future reason",
                         "type": "multiple_select"}]}
        sidecar = wrf.build_sidecar(EXAM, site=self._site(),
                                    fidelity=fidelity)
        self.assertNotIn("q010", _entries(sidecar))

    def test_exported_domain_row_merges_with_mapper_flag(self):
        fidelity = {"exam": EXAM, "total": 1, "exported": 1,
                    "held": 0, "items": [
                        {"question_key": "q010",
                         "status": "exported",
                         "flags": ["domain_unmapped"],
                         "reason": "",
                         "type": "multiple_select"}]}
        domain_mapping = {"flagged": [
            {"question_key": "q010",
             "flags": ["domain_unmapped"],
             "flag_reason": "Domain is not mapped.",
             "confidence_pct": 30,
             "confidence_source": "fallback",
             "answer_status": "owner_key"}]}
        sidecar = wrf.build_sidecar(
            EXAM, site=self._site(), fidelity=fidelity,
            domain_mapping=domain_mapping)
        entries = _entries(sidecar)
        self.assertIn("q010", entries)
        self.assertEqual(entries["q010"]["flags"],
                         ["domain_unmapped"])


if __name__ == "__main__":
    unittest.main()
