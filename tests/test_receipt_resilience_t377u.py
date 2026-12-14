#!/usr/bin/env python3
"""Receipt resilience tests for owner rule t377u (ORDER-025, FULL-PLAN 24.2).

A single missing or unverifiable receipt must never fail the whole
run. Only the items and facts that depend on that receipt are held
(receipt_unverified for an item, fact_receipt_unverified for a fact,
naming the receipt id), each listed with its reason in the run
report, and everything else builds. The run still fails only for a
builder fault (the receipt verifier crashing, or the receipts dir
missing entirely).

All fixtures are synthetic; no real exam text, no real receipts.
The fixture vendor is a made-up example host, not a real vendor.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

FAKE_PIPELINE = """import json, sys
from pathlib import Path
argv = sys.argv[1:]
root = Path(argv[argv.index('--root') + 1])
exam = argv[argv.index('--exam') + 1]
out = root / 'out' / exam
(out / 'extracted').mkdir(parents=True, exist_ok=True)
site = {'exam': {'vendor': 'Test', 'certification': exam,
        'exam_code': exam, 'name': exam, 'question_count': 3},
        'questions': [
            {'question_key': exam + '-q001', 'version': 1,
             'type': 'single_choice', 'domain': 'Unassigned',
             'learner': {'stem': [{'type': 'paragraph',
             'content': [{'text': 'First synthetic question?'}]}],
             'choices': [[{'type': 'paragraph', 'content': [{'text': 'North'}]}],
             [{'type': 'paragraph', 'content': [{'text': 'South'}]}]]},
             'answer': {'answer_key': [0], 'status': 'owner_key'}},
            {'question_key': exam + '-q002', 'version': 1,
             'type': 'single_choice', 'domain': 'Unassigned',
             'learner': {'stem': [{'type': 'paragraph',
             'content': [{'text': 'Second synthetic question?'}]}],
             'choices': [[{'type': 'paragraph', 'content': [{'text': 'East'}]}],
             [{'type': 'paragraph', 'content': [{'text': 'West'}]}]]},
             'answer': {'answer_key': [1], 'status': 'owner_key'}},
            {'question_key': exam + '-q003', 'version': 1,
             'type': 'multiple_select', 'domain': 'Unassigned',
             'learner': {'stem': [{'type': 'paragraph',
             'content': [{'text': 'Third synthetic question?'}]}],
             'choices': [[{'type': 'paragraph', 'content': [{'text': 'Red'}]}],
             [{'type': 'paragraph', 'content': [{'text': 'Blue'}]}],
             [{'type': 'paragraph', 'content': [{'text': 'Green'}]}]]},
             'answer': {'answer_key': [0, 2], 'status': 'owner_key'}},
        ]}
(out / (exam + '.site-format.v2.json')).write_text(json.dumps(site, indent=2), encoding='utf-8')
(out / 'validate-site.json').write_text(json.dumps({
    'exam': exam, 'pass': True, 'questions': len(site['questions']),
    'failures': [], 'held': [], 'import_ready': None}), encoding='utf-8')
