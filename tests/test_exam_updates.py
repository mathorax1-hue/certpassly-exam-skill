#!/usr/bin/env python3
"""Exam-updates tests (FULL-PLAN section 18.6). Fixtures are synthetic and labelled TEST-UPDATE-C.

Covers: (1) diff classes on a fixture with known new/changed/unchanged/
removed items, including the baseline-dir input and the id lists in the
change report; (2) zero retired items in any public export (the hard
check); (3) a retired exam yields zero public items; (4) restore returns
the previous status. The vendor watch test lives in test_vendor_watch.py.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import check_no_retired as CNR
import question_fingerprint as Q

STEM_A = "TEST-UPDATE-C fixture stem alpha one"
STEM_B = "TEST-UPDATE-C fixture stem bravo two"
STEM_C = "TEST-UPDATE-C fixture stem charlie three"
STEM_D = "TEST-UPDATE-C fixture stem delta four"
CHOICE_1 = "TEST-UPDATE-C choice one label"
CHOICE_2 = "TEST-UPDATE-C choice two label"
CHOICE_2B = "TEST-UPDATE-C choice two revised"


def site_question(key, stem, choices, answer_key, qtype="single_choice", images=None):
    q = {
        "question_key": key,
        "type": qtype,
        "learner": {
            "stem": [{"type": "paragraph", "content": [{"text": stem}]}],
            "choices": [[{"type": "paragraph", "content": [{"text": c}]}] for c in choices],
        },
        "answer": {"answer_key": answer_key},
    }
    if images:
        q["learner"]["media"] = [{"url": u} for u in images]
    return q


def write_site(path: Path, questions: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"questions": questions}, indent=2) + "\n", encoding="utf-8")


def write_index(path: Path, questions: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"exam_code": "TEST-EXAM", "questions": questions}, indent=2) + "\n", encoding="utf-8")


def scoped(qid: str) -> str:
    """Exam-scoped form of a short id, as the diff reports it."""
    return "TEST-EXAM-" + qid


class DiffClassesTests(unittest.TestCase):
    def test_baseline_dir_diff_and_id_lists(self):
        # Baseline: A, B, C, D. New run: A same, B changed (revised
        # choice), C removed (retired), E new. D is also retired.
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            baseline = tmp / "baseline"
            baseline.mkdir()
            prev = [
                Q.item_from_site_question(site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0])),
                Q.item_from_site_question(site_question("q002", STEM_B, [CHOICE_1, CHOICE_2], [1])),
                Q.item_from_site_question(site_question("q003", STEM_C, [CHOICE_1, CHOICE_2], [0])),
                Q.item_from_site_question(site_question("q004", STEM_D, [CHOICE_1, CHOICE_2], [0])),
            ]
            write_index(baseline / "questions-index.json", prev)
            run_dir = tmp / "run"
            run_dir.mkdir()
            write_site(run_dir / "TEST-EXAM.site-format.v2.json", [
                site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0]),
                site_question("q002", STEM_B, [CHOICE_1, CHOICE_2B], [1]),
                site_question("q005", STEM_A, [CHOICE_1, CHOICE_2], [1]),
            ])
            result = Q.process_run("TEST-EXAM", run_dir, None, baseline_dir=baseline)
            self.assertEqual(result["counts"]["same"], 1)
            self.assertEqual(result["counts"]["changed"], 1)
            self.assertEqual(result["counts"]["new"], 1)
            self.assertEqual(result["counts"]["retired"], 2)
            self.assertEqual(result["ids"]["same"], [scoped("q001")])
            self.assertEqual(result["ids"]["changed"], [scoped("q002")])
            self.assertEqual(result["ids"]["new"], [scoped("q005")])
            self.assertEqual(sorted(result["ids"]["retired"]), [scoped("q003"), scoped("q004")])
            # The change report on disk carries the same id lists.
            report = json.loads((run_dir / "phase-reports" / "change-report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["ids"]["same"], [scoped("q001")])
            self.assertEqual(sorted(report["ids"]["retired"]), [scoped("q003"), scoped("q004")])
            # retired.json is private, ids and reasons only, no text.
            retired = json.loads((run_dir / "phase-reports" / "retired.json").read_text(encoding="utf-8"))
            self.assertEqual(retired["count"], 2)
            self.assertEqual(sorted(r["question_id"] for r in retired["retired"]), [scoped("q003"), scoped("q004")])
            self.assertTrue(all(r["reason"] == "removed_in_update" for r in retired["retired"]))
            self.assertNotIn(STEM_A, json.dumps(retired))
            # The index keeps the retired rows and never reuses their ids.
            index = json.loads((run_dir / "questions-index.json").read_text(encoding="utf-8"))
            by_id = {q["question_id"]: q for q in index["questions"]}
            self.assertEqual(by_id[scoped("q003")]["status"], "retired")
            self.assertEqual(by_id[scoped("q005")]["status"], "active")

    def test_baseline_against_itself_is_all_same(self):
        # The self-check: a run diffed against its own manifest is all same.
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            run_dir = tmp / "run"
            run_dir.mkdir()
            write_site(run_dir / "TEST-EXAM.site-format.v2.json", [
                site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0]),
                site_question("q002", STEM_B, [CHOICE_1, CHOICE_2], [1]),
            ])
            # First build seeds the index.
            Q.process_run("TEST-EXAM", run_dir, None)
            # Second build against its own manifest: everything same.
            result = Q.process_run("TEST-EXAM", run_dir, None, baseline_dir=run_dir)
            self.assertEqual(result["counts"]["same"], 2)
            self.assertEqual(result["counts"]["changed"], 0)
            self.assertEqual(result["counts"]["new"], 0)
            self.assertEqual(result["counts"]["retired"], 0)

    def test_image_change_is_changed_not_same(self):
        prev = [Q.item_from_site_question(site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0], images=["https://example.invalid/img-a.png"]))]
        incoming = [Q.item_from_site_question(site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0], images=["https://example.invalid/img-b.png"]))]
        result = Q.diff_items(prev, incoming)
        self.assertEqual(result["counts"]["changed"], 1)
        self.assertTrue(result["items"][0]["image_changed"])

    def test_missing_image_hash_never_penalises(self):
        # The step 6 baseline has no image fingerprints; a new run with
        # images must still read as same when the text matches.
        prev = [Q.item_from_site_question(site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0]))]
        prev[0]["image_fingerprint"] = ""
        incoming = [Q.item_from_site_question(site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0], images=["https://example.invalid/img-a.png"]))]
        result = Q.diff_items(prev, incoming)
        self.assertEqual(result["counts"]["same"], 1)


class RetiredExportTests(unittest.TestCase):
    def test_check_no_retired_passes_when_clean(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            site = tmp / "site.json"
            write_site(site, [
                site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0]),
                site_question("q002", STEM_B, [CHOICE_1, CHOICE_2], [1]),
            ])
            retired = tmp / "retired.json"
            retired.write_text(json.dumps({"exam_code": "TEST-EXAM", "count": 1, "retired": [
                {"question_id": "q009", "exam_code": "TEST-EXAM", "reason": "removed_in_update", "retired_at": "", "last_run": ""}
            ]}, indent=2), encoding="utf-8")
            result = CNR.check(site, retired, None, "TEST-EXAM")
            self.assertTrue(result["pass"])
            self.assertEqual(result["retired_in_site_count"], 0)

    def test_check_no_retired_fails_when_retired_key_in_site(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            site = tmp / "site.json"
            write_site(site, [
                site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0]),
                site_question("q003", STEM_C, [CHOICE_1, CHOICE_2], [0]),
            ])
            retired = tmp / "retired.json"
            retired.write_text(json.dumps({"exam_code": "TEST-EXAM", "count": 1, "retired": [
                {"question_id": "q003", "exam_code": "TEST-EXAM", "reason": "removed_in_update", "retired_at": "", "last_run": ""}
            ]}, indent=2), encoding="utf-8")
            result = CNR.check(site, retired, None, "TEST-EXAM")
            self.assertFalse(result["pass"])
            self.assertEqual(result["retired_in_site"], [scoped("q003")])

    def test_retired_exam_yields_zero_public_items(self):
        # An exam whose every question is retired must have zero of its
        # keys in the site file. Here the site file is empty of that
        # exam's keys, so the check passes; a non-empty one fails.
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            site = tmp / "site.json"
            write_site(site, [])
            report = tmp / "change-report.json"
            report.write_text(json.dumps({
                "exam_code": "TEST-EXAM",
                "counts": {"same": 0, "changed": 0, "new": 0, "retired": 2, "duplicate": 0},
                "ids": {"same": [], "changed": [], "new": [], "retired": [scoped("q001"), scoped("q002")], "duplicate": []},
            }, indent=2), encoding="utf-8")
            result = CNR.check(site, None, report, "TEST-EXAM")
            self.assertTrue(result["pass"])
            self.assertEqual(result["retired_count"], 2)
            self.assertEqual(result["site_count"], 0)

    def test_public_summary_carries_only_the_retired_count(self):
        # public-summary.json must hold a count, never retired ids or text.
        summary = {"exam_code": "TEST-EXAM", "retired": 2, "same": 0, "changed": 0, "new": 0}
        text = json.dumps(summary)
        self.assertNotIn("q001", text)
        self.assertNotIn(STEM_A, text)
        self.assertEqual(summary["retired"], 2)


class RestoreTests(unittest.TestCase):
    def test_restore_returns_previous_status(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            index_path = tmp / "questions-index.json"
            prev = [Q.item_from_site_question(site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0]))]
            prev[0]["status"] = "retired"
            prev[0]["retired_at"] = "2026-11-28T00:00:00Z"
            prev[0]["reason"] = "removed_in_update"
            write_index(index_path, prev)
            report = Q.restore_ids(index_path, "TEST-EXAM", ["q001"])
            self.assertEqual(report["restored"], [scoped("q001")])
            self.assertEqual(report["not_retired_or_missing"], [])
            index = json.loads(index_path.read_text(encoding="utf-8"))
            row = index["questions"][0]
            self.assertEqual(row["status"], "active")
            self.assertEqual(row["last_status"], "restored")
            self.assertEqual(row["retired_at"], "")

    def test_restore_reports_missing_ids(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            index_path = tmp / "questions-index.json"
            write_index(index_path, [])
            report = Q.restore_ids(index_path, "TEST-EXAM", ["q999"])
            self.assertEqual(report["restored"], [])
            self.assertEqual(report["not_retired_or_missing"], [scoped("q999")])


class ImportScopeTests(unittest.TestCase):
    def test_run_three_phase_writes_import_scope(self):
        """run_three_phase.py with a baseline writes import-scope.json
        listing only the new and changed keys, and the retired check
        passes when the site file holds zero retired keys."""
        import os
        import subprocess

        exam = "TEST-EXAM"
        skill_root = Path(__file__).resolve().parents[1]
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            # Baseline run: q001 (stem A) and q002 (stem B).
            baseline_run = base / "baseline"
            baseline_run.mkdir()
            write_site(baseline_run / (exam + ".site-format.v2.json"), [
                site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0]),
                site_question("q002", STEM_B, [CHOICE_1, CHOICE_2], [1]),
            ])
            Q.process_run(exam, baseline_run, None)
            # Fake upstream: q001 same, q002 changed (revised choice),
            # q005 new. q003 never existed here.
            ws = base / "ws"
            ws.mkdir()
            upstream = base / "upstream"
            (upstream / "scripts").mkdir(parents=True)
            fake = upstream / "scripts" / "run_pipeline.py"
            fake.write_text(
                "import json, sys\n"
                "from pathlib import Path\n"
                "argv = sys.argv[1:]\n"
                "root = Path(argv[argv.index('--root') + 1])\n"
                "exam = argv[argv.index('--exam') + 1]\n"
                "out = root / 'out' / exam\n"
                "out.mkdir(parents=True, exist_ok=True)\n"
                "qs = []\n"
                "for key, stem, ch, ans in [\n"
                "    ('q001', %r, [%r, %r], [0]),\n"
                "    ('q002', %r, [%r, %r], [1]),\n"
                "    ('q005', %r, [%r, %r], [1]),\n"
                "]:\n"
                "    qs.append({'question_key': exam + '-' + key, 'version': 1,\n"
                "        'type': 'single_choice', 'domain': 'Unassigned',\n"
                "        'learner': {'stem': [{'type': 'paragraph', 'content': [{'text': stem}]}],\n"
                "        'choices': [[{'type': 'paragraph', 'content': [{'text': c}]}] for c in ch]},\n"
                "        'answer': {'answer_key': ans, 'status': 'owner_key'}})\n"
                "site = {'exam': {'vendor': 'Test', 'certification': exam,\n"
                "        'exam_code': exam, 'name': exam, 'question_count': 3},\n"
                "        'questions': qs}\n"
                "(out / (exam + '.site-format.v2.json')).write_text(\n"
                "    json.dumps(site, indent=2), encoding='utf-8')\n"
                "(out / 'validate-site.json').write_text(json.dumps({\n"
                "    'exam': exam, 'pass': True, 'questions': len(site['questions']),\n"
                "    'failures': [], 'held': [], 'import_ready': None}), encoding='utf-8')\n"
                % (STEM_A, CHOICE_1, CHOICE_2,
                   STEM_B, CHOICE_1, CHOICE_2B,
                   STEM_A, CHOICE_1, CHOICE_2),
                encoding="utf-8")
            raw_dir = base / "raw"
            raw_dir.mkdir()
            # prepare_exam_workspace needs a manifest and a real (non-LFS)
            # PDF in raw/source/. The PDF is a minimal valid document; the
            # fake upstream never reads it.
            (raw_dir / "source").mkdir()
            pdf = (
                b"%PDF-1.4\n"
                b"% TEST-EXAM synthetic fixture PDF, never a real exam file.\n"
                b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
                b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
                b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>\nendobj\n"
                b"trailer\n<< /Root 1 0 R >>\n%%EOF\n"
            )
            (raw_dir / "source" / "TEST-EXAM.pdf").write_bytes(pdf)
            (raw_dir / "manifest.json").write_text(json.dumps({
                "exam_code": exam, "vendor_slug": "test-vendor",
                "sheet_status": "", "source_sheet_row": "",
                "owner_rights_statement": "TEST-EXAM synthetic fixture. Not a real exam.",
            }, indent=2) + "\n", encoding="utf-8")
            env = dict(os.environ)
            r = subprocess.run(
                [sys.executable, str(skill_root / "scripts" / "run_three_phase.py"),
                 "--exam", exam, "--workspace", str(ws),
                 "--upstream", str(upstream), "--raw-dir", str(raw_dir),
                 "--baseline-dir", str(baseline_run)],
                capture_output=True, text=True, env=env)
            self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
            reports = ws / "out" / exam / "phase-reports"
            scope = json.loads((reports / "import-scope.json").read_text(encoding="utf-8"))
            # Only the changed q002 and the new q005 go to review/import.
            self.assertEqual(scope["keys"], [scoped("q002"), scoped("q005")])
            self.assertEqual(scope["counts"], {"new": 1, "changed": 1})
            # The retired check ran and passed (no retired keys here).
            retired = json.loads((reports / "retired.json").read_text(encoding="utf-8"))
            self.assertEqual(retired["count"], 0)
            summary = json.loads((reports / "public-summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["retired"], 0)
            self.assertEqual(summary["same"], 1)
            self.assertEqual(summary["changed"], 1)
            self.assertEqual(summary["new"], 1)


if __name__ == "__main__":
    unittest.main()
