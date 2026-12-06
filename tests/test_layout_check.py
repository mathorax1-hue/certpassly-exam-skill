#!/usr/bin/env python3
"""Layout check tests (ORDER-026 P37, FULL-PLAN sections 22.11, 22.12).

All fixtures are synthetic. The vendor is fictional Acme Cloud and
the exam is fictional ACM-100. No real exam text is used.

Covers: a fixture with every file in the right place passes; a
fixture with one file in the wrong place holds that exam with its
reason; a run folder is never overwritten; a vendor folder has
vendor.json, research/, pages/ and status.json; an exam page folder
has draft.md, sources.json, seo.json and checks.json; a changed fact
flags every citing page for update in the queue; a page that cites
nothing fails the check.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import layout_check as LC

STATUS = {
    "exam_code": "ACM-100",
    "state": "in_progress",
    "held_items": [],
    "needs_owner": [],
    "last_run": "run-001",
    "updated_at": "2026-12-06T00:00:00Z",
}


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def page_sources(*fact_ids: str) -> dict:
    return {"facts": [{"fact_id": fact_id, "receipt_id": "receipt-" + fact_id,
                       "text": "A synthetic fact."} for fact_id in fact_ids]}


def make_page(page_dir: Path, *fact_ids: str) -> None:
    page_dir.mkdir(parents=True, exist_ok=True)
    (page_dir / "draft.md").write_text(
        "# Synthetic page\n\nA synthetic page about Acme Cloud.\n",
        encoding="utf-8")
    write_json(page_dir / "sources.json", page_sources(*fact_ids))
    write_json(page_dir / "seo.json",
               {"title": "Synthetic page", "meta": "Synthetic meta.",
                "slug": "synthetic-page", "structured_data": {}})
    write_json(page_dir / "checks.json",
               {"style": "pass", "fact": "pass", "site_format": "pass"})


def make_exam(root: Path, code: str = "ACM-100") -> Path:
    exam_dir = root / "exams" / code
    for name in LC.EXAM_SUBFOLDERS:
        (exam_dir / name).mkdir(parents=True, exist_ok=True)
    (exam_dir / "runs" / "run-001").mkdir(parents=True, exist_ok=True)
    (exam_dir / "runs" / "run-001" / "run.json").write_text(
        json.dumps({"run_id": "run-001"}) + "\n", encoding="utf-8")
    write_json(exam_dir / "status.json", dict(STATUS, exam_code=code))
    make_page(exam_dir / "pages" / "exam-page", "fact-1")
    make_page(exam_dir / "pages" / "study-guide", "fact-1", "fact-2")
    return exam_dir


def make_vendor(root: Path) -> Path:
    vendor_dir = root / "catalog" / "vendors" / "acme-cloud"
    for name in ("research", "pages"):
        (vendor_dir / name).mkdir(parents=True, exist_ok=True)
    write_json(vendor_dir / "vendor.json",
               {"slug": "acme-cloud", "display_name": "Acme Cloud",
                "facts": [], "links": [], "receipts": []})
    write_json(vendor_dir / "status.json",
               {"exam_code": "acme-cloud", "state": "in_progress",
                "held_items": [], "needs_owner": [], "last_run": "",
                "updated_at": "2026-12-06T00:00:00Z"})
    cert_dir = vendor_dir / "certifications" / "acme-associate"
    for name in ("research", "pages"):
        (cert_dir / name).mkdir(parents=True, exist_ok=True)
    write_json(cert_dir / "cert.json",
               {"slug": "acme-associate", "exam_codes": ["ACM-100"],
                "facts": []})
    write_json(cert_dir / "status.json",
               {"exam_code": "acme-associate", "state": "in_progress",
                "held_items": [], "needs_owner": [], "last_run": "",
                "updated_at": "2026-12-06T00:00:00Z"})
    return vendor_dir


class LayoutCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_good_fixture_passes(self):
        make_exam(self.root)
        make_vendor(self.root)
        report = LC.run_layout_check(self.root, None)
        self.assertTrue(report["passed"], report["problems"])
        self.assertEqual(report["held_exams"], [])
        self.assertEqual(report["exams_checked"], ["ACM-100"])
        self.assertIn(str(self.root / "exams" / "ACM-100" / "runs" / "run-001"),
                      report["run_folders"])

    def test_vendor_folder_has_required_files(self):
        vendor_dir = make_vendor(self.root)
        make_exam(self.root)
        report = LC.run_layout_check(self.root, None)
        self.assertTrue((vendor_dir / "vendor.json").is_file())
        self.assertTrue((vendor_dir / "research").is_dir())
        self.assertTrue((vendor_dir / "pages").is_dir())
        self.assertTrue((vendor_dir / "status.json").is_file())
        self.assertTrue(report["passed"], report["problems"])

    def test_exam_page_folder_has_required_files(self):
        exam_dir = make_exam(self.root)
        for name in LC.PAGE_FILES:
            self.assertTrue((exam_dir / "pages" / "exam-page" / name).is_file(),
                            name)
        report = LC.run_layout_check(self.root, None)
        self.assertTrue(report["passed"], report["problems"])

    def test_file_in_wrong_place_holds_exam(self):
        exam_dir = make_exam(self.root)
        (exam_dir / "stray.txt").write_text("A file at the exam root.\n",
                                            encoding="utf-8")
        report = LC.run_layout_check(self.root, None)
        self.assertFalse(report["passed"])
        self.assertEqual(len(report["held_exams"]), 1)
        held = report["held_exams"][0]
        self.assertEqual(held["exam_code"], "ACM-100")
        self.assertEqual(held["reason"], "file_wrong_place")
        self.assertIn("stray.txt", held["detail"])

    def test_run_folder_never_overwritten(self):
        exam_dir = make_exam(self.root)
        run_file = exam_dir / "runs" / "run-001" / "run.json"
        before = run_file.read_bytes()
        out = self.root / "report.json"
        self.assertEqual(LC.main(["--root", str(self.root),
                                  "--out", str(out)]), 0)
        self.assertEqual(run_file.read_bytes(), before)
        self.assertEqual(LC.main(["--root", str(self.root),
                                  "--out", str(out)]), 0)
        self.assertEqual(run_file.read_bytes(), before)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["runs_overwritten"], [])

    def test_changed_fact_flags_every_citing_page(self):
        make_exam(self.root)
        changed = self.root / "changed.json"
        write_json(changed, ["fact-1"])
        out = self.root / "report.json"
        self.assertEqual(LC.main(["--root", str(self.root),
                                  "--out", str(out),
                                  "--changed-facts", str(changed)]), 0)
        report = json.loads(out.read_text(encoding="utf-8"))
        flagged = [flag["page"] for flag in report["fact_update_flags"]]
        self.assertEqual(len(flagged), 2)
        self.assertTrue(any("exam-page" in page for page in flagged))
        self.assertTrue(any("study-guide" in page for page in flagged))
        self.assertTrue(all(flag["queue_type"] == "domain_update"
                            for flag in report["fact_update_flags"]))
        self.assertTrue(all(flag["fact_id"] == "fact-1"
                            for flag in report["fact_update_flags"]))

    def test_changed_fact_no_citing_page_flags_nothing(self):
        make_exam(self.root)
        report = LC.run_layout_check(self.root, ["fact-9"])
        self.assertEqual(report["fact_update_flags"], [])

    def test_page_that_cites_nothing_fails(self):
        exam_dir = make_exam(self.root)
        page_dir = exam_dir / "pages" / "faq"
        page_dir.mkdir(parents=True, exist_ok=True)
        (page_dir / "draft.md").write_text("# FAQ\n\nNo citations.\n",
                                           encoding="utf-8")
        write_json(page_dir / "sources.json", {"facts": []})
        write_json(page_dir / "seo.json",
                   {"title": "FAQ", "meta": "FAQ.", "slug": "faq",
                    "structured_data": {}})
        write_json(page_dir / "checks.json",
                   {"style": "pass", "fact": "pass", "site_format": "pass"})
        report = LC.run_layout_check(self.root, None)
        self.assertFalse(report["passed"])
        reasons = [item["reason"] for item in report["problems"]]
        self.assertIn("page_cites_nothing", reasons)


if __name__ == "__main__":
    unittest.main()
