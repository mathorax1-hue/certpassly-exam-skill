#!/usr/bin/env python3
"""Answer-key rule tests for owner rules t416u/t418u (ORDER-025
addendum A1, FULL-PLAN 24.5).

For every exam, an uncertain or missing answer key is never held
or disapproved. Research it in official vendor documentation,
record the PDF answer, the researched answer, a confidence level
(high, medium, low) and the citation URL, and put it in the ready
set. A missing key records pdf_answer as not_found; if research
settles it, the item ships with the researched key; if research
does not settle it, the item ships with answer status
answer_not_found and no key is invented. Only a source failure
like an unreadable page is still held. Never invent an answer.
The owner reviews everything at publish time.

All fixtures are synthetic; no real exam text, no real answer
keys, no real receipts. The fixture vendor is a made-up example
host, not a real vendor. The tests are parameterised by exam
code so they run on any exam, not only the pilot.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import apply_answer_keys  # noqa: E402

HOST = "learn.vendor-official.example"


def _site_file(exam: str) -> dict:
    """A synthetic site file with the four fixture cases."""
    def q(qid, qtype, choices, key, status="owner_key"):
        return {
            "question_key": exam + "-" + qid,
            "version": 1,
            "type": qtype,
            "domain": "Unassigned",
            "learner": {
                "stem": [{"type": "paragraph",
                          "content": [{"text": "Synthetic question " + qid + "?"}]}],
                "choices": [[{"type": "paragraph",
                              "content": [{"text": c}]}] for c in choices],
            },
            "answer": {"answer_key": key, "status": status},
        }

    return {
        "exam": {"vendor": "Test", "certification": exam,
                 "exam_code": exam, "name": exam, "question_count": 4},
        "questions": [
            # q001: uncertain key (stored A), research settles it to B.
            q("q001", "single_choice", ["North", "South", "East", "West"], [0]),
            # q002: missing key (empty), research settles it to AC.
            q("q002", "multiple_select",
              ["Red", "Blue", "Green", "Yellow"], []),
            # q003: missing key (empty), research does not settle it.
            q("q003", "single_choice", ["One", "Two", "Three", "Four"], []),
            # q004: stored key A, source page unreadable.
            q("q004", "single_choice", ["Up", "Down", "Left", "Right"], [0]),
        ],
    }


def _record(exam: str) -> dict:
    """The answer-keys record for the four fixture cases."""
    return {
        "exam": exam,
        "rule": "t416u",
        "date": "2026-12-06",
        "confidence_levels": {
            "high": "confidence_pct 90 to 97",
            "medium": "confidence_pct 50 to 89",
            "low": "confidence_pct below 50",
        },
        "shipped_key_rule": "the researched answer ships as the key",
        "items": [
            {
                "question_key": exam + "-q001",
                "pdf_answer": "A",
                "researched_answer": "B",
                "shipped_key": "B",
                "confidence_level": "high",
                "confidence_pct": 92,
                "citation_url": "https://%s/answer-b" % HOST,
                "receipt_ids": ["ak-100"],
                "primary_receipt_id": "ak-100",
                "answer_status": "researched_official",
            },
            {
                "question_key": exam + "-q002",
                "pdf_answer": "not_found",
                "researched_answer": "AC",
                "shipped_key": "AC",
                "confidence_level": "medium",
                "confidence_pct": 70,
                "citation_url": "https://%s/answer-ac" % HOST,
                "receipt_ids": ["ak-101"],
                "primary_receipt_id": "ak-101",
                "answer_status": "researched_unverified",
            },
            {
                "question_key": exam + "-q003",
                "pdf_answer": "not_found",
                "researched_answer": "",
                "shipped_key": None,
                "confidence_level": "low",
                "confidence_pct": 30,
                "citation_url": "",
                "receipt_ids": [],
                "primary_receipt_id": None,
                "answer_status": "answer_not_found",
            },
            {
                "question_key": exam + "-q004",
                "pdf_answer": "A",
                "researched_answer": "",
                "shipped_key": None,
                "confidence_level": "low",
                "confidence_pct": 10,
                "citation_url": "",
                "receipt_ids": [],
                "primary_receipt_id": None,
                "answer_status": "answer_not_found",
                "source_status": "unreadable",
            },
        ],
    }


def _explanation_record(exam: str, qid: str) -> dict:
    return {
        "exam": exam,
        "question_key": exam + "-" + qid,
        "status": "ready",
        "body": ("The researched answer is correct because the official "
                 "guide states the deciding fact directly."),
    }


class ApplyAnswerKeysTests(unittest.TestCase):
    """The four-case fixture, run for more than one exam code."""

    def test_four_cases_for_any_exam(self):
        for exam in ("TEST-AK1", "TEST-AK2"):
            with self.subTest(exam=exam):
                tmp = tempfile.TemporaryDirectory()
                base = Path(tmp.name)
                site_path = base / (exam + ".site-format.v2.json")
                site_path.write_text(json.dumps(_site_file(exam), indent=2),
                                     encoding="utf-8")
                review = base / "review"
                review.mkdir()
                for qid in ("q001", "q002", "q003"):
                    (review / (exam + "-" + qid +
                               ".explanation-ready.json")).write_text(
                        json.dumps(_explanation_record(exam, qid), indent=2),
                        encoding="utf-8")
                report = apply_answer_keys.apply(
                    site_path, _record(exam), [review])
                self.assertEqual(report["applied_count"], 3)
                self.assertEqual(report["held_count"], 1)
                self.assertEqual(report["shipped_count"], 3)
                held = report["held"]
                self.assertEqual(len(held), 1)
                self.assertEqual(held[0]["question_key"], exam + "-q004")
                self.assertEqual(held[0]["reason"], "source_unreadable")
                site = json.loads(site_path.read_text(encoding="utf-8"))
                by_key = {q["question_key"]: q for q in site["questions"]}
                # q001: uncertain key ships with the researched key B,
                # high confidence, researched_official, citation in
                # references, explanation merged, PDF answer recorded.
                a1 = by_key[exam + "-q001"]["answer"]
                self.assertEqual(a1["answer_key"], [1])
                self.assertEqual(a1["status"], "researched_official")
                self.assertFalse(a1["scoring_excluded"])
                self.assertFalse(a1["reviewer_needed"])
                self.assertEqual(a1["references"],
                                 ["https://%s/answer-b" % HOST])
                self.assertTrue(apply_answer_keys._has_rich_text(
                    a1.get("explanation")))
                app1 = next(e for e in report["applied"]
                            if e["question_key"] == exam + "-q001")
                self.assertEqual(app1["pdf_answer"], "A")
                self.assertEqual(app1["researched_answer"], "B")
                self.assertEqual(app1["confidence_level"], "high")
                self.assertEqual(app1["confidence_pct"], 92)
                self.assertEqual(app1["citation_url"],
                                 "https://%s/answer-b" % HOST)
                self.assertTrue(app1["explanation_merged"])
                # q002: missing key research settles ships AC, medium.
                a2 = by_key[exam + "-q002"]["answer"]
                self.assertEqual(a2["answer_key"], [0, 2])
                self.assertEqual(a2["status"], "researched_unverified")
                self.assertFalse(a2["scoring_excluded"])
                self.assertEqual(a2["references"],
                                 ["https://%s/answer-ac" % HOST])
                app2 = next(e for e in report["applied"]
                            if e["question_key"] == exam + "-q002")
                self.assertEqual(app2["pdf_answer"], "not_found")
                self.assertEqual(app2["researched_answer"], "AC")
                self.assertEqual(app2["confidence_level"], "medium")
                # q003: missing key research does not settle ships
                # answer_not_found with NO invented key.
                a3 = by_key[exam + "-q003"]["answer"]
                self.assertIsNone(a3["answer_key"])
                self.assertEqual(a3["status"], "answer_not_found")
                self.assertTrue(a3["scoring_excluded"])
                self.assertTrue(a3["reviewer_needed"])
                app3 = next(e for e in report["applied"]
                            if e["question_key"] == exam + "-q003")
                self.assertIsNone(app3["shipped_key"])
                self.assertEqual(app3["answer_status"], "answer_not_found")
                # q004: unreadable source is held, key unchanged.
                a4 = by_key[exam + "-q004"]["answer"]
                self.assertEqual(a4["answer_key"], [0])
                self.assertEqual(a4["status"], "owner_key")
                tmp.cleanup()

    def test_invalid_researched_key_ships_flagged_not_guessed(self):
        # ORDER-027 item 7 (t436u), ORDER-028 addendum A1 Ruling 2:
        # a researched key that names no matching option ships to
        # ready flagged, not held. No key is guessed: the item ships
        # with a null key, status answer_not_found, scoring excluded
        # and reviewer_needed true, and the flag
        # invalid_researched_key names the letter. The flag entry
        # carries the official citation from the record and the C4
        # pdf_only confidence (the record pct does not apply to an
        # invalid key).
        exam = "TEST-AK3"
        tmp = tempfile.TemporaryDirectory()
        base = Path(tmp.name)
        site_path = base / (exam + ".site-format.v2.json")
        site_path.write_text(json.dumps(_site_file(exam), indent=2),
                             encoding="utf-8")
        record = _record(exam)
        # The researched key names an option past the last choice.
        record["items"][0]["researched_answer"] = "Z"
        sidecar = base / "review" / ("ready-flags-%s.json" % exam)
        report = apply_answer_keys.apply(site_path, record, [], None, sidecar)
        self.assertEqual(report["applied_count"], 3)
        self.assertEqual(report["held_count"], 1)
        self.assertEqual(report["flagged_count"], 1)
        reasons = {e["question_key"]: e["reason"] for e in report["held"]}
        self.assertEqual(reasons[exam + "-q004"], "source_unreadable")
        site = json.loads(site_path.read_text(encoding="utf-8"))
        by_key = {q["question_key"]: q for q in site["questions"]}
        a1 = by_key[exam + "-q001"]["answer"]
        self.assertIsNone(a1["answer_key"])
        self.assertEqual(a1["status"], "answer_not_found")
        self.assertTrue(a1["scoring_excluded"])
        self.assertTrue(a1["reviewer_needed"])
        app1 = next(e for e in report["applied"]
                    if e["question_key"] == exam + "-q001")
        self.assertEqual(app1["flag"], "invalid_researched_key")
        self.assertIn("Z", app1["flag_reason"])
        self.assertEqual(app1["flag_confidence_pct"], 30)
        self.assertEqual(app1["flag_confidence_source"], "c4_pdf_only")
        self.assertEqual(app1["citation_url"],
                         "https://%s/answer-b" % HOST)
        data = json.loads(sidecar.read_text(encoding="utf-8"))
        self.assertEqual(len(data["items"]), 1)
        self.assertEqual(data["items"][0]["flags"],
                         ["invalid_researched_key"])
        self.assertEqual(data["items"][0]["confidence_pct"], 30)
        self.assertEqual(data["items"][0]["confidence_source"],
                         "c4_pdf_only")
        self.assertEqual(data["items"][0]["citation"],
                         "https://%s/answer-b" % HOST)
        tmp.cleanup()

    def test_question_not_in_site_file_is_held(self):
        exam = "TEST-AK4"
        tmp = tempfile.TemporaryDirectory()
        base = Path(tmp.name)
        site_path = base / (exam + ".site-format.v2.json")
        site = _site_file(exam)
        site["questions"] = site["questions"][:1]
        site_path.write_text(json.dumps(site, indent=2), encoding="utf-8")
        report = apply_answer_keys.apply(site_path, _record(exam), [])
        self.assertEqual(report["applied_count"], 1)
        self.assertEqual(report["held_count"], 3)
        reasons = {e["question_key"]: e["reason"] for e in report["held"]}
        self.assertEqual(reasons[exam + "-q002"], "question_not_in_site_file")
        tmp.cleanup()

    def test_letters_to_indexes(self):
        self.assertEqual(apply_answer_keys.letters_to_indexes("BE", 5), [1, 4])
        self.assertEqual(apply_answer_keys.letters_to_indexes("AC", 4), [0, 2])
        self.assertEqual(apply_answer_keys.letters_to_indexes("A", 4), [0])
        self.assertIsNone(apply_answer_keys.letters_to_indexes("Z", 4))
        self.assertIsNone(apply_answer_keys.letters_to_indexes("E", 4))
        self.assertIsNone(apply_answer_keys.letters_to_indexes("", 4))
        self.assertIsNone(apply_answer_keys.letters_to_indexes("A1", 4))

    def test_derive_status(self):
        self.assertEqual(
            apply_answer_keys.derive_status(
                {"answer_status": "researched_official"}),
            "researched_official")
        self.assertEqual(
            apply_answer_keys.derive_status({"confidence_level": "high"}),
            "researched_official")
        self.assertEqual(
            apply_answer_keys.derive_status({"confidence_level": "medium"}),
            "researched_unverified")
        self.assertEqual(
            apply_answer_keys.derive_status({"confidence_level": "low"}),
            "researched_unverified")
        self.assertEqual(
            apply_answer_keys.derive_status({}),
            "researched_unverified")


class ApplyAnswerKeysCliTests(unittest.TestCase):
    """CLI: no record is a no-op, a bad record exits 1."""

    def test_missing_record_is_noop(self):
        tmp = tempfile.TemporaryDirectory()
        base = Path(tmp.name)
        site_path = base / "x.site-format.v2.json"
        site_path.write_text(json.dumps(_site_file("TEST-AK5"), indent=2),
                             encoding="utf-8")
        report_path = base / "answer-keys-applied.json"
        r = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "apply_answer_keys.py"),
             "--site-file", str(site_path),
             "--record", str(base / "no-record.json"),
             "--report", str(report_path)],
            capture_output=True, text=True)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertEqual(report["applied_count"], 0)
        self.assertEqual(report["held_count"], 0)
        tmp.cleanup()

    def test_bad_record_json_exits_1(self):
        tmp = tempfile.TemporaryDirectory()
        base = Path(tmp.name)
        site_path = base / "x.site-format.v2.json"
        site_path.write_text(json.dumps(_site_file("TEST-AK6"), indent=2),
                             encoding="utf-8")
        record_path = base / "bad.json"
        record_path.write_text("{not json", encoding="utf-8")
        r = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "apply_answer_keys.py"),
             "--site-file", str(site_path),
             "--record", str(record_path)],
            capture_output=True, text=True)
        self.assertEqual(r.returncode, 1)
        tmp.cleanup()


FAKE_PIPELINE_AK = """import json, sys
from pathlib import Path
argv = sys.argv[1:]
root = Path(argv[argv.index('--root') + 1])
exam = argv[argv.index('--exam') + 1]
out = root / 'out' / exam
(out / 'extracted').mkdir(parents=True, exist_ok=True)
def q(qid, qtype, choices, key):
    return {'question_key': exam + '-' + qid, 'version': 1, 'type': qtype,
            'domain': 'Unassigned',
            'learner': {'stem': [{'type': 'paragraph', 'content': [{'text': 'Synthetic question ' + qid + '?'}]}],
            'choices': [[{'type': 'paragraph', 'content': [{'text': c}]}] for c in choices]},
            'answer': {'answer_key': key, 'status': 'owner_key'}}
