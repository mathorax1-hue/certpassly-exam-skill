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

t114 MM-06: the stored CKA run shape (run 47709112304: 0
exported, 48 held, 25 flagged labs) as a synthetic fixture:
25 verified labs emit, 23 rejected or unverified labs stay
held, both existing and reviewer flags survive, and the
emission, final validation, worklist, sidecar and summary
counts reconcile (25 flagged plus 23 held equals 48). CKA
stays out of ready-exams: the fixture exam is synthetic
(SYNTH-LAB), nothing is written to ready-exams, and no live
or isolated site import is run here. The OD-11 maintainer
import proof stays open.

t60u extensions: emission updates the fidelity exported and
held totals and keeps a pre-existing flag beside the lab flag;
a stale fidelity file still falls back to the site file; the
emitted lab passes the real site validator; and the second
validation after emission keeps the earlier holds and their
reason details whether it succeeds or fails, with a failed
re-run marking the run failed instead of presenting a partial
export as successful.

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

    def _write_run(self, lab_flags=None):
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
                        _fid_row(EXAM + "-q001",
                                 flags=list(lab_flags or []),
                                 reason="cannot_convert: "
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

    def test_emission_updates_fidelity_totals_and_keeps_both_flags(self):
        # t60u P1-5: the lab already carries another flag
        # (domain_unmapped). Emission must keep it and add the
        # lab flag, and the fidelity totals must match the rows.
        self._write_run(lab_flags=["domain_unmapped"])
        emitted = r3p._emit_ship_flagged_lab_tasks(
            self.site_path, self.cannot_path, self.questions_path,
            self.fidelity_path)
        self.assertEqual(emitted, [EXAM + "-q001"])
        fidelity = self._read(self.fidelity_path)
        self.assertEqual(fidelity["exported"], 1)
        self.assertEqual(fidelity["held"], 2)
        self.assertEqual(fidelity["total"], 3)
        row = [r for r in fidelity["items"]
               if r["question_key"] == EXAM + "-q001"][0]
        self.assertEqual(row["status"], "exported")
        self.assertEqual(row["flags"],
                         ["domain_unmapped", "lab_task_reviewer_graded"])
        # The sidecar entry carries both flags.
        site = self._read(self.site_path)
        sidecar = wrf.build_sidecar(
            EXAM, site=site,
            cannot_convert=self._read(self.cannot_path),
            questions=self._read(self.questions_path),
            fidelity=fidelity)
        entry = self._sidecar_entry(sidecar, EXAM + "-q001")
        self.assertIsNotNone(entry)
        self.assertEqual(entry["flags"],
                         ["domain_unmapped", "lab_task_reviewer_graded"])

    def test_stale_fidelity_falls_back_to_the_site_file(self):
        # The fidelity file was not updated after emission (the
        # row still says held, with no flags). The site-file
        # fallback must still flag the shipped lab.
        self._write_run()
        fidelity_before = self.fidelity_path.read_text(encoding="utf-8")
        r3p._emit_ship_flagged_lab_tasks(
            self.site_path, self.cannot_path, self.questions_path,
            self.fidelity_path)
        self.fidelity_path.write_text(fidelity_before, encoding="utf-8")
        site = self._read(self.site_path)
        self.assertEqual([q["question_key"] for q in site["questions"]],
                         [EXAM + "-q001"])
        sidecar = wrf.build_sidecar(
            EXAM, site=site,
            cannot_convert=self._read(self.cannot_path),
            questions=self._read(self.questions_path),
            fidelity=self._read(self.fidelity_path))
        entry = self._sidecar_entry(sidecar, EXAM + "-q001")
        self.assertIsNotNone(entry)
        self.assertEqual(entry["flags"], ["lab_task_reviewer_graded"])
        self.assertEqual(entry["confidence_pct"], 50)
        self.assertEqual(entry["confidence_source"], "c4_verified")

    def test_lab_with_preexisting_flag_keeps_both_flags(self):
        # t69u B02: the lab was emitted, fidelity is stale (the
        # row still says held), and the domain mapper already
        # flagged the lab domain_unmapped. The site-file fallback
        # must MERGE the reviewer flag into that existing entry,
        # not skip the lab because it already has a flag.
        self._write_run()
        fidelity_before = self.fidelity_path.read_text(encoding="utf-8")
        r3p._emit_ship_flagged_lab_tasks(
            self.site_path, self.cannot_path, self.questions_path,
            self.fidelity_path)
        self.fidelity_path.write_text(fidelity_before, encoding="utf-8")
        site = self._read(self.site_path)
        domain_mapping = {"flagged": [{
            "question_key": EXAM + "-q001",
            "flags": ["domain_unmapped"],
            "flag_reason": "No domains file exists for this exam.",
            "confidence_pct": 50, "confidence_source": "c4_fallback",
            "answer_status": "answer_not_found", "citation": ""}]}
        sidecar = wrf.build_sidecar(
            EXAM, site=site,
            cannot_convert=self._read(self.cannot_path),
            questions=self._read(self.questions_path),
            fidelity=self._read(self.fidelity_path),
            domain_mapping=domain_mapping)
        entry = self._sidecar_entry(sidecar, EXAM + "-q001")
        self.assertIsNotNone(entry)
        self.assertEqual(entry["flags"],
                         ["domain_unmapped", "lab_task_reviewer_graded"])
        self.assertTrue(entry["reviewer_needed"])

    def test_emitted_lab_passes_the_site_validator(self):
        # t60u P1-5: an emitted lab must pass the applicable
        # validation, run here with the real patched validator
        # on the amended site file.
        import subprocess
        self._write_run()
        r3p._emit_ship_flagged_lab_tasks(
            self.site_path, self.cannot_path, self.questions_path,
            self.fidelity_path)
        validator = (ROOT / "vendor" / "certpassly-exam-pipeline"
                     / "scripts" / "validate_question_v2.py")
        held_out = self.base / "held.json"
        result = subprocess.run(
            [sys.executable, str(validator), "--schema",
             str(ROOT / "docs" / "musi" / "site-types" / "04ff67b84"
                 / "question.schema.json"),
             "--held-out", str(held_out), str(self.site_path)],
            capture_output=True, text=True, cwd=str(ROOT))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("PASS", result.stdout)

    def _write_validate_report(self, held, passed, only_failure=True):
        self.run_dir.mkdir(parents=True, exist_ok=True)
        report = {"exam": EXAM, "pass": passed, "import_ready": None if passed else False,
                  "questions": 1, "validate_site_only_failure": only_failure,
                  "failed_stages": [] if passed else ["validate_site"],
                  "failures": [] if passed else ["$.questions[0]: bad"],
                  "held": held}
        (self.run_dir / "validate-site.json").write_text(
            json.dumps(report, indent=2), encoding="utf-8")
        (self.run_dir / "validate-site-held.json").write_text(
            json.dumps(held, indent=2), encoding="utf-8")
        return report

    def test_second_validation_success_keeps_earlier_holds(self):
        # t60u second validation: the re-run succeeds, but the
        # earlier holds (and their reason details) must survive
        # in the final report, not vanish with the stale files.
        earlier = [{"id": EXAM + "-q050", "reason": "held_validate_site",
                    "stage": "validate_site",
                    "detail": ["answer.answer_key: [] is too short at "
                               "$.questions[0].answer.answer_key"]}]
        self._write_validate_report(
            [{"id": EXAM + "-q060", "reason": "held_validate_site",
              "stage": "validate_site",
              "detail": ["answer.answer_key: [] is too short at "
                         "$.questions[1].answer.answer_key"]}],
            passed=True)
        merged = r3p._merge_earlier_validate_holds(
            self.run_dir, earlier, earlier)
        self.assertEqual([h["id"] for h in merged],
                         [EXAM + "-q050", EXAM + "-q060"])
        final = self._read(self.run_dir / "validate-site.json")
        self.assertTrue(final["pass"])
        self.assertEqual(final["held"], merged)
        for entry in final["held"]:
            self.assertEqual(entry["reason"], "held_validate_site")
            self.assertTrue(entry["detail"])
        held_file = self._read(self.run_dir / "validate-site-held.json")
        self.assertEqual([h["id"] for h in held_file],
                         [EXAM + "-q050", EXAM + "-q060"])
        self.assertFalse(r3p._pipeline_validate_failed(self.base, EXAM))

    def _write_cka_run(self):
        # t114 MM-06: the stored CKA run shape (run 47709112304:
        # 0 exported, 48 held, 25 flagged labs) as synthetic
        # fixtures. 25 verified labs ship: a lab stem with a
        # second OCR read agreeing. 23 stay held: 10 labs whose
        # text is not verified, 8 non-lab items, and 5 exact
        # duplicates. 5 of the verified labs already carry a
        # domain_unmapped flag, so both flags must survive.
        self.export_dir.mkdir(parents=True, exist_ok=True)
        self.reports.mkdir(parents=True, exist_ok=True)
        cannot = []
        bank_records = []
        fidelity_items = []
        verified = []
        held = []
        for n in range(1, 49):
            key = "%s-q%03d" % (EXAM, n)
            if n <= 25:
                verified.append(key)
                stem = ("Create a pod named demo-pod-%d with image "
                        "nginx in the namespace test-ns and expose "
                        "it on port 80." % n)
                qtype = "cannot_convert"
                fid = _lab_fidelity(True, 91.0)
                reason = ("cannot_convert: no type rule matched; "
                          "answer key is not certain")
                flags = (["domain_unmapped"] if n <= 5 else [])
            elif n <= 35:
                held.append(key)
                stem = ("Scale the deployment web-server-%d to 6 "
                        "pods and confirm all 6 reach the ready "
                        "state." % n)
                qtype = "cannot_convert"
                fid = _lab_fidelity(False, 82.0)
                reason = ("cannot_convert: no type rule matched; "
                          "answer key is not certain")
                flags = []
            elif n <= 43:
                held.append(key)
                stem = MS_STEM
                qtype = "multiple_select"
                fid = _lab_fidelity(False, 82.0)
                reason = ("multiple_select key is empty; answer "
                          "letters do not map to existing choice "
                          "ids; OCR words below 90")
                flags = []
            else:
                held.append(key)
                stem = ("Create a pod named demo-pod-%d with image "
                        "nginx in the namespace test-ns and expose "
                        "it on port 80." % n)
                qtype = "cannot_convert"
                fid = _lab_fidelity(True, 91.0)
                reason = ("duplicate_of %s-q001" % EXAM)
                flags = []
            cannot.append(_cannot_item(key, reason, fid, 91.0
                                       if n <= 25 or n >= 44 else 82.0))
            bank_records.append({"question_key": key,
                                 "question_type": qtype, "stem": stem})
            fidelity_items.append(_fid_row(key, flags=list(flags),
                                           reason=reason))
        self.site_path.write_text(json.dumps(_site_doc(), indent=2),
                                  encoding="utf-8")
        self.cannot_path.write_text(json.dumps(cannot, indent=2),
                                    encoding="utf-8")
        self.fidelity_path.write_text(json.dumps(
            {"exam": EXAM, "total": 48, "exported": 0, "held": 48,
             "items": fidelity_items}, indent=2), encoding="utf-8")
        self.questions_path.write_text(
            json.dumps(_bank(bank_records), indent=2), encoding="utf-8")
        (self.reports / "domain-mapping.json").write_text(
            json.dumps({"status": "mapped", "unmapped_count": 0,
                        "mapped": [], "unmapped": [], "errors": [],
                        "promotion_blocker": False}), encoding="utf-8")
        return verified, held

    def test_cka_shape_emission_reconciles(self):
        # t114 MM-06: the full CKA-shaped path. Emission, then
        # final validation, then the worklist, then the sidecar
        # (both the fidelity path and the site-file fallback),
        # then the summary. 25 flagged plus 23 held equals 48.
        verified, held = self._write_cka_run()
        self.assertEqual(len(verified), 25)
        self.assertEqual(len(held), 23)
        emitted = r3p._emit_ship_flagged_lab_tasks(
            self.site_path, self.cannot_path, self.questions_path,
            self.fidelity_path)
        self.assertEqual(emitted, verified)
        site = self._read(self.site_path)
        self.assertEqual(site["exam"]["question_count"], 25)
        self.assertEqual([q["question_key"] for q in site["questions"]],
                         verified)
        for q in site["questions"]:
            self.assertEqual(q["type"], "lab_task")
            self.assertTrue(q["answer"]["reviewer_needed"])
            self.assertTrue(q["answer"]["scoring_excluded"])
            self.assertEqual(q["answer"]["status"], "answer_not_found")
        # The cannot-convert file now holds only the 23 that
        # stay held: rejected and unverified labs.
        kept = [i["question_key"] for i in self._read(self.cannot_path)]
        self.assertEqual(kept, held)
        # The fidelity totals reconcile with the rows.
        fidelity = self._read(self.fidelity_path)
        self.assertEqual(fidelity["exported"], 25)
        self.assertEqual(fidelity["held"], 23)
        self.assertEqual(fidelity["total"], 48)
        for row in fidelity["items"]:
            if row["question_key"] in verified:
                self.assertEqual(row["status"], "exported")
                self.assertIn("lab_task_reviewer_graded", row["flags"])
                if row["question_key"] in verified[:5]:
                    self.assertEqual(row["flags"],
                                     ["domain_unmapped",
                                      "lab_task_reviewer_graded"])
            else:
                self.assertEqual(row["status"], "held")
                self.assertNotIn("lab_task_reviewer_graded",
                                 row["flags"])
        # Final validation: the re-run succeeds, and the 23 held
        # items survive with their reasons.
        earlier = [{"id": k, "reason": "held_validate_site",
                    "stage": "validate_site", "detail": ["kept"]}
                   for k in held]
        self._write_validate_report([], passed=True)
        merged = r3p._merge_earlier_validate_holds(
            self.run_dir, earlier, earlier)
        self.assertEqual([h["id"] for h in merged], held)
        final = self._read(self.run_dir / "validate-site.json")
        self.assertTrue(final["pass"])
        # The worklist lists only the 23 held items as held,
        # and the 25 emitted labs as answer_not_found.
        rc = wrk.main(["--exam", EXAM, "--export-dir",
                       str(self.export_dir), "--output",
                       str(self.worklist_path)])
        self.assertEqual(rc, 0)
        worklist = self._read(self.worklist_path)
        self.assertEqual([h["question_key"] for h in worklist["held"]],
                         held)
        self.assertEqual(sorted(a["question_key"]
                                for a in worklist["answer_not_found"]),
                         sorted(verified))
        # The sidecar carries both flags where they exist, and
        # the reviewer flag on every emitted lab.
        sidecar = wrf.build_sidecar(
            EXAM, site=site,
            cannot_convert=self._read(self.cannot_path),
            questions=self._read(self.questions_path),
            fidelity=fidelity)
        for key in verified:
            entry = self._sidecar_entry(sidecar, key)
            self.assertIsNotNone(entry)
            self.assertIn("lab_task_reviewer_graded", entry["flags"])
            self.assertTrue(entry["reviewer_needed"])
        # Labs without a pre-existing flag carry the ship
        # decision's C4 confidence. Labs that already had a
        # domain_unmapped flag keep that flag's confidence on
        # the merged entry (the merge keeps the first flag's
        # values); the flags themselves are what must survive.
        for key in verified[5:]:
            entry = self._sidecar_entry(sidecar, key)
            self.assertEqual(entry["confidence_pct"], 50)
            self.assertEqual(entry["confidence_source"], "c4_verified")
        for key in verified[:5]:
            entry = self._sidecar_entry(sidecar, key)
            self.assertEqual(entry["flags"],
                             ["domain_unmapped",
                              "lab_task_reviewer_graded"])
        for key in held:
            entry = self._sidecar_entry(sidecar, key)
            if entry is not None:
                self.assertNotIn("lab_task_reviewer_graded",
                                 entry.get("flags") or [])
        # The site-file fallback (no fidelity at all) still
        # flags every emitted lab from the shipped site file.
        fallback = wrf.build_sidecar(
            EXAM, site=site,
            cannot_convert=self._read(self.cannot_path),
            questions=self._read(self.questions_path),
            fidelity=None)
        for key in verified:
            entry = self._sidecar_entry(fallback, key)
            self.assertIsNotNone(entry)
            self.assertIn("lab_task_reviewer_graded", entry["flags"])
        # The summary counts reconcile: 25 flagged plus 23
        # held equals the 48 stored items.
        summary = r3p._write_public_summary(
            self.reports, EXAM, {}, "ok", 0, "", ready_flags=sidecar)
        self.assertEqual(summary["flagged_count"], 25)
        self.assertEqual([e["id"] for e in summary["flagged_items"]],
                         verified)
        self.assertEqual(summary["held_count"], 23)
        self.assertEqual([e["id"] for e in summary["held_items"]], held)
        self.assertEqual(summary["flagged_count"] + summary["held_count"],
                         48)

    def test_second_validation_failure_keeps_holds_and_marks_failed(self):
        # t60u second validation: the re-run FAILS. The earlier
        # holds must still survive, the report must still say
        # pass False, and the run must be marked failed (not
        # presented as a successful partial export): the
        # validator-failed flag is True and something was
        # exported, so the status logic marks it failed.
        earlier = [{"id": EXAM + "-q050", "reason": "held_validate_site",
                    "stage": "validate_site",
                    "detail": ["answer.answer_key: [] is too short at "
                               "$.questions[0].answer.answer_key"]}]
        self._write_run()
        r3p._emit_ship_flagged_lab_tasks(
            self.site_path, self.cannot_path, self.questions_path,
            self.fidelity_path)
        self._write_validate_report(
            [{"id": EXAM + "-q060", "reason": "held_validate_site",
              "stage": "validate_site",
              "detail": ["answer.answer_key: [] is too short at "
                         "$.questions[1].answer.answer_key"]}],
            passed=False)
        merged = r3p._merge_earlier_validate_holds(
            self.run_dir, earlier, earlier)
        self.assertEqual([h["id"] for h in merged],
                         [EXAM + "-q050", EXAM + "-q060"])
        final = self._read(self.run_dir / "validate-site.json")
        self.assertFalse(final["pass"])
        self.assertTrue(final["validate_site_only_failure"])
        self.assertEqual(final["failures"], ["$.questions[0]: bad"])
        self.assertTrue(r3p._pipeline_validate_failed(self.base, EXAM))
        # The site file holds the emitted lab, so this is not
        # the all-held "nothing exportable yet" state.
        self.assertFalse(r3p._nothing_exportable_yet(self.base, EXAM))


if __name__ == "__main__":
    unittest.main()
