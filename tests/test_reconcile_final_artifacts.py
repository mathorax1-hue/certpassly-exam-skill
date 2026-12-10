"""Exercise the coordinator's final-artifact reconciliation wiring.

Synthetic fixtures only; exam TEST-REC. No real exam content.
Covers the three plan cases: a clean run passes, a summary that
omits a held ID fails naming the ID, and a summary that flags an
exported question as held fails naming the ID. Also the site
header case, the q484 shape, the flagged exclusions, the skip on
an already failed run, and the summary flip on failure.
"""

import json
import sys
from pathlib import Path
import tempfile
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import run_three_phase as r3p

EXAM = "TEST-REC"


def _qid(n):
    return EXAM + "-q%03d" % n


def _build(root, n_exported=7, held=(8, 9), duplicate=(10, 1),
           header=None, summary_held=None, summary_flagged=None,
           flagged_entries=None):
    """Build a synthetic run dir and a summary dict.

    Default: 10 incoming, 7 exported, 2 held rows, 1 removed
    duplicate (q010 of q001). Returns (ws, reports, summary).
    """
    ws = Path(root)
    run_dir = ws / "out" / EXAM
    reports = run_dir / "phase-reports"
    (run_dir / "extracted").mkdir(parents=True)
    reports.mkdir(parents=True)
    site_rows = [{"question_key": _qid(n)}
                 for n in range(1, n_exported + 1)]
    site_header = len(site_rows) if header is None else header
    (run_dir / (EXAM + ".site-format.v2.json")).write_text(json.dumps({
        "exam": {"exam_code": EXAM, "question_count": site_header},
        "questions": site_rows,
    }))
    index_rows = [{"question_id": _qid(n), "export_status": "exported",
                   "status": "active"}
                  for n in range(1, n_exported + 1)]
    for n in held:
        index_rows.append({"question_id": _qid(n),
                           "export_status": "held", "status": "active"})
    # A removed duplicate gets no index row: the pilot index holds
    # only q022 and q077, while the duplicate q076 is accounted
    # for only in the duplicates list and the summary held list.
    # Exported, held and removed are three disjoint categories.
    (run_dir / "questions-index.json").write_text(json.dumps({
        "questions": index_rows}))
    kept = list(range(1, n_exported + 1)) + list(held)
    total = n_exported + len(held) + (1 if duplicate else 0)
    dedupe = {"counts": {"questions_in": total,
                         "kept": len(kept),
                         "held": 1 if duplicate else 0},
              "duplicates": [],
              "kept_keys": [_qid(n) for n in kept],
              "held_keys": [_qid(duplicate[0])] if duplicate else []}
    if duplicate is not None:
        dedupe["duplicates"].append({
            "held": _qid(duplicate[0]), "kept": _qid(duplicate[1]),
            "kind": "exact_text"})
    (reports / "dedupe-report.json").write_text(json.dumps(dedupe))
    if duplicate is not None:
        (run_dir / "extracted" / "dedupe-held.json").write_text(
            json.dumps({"held": [{
                "question_key": _qid(duplicate[0]),
                "duplicate_of": _qid(duplicate[1]),
                "kind": "exact_text"}]}))
    bank_questions = [{"question_key": _qid(n)}
                      for n in range(1, n_exported + 1)]
    bank_held = [{"question_key": _qid(n), "reason": "ocr_low"}
                 for n in held]
    if duplicate is not None:
        bank_held.append({"question_key": _qid(duplicate[0]),
                          "reason": "duplicate_of " + _qid(duplicate[1])})
    (run_dir / "questions.json").write_text(json.dumps({
        "questions": bank_questions,
        "cannot_convert": bank_held,
        "counts": {"detected": n_exported, "held": len(bank_held),
                   "total": total}}))
    if summary_held is None:
        summary_held = list(held) + ([duplicate[0]] if duplicate else [])
    held_items = [{"id": _qid(n), "reason": "ocr_low",
                   "stage": "export"} for n in summary_held]
    if summary_flagged is None:
        summary_flagged = [1]
    flagged_items = [{"id": _qid(n), "flag": "flagged",
                      "reason": "shipped flagged",
                      "stage": "validate_site", "flags": []}
                     for n in summary_flagged]
    if flagged_entries:
        flagged_items.extend(flagged_entries)
    summary = {"held_items": held_items, "flagged_items": flagged_items}
    return ws, reports, summary


