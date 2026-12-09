"""Coordinator test for t52u P1-5: the emitted lab keeps its flag end to end.

Drives the real coordinator steps in order on a synthetic run dir
shaped like the CKA run (an empty site file: a full exam block
with questions []): emission, then the research worklist, then
the ready-flags sidecar, then the public summary. The emitted
lab must appear in the site file, carry the lab_task_reviewer_graded
flag with its reason and C4 confidence in the sidecar, count as
flagged (not held) in the summary, and not appear in the worklist
held list. The two items that stay held must stay held everywhere.

Also covered: the sidecar site-file fallback (no fidelity row),
and the missing site file (emission skipped, nothing lost).

All fixtures are synthetic; no real exam text.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
sys.path.insert(0, str(SCRIPTS))

import run_three_phase as r3p  # noqa: E402
import write_ready_flags as wrf  # noqa: E402
import build_research_worklist as wrk  # noqa: E402
import ship_flagged as sf  # noqa: E402

EXAM = "SYNTH-LAB"

LAB_STEM = ("Create a pod named demo-pod with image nginx in the "
            "namespace test-ns and expose it on port 80.")
UNVERIFIED_STEM = ("Scale the deployment web-server to 6 pods and "
                   "confirm all 6 reach the ready state.")
MS_STEM = "Select the two correct options from the list below."


def _site_doc():
    return {"exam": {"vendor": "Test", "certification": EXAM,
                     "exam_code": EXAM, "name": EXAM,
                     "question_count": 0},
            "questions": []}


def _cannot_item(key, reason, fid, ocr_conf):
    return {"question_key": key, "reason": reason,
            "ocr_confidence": ocr_conf, "rule_id": None, "markers": [],
            "suggested_type": None, "matched_rules": [],
            "fidelity": fid}


def _fid_row(key, status="held", flags=None, reason=""):
    return {"question_key": key, "status": status,
            "coverage_percent": 0.0, "reason": reason,
            "flags": flags or [], "ok": False,
            "missing_words": [], "ocr_agree": True,
            "ocr_overall_confidence": 91.0, "type": None,
            "rule_id": None}


def _lab_fidelity(agree, conf):
    return {"ok": False, "status": "held", "coverage_percent": 0.0,
            "missing_words": [], "ocr_agree": agree,
            "ocr_overall_confidence": conf, "type": None, "rule_id": None}


def _bank(records):
    return {"questions": records}


class CoordinatorTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.run_dir = self.base / "out" / EXAM
        self.export_dir = self.run_dir / "export"
        self.reports = self.run_dir / "phase-reports"
        self.site_path = self.run_dir / (EXAM + ".site-format.v2.json")
        self.cannot_path = self.export_dir / "cannot-convert.json"
        self.fidelity_path = self.export_dir / "fidelity.json"
        self.questions_path = self.run_dir / "questions.json"
        self.worklist_path = self.reports / "research-worklist.json"

    def tearDown(self):
        self.tmp.cleanup()

    def _write_run(self):
        self.export_dir.mkdir(parents=True, exist_ok=True)
        self.reports.mkdir(parents=True, exist_ok=True)
        cannot = [
            _cannot_item(EXAM + "-q001",
                         "cannot_convert: no type rule matched; "
                         "answer key is not certain",
                         _lab_fidelity(True, 91.0), 91.0),
            _cannot_item(EXAM + "-q002",
                         "cannot_convert: no type rule matched; "
                         "answer key is not certain",
                         _lab_fidelity(False, 82.0), 82.0),
            _cannot_item(EXAM + "-q003",
                         "multiple_select key is empty; answer "
                         "letters do not map to existing choice "
                         "ids; OCR words below 90",
                         _lab_fidelity(False, 82.0), 82.0),
        ]
        bank = _bank([
            {"question_key": EXAM + "-q001", "question_type": "cannot_convert",
             "stem": LAB_STEM},
            {"question_key": EXAM + "-q002", "question_type": "cannot_convert",
             "stem": UNVERIFIED_STEM},
            {"question_key": EXAM + "-q003", "question_type": "multiple_select",
             "stem": MS_STEM},
        ])
        fidelity = {"exam": EXAM, "total": 3, "exported": 0, "held": 3,
                    "items": [
                        _fid_row(EXAM + "-q001", reason="cannot_convert: "
                                 "no type rule matched; answer key is "
                                 "not certain"),
                        _fid_row(EXAM + "-q002", reason="cannot_convert: "
                                 "no type rule matched; answer key is "
                                 "not certain"),
                        _fid_row(EXAM + "-q003", reason="multiple_select "
                                 "key is empty"),
                    ]}
        self.site_path.write_text(json.dumps(_site_doc(), indent=2),
                                  encoding="utf-8")
        self.cannot_path.write_text(json.dumps(cannot, indent=2),
                                    encoding="utf-8")
        self.fidelity_path.write_text(json.dumps(fidelity, indent=2),
                                      encoding="utf-8")
        self.questions_path.write_text(json.dumps(bank, indent=2),
                                       encoding="utf-8")
        (self.reports / "domain-mapping.json").write_text(
            json.dumps({"status": "mapped", "unmapped_count": 0,
                        "mapped": [], "unmapped": [], "errors": [],
                        "promotion_blocker": False}), encoding="utf-8")

    def _read(self, path):
        return json.loads(path.read_text(encoding="utf-8"))

    def _sidecar_entry(self, sidecar, key):
        for entry in sidecar.get("items") or []:
            if isinstance(entry, dict) \
                    and entry.get("question_key") == key:
                return entry
        return None

    def test_emitted_lab_keeps_flag_through_sidecar_and_summary(self):
        self._write_run()
        emitted = r3p._emit_ship_flagged_lab_tasks(
            self.site_path, self.cannot_path, self.questions_path,
            self.fidelity_path)
        self.assertEqual(emitted, [EXAM + "-q001"])
        # The site file holds the emitted lab (the CKA run started
        # empty and exported 0; now it holds 1).
        site = self._read(self.site_path)
        self.assertEqual(site["exam"]["question_count"], 1)
        self.assertEqual([q["question_key"] for q in site["questions"]],
                         [EXAM + "-q001"])
        self.assertEqual(site["questions"][0]["type"], "lab_task")
        # The fidelity row is exported with the reviewer flag, so
        # the item is no longer a held record anywhere.
        fidelity = self._read(self.fidelity_path)
        row = [r for r in fidelity["items"]
               if r["question_key"] == EXAM + "-q001"][0]
        self.assertEqual(row["status"], "exported")
        self.assertEqual(row["flags"], ["lab_task_reviewer_graded"])
        # The worklist (real builder) does not list it as held.
        rc = wrk.main(["--exam", EXAM, "--export-dir",
                       str(self.export_dir), "--output",
                       str(self.worklist_path)])
        self.assertEqual(rc, 0)
        worklist = self._read(self.worklist_path)
        self.assertEqual([h["question_key"] for h in worklist["held"]],
                         [EXAM + "-q002", EXAM + "-q003"])
        # It is an answer_not_found work item for the reviewer
        # (that is what the flag means), not a held item.
        self.assertIn(EXAM + "-q001",
                      [a["question_key"]
                       for a in worklist["answer_not_found"]])
        # The sidecar (real builder) carries the flag, the reason
        # and the C4 confidence.
        sidecar = wrf.build_sidecar(
            EXAM, site=site,
            cannot_convert=self._read(self.cannot_path),
            questions=self._read(self.questions_path),
            fidelity=fidelity)
        entry = self._sidecar_entry(sidecar, EXAM + "-q001")
        self.assertIsNotNone(entry)
        self.assertEqual(entry["flags"], ["lab_task_reviewer_graded"])
        self.assertEqual(entry["flag_reason"], sf.LAB_TASK_REASON)
        self.assertEqual(entry["confidence_pct"], 50)
        self.assertEqual(entry["confidence_source"], "c4_verified")
        self.assertTrue(entry["reviewer_needed"])
        self.assertEqual(entry["answer_status"], "answer_not_found")
        for key in (EXAM + "-q002", EXAM + "-q003"):
            other = self._sidecar_entry(sidecar, key)
            if other is not None:
                self.assertNotIn("lab_task_reviewer_graded",
                                 other.get("flags") or [])
        # The summary counts it as flagged, not held.
        summary = r3p._write_public_summary(
            self.reports, EXAM, {}, "ok", 0, "", ready_flags=sidecar)
        self.assertEqual(summary["flagged_count"], 1)
        self.assertEqual([e["id"] for e in summary["flagged_items"]],
                         [EXAM + "-q001"])
        self.assertEqual(summary["held_count"], 2)
        self.assertEqual([e["id"] for e in summary["held_items"]],
                         [EXAM + "-q002", EXAM + "-q003"])

    def test_sidecar_site_file_fallback_without_fidelity(self):
        # No fidelity row at all: the site-file branch still adds
        # the flag from the shipped lab_task question itself.
        self._write_run()
        r3p._emit_ship_flagged_lab_tasks(
            self.site_path, self.cannot_path, self.questions_path,
            self.fidelity_path)
        site = self._read(self.site_path)
        sidecar = wrf.build_sidecar(
            EXAM, site=site,
            cannot_convert=self._read(self.cannot_path),
            questions=self._read(self.questions_path),
            fidelity=None)
        entry = self._sidecar_entry(sidecar, EXAM + "-q001")
        self.assertIsNotNone(entry)
        self.assertEqual(entry["flags"], ["lab_task_reviewer_graded"])
        self.assertEqual(entry["confidence_pct"], 50)
        self.assertEqual(entry["confidence_source"], "c4_verified")

    def test_missing_site_file_skips_emission_without_loss(self):
        self._write_run()
        cannot_before = self.cannot_path.read_text(encoding="utf-8")
        fidelity_before = self.fidelity_path.read_text(encoding="utf-8")
        missing = self.run_dir / "no-such-site.json"
        emitted = r3p._emit_ship_flagged_lab_tasks(
            missing, self.cannot_path, self.questions_path,
            self.fidelity_path)
        self.assertEqual(emitted, [])
        self.assertFalse(missing.is_file())
        self.assertEqual(self.cannot_path.read_text(encoding="utf-8"),
                         cannot_before)
        self.assertEqual(self.fidelity_path.read_text(encoding="utf-8"),
                         fidelity_before)


if __name__ == "__main__":
    unittest.main()
