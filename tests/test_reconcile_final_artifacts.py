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
                  require_index=True, require_evidence=False):
        return r3p._reconcile_final_artifacts(
            ws, EXAM, reports, summary, run_status, require_index,
            require_evidence=require_evidence)

    def test_dedupe_kept_short_ids_resolve_to_exact_same_exam_bank_ids(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(
                temp, n_exported=45, held=(), duplicate=None)
            path = reports / "dedupe-report.json"
            doc = json.loads(path.read_text())
            doc["kept_keys"] = [f"q{n:03d}" for n in range(1, 46)]
            path.write_text(json.dumps(doc))
            failures, manifest = self.reconcile(ws, reports, summary)
            self.assertEqual(failures, [])
            self.assertEqual(manifest["counts"]["incoming"], 45)
            self.assertEqual(manifest["counts"]["exported"], 45)
            self.assertEqual(manifest["dedupe_kept_aliases"]["q001"], _qid(1))

    def _occurrence_fixture(self, temp):
        ws, reports, summary = _build(
            temp, n_exported=2, held=(), duplicate=None)
        occurrence = _qid(1) + "o2"
        run_dir = reports.parent
        for path, key in (
            (run_dir / (EXAM + ".site-format.v2.json"), "question_key"),
            (run_dir / "questions-index.json", "question_id"),
            (run_dir / "questions.json", "question_key"),
        ):
            doc = json.loads(path.read_text())
            doc["questions"][1][key] = occurrence
            path.write_text(json.dumps(doc))
        dedupe_path = reports / "dedupe-report.json"
        dedupe = json.loads(dedupe_path.read_text())
        dedupe["kept_keys"] = ["q001", "q001o2"]
        dedupe_path.write_text(json.dumps(dedupe))
        return ws, reports, summary, occurrence

    def test_dedupe_kept_occurrence_resolves_to_exact_bank_id(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary, occurrence = self._occurrence_fixture(temp)
            failures, manifest = self.reconcile(ws, reports, summary)
            self.assertEqual(failures, [])
            self.assertEqual(manifest["dedupe_kept_aliases"], {
                "q001": _qid(1), "q001o2": occurrence,
            })
            self.assertEqual(manifest["counts"]["incoming"], 2)
            self.assertEqual(manifest["counts"]["exported"], 2)
            self.assertCountEqual(manifest["incoming"], [_qid(1), occurrence])
            self.assertCountEqual(manifest["exported"], [_qid(1), occurrence])
            self.assertEqual(manifest["duplicates"], [])

    def test_dedupe_kept_occurrence_needs_exact_same_exam_bank_id(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary, _ = self._occurrence_fixture(temp)
            # Site/index still name the exact local occurrence; a foreign
            # bank row with the same suffix must not license the alias.
            bank_path = reports.parent / "questions.json"
            bank = json.loads(bank_path.read_text())
            bank["questions"][1]["question_key"] = "OTHER-q001o2"
            bank_path.write_text(json.dumps(bank))
            failures, manifest = self.reconcile(ws, reports, summary)
            self.assertTrue(failures)
            self.assertNotIn("q001o2", manifest.get("dedupe_kept_aliases", {}))

    def test_dedupe_kept_occurrence_rejects_malformed_and_foreign_ids(self):
        for bad in ("q001o", "q001O2", "q001o2o3", "OTHER-q001o2"):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as temp:
                ws, reports, summary, _ = self._occurrence_fixture(temp)
                path = reports / "dedupe-report.json"
                doc = json.loads(path.read_text())
                doc["kept_keys"][1] = bad
                path.write_text(json.dumps(doc))
                failures, manifest = self.reconcile(ws, reports, summary)
                self.assertTrue(any(bad in f for f in failures), failures)
                self.assertNotIn(bad, manifest.get("dedupe_kept_aliases", {}))

    def test_dedupe_kept_occurrence_cannot_override_removal_evidence(self):
        for removed in ("q001o2", _qid(1) + "o2"):
            with self.subTest(removed=removed), tempfile.TemporaryDirectory() as temp:
                ws, reports, summary, _ = self._occurrence_fixture(temp)
                path = reports / "dedupe-report.json"
                doc = json.loads(path.read_text())
                doc["held_keys"] = [removed]
                path.write_text(json.dumps(doc))
                failures, manifest = self.reconcile(ws, reports, summary)
                self.assertTrue(failures)
                self.assertNotIn("q001o2", manifest.get("dedupe_kept_aliases", {}))

    def test_dedupe_kept_occurrence_alias_collision_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary, occurrence = self._occurrence_fixture(temp)
            path = reports / "dedupe-report.json"
            doc = json.loads(path.read_text())
            doc["kept_keys"].append(occurrence)
            path.write_text(json.dumps(doc))
            failures, _ = self.reconcile(ws, reports, summary)
            self.assertIn("dedupe-report.json repeats kept ids: " + occurrence,
                          failures)

    def test_repeated_bank_occurrence_still_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary, occurrence = self._occurrence_fixture(temp)
            path = reports.parent / "questions.json"
            doc = json.loads(path.read_text())
            doc["questions"].append({"question_key": occurrence})
            path.write_text(json.dumps(doc))
            failures, _ = self.reconcile(ws, reports, summary)
            self.assertIn("questions.json repeats records: " + occurrence,
                          failures)

    def test_dedupe_kept_alias_collision_is_not_silently_collapsed(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp)
            path = reports / "dedupe-report.json"
            doc = json.loads(path.read_text())
            doc["kept_keys"].append("q001")
            path.write_text(json.dumps(doc))
            failures, _ = self.reconcile(ws, reports, summary)
            self.assertTrue(any("repeats kept ids: " + _qid(1) in f
                                for f in failures), failures)

    def test_dedupe_kept_unknown_and_foreign_ids_are_not_suffix_matches(self):
        for bad in ("q999", "OTHER-q001"):
            with self.subTest(bad=bad), tempfile.TemporaryDirectory() as temp:
                ws, reports, summary = _build(temp)
                path = reports / "dedupe-report.json"
                doc = json.loads(path.read_text())
                doc["kept_keys"][0] = bad
                path.write_text(json.dumps(doc))
                failures, manifest = self.reconcile(ws, reports, summary)
                self.assertTrue(any(bad in f for f in failures), failures)
                self.assertNotIn(bad, manifest.get("dedupe_kept_aliases", {}))

    def test_dedupe_kept_alias_cannot_resolve_to_removed_question(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp)
            path = reports / "dedupe-report.json"
            doc = json.loads(path.read_text())
            doc["kept_keys"].append("q010")
            path.write_text(json.dumps(doc))
            failures, manifest = self.reconcile(ws, reports, summary)
            self.assertTrue(any("q010" in f for f in failures), failures)
            self.assertNotIn("q010", manifest.get("dedupe_kept_aliases", {}))

    def test_short_removed_id_requires_matching_retained_edge_and_bank_reason(self):
        for target_ok in (True, False):
            with self.subTest(target_ok=target_ok), tempfile.TemporaryDirectory() as temp:
                ws, reports, summary = _build(temp)
                dedupe_path = reports / "dedupe-report.json"
                dedupe = json.loads(dedupe_path.read_text())
                dedupe["duplicates"][0].update(held="q010", kept="q001")
                dedupe["held_keys"] = ["q010"]
                dedupe_path.write_text(json.dumps(dedupe))
                bank_path = reports.parent / "questions.json"
                bank = json.loads(bank_path.read_text())
                bank["cannot_convert"][-1].update(
                    question_key="q010",
                    reason="duplicate_of " + ("q001" if target_ok else "q002"))
                bank_path.write_text(json.dumps(bank))
                failures, manifest = self.reconcile(ws, reports, summary)
                if target_ok:
                    self.assertEqual(failures, [])
                    self.assertEqual(manifest["counts"]["incoming"], 10)
                else:
                    self.assertTrue(any("q010" in f for f in failures), failures)

    def test_cross_view_hold_requires_explicit_held_record(self):
        for held_marker in (True, False):
            with self.subTest(held_marker=held_marker), tempfile.TemporaryDirectory() as temp:
                ws, reports, summary = _build(temp)
                bank_path = reports.parent / "questions.json"
                bank = json.loads(bank_path.read_text())
                bank["questions"].append({"question_key": _qid(8), "held": held_marker})
                bank_path.write_text(json.dumps(bank))
                failures, manifest = self.reconcile(ws, reports, summary)
                if held_marker:
                    self.assertEqual(failures, [])
                    self.assertEqual(manifest["counts"]["incoming"], 10)
                else:
                    self.assertTrue(any("repeats records" in f for f in failures), failures)

    def test_indexed_duplicate_hold_needs_matching_bank_and_dedupe_edge(self):
        for target, bank_target, ok in ((1, 1, True), (8, 8, True), (8, 9, False)):
            with self.subTest(target=target, bank_target=bank_target), tempfile.TemporaryDirectory() as temp:
                ws, reports, summary = _build(temp, duplicate=(10, target))
                ip = reports.parent / "questions-index.json"
                index = json.loads(ip.read_text())
                index["questions"].append({"question_id": _qid(10),
                                           "status": "active", "export_status": "held"})
                ip.write_text(json.dumps(index))
                dp = reports / "dedupe-report.json"
                dedupe = json.loads(dp.read_text())
                dedupe["duplicates"][0].update(held="q010", kept=f"q{target:03d}")
                dedupe["held_keys"] = ["q010"]
                dp.write_text(json.dumps(dedupe))
                bp = reports.parent / "questions.json"
                bank = json.loads(bp.read_text())
                bank["cannot_convert"][-1].update(
                    question_key="q010", reason=f"duplicate_of q{bank_target:03d}")
                bp.write_text(json.dumps(bank))
                failures, manifest = self.reconcile(ws, reports, summary)
                if ok:
                    self.assertEqual(failures, [])
                    self.assertEqual(manifest["counts"]["held"], 3)
                    self.assertEqual(manifest["counts"]["duplicates"], 0)
                    self.assertEqual(manifest["indexed_duplicate_holds"], {_qid(10): _qid(target)})
                else:
                    self.assertTrue(failures)
                    self.assertNotIn("indexed_duplicate_holds", manifest)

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

    def test_stub_index_fails(self):
        # t114 MM-08: a stub index is a BLOCKING failure for a
        # promotion candidate, not a skip with an empty failure
        # list. The rows carry no disposition at all.
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp)
            (ws / "out" / EXAM / "questions-index.json").write_text(
                json.dumps({"questions": [{"id": _qid(1)},
                                          {"id": _qid(3)}]}))
            failures, manifest = self.reconcile(ws, reports, summary)
            joined = " ".join(failures)
            self.assertIn("question_id", joined)
            self.assertEqual(manifest["status"], "fail")

    def test_stub_index_without_raw_dir_skips(self):
        # A run with no --raw-dir keeps the skip for a stub
        # index, and such a diagnostic-only run never promotes.
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp)
            (ws / "out" / EXAM / "questions-index.json").write_text(
                json.dumps({"questions": [{"id": _qid(1)},
                                          {"id": _qid(3)}]}))
            failures, manifest = self.reconcile(
                ws, reports, summary, require_index=False)
            self.assertEqual(failures, [])
            self.assertEqual(manifest["status"], "skipped")
            self.assertIn("disposition", manifest["note"])

    def test_missing_dedupe_report_fails(self):
        # t114 MM-08: a missing dedupe report is a BLOCKING
        # failure for a promotion candidate: the duplicates set
        # and part of the incoming set are unknown.
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp)
            (reports / "dedupe-report.json").unlink()
            failures, manifest = self.reconcile(
                ws, reports, summary, require_evidence=True)
            joined = " ".join(failures)
            self.assertIn("dedupe-report.json missing", joined)
            self.assertEqual(manifest["status"], "fail")

    def test_missing_dedupe_report_without_promotion_skips(self):
        # A run that never promotes keeps the old skip for a
        # missing dedupe report: the end-to-end fixtures run
        # the vendor stub without one, and their runs pass.
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp)
            (reports / "dedupe-report.json").unlink()
            failures, manifest = self.reconcile(ws, reports, summary)
            self.assertEqual(failures, [])
            self.assertEqual(manifest["status"], "skipped")
            self.assertIn("dedupe-report.json", manifest["note"])

    def test_missing_dedupe_report_without_raw_dir_skips(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp)
            (reports / "dedupe-report.json").unlink()
            failures, manifest = self.reconcile(
                ws, reports, summary, require_index=False)
            self.assertEqual(failures, [])
            self.assertEqual(manifest["status"], "skipped")
            self.assertIn("dedupe-report.json", manifest["note"])

    def test_non_json_index_fails(self):
        # A present-but-unreadable index fails closed for every
        # run: it is evidence that exists but cannot be parsed,
        # not an absent file.
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp)
            (ws / "out" / EXAM / "questions-index.json").write_text(
                "{not json")
            failures, manifest = self.reconcile(ws, reports, summary)
            joined = " ".join(failures)
            self.assertIn("not valid JSON", joined)
            self.assertEqual(manifest["status"], "fail")

    def test_repeated_index_rows_fail_and_name_id(self):
        # Occurrence counts before set math: a repeated index
        # ID is a failure, not a silent collapse into the set.
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp)
            index_path = ws / "out" / EXAM / "questions-index.json"
            doc = json.loads(index_path.read_text())
            doc["questions"].append(
                {"question_id": _qid(8), "export_status": "held",
                 "status": "active"})
            index_path.write_text(json.dumps(doc))
            failures, manifest = self.reconcile(ws, reports, summary)
            joined = " ".join(failures)
            self.assertIn(_qid(8), joined)
            self.assertIn("repeats rows", joined)
            self.assertEqual(manifest["status"], "fail")

    def test_index_overlap_exported_and_held_fails(self):
        # An ID counted as both exported and held is a
        # disposition overlap, validated before set math.
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp)
            index_path = ws / "out" / EXAM / "questions-index.json"
            doc = json.loads(index_path.read_text())
            doc["questions"].append(
                {"question_id": _qid(1), "export_status": "held",
                 "status": "active"})
            index_path.write_text(json.dumps(doc))
            failures, manifest = self.reconcile(ws, reports, summary)
            joined = " ".join(failures)
            self.assertIn(_qid(1), joined)
            self.assertIn("both exported and held", joined)
            self.assertEqual(manifest["status"], "fail")

    def test_malformed_site_header_fails(self):
        # A site header count that is not an integer is
        # malformed evidence, not an optional hint.
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp, header="7")
            failures, manifest = self.reconcile(ws, reports, summary)
            joined = " ".join(failures)
            self.assertIn("question_count", joined)
            self.assertIn("not an integer", joined)
            self.assertEqual(manifest["status"], "fail")

    def test_missing_bank_fails(self):
        # A missing questions.json bank is a BLOCKING failure
        # for a promotion candidate: the incoming set is unknown.
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp)
            (ws / "out" / EXAM / "questions.json").unlink()
            failures, manifest = self.reconcile(
                ws, reports, summary, require_evidence=True)
            joined = " ".join(failures)
            self.assertIn("questions.json missing", joined)
            self.assertEqual(manifest["status"], "fail")

    def test_missing_bank_without_promotion_keeps_note(self):
        # A run that never promotes keeps the old note for a
        # missing bank, with incoming from dedupe keys only.
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp)
            (ws / "out" / EXAM / "questions.json").unlink()
            failures, manifest = self.reconcile(ws, reports, summary)
            self.assertNotIn("questions.json missing",
                             " ".join(failures))
            self.assertIn("questions.json missing",
                          manifest.get("note") or "")

    def test_repeated_bank_rows_fail_and_name_id(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp)
            bank_path = ws / "out" / EXAM / "questions.json"
            doc = json.loads(bank_path.read_text())
            doc["questions"].append({"question_key": _qid(1)})
            bank_path.write_text(json.dumps(doc))
            failures, manifest = self.reconcile(ws, reports, summary)
            joined = " ".join(failures)
            self.assertIn(_qid(1), joined)
            self.assertIn("repeats records", joined)
            self.assertEqual(manifest["status"], "fail")

    def test_non_json_dedupe_fails(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports, summary = _build(temp)
            (reports / "dedupe-report.json").write_text("{not json")
            failures, manifest = self.reconcile(ws, reports, summary)
            joined = " ".join(failures)
            self.assertIn("dedupe-report.json is not valid JSON", joined)
            self.assertEqual(manifest["status"], "fail")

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


class AZ305FixtureTests(unittest.TestCase):
    """t114 M2-15 builder part: the AZ-305 fixture.

    Stored run 48506621117: 339 index rows (36 exported, 303
    held), public held 287, 16 missing (q003, q011, q064, q066,
    q070, q077, q082, q166, q169, q183, q184, q197, q221, q285,
    q317, q319), split 369 starts, 369 answers, 339 items.
    The 16 missing ids are the real ones; the other rows are
    synthetic companions that keep the counts exact.
    """
    EXAM305 = "AZ-305"
    MISSING = ["q003", "q011", "q064", "q066", "q070", "q077", "q082",
               "q166", "q169", "q183", "q184", "q197", "q221", "q285",
               "q317", "q319"]

    def _az305(self, root, flagged_missing=False):
        ws = Path(root)
        run_dir = ws / "out" / self.EXAM305
        (run_dir / "phase-reports").mkdir(parents=True)
        (run_dir / "export").mkdir(parents=True)
        (run_dir / "extracted").mkdir(parents=True)
        exported = ["AZ-305-q%03d" % n for n in range(700, 736)]
        held = ["AZ-305-" + m for m in self.MISSING]
        held += ["AZ-305-q%03d" % n for n in range(340, 627)]
        assert len(exported) == 36 and len(held) == 303
        site = {"question_count": len(exported),
                "questions": [{"question_key": k} for k in exported]}
        (run_dir / "AZ-305.site-format.v2.json").write_text(
            json.dumps(site))
        rows = ([{"question_id": k, "export_status": "exported",
                  "status": "active"} for k in exported]
                + [{"question_id": k, "export_status": "held",
                    "status": "active"} for k in held])
        (run_dir / "questions-index.json").write_text(
            json.dumps({"questions": rows}))
        missing = {"AZ-305-" + m for m in self.MISSING}
        cannot = [{"question_key": k, "reason": "ocr_low"}
                  for k in held if k not in missing]
        (run_dir / "export" / "cannot-convert.json").write_text(
            json.dumps(cannot))
        (run_dir / "phase-reports" / "research-worklist.json"
         ).write_text(json.dumps({"exported_question_count": 36}))
        (run_dir / "phase-reports" / "dedupe-report.json").write_text(
            json.dumps({"counts": {"questions_in": 339},
                        "duplicates": [], "kept_keys": [],
                        "held_keys": []}))
        bank = {"questions": [{"question_key": k} for k in exported],
                "cannot_convert": [{"question_key": k} for k in held],
                "counts": {"total": 339}}
        (run_dir / "questions.json").write_text(json.dumps(bank))
        split = {"question_starts_found": 369,
                 "answer_markers_found": 369, "items": 339,
                 "split_mode": "question_starts", "fallback": 0,
                 "lab": 0, "blocks_held": 0, "mismatch": False}
        (run_dir / "extracted" / "split_report.json").write_text(
            json.dumps(split))
        if flagged_missing:
            fid = {"items": [
                {"question_key": "AZ-305-" + m, "status": "held",
                 "flags": ["ocr_below_threshold"
                           if m in ("q066", "q169")
                           else "answer_count_mismatch"]}
                for m in self.MISSING]}
            (run_dir / "export" / "fidelity.json").write_text(
                json.dumps(fid))
        return ws, run_dir / "phase-reports"

    def test_index_recovery_restores_the_16_missing_holds(self):
        # The 16 sit in the index only: not in cannot-convert,
        # not flagged. The summary recovers them from the final
        # validated disposition.
        with tempfile.TemporaryDirectory() as tmp:
            ws, reports = self._az305(tmp)
            summary = r3p._write_public_summary(
                reports, self.EXAM305, {}, "ok", 0, "")
            self.assertEqual(summary["held_count"], 303)
            self.assertEqual(summary["flagged_count"], 0)
            held_ids = {e["id"] for e in summary["held_items"]}
            for m in self.MISSING:
                self.assertIn("AZ-305-" + m, held_ids)
            self.assertEqual(summary["exported_question_count"], 36)

    def test_flagged_missing_holds_move_back_to_held(self):
        # The 16 sit in fidelity as flagged rows (the stored
        # shape: 14 answer_count_mismatch, 2 ocr_below_threshold)
        # but none is in the site file. They move back to held
        # with their flag as the reason, and no off-site id stays
        # flagged as shipped.
        with tempfile.TemporaryDirectory() as tmp:
            ws, reports = self._az305(tmp, flagged_missing=True)
            summary = r3p._write_public_summary(
                reports, self.EXAM305, {}, "ok", 0, "")
            self.assertEqual(summary["held_count"], 303)
            self.assertEqual(summary["flagged_count"], 0)
            by_id = {e["id"]: e for e in summary["held_items"]}
            for m in self.MISSING:
                entry = by_id["AZ-305-" + m]
                want = ("ocr_below_threshold" if m in ("q066", "q169")
                        else "answer_count_mismatch")
                self.assertEqual(entry["reason"], want)

    def test_intake_fails_on_369_starts_339_items(self):
        # The pre-split accounting fails naming the counts: 369
        # starts, 339 emitted, 30 records lost without an
        # occurrence identity.
        with tempfile.TemporaryDirectory() as tmp:
            ws, reports = self._az305(tmp)
            summary = r3p._write_public_summary(
                reports, self.EXAM305, {}, "ok", 0, "")
            self.assertEqual(summary["held_count"], 303)
            failures, manifest = r3p._reconcile_final_artifacts(
                ws, self.EXAM305, reports, summary, "ok",
                require_index=True)
            joined = " ".join(failures)
            self.assertIn("369 question starts", joined)
            self.assertIn("emitted 339 items", joined)
            self.assertIn("30 records lost", joined)
            self.assertEqual(manifest["status"], "fail")
            intake = manifest["intake"]
            self.assertTrue(intake["available"])
            self.assertEqual(intake["starts"], 369)
            self.assertEqual(intake["answers"], 369)
            self.assertEqual(intake["emitted"], 339)
            self.assertEqual(intake["index_rows"], 339)
            self.assertEqual(intake["distinct_incoming"], 339)
            self.assertEqual(intake["bank_total"], 339)

    def test_repeated_number_fixture_fails_on_silent_loss(self):
        # Synthetic repeated numbers: 5 starts, 5 answers, 2
        # items out (the split_items probe: 5,5,6,6,6 emits 2,
        # 3 lost, last occurrence wins, silently). The
        # reconciler fails naming the loss.
        with tempfile.TemporaryDirectory() as tmp:
            ws, reports, summary = _build(tmp)
            split = {"question_starts_found": 5,
                     "answer_markers_found": 5, "items": 2,
                     "split_mode": "question_starts"}
            run_dir = ws / "out" / EXAM
            (run_dir / "extracted").mkdir(parents=True, exist_ok=True)
            (run_dir / "extracted" / "split_report.json").write_text(
                json.dumps(split))
            failures, manifest = r3p._reconcile_final_artifacts(
                ws, EXAM, reports, summary, "ok",
                require_index=True)
            joined = " ".join(failures)
            self.assertIn("5 question starts", joined)
            self.assertIn("emitted 2 items", joined)
            self.assertIn("3 records lost", joined)
            self.assertEqual(manifest["status"], "fail")

    def test_matching_split_passes_and_reports_intake(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws, reports, summary = _build(tmp)
            split = {"question_starts_found": 10,
                     "answer_markers_found": 10, "items": 10,
                     "split_mode": "question_starts"}
            run_dir = ws / "out" / EXAM
            (run_dir / "extracted").mkdir(parents=True, exist_ok=True)
            (run_dir / "extracted" / "split_report.json").write_text(
                json.dumps(split))
            failures, manifest = r3p._reconcile_final_artifacts(
                ws, EXAM, reports, summary, "ok",
                require_index=True)
            self.assertEqual(failures, [])
            self.assertEqual(manifest["status"], "pass")
            intake = manifest["intake"]
            self.assertTrue(intake["available"])
            self.assertEqual(intake["starts"], 10)
            self.assertEqual(intake["emitted"], 10)
            # 10 split items: 9 index rows plus 1 removed
            # duplicate carried by the dedupe report.
            self.assertEqual(intake["index_rows"], 9)
            self.assertEqual(intake["distinct_incoming"], 10)

    def test_absent_split_report_records_intake_unavailable(self):
        with tempfile.TemporaryDirectory() as tmp:
            ws, reports, summary = _build(tmp)
            failures, manifest = r3p._reconcile_final_artifacts(
                ws, EXAM, reports, summary, "ok",
                require_index=True)
            self.assertEqual(failures, [])
            self.assertEqual(manifest["status"], "pass")
            self.assertFalse(manifest["intake"]["available"])


class TwoPrefixFixtureTests(unittest.TestCase):
    """t114 CX-01 runner part: the two-prefix fixture.

    TEST-SHIP-q004 ships, TEST-SHIP-ALT-q004 is held, and the
    bare q004 is quarantined even with a single-target alias
    naming the shipped one: resolve_ids needs exactly one
    candidate in the full trusted universe, and there are two.
    Exact full ids keep their dispositions, and a unique
    approved alias resolves a bare id whose suffix has exactly
    one candidate.
    """

    def _summary_run_dir(self, root, site_ids, held, aliases=None,
                         fidelity=None):
        """A run dir with a site file, cannot-convert holds, an
        alias table, and fidelity rows, for _write_public_summary.
        """
        ws = Path(root)
        run_dir = ws / "out" / EXAM
        (run_dir / "phase-reports").mkdir(parents=True)
        (run_dir / "export").mkdir(parents=True)
        site = {"question_count": len(site_ids),
                "questions": [{"question_key": k} for k in site_ids]}
        (run_dir / (EXAM + ".site-format.v2.json")).write_text(
            json.dumps(site))
        cannot = [{"question_key": k, "reason": r}
                  for k, r in held]
        (run_dir / "export" / "cannot-convert.json").write_text(
            json.dumps(cannot))
        if aliases is not None:
            (run_dir / "aliases.json").write_text(json.dumps(aliases))
        if fidelity is not None:
            (run_dir / "export" / "fidelity.json").write_text(
                json.dumps({"items": fidelity}))
        return run_dir / "phase-reports"

    def _fid(self, key, status, flags):
        return {"question_key": key, "status": status, "flags": flags}

    def _bare_sidecar(self, qid):
        return {"schema_version": 1, "exam": EXAM, "items": [
            {"question_key": qid,
             "flags": ["domain_unmapped"],
             "flag_reason": "No domains file exists for this exam.",
             "confidence_pct": 30, "confidence_source": "fallback",
             "reviewer_needed": False},
        ]}

    def test_bare_q004_quarantined_with_single_target_alias(self):
        with tempfile.TemporaryDirectory() as tmp:
            reports = self._summary_run_dir(
                tmp, [EXAM + "-q004"],
                [(EXAM + "-ALT-q004",
                  "duplicate_of " + EXAM + "-q003"),
                 ("q004", "held: no official source")],
                aliases={"q004": EXAM + "-q004"},
                fidelity=[self._fid(EXAM + "-q004", "exported",
                                    ["domain_unmapped"])])
            summary = r3p._write_public_summary(
                reports, EXAM, {}, "ok", 0, "",
                ready_flags=self._bare_sidecar("q004"))
            # The shipped id stays flagged; the held full id
            # stays held; the bare id moves back to held with
            # the ambiguity diagnostic.
            self.assertEqual([e["id"] for e in summary["flagged_items"]],
                             [EXAM + "-q004"])
            self.assertEqual([e["id"] for e in summary["held_items"]],
                             [EXAM + "-ALT-q004", "q004"])
            bare = [e for e in summary["held_items"]
                    if e["id"] == "q004"][0]
            self.assertIn("ambiguous_bare_id", bare["fix_hint"])

    def test_exact_full_ids_keep_dispositions(self):
        with tempfile.TemporaryDirectory() as tmp:
            reports = self._summary_run_dir(
                tmp, [EXAM + "-q004"],
                [(EXAM + "-ALT-q004",
                  "duplicate_of " + EXAM + "-q003")],
                aliases={"q004": EXAM + "-q004"},
                fidelity=[self._fid(EXAM + "-q004", "exported",
                                    ["domain_unmapped"])])
            summary = r3p._write_public_summary(
                reports, EXAM, {}, "ok", 0, "")
            self.assertEqual([e["id"] for e in summary["flagged_items"]],
                             [EXAM + "-q004"])
            self.assertEqual([e["id"] for e in summary["held_items"]],
                             [EXAM + "-ALT-q004"])

    def test_unique_approved_alias_resolves(self):
        with tempfile.TemporaryDirectory() as tmp:
            reports = self._summary_run_dir(
                tmp, [EXAM + "-q004"],
                [("q004", "held: no official source")],
                aliases={"q004": EXAM + "-q004"},
                fidelity=[self._fid(EXAM + "-q004", "exported",
                                    ["domain_unmapped"])])
            summary = r3p._write_public_summary(
                reports, EXAM, {}, "ok", 0, "",
                ready_flags=self._bare_sidecar("q004"))
            self.assertEqual([e["id"] for e in summary["flagged_items"]],
                             [EXAM + "-q004", "q004"])
            self.assertEqual(summary["held_count"], 0)


class FinishRunOrchestratorTests(unittest.TestCase):
    """t114 MM-08: the promoter runs only after reconciliation passes.

    _finish_run is the final boundary: draft summary, reconcile,
    then promote. A recording run_cmd stub stands in for
    promote_ready_exam.py: it records the call and writes the
    promotion.json the real promoter would write, but creates no
    destination. Every failure case must give a nonzero exit and
    zero promoter calls.
    """

    def _orchestrator_build(self, root, cannot_held=None,
                            cannot_extra=None, **kwargs):
        """A _build fixture plus the export cannot-convert.json
        _write_public_summary reads, so the draft summary holds
        exactly the index held rows plus the removed duplicate.
        cannot_held names the rows written to cannot-convert
        (default: the index held rows); cannot_extra names
        extra cannot-convert rows for ids with no index row
        (a phantom hold the reconciler must reject).
        """
        ws, reports, summary = _build(root, **kwargs)
        run_dir = ws / "out" / EXAM
        held = kwargs.get("held", (8, 9))
        duplicate = kwargs.get("duplicate", (10, 1))
        if cannot_held is None:
            cannot_held = held
        cannot = [{"question_key": _qid(n), "reason": "ocr_low"}
                  for n in cannot_held]
        for qid, reason in (cannot_extra or []):
            cannot.append({"question_key": qid, "reason": reason})
        if duplicate is not None:
            cannot.append({"question_key": _qid(duplicate[0]),
                           "reason": "duplicate_of " + _qid(duplicate[1])})
        (run_dir / "export").mkdir(parents=True, exist_ok=True)
        (run_dir / "export" / "cannot-convert.json").write_text(
            json.dumps(cannot))
        # t183: genuine run sources for the package integrity
        # inputs writer. The writer derives the inputs file in
        # the finalizer; no test hand-writes it. Site questions
        # carry a merged explanation, the ready-flags sidecar
        # flags q001, and the receipt report verified one
        # receipt.
        n_exp = kwargs.get("n_exported", 7)
        site_path = run_dir / (EXAM + ".site-format.v2.json")
        site_doc = json.loads(site_path.read_text())
        site_doc["exam"].update(vendor="Fixture", certification="Demo", name="Demo")
        for question in site_doc["questions"]:
            question.update(version=1, domain="Basics")
            question["answer"] = {"explanation": "Synthetic."}
        site_path.write_text(json.dumps(site_doc))
        review_dir = run_dir / "review"
        review_dir.mkdir(parents=True, exist_ok=True)
        (review_dir / ("ready-flags-%s.json" % EXAM)).write_text(
            json.dumps({
                "rule": "t436u", "exam": EXAM,
                "items": [{"question_key": _qid(1),
                           "flags": ["domain_unmapped"]}],
                "facts": []}))
        (reports / "receipt-verification.json").write_text(
            json.dumps({
                "status": "stored_source_integrity_consistent"
                          "_pending_semantic_review",
                "receipt_count": 1,
                "entries": [{"receipt": "r1.source.json",
                             "sha256": "a" * 64}],
                "errors": [], "error_count": 0}))
        return ws, reports

    def _finish(self, ws, reports, events, calls, run_status="ok",
                require_index=True, promote=True):
        """Call _finish_run with a recording promoter stub."""
        real_run_cmd = r3p.run_cmd
        real_reconcile = r3p._reconcile_final_artifacts

        def recording_run_cmd(cmd, cwd=None, allowed=(0,)):
            calls.append([str(c) for c in cmd])
            if any("promote_ready_exam.py" in c for c in cmd):
                events.append("promote")
                (reports / "promotion.json").write_text(json.dumps({
                    "status": "ready", "blockers": []}))
            return 0

        def recording_reconcile(*args, **kwargs):
            events.append("reconcile")
            return real_reconcile(*args, **kwargs)

        r3p.run_cmd = recording_run_cmd
        r3p._reconcile_final_artifacts = recording_reconcile
        cmd = [sys.executable, "promote_ready_exam.py",
               "--exam", EXAM]
        if promote:
            cmd.append("--promote")
        try:
            return r3p._finish_run(
                ws, EXAM, reports, {}, run_status,
                0 if run_status == "ok" else 1, "",
                None, None, None, None, [], [], None, cmd,
                require_index=require_index)
        finally:
            r3p.run_cmd = real_run_cmd
            r3p._reconcile_final_artifacts = real_reconcile

    def _assert_blocked(self, reports, calls, code):
        self.assertNotEqual(code, 0)
        self.assertEqual(calls, [])
        self.assertFalse((reports / "promotion.json").is_file())
        summary = json.loads(
            (reports / "public-summary.json").read_text())
        self.assertEqual(summary["run_status"], "failed")
        self.assertIs(summary["publish_ready"], False)
        self.assertEqual(summary["reconciliation"]["status"], "fail")

    def test_clean_run_reaches_promoter_only_after_pass(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports = self._orchestrator_build(temp)
            events, calls = [], []
            code = self._finish(ws, reports, events, calls)
            self.assertEqual(code, 0)
            self.assertEqual(events, ["reconcile", "promote"])
            self.assertEqual(len(calls), 1)
            self.assertIn("promote_ready_exam.py", calls[0][1])
            self.assertTrue((reports / "promotion.json").is_file())
            summary = json.loads(
                (reports / "public-summary.json").read_text())
            self.assertEqual(summary["run_status"], "ok")
            self.assertEqual(summary["reconciliation"]["status"], "pass")
            self.assertTrue(summary["phases_built"]["promotion"])
            self.assertEqual(summary["promotion"], "ready")

    def test_absent_dedupe_blocks_promotion(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports = self._orchestrator_build(temp)
            (reports / "dedupe-report.json").unlink()
            events, calls = [], []
            code = self._finish(ws, reports, events, calls)
            self._assert_blocked(reports, calls, code)
            self.assertEqual(events, ["reconcile"])

    def test_stub_index_blocks_promotion(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports = self._orchestrator_build(temp)
            (ws / "out" / EXAM / "questions-index.json").write_text(
                json.dumps({"questions": [{"id": _qid(1)},
                                          {"id": _qid(3)}]}))
            events, calls = [], []
            code = self._finish(ws, reports, events, calls)
            self._assert_blocked(reports, calls, code)

    def test_non_json_index_blocks_promotion(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports = self._orchestrator_build(temp)
            (ws / "out" / EXAM / "questions-index.json").write_text(
                "{not json")
            events, calls = [], []
            code = self._finish(ws, reports, events, calls)
            self._assert_blocked(reports, calls, code)

    def test_repeated_index_rows_block_promotion(self):
        with tempfile.TemporaryDirectory() as temp:
            ws, reports = self._orchestrator_build(temp)
            index_path = ws / "out" / EXAM / "questions-index.json"
            doc = json.loads(index_path.read_text())
            doc["questions"].append(
                {"question_id": _qid(8), "export_status": "held",
                 "status": "active"})
            index_path.write_text(json.dumps(doc))
            events, calls = [], []
            code = self._finish(ws, reports, events, calls)
            self._assert_blocked(reports, calls, code)

    def test_malformed_header_repaired_by_t134_reporting(self):
        # t160 union: t134 reporting resets exam.question_count
        # to the exported array length in _write_public_summary,
        # so a malformed header is repaired before reconciliation
        # instead of blocking promotion. The repaired header must
        # equal the exported count and reconciliation must pass.
        with tempfile.TemporaryDirectory() as temp:
            ws, reports = self._orchestrator_build(temp, header="7")
            events, calls = [], []
            code = self._finish(ws, reports, events, calls)
            self.assertEqual(code, 0)
            self.assertEqual(events, ["reconcile", "promote"])
            site = json.loads(
                (ws / "out" / EXAM
                 / (EXAM + ".site-format.v2.json")).read_text())
            self.assertEqual(site["exam"]["question_count"],
                             len(site["questions"]))

    def test_late_hold_leak_blocks_promotion(self):
        # A phantom hold: the draft summary holds an id with no
        # index row (a hold that leaked in after the disposition
        # was validated). The index recovery cannot heal it (the
        # index never held it), reconciliation fails naming it,
        # and the promoter never runs.
        with tempfile.TemporaryDirectory() as temp:
            ws, reports = self._orchestrator_build(
                temp, cannot_extra=[(_qid(11), "ocr_low")])
            events, calls = [], []
            code = self._finish(ws, reports, events, calls)
            self._assert_blocked(reports, calls, code)
            summary = json.loads(
                (reports / "public-summary.json").read_text())
            self.assertIn(_qid(11), " ".join(
                summary["reconciliation"]["failures"]))

    def test_skipped_reconciliation_dry_run_still_evaluates(self):
        # A diagnostic-only run (no --raw-dir) never promotes,
        # but its dry-run promoter still evaluates and writes
        # promotion.json, as the end-to-end runs rely on. The
        # run dir carries no index, dedupe or bank, so
        # reconciliation skips instead of passing.
        with tempfile.TemporaryDirectory() as temp:
            ws, reports = self._orchestrator_build(temp)
            (ws / "out" / EXAM / "questions-index.json").unlink()
            (reports / "dedupe-report.json").unlink()
            (ws / "out" / EXAM / "questions.json").unlink()
            events, calls = [], []
            code = self._finish(ws, reports, events, calls,
                                require_index=False, promote=False)
            self.assertEqual(code, 0)
            self.assertEqual(events, ["reconcile", "promote"])
            self.assertEqual(len(calls), 1)
            self.assertNotIn("--promote", calls[0])
            self.assertTrue((reports / "promotion.json").is_file())
            summary = json.loads(
                (reports / "public-summary.json").read_text())
            self.assertEqual(summary["run_status"], "ok")
            self.assertEqual(summary["reconciliation"]["status"],
                             "skipped")

    def test_skipped_reconciliation_with_promote_is_blocking(self):
        # A skipped reconciliation with a real promotion request
        # is a blocking failure: no promoter call, exit 1, and
        # the summary is flipped to failed.
        with tempfile.TemporaryDirectory() as temp:
            ws, reports = self._orchestrator_build(temp)
            (ws / "out" / EXAM / "questions-index.json").unlink()
            (reports / "dedupe-report.json").unlink()
            (ws / "out" / EXAM / "questions.json").unlink()
            events, calls = [], []
            code = self._finish(ws, reports, events, calls,
                                require_index=False, promote=True)
            self.assertNotEqual(code, 0)
            self.assertEqual(calls, [])
            self.assertFalse((reports / "promotion.json").is_file())
            summary = json.loads(
                (reports / "public-summary.json").read_text())
            self.assertEqual(summary["run_status"], "failed")
            self.assertIs(summary["publish_ready"], False)
            self.assertEqual(summary["reconciliation"]["status"],
                             "skipped")

    def test_failed_run_with_promote_never_promotes(self):
        # A pass with an already failed run status never reaches
        # the promoter with --promote.
        with tempfile.TemporaryDirectory() as temp:
            ws, reports = self._orchestrator_build(temp)
            events, calls = [], []
            code = self._finish(ws, reports, events, calls,
                                run_status="failed", promote=True)
            self.assertNotEqual(code, 0)
            self.assertEqual(calls, [])
            self.assertEqual(events, ["reconcile"])
            self.assertFalse((reports / "promotion.json").is_file())

    def test_second_validation_no_report_preserves_earlier_holds(self):
        # t69u B06 through the t114 orchestrator: a revalidation
        # that wrote no report must preserve every earlier hold.
        with tempfile.TemporaryDirectory() as temp:
            out_dir = Path(temp)
            saved_report = [{"id": _qid(150),
                             "reason": "held_validate_site",
                             "stage": "validate_site",
                             "fix_hint": "fix the question"}]
            saved_file = [{"id": _qid(150),
                           "reason": "held_validate_site",
                           "stage": "validate_site",
                           "fix_hint": "fix the question"}]
            held = r3p._merge_earlier_validate_holds(
                out_dir, saved_report, saved_file)
            self.assertEqual(held, saved_report)
            failure = json.loads(
                (out_dir / "validate-site-revalidation-failure.json"
                 ).read_text())
            self.assertEqual(failure["status"], "revalidation_no_report")
            self.assertEqual(failure["saved_report_held"], saved_report)
            restored = json.loads(
                (out_dir / "validate-site-held.json").read_text())
            self.assertEqual(restored, saved_file)
            report = json.loads(
                (out_dir / "validate-site.json").read_text())
            self.assertFalse(report["pass"])
            self.assertEqual(report["held"], saved_report)


if __name__ == "__main__":
    unittest.main()


def test_final_artifacts_reject_removed_duplicate_of_held_target(tmp_path):
    ws, reports, summary = _build(tmp_path, duplicate=(10, 8))
    failures, manifest = r3p._reconcile_final_artifacts(
        ws, EXAM, reports, summary, "ok", True)
    assert manifest["status"] == "fail", failures
    assert any(_qid(10) in f and _qid(8) in f and "not exported" in f
               for f in failures), failures