"""

QUOTE = "The exam lasts 90 minutes."
HOST = "learn.vendor-official.example"


def _receipt(folder: Path, rid: str, good: bool = True) -> None:
    """One synthetic saved receipt plus its page bytes."""
    folder.mkdir(parents=True, exist_ok=True)
    page = ("<html><body><p>Official page. " + QUOTE + "</p></body></html>")
    blob = page.encode("utf-8")
    (folder / (rid + ".html")).write_bytes(blob)
    digest = hashlib.sha256(blob).hexdigest()
    if not good:
        digest = "0" * 64
    record = {
        "source_url": "https://%s/%s" % (HOST, rid),
        "saved_content_path": rid + ".html",
        "sha256": digest,
        "bytes": len(blob),
        "content_type": "text/html",
        "quote": QUOTE,
        "captured_at_utc": "2026-12-01T05:00:00+00:00",
        "capture_mode": "downloaded",
    }
    (folder / (rid + ".source.json")).write_text(
        json.dumps(record, indent=2), encoding="utf-8")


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


def _write_hosts(exam_dir: Path) -> None:
    path = exam_dir / "research" / "official-hosts.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({
        "exam": "TEST-T37",
        "official_hosts": [HOST],
    }, indent=2), encoding="utf-8")


def _review_record(exam: str, qid: str, receipt_ids) -> dict:
    """A synthetic review record naming the receipts it depends on."""
    return {
        "exam": exam,
        "question_key": exam + "-" + qid,
        "status": "ready",
        "queue": "ready",
        "stored_key": "A",
        "receipt_ids": list(receipt_ids),
    }


class ReceiptResilienceTests(unittest.TestCase):
    """t377u: one bad receipt among good ones holds only its dependent."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.ws = self.base / "ws"
        self.ws.mkdir(parents=True)
        self.upstream = self.base / "upstream"
        (self.upstream / "scripts").mkdir(parents=True)
        (self.upstream / "scripts" / "run_pipeline.py").write_text(
            FAKE_PIPELINE, encoding="utf-8")
        self.raw = _make_raw_exam(self.base, "TEST-T37")
        _write_hosts(self.raw)
        # Three receipts: syn-100 and syn-300 good, syn-200 bad
        # (its recorded sha256 does not match the saved bytes).
        receipts = self.raw / "review" / "receipts"
        _receipt(receipts, "syn-100", good=True)
        _receipt(receipts, "syn-200", good=False)
        _receipt(receipts, "syn-300", good=True)
        # Review records: q001 cites the good syn-100, q002 cites
        # the bad syn-200, q003 cites the good syn-300.
        review = self.raw / "review"
        review.mkdir(parents=True, exist_ok=True)
        for qid, rids in (("q001", ["syn-100"]), ("q002", ["syn-200"]),
                          ("q003", ["syn-300"])):
            (review / ("TEST-T37-" + qid + ".json")).write_text(
                json.dumps(_review_record("TEST-T37", qid, rids), indent=2),
                encoding="utf-8")
        # A fact whose receipt is the bad syn-200 (same recorded
        # sha256 and URL as the bad receipt file).
        facts = {
            "facts": [{
                "id": "fact-bad",
                "text": "The exam lasts 90 minutes.",
                "receipt": {
                    "url": "https://%s/syn-200" % HOST,
                    "sha256": "0" * 64,
                    "date_karachi": "2026-12-01T10:00:00+05:00",
                    "quote": QUOTE,
                },
            }, {
                "id": "fact-good",
                "text": "The exam has three parts.",
                "receipt": {
                    "url": "https://%s/syn-100" % HOST,
                    "sha256": hashlib.sha256(
                        ("<html><body><p>Official page. " + QUOTE +
                         "</p></body></html>").encode("utf-8")).hexdigest(),
                    "date_karachi": "2026-12-01T10:00:00+05:00",
                    "quote": QUOTE,
                },
            }],
        }
        facts_path = self.raw / "research" / "facts.json"
        facts_path.parent.mkdir(parents=True, exist_ok=True)
        facts_path.write_text(json.dumps(facts, indent=2), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, *extra):
        env = dict(os.environ)
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "run_three_phase.py"),
             "--exam", "TEST-T37", "--workspace", str(self.ws),
             "--upstream", str(self.upstream),
             "--raw-dir", str(self.raw), *extra],
            capture_output=True, text=True, env=env)

    def _reports(self):
        return self.ws / "out" / "TEST-T37" / "phase-reports"

    def _summary(self):
        return json.loads(
            (self._reports() / "public-summary.json").read_text(
                encoding="utf-8"))

    def test_one_bad_receipt_holds_only_dependent_item(self):
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        summary = self._summary()
        self.assertEqual(summary["run_status"], "ok")
        self.assertEqual(summary["receipt_error_count"], 1)
        # The bad receipt id is listed in the holds file.
        holds = json.loads(
            (self._reports() / "receipt-holds.json").read_text(
                encoding="utf-8"))
        self.assertEqual(holds["failed_receipt_ids"], ["syn-200"])
        self.assertEqual(holds["held_item_count"], 1)
        self.assertEqual(holds["held_fact_count"], 1)
        # ORDER-027 t436u: a bad receipt still affects only the
        # dependent item (t377u scope is unchanged), but the
        # outcome is now ready with a flag, not held. The dependent
        # item and the dependent fact both carry the receipt flag
        # in flagged_items; the held list is empty. The other two
        # items are neither flagged nor held.
        held = summary["held_items"]
        held_ids = [e.get("id") for e in held]
        self.assertEqual(held_ids, [])
        flagged = summary["flagged_items"]
        flagged_ids = [e.get("id") for e in flagged]
        self.assertIn("TEST-T37-q002", flagged_ids)
        self.assertNotIn("TEST-T37-q001", flagged_ids)
        self.assertNotIn("TEST-T37-q003", flagged_ids)
        item = next(e for e in flagged if e.get("id") == "TEST-T37-q002")
        # ORDER-027 item 2: the public summary carries the reason
        # code only; the receipt id stays in receipt-holds.json.
        self.assertEqual(item["reason"], "receipt_unverified")
        self.assertEqual(item["flag"], "receipt_unverified")
        # The dependent fact is flagged with the fact reason.
        self.assertIn("fact-bad", flagged_ids)
        fact = next(e for e in flagged if e.get("id") == "fact-bad")
        self.assertEqual(fact["reason"], "fact_receipt_unverified")
        self.assertEqual(fact["flag"], "fact_receipt_unverified")
        self.assertNotIn("fact-good", flagged_ids)
        # Everything else still builds: all three questions are in
        # the site file.
        site = json.loads(
            (self.ws / "out" / "TEST-T37" /
             "TEST-T37.site-format.v2.json").read_text(encoding="utf-8"))
        self.assertEqual(len(site["questions"]), 3)
        self.assertEqual(
            sorted(q["question_key"] for q in site["questions"]),
            ["TEST-T37-q001", "TEST-T37-q002", "TEST-T37-q003"])

    def test_all_good_receipts_hold_nothing(self):
        receipts = self.raw / "review" / "receipts"
        # Repair the bad receipt: write the true sha256.
        blob = (receipts / "syn-200.html").read_bytes()
        record = json.loads(
            (receipts / "syn-200.source.json").read_text(encoding="utf-8"))
        record["sha256"] = hashlib.sha256(blob).hexdigest()
        (receipts / "syn-200.source.json").write_text(
            json.dumps(record, indent=2), encoding="utf-8")
        # The fact cited the bad recorded hash, so it no longer
        # matches any failed receipt; repair it too.
        facts_path = self.raw / "research" / "facts.json"
        facts = json.loads(facts_path.read_text(encoding="utf-8"))
        facts["facts"][0]["receipt"]["sha256"] = record["sha256"]
        facts_path.write_text(json.dumps(facts, indent=2), encoding="utf-8")
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        self.assertEqual(self._summary()["receipt_error_count"], 0)
        # No receipt failed, so no holds file is written at all.
        self.assertFalse(
            (self._reports() / "receipt-holds.json").is_file())


