#!/usr/bin/env python3
"""Change report and import scope counts (ORDER-022 Z4, skill 0.2.69).

Fixtures are synthetic and labelled TEST-Z4. Every test here must fail
on the 0.2.68 tree and pass on the fixed tree.

Rule A (held first): an incoming item whose current export_status is
"held" gets status "held" in every branch, never "same", "changed" or
"new". It still claims its previous match, so the previous twin never
retires. Duplicates stay in the duplicates list and are counted in
held as well, so held is held rows plus duplicates. incoming counts
every incoming item once: same plus changed plus new plus held.

Rule B (first import): with no baseline dir and no prior import
record, nothing is unchanged. Every exported incoming item reads
"new", every held one reads "held", and the import scope lists every
exported key.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import question_fingerprint as Q
import run_three_phase as R3P

STEM_A = "TEST-Z4 fixture stem alpha one"
STEM_B = "TEST-Z4 fixture stem bravo two"
STEM_C = "TEST-Z4 fixture stem charlie three"
STEM_D = "TEST-Z4 fixture stem delta four"
STEM_E = "TEST-Z4 fixture stem echo five"
STEM_F = "TEST-Z4 fixture stem foxtrot six"
CHOICE_1 = "TEST-Z4 choice one label"
CHOICE_2 = "TEST-Z4 choice two label"
CHOICE_2B = "TEST-Z4 choice two revised"
CHOICE_3 = "TEST-Z4 choice three label"
EXAM = "TEST-EXAM"
HOLD_REASON = "TEST-Z4 fixture hold; held_out_of_scope"


def site_question(key, stem, choices, answer_key, qtype="single_choice"):
    return {
        "question_key": key,
        "type": qtype,
        "learner": {
            "stem": [{"type": "paragraph", "content": [{"text": stem}]}],
            "choices": [[{"type": "paragraph", "content": [{"text": c}]}] for c in choices],
        },
        "answer": {"answer_key": answer_key},
    }


def write_site(path: Path, questions: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"questions": questions}, indent=2) + "\n", encoding="utf-8")


def scoped(qid: str) -> str:
    return EXAM + "-" + qid


def held_item(key, stem, choices=None, answer_key=0):
    item = Q.item_from_site_question(
        site_question(key, stem, choices or [CHOICE_1, CHOICE_2], [answer_key]))
    item["export_status"] = "held"
    item["hold_reason"] = HOLD_REASON
    return item


def exported_item(key, stem, choices=None, answer_key=0):
    item = Q.item_from_site_question(
        site_question(key, stem, choices or [CHOICE_1, CHOICE_2], [answer_key]))
    item["export_status"] = "exported"
    return item


class HeldFirstTests(unittest.TestCase):
    def test_held_matching_previous_reads_held_not_same(self):
        prev = [exported_item("q001", STEM_A)]
        incoming = [held_item("q001", STEM_A)]
        result = Q.diff_items(prev, incoming)
        self.assertEqual(result["items"][0]["status"], "held")
        self.assertEqual(result["counts"]["same"], 0)
        self.assertEqual(result["counts"]["held"], 1)
        self.assertEqual(result["counts"]["retired"], 0)
        self.assertEqual(Q.id_lists(result)["held"], ["q001"])

    def test_held_changed_content_reads_held_not_changed(self):
        prev = [exported_item("q001", STEM_A)]
        incoming = [held_item("q001", STEM_A, [CHOICE_1, CHOICE_2B], 1)]
        result = Q.diff_items(prev, incoming)
        self.assertEqual(result["items"][0]["status"], "held")
        self.assertEqual(result["counts"]["changed"], 0)
        self.assertEqual(result["counts"]["held"], 1)
        self.assertEqual(result["counts"]["retired"], 0)

    def test_held_with_no_previous_match_reads_held_not_new(self):
        result = Q.diff_items([], [held_item("q002", STEM_B)])
        self.assertEqual(result["items"][0]["status"], "held")
        self.assertEqual(result["items"][0]["question_id"], "q002")
        self.assertEqual(result["counts"]["new"], 0)
        self.assertEqual(result["counts"]["held"], 1)

    def test_duplicate_stays_duplicate_and_counts_in_held(self):
        kept = exported_item("q001", STEM_A)
        dup = held_item("q099", STEM_A)
        dup["hold_reason"] = "duplicate_of q001"
        result = Q.diff_items([], [kept, dup])
        self.assertEqual(result["counts"]["new"], 1)
        self.assertEqual(result["counts"]["duplicate"], 1)
        self.assertEqual(result["counts"]["held"], 1)
        self.assertEqual(Q.counts_only(result)["incoming"], 2)
        self.assertEqual(len(result["items"]), 1)
        self.assertEqual(result["duplicates"][0]["incoming_id"], "q099")
        self.assertEqual(result["duplicates"][0]["reason"], "duplicate_of q001")
        held = Q.held_entries(result)
        self.assertEqual(len(held), 1)
        self.assertEqual(held[0]["question_id"], "q099")
        self.assertEqual(held[0]["reason"], "duplicate_of q001")
        self.assertEqual(held[0]["stage"], "export")

    def test_held_item_never_makes_later_exported_item_a_duplicate(self):
        # The held item comes first with the same fingerprint; the
        # exported item after it is the kept one, not a duplicate.
        held = held_item("q001", STEM_A)
        exported = exported_item("q002", STEM_A)
        result = Q.diff_items([], [held, exported])
        self.assertEqual(result["counts"]["duplicate"], 0)
        self.assertEqual(result["counts"]["new"], 1)
        self.assertEqual(result["counts"]["held"], 1)
        self.assertEqual(Q.counts_only(result)["incoming"], 2)

    def test_held_to_exported_same_content_still_same(self):
        # Guard: the rule keys on the CURRENT export status, not the
        # previous one. A formerly held item that now exports reads same.
        prev = held_item("q048", STEM_A)
        incoming = exported_item("q048", STEM_A)
        result = Q.diff_items([prev], [incoming])
        self.assertEqual(result["counts"]["same"], 1)
        self.assertEqual(result["counts"]["held"], 0)
        self.assertEqual(result["counts"]["export_status_changed"], 1)
        row = result["items"][0]
        self.assertEqual(row["status"], "same")
        self.assertEqual(row["export_status"], "exported")
        self.assertEqual(row["previous_export_status"], "held")


class FirstImportTests(unittest.TestCase):
    def test_first_import_diff_against_seed_is_all_new(self):
        # Seed index built from the same items, as seed_exam_index.py
        # builds it. One held, one duplicate, one seed id missing.
        prev = [
            exported_item("q001", STEM_A),
            exported_item("q002", STEM_B),
            exported_item("q003", STEM_C),
            held_item("q004", STEM_D),
            exported_item("q006", STEM_F),
        ]
        incoming = [
            exported_item("q001", STEM_A),
            exported_item("q002", STEM_B),
            exported_item("q003", STEM_C),
            held_item("q004", STEM_D),
            exported_item("q005", STEM_A),
        ]
        result = Q.diff_items(prev, incoming, first_import=True)
        self.assertEqual(result["counts"]["new"], 3)
        self.assertEqual(result["counts"]["same"], 0)
        self.assertEqual(result["counts"]["changed"], 0)
        self.assertEqual(result["counts"]["held"], 2)
        self.assertEqual(result["counts"]["duplicate"], 1)
        self.assertEqual(Q.counts_only(result)["incoming"], 5)
        # The seed id missing from the incoming run still retires.
        self.assertEqual(result["counts"]["retired"], 1)
        retired = [r for r in result["items"] if r["status"] == "retired"]
        self.assertEqual([r["question_id"] for r in retired], ["q006"])
        # Held rows keep their ids; nothing is double counted.
        self.assertEqual(
            result["counts"]["new"] + result["counts"]["held"],
            Q.counts_only(result)["incoming"],
        )

    def test_baseline_dir_diff_is_unchanged(self):
        prev = [
            exported_item("q001", STEM_A),
            exported_item("q002", STEM_B),
        ]
        incoming = [
            exported_item("q001", STEM_A),
            exported_item("q002", STEM_B, [CHOICE_1, CHOICE_2B], 1),
            exported_item("q005", STEM_E, [CHOICE_1, CHOICE_3], 1),
        ]
        result = Q.diff_items(prev, incoming)
        self.assertEqual(result["counts"]["same"], 1)
        self.assertEqual(result["counts"]["changed"], 1)
        self.assertEqual(result["counts"]["new"], 1)
        self.assertEqual(result["counts"]["retired"], 0)


class ChangeReportFileTests(unittest.TestCase):
    def _run_dir_with_held(self, root: Path) -> Path:
        run_dir = root / "run"
        items_dir = run_dir / "extracted" / "items"
        items_dir.mkdir(parents=True)
        extracted = [
            ("q001", STEM_A, [CHOICE_1, CHOICE_2], "A"),
            ("q002", STEM_B, [CHOICE_1, CHOICE_2], "B"),
            ("q003", STEM_C, [CHOICE_1, CHOICE_2], "A"),
            ("q004", STEM_D, [CHOICE_1, CHOICE_2], "A"),
            ("q005", STEM_A, [CHOICE_1, CHOICE_2], "A"),
        ]
        for key, stem, choices, answer in extracted:
            opts = {chr(ord("a") + i): c for i, c in enumerate(choices)}
            (items_dir / (key + ".json")).write_text(json.dumps({
                "question_key": key, "stem": stem,
                "options": opts, "answer_raw": answer,
            }), encoding="utf-8")
        # q001, q002, q003 export; q004 is held out of scope; q005
        # duplicates q001 and is held as its duplicate.
        write_site(run_dir / (EXAM + ".site-format.v2.json"), [
            site_question(scoped("q001"), STEM_A, [CHOICE_1, CHOICE_2], [0]),
            site_question(scoped("q002"), STEM_B, [CHOICE_1, CHOICE_2], [1]),
            site_question(scoped("q003"), STEM_C, [CHOICE_1, CHOICE_2], [0]),
        ])
        (run_dir / "export").mkdir(parents=True)
        (run_dir / "export" / "cannot-convert.json").write_text(json.dumps([
            {"question_key": "q004", "reason": HOLD_REASON},
            {"question_key": "q005", "reason": "duplicate_of q001"},
        ]), encoding="utf-8")
        return run_dir

    def test_first_import_process_run_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = self._run_dir_with_held(root)
            raw = root / EXAM
            raw.mkdir()
            # Seed the exam folder index from the same run, the way
            # seed_exam_index.py does on a first build.
            Q.process_run(EXAM, run_dir, raw, run_dir / "phase-reports")
            # First import against that seed index.
            result = Q.process_run(
                EXAM, run_dir, raw, run_dir / "phase-reports",
                first_import=True)
            self.assertEqual(result["counts"]["new"], 3)
            self.assertEqual(result["counts"]["same"], 0)
            self.assertEqual(result["counts"]["changed"], 0)
            self.assertEqual(result["counts"]["held"], 2)
            self.assertEqual(result["counts"]["duplicate"], 1)
            self.assertEqual(result["counts"]["incoming"], 5)
            self.assertEqual(result["counts"]["retired"], 0)
            self.assertEqual(result["ids"]["held"], [scoped("q004"), scoped("q005")])
            report = json.loads(
                (run_dir / "phase-reports" / "change-report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["baseline"], "")
            self.assertTrue(report["first_import"])
            self.assertEqual(report["counts"]["new"], 3)
            self.assertEqual(report["counts"]["held"], 2)
            self.assertEqual(
                [h["question_id"] for h in report["held"]],
                [scoped("q004"), scoped("q005")])
            self.assertEqual(report["held"][0]["reason"], HOLD_REASON)
            self.assertEqual(report["held"][1]["reason"], "duplicate_of q001")
            md = (run_dir / "phase-reports" / "change-report.md").read_text(encoding="utf-8")
            self.assertIn("- held: 2", md)
            self.assertIn(scoped("q004"), md)
            self.assertIn(HOLD_REASON, md)
            # Scope rule: new plus changed only. Held items never enter it.
            scope_keys = sorted(set(report["ids"]["new"]) | set(report["ids"]["changed"]))
            self.assertEqual(scope_keys, [scoped("q001"), scoped("q002"), scoped("q003")])
            # Leak check: no question text in either report file.
            blob = json.dumps(report) + md
            for text in (STEM_A, STEM_B, STEM_C, STEM_D, CHOICE_1, CHOICE_2):
                self.assertNotIn(text, blob)

    def test_change_report_without_first_import_has_baseline_fields(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = root / "run"
            run_dir.mkdir()
            write_site(run_dir / (EXAM + ".site-format.v2.json"), [
                site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0]),
            ])
            Q.process_run(EXAM, run_dir, None)
            report = json.loads(
                (run_dir / "phase-reports" / "change-report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["baseline"], "")
            self.assertFalse(report["first_import"])
            self.assertEqual(report["held"], [])


class PriorImportTests(unittest.TestCase):
    def test_has_prior_import_reads_import_gate(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exam_root = root / "exams" / EXAM
            gate_dir = exam_root / "runs" / "111" / "phase-reports"
            gate_dir.mkdir(parents=True)
            self.assertFalse(R3P._has_prior_import(exam_root, EXAM))
            (gate_dir / "import-gate.json").write_text(
                json.dumps({"created_count": 0}), encoding="utf-8")
            self.assertFalse(R3P._has_prior_import(exam_root, EXAM))
            (gate_dir / "import-gate.json").write_text(
                json.dumps({"created_count": 3}), encoding="utf-8")
            self.assertTrue(R3P._has_prior_import(exam_root, EXAM))
            # The repo-root shape works too.
            self.assertTrue(R3P._has_prior_import(root, EXAM))

    def test_has_prior_import_ignores_bad_gate_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exam_root = root / EXAM
            gate_dir = exam_root / "runs" / "111" / "phase-reports"
            gate_dir.mkdir(parents=True)
            (gate_dir / "import-gate.json").write_text("not json", encoding="utf-8")
            self.assertFalse(R3P._has_prior_import(exam_root, EXAM))


def _fake_upstream(upstream: Path) -> None:
    """A fake upstream pipeline: q001 and q002 export, q003 is held.

    Writes extracted items, cannot-convert.json and the site file, so
    the fingerprint step sees the held item through the extracted path.
    """
    (upstream / "scripts").mkdir(parents=True)
    fake = upstream / "scripts" / "run_pipeline.py"
    fake.write_text(
        "import json, sys\n"
        "from pathlib import Path\n"
        "argv = sys.argv[1:]\n"
        "root = Path(argv[argv.index('--root') + 1])\n"
        "exam = argv[argv.index('--exam') + 1]\n"
        "out = root / 'out' / exam\n"
        "(out / 'extracted' / 'items').mkdir(parents=True, exist_ok=True)\n"
        "(out / 'export').mkdir(parents=True, exist_ok=True)\n"
        "for key, stem, ans in [\n"
        "    ('q001', %r, 'A'),\n"
        "    ('q002', %r, 'B'),\n"
        "    ('q003', %r, 'A'),\n"
        "]:\n"
        "    (out / 'extracted' / 'items' / (key + '.json')).write_text(\n"
        "        json.dumps({'question_key': key, 'stem': stem,\n"
        "            'options': {'a': %r, 'b': %r}, 'answer_raw': ans}), encoding='utf-8')\n"
        "(out / 'export' / 'cannot-convert.json').write_text(\n"
        "    json.dumps([{'question_key': 'q003', 'reason': %r}]), encoding='utf-8')\n"
        "qs = []\n"
        "for key, stem, ch, ans in [\n"
        "    ('q001', %r, [%r, %r], [0]),\n"
        "    ('q002', %r, [%r, %r], [1]),\n"
        "]:\n"
        "    qs.append({'question_key': exam + '-' + key, 'version': 1,\n"
        "        'type': 'single_choice', 'domain': 'Unassigned',\n"
        "        'learner': {'stem': [{'type': 'paragraph', 'content': [{'text': stem}]}],\n"
        "        'choices': [[{'type': 'paragraph', 'content': [{'text': c}]}] for c in ch]},\n"
        "        'answer': {'answer_key': ans, 'status': 'owner_key'}})\n"
        "site = {'exam': {'vendor': 'Test', 'certification': exam,\n"
        "        'exam_code': exam, 'name': exam, 'question_count': 2},\n"
        "        'questions': qs}\n"
        "(out / (exam + '.site-format.v2.json')).write_text(\n"
        "    json.dumps(site, indent=2), encoding='utf-8')\n"
        "(out / 'validate-site.json').write_text(json.dumps({\n"
        "    'exam': exam, 'pass': True, 'questions': len(site['questions']),\n"
        "    'failures': [], 'held': [], 'import_ready': None}), encoding='utf-8')\n"
        % (STEM_A, STEM_B, STEM_C, CHOICE_1, CHOICE_2, HOLD_REASON,
           STEM_A, CHOICE_1, CHOICE_2,
           STEM_B, CHOICE_1, CHOICE_2),
        encoding="utf-8")


def _raw_dir_with_manifest(base: Path) -> Path:
    raw_dir = base / "raw"
    raw_dir.mkdir()
    (raw_dir / "source").mkdir()
    pdf = (
        b"%PDF-1.4\n"
        b"% TEST-Z4 synthetic fixture PDF, never a real exam file.\n"
        b"1 0 obj\n<< /Type /Catalog /Pages 2 0 R >>\nendobj\n"
        b"2 0 obj\n<< /Type /Pages /Kids [3 0 R] /Count 1 >>\nendobj\n"
        b"3 0 obj\n<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] >>\nendobj\n"
        b"trailer\n<< /Root 1 0 R >>\n%%EOF\n"
    )
    (raw_dir / "source" / "TEST-EXAM.pdf").write_bytes(pdf)
    (raw_dir / "manifest.json").write_text(json.dumps({
        "exam_code": EXAM, "vendor_slug": "test-vendor",
        "sheet_status": "", "source_sheet_row": "",
        "owner_rights_statement": "TEST-Z4 synthetic fixture. Not a real exam.",
    }, indent=2) + "\n", encoding="utf-8")
    return raw_dir


class ImportScopeTests(unittest.TestCase):
    def _run(self, base: Path, with_baseline: bool):
        skill_root = Path(__file__).resolve().parents[1]
        ws = base / "ws"
        ws.mkdir()
        upstream = base / "upstream"
        _fake_upstream(upstream)
        raw_dir = _raw_dir_with_manifest(base)
        cmd = [sys.executable, str(skill_root / "scripts" / "run_three_phase.py"),
               "--exam", EXAM, "--workspace", str(ws),
               "--upstream", str(upstream), "--raw-dir", str(raw_dir)]
        if with_baseline:
            baseline_run = base / "baseline"
            baseline_run.mkdir()
            write_site(baseline_run / (EXAM + ".site-format.v2.json"), [
                site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0]),
                site_question("q002", STEM_B, [CHOICE_1, CHOICE_2], [1]),
            ])
            Q.process_run(EXAM, baseline_run, None)
            cmd.extend(["--baseline-dir", str(baseline_run)])
        env = dict(os.environ)
        r = subprocess.run(cmd, capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        return ws / "out" / EXAM / "phase-reports"

    def test_first_import_scope_lists_every_exported_key(self):
        with tempfile.TemporaryDirectory() as tmp:
            reports = self._run(Path(tmp), with_baseline=False)
            scope = json.loads((reports / "import-scope.json").read_text(encoding="utf-8"))
            self.assertTrue(scope["first_import"])
            self.assertEqual(scope["baseline"], "")
            self.assertEqual(scope["counts"], {"new": 2, "changed": 0})
            self.assertEqual(scope["keys"], [scoped("q001"), scoped("q002")])
            self.assertEqual(
                scope["note"],
                "First import: no baseline exists, so nothing is unchanged. "
                "All 2 exported keys go to review and import.")
            # The held q003 is in the change report held list, not the scope.
            report = json.loads((reports / "change-report.json").read_text(encoding="utf-8"))
            self.assertEqual(report["counts"]["new"], 2)
            self.assertEqual(report["counts"]["held"], 1)
            self.assertEqual(report["counts"]["same"], 0)
            self.assertEqual([h["question_id"] for h in report["held"]], [scoped("q003")])
            self.assertNotIn(scoped("q003"), scope["keys"])

    def test_baseline_scope_keeps_old_note_and_keys(self):
        with tempfile.TemporaryDirectory() as tmp:
            reports = self._run(Path(tmp), with_baseline=True)
            scope = json.loads((reports / "import-scope.json").read_text(encoding="utf-8"))
            self.assertFalse(scope["first_import"])
            self.assertEqual(scope["counts"], {"new": 0, "changed": 0})
            self.assertEqual(scope["keys"], [])
            self.assertEqual(
                scope["note"],
                "Only these question keys go to review and import. "
                "Unchanged questions keep their ids and verified data.")


if __name__ == "__main__":
    unittest.main()
