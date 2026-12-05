#!/usr/bin/env python3
"""Change report name and source_version from the exam version
fact (ORDER-023 B2).

Today the stored change report is named
changes/vunknown-change-report.* because source_version is null:
load_source_meta reads sources.json current_version, and no
sources.json exists for this exam. The fix: when sources.json
gives no version, the version comes from the exam version fact
in research/facts.json (fact-version_code first when it parses
as a date, else fact-skills_measured_or_version_date), so the
file is named changes/v2024-01-25-change-report.* with
source_version "2024-01-25" inside. sources.json still wins
when it gives a version. With no version anywhere the file
stays vunknown, with a note saying so in both the JSON and the
Markdown. Old vunknown files are never deleted.

All fixtures are synthetic and labelled TEST-B2.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import question_fingerprint as Q

EXAM = "TEST-EXAM"
VERSION_DATE_TEXT = "Exam Details (Last Updated: 1/25/2024)"
VUNKNOWN_NOTE = "vunknown-change-report"


def site_question(key, stem, choices, answer_key):
    return {
        "question_key": key,
        "type": "single_choice",
        "learner": {
            "stem": [{"type": "paragraph",
                      "content": [{"text": stem}]}],
            "choices": [[{"type": "paragraph",
                          "content": [{"text": c}]}] for c in choices],
        },
        "answer": {"answer_key": answer_key},
    }


def run_dir_with_one_question(root: Path) -> Path:
    run_dir = root / "run"
    run_dir.mkdir(parents=True)
    site = run_dir / (EXAM + ".site-format.v2.json")
    site.write_text(json.dumps({"questions": [
        site_question("q001", "TEST-B2 fixture stem alpha one",
                      ["TEST-B2 choice one label",
                       "TEST-B2 choice two label"], [0]),
    ]}, indent=2) + "\n", encoding="utf-8")
    return run_dir


def write_facts(raw: Path, facts) -> None:
    path = raw / "research" / "facts.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"facts": facts}, indent=2) + "\n",
                    encoding="utf-8")


def version_date_fact():
    return {"id": "fact-skills_measured_or_version_date",
            "text": VERSION_DATE_TEXT}


def version_code_fact(text):
    return {"id": "fact-version_code", "text": text}


class LoadExamVersionFactTests(unittest.TestCase):
    def test_version_date_fact(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / EXAM
            raw.mkdir()
            write_facts(raw, [version_date_fact()])
            self.assertEqual(Q.load_exam_version_fact(raw, EXAM),
                             "2024-01-25")

    def test_version_code_fact_iso(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / EXAM
            raw.mkdir()
            write_facts(raw, [version_code_fact("2024-01-25"),
                              version_date_fact()])
            self.assertEqual(Q.load_exam_version_fact(raw, EXAM),
                             "2024-01-25")

    def test_version_code_fact_us_date(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / EXAM
            raw.mkdir()
            write_facts(raw, [version_code_fact("1/25/2024")])
            self.assertEqual(Q.load_exam_version_fact(raw, EXAM),
                             "2024-01-25")

    def test_non_date_version_code_fact_falls_through(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / EXAM
            raw.mkdir()
            write_facts(raw, [version_code_fact("REV. 12/2023"),
                              version_date_fact()])
            self.assertEqual(Q.load_exam_version_fact(raw, EXAM),
                             "2024-01-25")

    def test_no_facts_file_is_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / EXAM
            raw.mkdir()
            self.assertIsNone(Q.load_exam_version_fact(raw, EXAM))

    def test_repo_root_raw_dir_shape(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            exam_root = root / "exams" / EXAM
            exam_root.mkdir(parents=True)
            write_facts(exam_root, [version_date_fact()])
            self.assertEqual(
                Q.load_exam_version_fact(root, EXAM), "2024-01-25")


class ChangeReportNameTests(unittest.TestCase):
    def test_version_fact_names_the_report(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = run_dir_with_one_question(root)
            raw = root / EXAM
            raw.mkdir()
            write_facts(raw, [version_date_fact()])
            Q.process_run(EXAM, run_dir, raw,
                          run_dir / "phase-reports")
            dated = raw / "changes" / "v2024-01-25-change-report.json"
            self.assertTrue(dated.is_file())
            report = json.loads(dated.read_text(encoding="utf-8"))
            self.assertEqual(report["source_version"], "2024-01-25")
            self.assertFalse(
                (raw / "changes" / "vunknown-change-report.json")
                .is_file())
            phase = json.loads(
                (run_dir / "phase-reports" / "change-report.json")
                .read_text(encoding="utf-8"))
            self.assertEqual(phase["source_version"], "2024-01-25")
            index = json.loads(
                (raw / "questions-index.json").read_text(
                    encoding="utf-8"))
            self.assertEqual(index["source_version"], "2024-01-25")

    def test_no_version_stays_vunknown_with_note(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = run_dir_with_one_question(root)
            raw = root / EXAM
            raw.mkdir()
            write_facts(raw, [{"id": "fact-code", "text": EXAM}])
            Q.process_run(EXAM, run_dir, raw,
                          run_dir / "phase-reports")
            unknown = raw / "changes" / "vunknown-change-report.json"
            self.assertTrue(unknown.is_file())
            report = json.loads(unknown.read_text(encoding="utf-8"))
            self.assertIsNone(report["source_version"])
            self.assertIn(VUNKNOWN_NOTE, report["note"])
            md = (raw / "changes" / "vunknown-change-report.md") \
                .read_text(encoding="utf-8")
            self.assertIn(VUNKNOWN_NOTE, md)
            self.assertIn("neither sources.json nor the exam version "
                          "fact gives a version", md)

    def test_sources_json_wins_over_fact(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = run_dir_with_one_question(root)
            raw = root / EXAM
            raw.mkdir()
            write_facts(raw, [version_date_fact()])
            (raw / "sources.json").write_text(json.dumps({
                "current_version": "2023-05-01",
                "sources": [{"version": "2023-05-01",
                             "sha256": "0" * 64,
                             "status": "active"}],
            }, indent=2) + "\n", encoding="utf-8")
            Q.process_run(EXAM, run_dir, raw,
                          run_dir / "phase-reports")
            dated = raw / "changes" / "v2023-05-01-change-report.json"
            self.assertTrue(dated.is_file())
            report = json.loads(dated.read_text(encoding="utf-8"))
            self.assertEqual(report["source_version"], "2023-05-01")

    def test_old_vunknown_file_is_never_deleted(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = run_dir_with_one_question(root)
            raw = root / EXAM
            changes = raw / "changes"
            changes.mkdir(parents=True)
            sentinel = changes / "vunknown-change-report.json"
            sentinel.write_text("TEST-B2 sentinel, do not delete\n",
                                encoding="utf-8")
            write_facts(raw, [version_date_fact()])
            Q.process_run(EXAM, run_dir, raw,
                          run_dir / "phase-reports")
            self.assertEqual(
                sentinel.read_text(encoding="utf-8"),
                "TEST-B2 sentinel, do not delete\n")
            self.assertTrue(
                (changes / "v2024-01-25-change-report.json").is_file())


if __name__ == "__main__":
    unittest.main()
