"""Runner wiring tests for ORDER-009: the new domain-mapper CLI and the
saved-receipt verification call in scripts/run_three_phase.py.

Covers: the runner calls map_exam_domains.py with --questions /
--domains / --out / --out-questions and --mapping only when
<workspace>/review/domain-mapping.json exists, in --flag-unmapped
mode (ORDER-028 item B), so a missing mapping file flags the
questions domain_unmapped with domain Unassigned instead of
holding them; a row naming an unknown domain fails the mapper
with no assignment and leaves the site file untouched; and
verify_saved_receipts.py runs when --receipts-dir is given, with a bad
receipt holding only its dependent items (ORDER-025 t377u) while the
run still exits 0 and the later steps still run.

All fixtures are synthetic; no real exam text, no real receipts.
"""
from __future__ import annotations

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
EXAM = "TEST-WIRE"

DOMAINS = {
    "domains": [
        {"domain_key": "D1", "domain_name": "Architecture and Technologies"},
        {"domain_key": "D4", "domain_name": "Troubleshooting and Repair"},
    ],
}

FAKE_PIPELINE = """import json, sys
from pathlib import Path
argv = sys.argv[1:]
root = Path(argv[argv.index('--root') + 1])
exam = argv[argv.index('--exam') + 1]
out = root / 'out' / exam
out.mkdir(parents=True, exist_ok=True)
site = {'exam': {'vendor': 'Test', 'certification': exam,
        'exam_code': exam, 'name': exam, 'question_count': 2},
        'questions': [
            {'question_key': exam + '-q001', 'version': 1,
             'type': 'single_choice', 'domain': 'Unassigned',
             'learner': {'stem': [{'type': 'paragraph',
             'content': [{'text': 'Synthetic stem one.'}]}]},
             'answer': {'answer_key': [0], 'status': 'owner_key'}},
            {'question_key': exam + '-q002', 'version': 1,
             'type': 'single_choice', 'domain': 'Unassigned',
             'learner': {'stem': [{'type': 'paragraph',
             'content': [{'text': 'Synthetic stem two.'}]}]},
             'answer': {'answer_key': [0], 'status': 'owner_key'}},
        ]}
(out / (exam + '.site-format.v2.json')).write_text(
    json.dumps(site, indent=2), encoding='utf-8')
(out / 'validate-site.json').write_text(json.dumps({
    'exam': exam, 'pass': True, 'questions': len(site['questions']),
    'failures': [], 'held': [], 'import_ready': None}), encoding='utf-8')
"""

MAPPING = [
    {"question_key": EXAM + "-q001",
     "domain": "Architecture and Technologies"},
    {"question_key": EXAM + "-q002",
     "domain": "Troubleshooting and Repair"},
]

QUOTE = "The exam lasts 90 minutes."


def _receipts_dir(base: Path, good: bool = True) -> Path:
    folder = base / "receipts"
    folder.mkdir(parents=True)
    page = ("<html><body><p>Official page. " + QUOTE + "</p></body></html>")
    blob = page.encode("utf-8")
    (folder / "syn-100.html").write_bytes(blob)
    digest = hashlib.sha256(blob).hexdigest()
    if not good:
        digest = "0" * 64
    record = {
        "source_url": "https://learn.vendor-official.example/syn-100",
        "saved_content_path": "syn-100.html",
        "sha256": digest,
        "bytes": len(blob),
        "content_type": "text/html",
        "quote": QUOTE,
        "captured_at_utc": "2026-12-01T05:00:00+00:00",
        "capture_mode": "downloaded",
    }
    (folder / "syn-100.source.json").write_text(
        json.dumps(record, indent=2), encoding="utf-8")
    return folder


class RunnerDomainReceiptWiringTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.ws = self.base / "ws"
        self.ws.mkdir(parents=True)
        self.upstream = self.base / "upstream"
        (self.upstream / "scripts").mkdir(parents=True)
        (self.upstream / "scripts" / "run_pipeline.py").write_text(
            FAKE_PIPELINE, encoding="utf-8")
        (self.ws / "domains.json").write_text(
            json.dumps(DOMAINS), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _reports(self) -> Path:
        return self.ws / "out" / EXAM / "phase-reports"

    def _site(self) -> dict:
        path = self.ws / "out" / EXAM / (EXAM + ".site-format.v2.json")
        return json.loads(path.read_text(encoding="utf-8"))

    def _load(self, name: str) -> dict:
        return json.loads(
            (self._reports() / name).read_text(encoding="utf-8"))

    def _run(self, *extra: str) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "run_three_phase.py"),
             "--exam", EXAM, "--workspace", str(self.ws),
             "--upstream", str(self.upstream), *extra],
            capture_output=True, text=True, env=env)

    def _with_mapping(self, rows=None):
        review = self.ws / "review"
        review.mkdir(parents=True, exist_ok=True)
        (review / "domain-mapping.json").write_text(
            json.dumps(rows if rows is not None else MAPPING),
            encoding="utf-8")

    def test_mapped_run_applies_domains_and_exits_zero(self):
        self._with_mapping()
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = self._load("domain-mapping.json")
        self.assertEqual(report["status"], "mapped")
        self.assertEqual(report["mapped_count"], 2)
        self.assertEqual(report["unmapped_count"], 0)
        site = self._site()
        by_key = {q["question_key"]: q for q in site["questions"]}
        self.assertEqual(by_key[EXAM + "-q001"]["domain"],
                         "Architecture and Technologies")
        self.assertEqual(by_key[EXAM + "-q002"]["domain"],
                         "Troubleshooting and Repair")
        summary = self._load("public-summary.json")
        self.assertEqual(summary["domain_mapping"], "mapped")
        self.assertEqual(summary["domain_unmapped_count"], 0)

    def test_no_mapping_file_flags_unmapped_but_run_exits_zero(self):
        # ORDER-028 item B: the runner calls the mapper with
        # --flag-unmapped, so a missing mapping file flags the
        # questions domain_unmapped with domain Unassigned
        # instead of holding them. The run exits 0, the report
        # is mapped_with_flags with no promotion blocker, and
        # the stage-1 sidecar rebuild keeps the flags.
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = self._load("domain-mapping.json")
        self.assertEqual(report["status"], "mapped_with_flags")
        self.assertEqual(report["unmapped_count"], 2)
        self.assertEqual(report["flagged_count"], 2)
        self.assertFalse(report["promotion_blocker"])
        self.assertTrue(all(row["reason"] == "domain_unmapped"
                            for row in report["unmapped"]))
        site = self._site()
        by_key = {q["question_key"]: q for q in site["questions"]}
        for key in (EXAM + "-q001", EXAM + "-q002"):
            self.assertEqual(by_key[key]["domain"], "Unassigned")
            self.assertTrue(
                by_key[key]["answer"]["reviewer_needed"])
        sidecar = self.ws / "out" / EXAM / "review" / (
            "ready-flags-%s.json" % EXAM)
        self.assertTrue(sidecar.is_file())
        flags = json.loads(sidecar.read_text())
        by_flag = {i["question_key"]: i for i in flags["items"]}
        for key in (EXAM + "-q001", EXAM + "-q002"):
            self.assertIn("domain_unmapped", by_flag[key]["flags"])
        summary = self._load("public-summary.json")
        self.assertEqual(summary["domain_mapping"], "domain_unmapped")
        self.assertEqual(summary["domain_unmapped_count"], 2)
        promotion = self._load("promotion.json")
        self.assertFalse(any("domain" in b.lower()
                             for b in promotion.get("blockers") or []))

    def test_unknown_domain_row_fails_with_no_assignment(self):
        self._with_mapping([
            {"question_key": EXAM + "-q001",
             "domain": "Not A Real Domain"},
            {"question_key": EXAM + "-q002",
             "domain": "Troubleshooting and Repair"},
        ])
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = self._load("domain-mapping.json")
        self.assertEqual(report["status"], "error")
        self.assertTrue(report["errors"])
        self.assertTrue(report["promotion_blocker"])
        # The site file is untouched: no domain was assigned.
        site = self._site()
        by_key = {q["question_key"]: q for q in site["questions"]}
        self.assertEqual(by_key[EXAM + "-q001"]["domain"], "Unassigned")
        self.assertEqual(by_key[EXAM + "-q002"]["domain"], "Unassigned")
        promotion = self._load("promotion.json")
        self.assertTrue(any("domain" in b.lower()
                            for b in promotion.get("blockers") or []))

    def test_clean_receipts_verify_and_run_exits_zero(self):
        self._with_mapping()
        receipts = _receipts_dir(self.base, good=True)
        result = self._run("--receipts-dir", str(receipts),
                           "--allow-host", "learn.vendor-official.example")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = self._load("receipt-verification.json")
        self.assertNotEqual(report["status"], "blocked")
        self.assertEqual(report["error_count"], 0)
        summary = self._load("public-summary.json")
        self.assertEqual(summary["receipt_verification"], report["status"])
        self.assertEqual(summary["receipt_error_count"], 0)

    def test_bad_receipt_does_not_fail_run_but_later_steps_still_run(self):
        # ORDER-025 t377u: a single bad receipt never fails the
        # whole run. The run exits 0 with run_status ok; the bad
        # receipt is still reported as blocked with one error, its
        # id is listed in receipt-holds.json, and the domain step
        # still ran after the failed verification.
        receipts = _receipts_dir(self.base, good=False)
        result = self._run("--receipts-dir", str(receipts),
                           "--allow-host", "learn.vendor-official.example")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = self._load("receipt-verification.json")
        self.assertEqual(report["status"], "blocked")
        self.assertEqual(report["error_count"], 1)
        holds = self._load("receipt-holds.json")
        self.assertEqual(holds["failed_receipt_ids"], ["syn-100"])
        # The domain step still ran after the failed verification.
        domain = self._load("domain-mapping.json")
        self.assertEqual(domain["status"], "mapped_with_flags")
        summary = self._load("public-summary.json")
        self.assertEqual(summary["run_status"], "ok")

    def test_receipts_dir_without_allow_host_is_rejected(self):
        receipts = _receipts_dir(self.base, good=True)
        result = self._run("--receipts-dir", str(receipts))
        self.assertEqual(result.returncode, 2)
        summary = self._load("public-summary.json")
        self.assertEqual(summary["run_status"], "failed")


if __name__ == "__main__":
    unittest.main()