class FinalArtifactsContract(unittest.TestCase):
    def reconcile(self, ws, reports, summary, run_status="ok",
                  require_index=True):
        return r3p._reconcile_final_artifacts(
            ws, EXAM, reports, summary, run_status, require_index)

    def test_clean_run_passes(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp)
            failures, manifest = self.reconcile(ws, reports, summary)
            self.assertEqual(failures, [])
            self.assertEqual(manifest["status"], "pass")
            self.assertEqual(manifest["counts"]["incoming"], 10)
            self.assertEqual(manifest["counts"]["exported"], 7)
            self.assertEqual(manifest["counts"]["held"], 2)
            self.assertEqual(manifest["counts"]["duplicates"], 1)
            self.assertEqual(manifest["counts"]["site_rows"], 7)
            self.assertEqual(manifest["counts"]["site_header"], 7)
            self.assertEqual(manifest["counts"]["summary_held"], 3)
            self.assertEqual(manifest["counts"]["summary_flagged"], 1)
            self.assertEqual(len(manifest["incoming"]), 10)
            self.assertEqual(manifest["site_question_ids"],
                             [_qid(n) for n in range(1, 8)])
            stored = json.loads(
                (reports / "reconciliation.json").read_text())
            self.assertEqual(stored["status"], "pass")

    def test_summary_omits_held_id_fails_and_names_id(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp, summary_held=[8, 10])
            failures, manifest = self.reconcile(ws, reports, summary)
            joined = " ".join(failures)
            self.assertIn(_qid(9), joined)
            self.assertIn("omits held", joined)
            self.assertEqual(manifest["status"], "fail")

    def test_summary_flags_exported_as_held_fails_and_names_id(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(
                temp, summary_held=[1, 8, 9, 10])
            failures, manifest = self.reconcile(ws, reports, summary)
            joined = " ".join(failures)
            self.assertIn(_qid(1), joined)
            self.assertIn("not held", joined)
            self.assertEqual(manifest["status"], "fail")

    def test_site_header_mismatch_fails_and_names_numbers(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(
                temp, n_exported=93, held=(), duplicate=None, header=94)
            failures, manifest = self.reconcile(ws, reports, summary)
            joined = " ".join(failures)
            self.assertIn("94", joined)
            self.assertIn("93", joined)
            self.assertEqual(manifest["status"], "fail")
            self.assertEqual(manifest["header"]["site_question_count"], 94)
            self.assertEqual(manifest["header"]["site_rows"], 93)

    def test_q484_shape_held_id_in_flagged_fails_and_names_id(self):
        with tempfile.TemporaryDirectory() as temp:
            entry = {"id": _qid(9), "flag": "held_no_explanation",
                     "reason": "held without explanation",
                     "stage": "validate_site", "flags": []}
            ws, reports, summary = _build(temp, flagged_entries=[entry])
            failures, manifest = self.reconcile(ws, reports, summary)
            joined = " ".join(failures)
            self.assertIn(_qid(9), joined)
            self.assertIn("absent from the site file", joined)
            self.assertEqual(manifest["status"], "fail")

    def test_out_of_scope_flagged_item_is_accounted(self):
        with tempfile.TemporaryDirectory() as temp:
            entry = {"id": _qid(9), "flag": "out_of_scope",
                     "reason": "verified out of scope",
                     "stage": "validate_site",
                     "flags": ["out_of_scope"]}
            ws, reports, summary = _build(
                temp, summary_held=[8, 10], flagged_entries=[entry])
            failures, manifest = self.reconcile(ws, reports, summary)
            self.assertEqual(failures, [])
            self.assertEqual(manifest["status"], "pass")
            self.assertEqual(
                [e["id"] for e in manifest["flagged_excluded"]],
                [_qid(9)])

    def test_fact_flag_is_excluded(self):
        with tempfile.TemporaryDirectory() as temp:
            entry = {"id": EXAM + "-f001",
                     "flag": "fact_receipt_unverified",
                     "reason": "fact receipt not verified",
                     "stage": "validate_site",
                     "flags": ["fact_receipt_unverified"]}
            ws, reports, summary = _build(temp, flagged_entries=[entry])
            failures, manifest = self.reconcile(ws, reports, summary)
            self.assertEqual(failures, [])
            self.assertEqual(manifest["status"], "pass")
            self.assertEqual(
                [e["id"] for e in manifest["flagged_excluded"]],
                [EXAM + "-f001"])

    def test_already_failed_run_is_skipped(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp)
            failures, manifest = self.reconcile(
                ws, reports, summary, run_status="failed")
            self.assertEqual(failures, [])
            self.assertEqual(manifest["status"], "skipped")
            stored = json.loads(
                (reports / "reconciliation.json").read_text())
            self.assertEqual(stored["status"], "skipped")

    def test_missing_index_with_raw_dir_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp)
            (ws / "out" / EXAM / "questions-index.json").unlink()
            failures, manifest = self.reconcile(
                ws, reports, summary, require_index=True)
            joined = " ".join(failures)
            self.assertIn("questions-index.json missing", joined)
            self.assertEqual(manifest["status"], "fail")

    def test_missing_index_without_raw_dir_skips(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp)
            (ws / "out" / EXAM / "questions-index.json").unlink()
            failures, manifest = self.reconcile(
                ws, reports, summary, require_index=False)
            self.assertEqual(failures, [])
            self.assertEqual(manifest["status"], "skipped")

    def test_stub_index_skips(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp)
            (ws / "out" / EXAM / "questions-index.json").write_text(
                json.dumps({"questions": [{"id": _qid(1)},
                                          {"id": _qid(3)}]}))
            failures, manifest = self.reconcile(ws, reports, summary)
            self.assertEqual(failures, [])
            self.assertEqual(manifest["status"], "skipped")
            self.assertIn("disposition", manifest["note"])

    def test_missing_dedupe_report_skips(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp)
            (reports / "dedupe-report.json").unlink()
            failures, manifest = self.reconcile(ws, reports, summary)
            self.assertEqual(failures, [])
            self.assertEqual(manifest["status"], "skipped")
            self.assertIn("dedupe-report.json", manifest["note"])

    def test_flip_rewrites_summary_to_failed(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp, summary_held=[8, 10])
            failures, manifest = self.reconcile(ws, reports, summary)
            self.assertEqual(manifest["status"], "fail")
            draft = {"run_status": "ok", "run_exit_code": 0,
                     "held_items": summary["held_items"],
                     "flagged_items": summary["flagged_items"]}
            (reports / "public-summary.json").write_text(
                json.dumps(draft))
            (ws / "out" / EXAM / "status.json").write_text(
                json.dumps({"status": "nothing exportable yet"}))
            r3p._rewrite_summary_with_reconciliation(
                reports, EXAM, manifest, "failed", 1,
                "reconciliation (see reconciliation.json)")
            rewritten = json.loads(
                (reports / "public-summary.json").read_text())
            self.assertEqual(rewritten["run_status"], "failed")
            self.assertEqual(rewritten["run_exit_code"], 1)
            self.assertEqual(
                rewritten["run_failed_step"],
                "reconciliation (see reconciliation.json)")
            self.assertEqual(rewritten["reconciliation"]["status"], "fail")
            self.assertFalse(
                (ws / "out" / EXAM / "status.json").exists())

    def test_pass_rewrite_attaches_manifest_and_keeps_status(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp)
            failures, manifest = self.reconcile(ws, reports, summary)
            self.assertEqual(manifest["status"], "pass")
            draft = {"run_status": "ok", "run_exit_code": 0,
                     "held_items": summary["held_items"],
                     "flagged_items": summary["flagged_items"]}
            (reports / "public-summary.json").write_text(
                json.dumps(draft))
            r3p._rewrite_summary_with_reconciliation(
                reports, EXAM, manifest, "ok", 0, "")
            rewritten = json.loads(
                (reports / "public-summary.json").read_text())
            self.assertEqual(rewritten["run_status"], "ok")
            self.assertEqual(rewritten["run_exit_code"], 0)
            self.assertEqual(rewritten["reconciliation"]["status"], "pass")


if __name__ == "__main__":
    unittest.main()