site = {'exam': {'vendor': 'Test', 'certification': exam, 'exam_code': exam, 'name': exam, 'question_count': 4},
        'questions': [
            q('q001', 'single_choice', ['North', 'South', 'East', 'West'], [0]),
            q('q002', 'multiple_select', ['Red', 'Blue', 'Green', 'Yellow'], []),
            q('q003', 'single_choice', ['One', 'Two', 'Three', 'Four'], []),
            q('q004', 'single_choice', ['Up', 'Down', 'Left', 'Right'], [0]),
        ]}
(out / (exam + '.site-format.v2.json')).write_text(json.dumps(site, indent=2), encoding='utf-8')
(out / 'validate-site.json').write_text(json.dumps({
    'exam': exam, 'pass': True, 'questions': len(site['questions']),
    'failures': [], 'held': [], 'import_ready': None}), encoding='utf-8')
"""


def _make_raw_exam(base: Path, exam: str) -> Path:
    """Synthetic raw-exam folder: the raw dir IS the exam folder."""
    exam_dir = base / "raw" / "exams" / exam
    (exam_dir / "source").mkdir(parents=True)
    blob = b"%PDF-1.4 synthetic fixture " + (b"x" * 500)
    (exam_dir / "source" / (exam + ".pdf")).write_bytes(blob)
    (exam_dir / "manifest.json").write_text(json.dumps({
        "exam_code": exam,
        "vendor_slug": "example",
        "owner_rights_statement": "The owner affirmed permission.",
    }), encoding="utf-8")
    return exam_dir


class AnswerKeysRunnerTests(unittest.TestCase):
    """The t416u step runs inside run_three_phase.py."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.ws = self.base / "ws"
        self.ws.mkdir(parents=True)
        self.upstream = self.base / "upstream"
        (self.upstream / "scripts").mkdir(parents=True)
        (self.upstream / "scripts" / "run_pipeline.py").write_text(
            FAKE_PIPELINE_AK, encoding="utf-8")
        self.exam = "TEST-AK1"
        self.raw = _make_raw_exam(self.base, self.exam)
        review = self.raw / "review"
        review.mkdir(parents=True, exist_ok=True)
        (review / ("answer-keys-" + self.exam + ".json")).write_text(
            json.dumps(_record(self.exam), indent=2), encoding="utf-8")
        for qid in ("q001", "q002", "q003"):
            (review / (self.exam + "-" + qid +
                       ".explanation-ready.json")).write_text(
                json.dumps(_explanation_record(self.exam, qid), indent=2),
                encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_runner_applies_record(self):
        env = dict(os.environ)
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        r = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "run_three_phase.py"),
             "--exam", self.exam, "--workspace", str(self.ws),
             "--upstream", str(self.upstream),
             "--raw-dir", str(self.raw)],
            capture_output=True, text=True, env=env)
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        reports = self.ws / "out" / self.exam / "phase-reports"
        applied = json.loads(
            (reports / "answer-keys-applied.json").read_text(
                encoding="utf-8"))
        self.assertEqual(applied["applied_count"], 3)
        self.assertEqual(applied["held_count"], 1)
        self.assertEqual(applied["held"][0]["question_key"],
                         self.exam + "-q004")
        site = json.loads(
            (self.ws / "out" / self.exam /
             (self.exam + ".site-format.v2.json")).read_text(
                encoding="utf-8"))
        by_key = {q["question_key"]: q for q in site["questions"]}
        self.assertEqual(by_key[self.exam + "-q001"]["answer"]["answer_key"],
                         [1])
        self.assertEqual(by_key[self.exam + "-q001"]["answer"]["status"],
                         "researched_official")
        self.assertEqual(by_key[self.exam + "-q002"]["answer"]["answer_key"],
                         [0, 2])
        self.assertEqual(by_key[self.exam + "-q002"]["answer"]["status"],
                         "researched_unverified")
        self.assertIsNone(by_key[self.exam + "-q003"]["answer"]["answer_key"])
        self.assertEqual(by_key[self.exam + "-q003"]["answer"]["status"],
                         "answer_not_found")
        self.assertEqual(by_key[self.exam + "-q004"]["answer"]["answer_key"],
                         [0])


if __name__ == "__main__":
    unittest.main()
