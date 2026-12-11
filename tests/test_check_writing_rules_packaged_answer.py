"""WR-MC-10 checked against the packaged answer (t84u MM-16).

WR-MC-10 used to read only the explanation's own prose, so a
self-consistent but wrong sidecar passed: correct_option says B,
the text teaches B, but the packaged key is C. These tests prove
that sidecar is now rejected when the packaged answer is supplied,
and that a matching sidecar still passes.

All page text is invented for these tests. No real exam content,
no real question text, no answer keys.
"""
from __future__ import annotations

import copy
import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "check_writing_rules.py"
spec = importlib.util.spec_from_file_location("check_writing_rules", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

EXPLANATION = {
    "text": (
        "Option A is right because Alpha service stores object data. "
        "Option B is wrong because Beta service stores file shares. "
        "Option C is wrong because Gamma service stores relational data. "
        'Official quote: "Alpha service is the object storage choice." '
        "Source: https://learn.vendor-official.example/syn-100/alpha"
    ),
    "correct_option": {"label": "A", "text": "Alpha service"},
    "wrong_options": [
        {"label": "B", "text": "Beta service"},
        {"label": "C", "text": "Gamma service"},
    ],
    "source_url": "https://learn.vendor-official.example/syn-100/alpha",
}


def valid_page() -> dict:
    return {
        "page_type": "exam",
        "title": "SYN-100 Practice Test | CertPassly",
        "meta_description": (
            "Prepare for the SYN-100 exam with a short practice set. "
            "Learn the official skills, the 90 minute duration and the 700 score."
        ),
        "breadcrumb": ["Home", "Synthetic Vendor", "SYN-100"],
        "body": "SYN-100 Practice Test helps you prepare for the exam. "
                "A short practice set for the SYN-100 exam.",
        "official_quotes": ["Alpha service is the object storage choice."],
        "fact_tables": [
            "Exam snapshot", "Exam format", "Skills measured",
            "Cost and scheduling", "Candidate profile",
        ],
        "facts_checked_line": "Official facts checked: 2026-12-01",
        "faq": [
            {"question": "What is the SYN-100 exam?",
             "answer": "It is the entry exam for the SYN-100."},
            {"question": "How long is the exam?",
             "answer": "The official duration is 90 minutes."},
            {"question": "What score do I need to pass?",
             "answer": "The official passing score is 700."},
            {"question": "How do I book the exam?",
             "answer": "You book the exam with the vendor."},
            {"question": "What should I study first?",
             "answer": "Start with the official skills list."},
        ],
        "structured_data": {
            "BreadcrumbList": {"items": [
                {"name": "Home"}, {"name": "Synthetic Vendor"},
                {"name": "SYN-100"}]},
            "EducationalOccupationalCredential": {"name": "SYN-100"},
        },
        "explanation": copy.deepcopy(EXPLANATION),
    }


def _choice(text: str) -> list[dict]:
    return [{"type": "paragraph", "content": [{"text": text}]}]


def _site_doc(key_index: int, texts: list[str]) -> dict:
    """One-question pinned site file for ACM-100-q001."""
    return {"questions": [{
        "question_key": "ACM-100-q001",
        "version": 1,
        "type": "single_choice",
        "domain": "Unassigned",
        "learner": {
            "stem": [{"type": "paragraph",
                      "content": [{"text": "Which Acme service stores objects?"}]}],
            "choices": [_choice(text) for text in texts],
        },
        "answer": {"answer_key": [key_index], "status": "owner_key"},
    }]}


def _explanation_teaching_b() -> dict:
    """Sales Cloud q153 failure mode, synthetic: the explanation
    teaches B while the package grades C. The stored q153 case is
    a real key-vs-explanation disagreement; this fixture models
    only the failure shape, with invented Acme text."""
    return {
        "text": (
            "Option B is right because Beta service stores file shares. "
            "Option A is wrong because Alpha service stores object data. "
            "Option C is wrong because Gamma service stores relational data. "
            'Official quote: "Beta service is the file share choice." '
            "Source: https://learn.vendor-official.example/syn-100/beta"
        ),
        "correct_option": {"label": "B", "text": "Beta service"},
        "wrong_options": [
            {"label": "A", "text": "Alpha service"},
            {"label": "C", "text": "Gamma service"},
        ],
        "source_url": "https://learn.vendor-official.example/syn-100/beta",
    }


class PackagedAnswerTests(unittest.TestCase):
    def _rule(self, page, packaged_answer):
        return tool.check(page, packaged_answer=packaged_answer)["rules"]["WR-MC-10"]

    def test_matching_packaged_answer_passes(self):
        rule = self._rule(valid_page(), {"label": "A", "text": "Alpha service"})
        self.assertTrue(rule["passed"], rule["details"])

    def test_self_consistent_but_wrong_sidecar_rejected(self):
        # The explanation teaches A and names A as correct, but the
        # package grades B. The old self-only check passed this.
        rule = self._rule(valid_page(), {"label": "B", "text": "Beta service"})
        self.assertFalse(rule["passed"])
        self.assertTrue(any("packaged answer" in d for d in rule["details"]),
                        rule["details"])

    def test_packaged_answer_text_mismatch_rejected(self):
        rule = self._rule(valid_page(),
                          {"label": "A", "text": "Alpha service v2"})
        self.assertFalse(rule["passed"])
        self.assertTrue(any("packaged answer" in d for d in rule["details"]),
                        rule["details"])

    def test_no_packaged_answer_keeps_old_behavior(self):
        report = tool.check(valid_page())
        self.assertTrue(report["rules"]["WR-MC-10"]["passed"])

    def _run_cli(self, page, site_doc, question_id, extra=None):
        """Run main() with temp files; return (exit code, report)."""
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        folder = Path(tmp.name)
        page_path = folder / "page.json"
        page_path.write_text(json.dumps(page), encoding="utf-8")
        argv = ["--input", str(page_path)]
        if site_doc is not None:
            site_path = folder / "site.json"
            site_path.write_text(json.dumps(site_doc), encoding="utf-8")
            argv += ["--site-file", str(site_path)]
        if question_id is not None:
            argv += ["--question-id", question_id]
        if extra:
            argv += extra
        out_path = folder / "report.json"
        argv += ["--output", str(out_path)]
        code = tool.main(argv)
        report = None
        if out_path.is_file():
            report = json.loads(out_path.read_text(encoding="utf-8"))
        return code, report

    def test_cli_exact_binding_passes(self):
        site = _site_doc(0, ["Alpha service", "Beta service",
                             "Gamma service"])
        code, report = self._run_cli(valid_page(), site, "ACM-100-q001")
        self.assertEqual(code, 0, report)
        self.assertTrue(report["rules"]["WR-MC-10"]["passed"])
        self.assertEqual(report["binding"]["packaged_answer"],
                         {"label": "A", "text": "Alpha service"})

    def test_cli_missing_binding_fails_wr_mc_10(self):
        site = _site_doc(0, ["Alpha service", "Beta service",
                             "Gamma service"])
        code, report = self._run_cli(valid_page(), site, "ACM-100-q999")
        self.assertEqual(code, 1)
        rule = report["rules"]["WR-MC-10"]
        self.assertFalse(rule["passed"])
        self.assertIn("not found", rule["details"][0])

    def test_cli_same_letter_different_option_text_fails(self):
        # Same letter A, but the packaged option text differs from
        # the explanation's A text. A letter alone is not a binding.
        site = _site_doc(0, ["Alpha service v2", "Beta service",
                             "Gamma service"])
        code, report = self._run_cli(valid_page(), site, "ACM-100-q001")
        self.assertEqual(code, 1)
        rule = report["rules"]["WR-MC-10"]
        self.assertFalse(rule["passed"])
        self.assertTrue(any("packaged answer" in d for d in rule["details"]))

    def test_cli_sales_cloud_q153_failure_mode(self):
        # The explanation teaches B; the package grades C. This is
        # the stored Sales Cloud q153 failure mode, modeled with
        # synthetic Acme text. WR-MC-10 must fail.
        page = valid_page()
        page["explanation"] = _explanation_teaching_b()
        page["official_quotes"] = ["Beta service is the file share choice."]
        site = _site_doc(2, ["Alpha service", "Beta service",
                             "Gamma service"])
        code, report = self._run_cli(page, site, "ACM-100-q001")
        self.assertEqual(code, 1)
        rule = report["rules"]["WR-MC-10"]
        self.assertFalse(rule["passed"])
        self.assertTrue(any("package says C" in d for d in rule["details"]),
                        rule["details"])

    def test_cli_site_sha256_mismatch_fails(self):
        site = _site_doc(0, ["Alpha service", "Beta service",
                             "Gamma service"])
        code, _report = self._run_cli(
            valid_page(), site, "ACM-100-q001",
            extra=["--site-sha256", "0" * 64])
        self.assertEqual(code, 2)

    def test_cli_site_sha256_match_passes(self):
        site = _site_doc(0, ["Alpha service", "Beta service",
                             "Gamma service"])
        digest = hashlib.sha256(
            json.dumps(site).encode("utf-8")).hexdigest()
        code, report = self._run_cli(
            valid_page(), site, "ACM-100-q001",
            extra=["--site-sha256", digest])
        self.assertEqual(code, 0, report)

    def test_cli_question_id_without_site_file_fails(self):
        code, _report = self._run_cli(valid_page(), None, "ACM-100-q001")
        self.assertEqual(code, 2)

    def test_cli_input_question_mismatch_fails(self):
        page = valid_page()
        page["question_key"] = "ACM-100-q002"
        site = _site_doc(0, ["Alpha service", "Beta service",
                             "Gamma service"])
        code, report = self._run_cli(page, site, "ACM-100-q001")
        self.assertEqual(code, 1)
        self.assertFalse(report["rules"]["WR-MC-10"]["passed"])


if __name__ == "__main__":
    unittest.main()