class ReceiptBuilderFaultTests(unittest.TestCase):
    """t377u: the run still fails for a builder fault only."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.ws = self.base / "ws"
        self.ws.mkdir(parents=True)
        self.upstream = self.base / "upstream"
        (self.upstream / "scripts").mkdir(parents=True)
        (self.upstream / "scripts" / "run_pipeline.py").write_text(
            FAKE_PIPELINE, encoding="utf-8")
        self.raw = _make_raw_exam(self.base, "TEST-T37")
        _write_hosts(self.raw)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, *extra):
        env = dict(os.environ)
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "run_three_phase.py"),
             "--exam", "TEST-T37", "--workspace", str(self.ws),
             "--upstream", str(self.upstream),
             "--raw-dir", str(self.raw), *extra],
            capture_output=True, text=True, env=env)

    def _summary(self):
        return json.loads(
            (self.ws / "out" / "TEST-T37" / "phase-reports" /
             "public-summary.json").read_text(encoding="utf-8"))

    def test_missing_receipts_dir_fails_run(self):
        missing = self.base / "no-such-receipts"
        r = self._run("--receipts-dir", str(missing),
                      "--allow-host", HOST)
        self.assertNotEqual(r.returncode, 0)
        summary = self._summary()
        self.assertEqual(summary["run_status"], "failed")
        self.assertIn("receipt verification",
                      summary["run_failed_step"])

    def test_receipts_dir_as_file_fails_run(self):
        not_a_dir = self.base / "receipts.txt"
        not_a_dir.write_text("not a dir", encoding="utf-8")
        r = self._run("--receipts-dir", str(not_a_dir),
                      "--allow-host", HOST)
        self.assertNotEqual(r.returncode, 0)
        self.assertEqual(self._summary()["run_status"], "failed")


if __name__ == "__main__":
    unittest.main()
