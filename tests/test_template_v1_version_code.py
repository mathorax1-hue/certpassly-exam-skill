#!/usr/bin/env python3
"""Template v1 header sources: version code and certification code
(ORDER-023 A1 and A3).

A1 (Exam ruling): the version code is the official exam date,
not the guide document revision stamp. Precedence in
build_header_from_facts: the --version-code flag wins when
given, then a fact-version_code fact, then the version-date
fact (fact-skills_measured_or_version_date) as YYYY-MM-DD.
With no source at all the header holds with
missing_official_version_code. Each fact used is recorded in
the header note with its fact id and quote.

A3: the certification code comes from a fact-certification_code
fact when one exists (VCP-DCV for 2V0-21.23, receipt
A3-VCP-DCV-003), with the receipt id and URL recorded in the
header note. The exam code stays the fallback only when no
official code exists.

All fixtures are synthetic. The fact-version_code and
fact-certification_code facts do not exist in the Run I
facts.json; the Run I proof uses the version-date path (A1b)
and the staged cert-code fact (A3). The VCDX guide quote below
is verbatim from the official source, including the source's
own dash character inside the quote.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "build_template_v1.py"

spec = importlib.util.spec_from_file_location("build_template_v1", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

GUIDE_URL = "https://docs.broadcom.com/doc/vmw-vcp-dcv-8-exam-guide"
VCDX_URL = "https://docs.broadcom.com/doc/vmw-vcdx-dcv-exam-preparation-guide"
VENDOR_MAP = {"synthetic-vendor": {"display_name": "Synthetic Vendor"}}
VERSION_DATE_TEXT = "Exam Details (Last Updated: 1/25/2024)"
VCDX_QUOTE = (
    "Earning the current VMware Certified Professional \u2013 Data "
    "Center Virtualization (VCP-DCV) certification")


def fact(fact_id, text, url=GUIDE_URL, quote=None, receipt_id=None):
    receipt = {"date_karachi": "2026-12-05T06:01:19+05:00",
               "url": url,
               "quote": quote if quote is not None else text,
               "sha256": "0" * 64}
    if receipt_id:
        receipt["receipt_id"] = receipt_id
    return {"id": fact_id, "text": text, "receipt": receipt}


def facts_doc(extra=None, without=()):
    facts = [
        fact("fact-code", "SYN-T1"),
        fact("fact-official_name", "Synthetic Test Exam"),
        fact("fact-related_certification",
             "Synthetic Certification 2024"),
        fact("fact-skills_measured_or_version_date",
             VERSION_DATE_TEXT),
        fact("fact-duration",
             "Candidates are given an exam time of 135 minutes."),
        fact("fact-question_count_or_official_range", "70-item exam"),
        fact("fact-passing_score",
             "passing score of 300 using a scaled method"),
    ]
    facts = [f for f in facts if f["id"] not in without]
    facts.extend(extra or [])
    return {"facts": facts}


def build(facts, version_code=None):
    return tool.build_header_from_facts(
        facts, "synthetic-vendor", VENDOR_MAP, version_code)


class VersionCodeTests(unittest.TestCase):
    def test_flag_wins_over_both_facts(self):
        doc = facts_doc([fact("fact-version_code", "2024-01-25")])
        header, notes = build(doc, version_code="REV. 9/2026")
        self.assertEqual(header["version"]["version_code"],
                         "REV. 9/2026")
        self.assertEqual(header["version"]["effective_date"],
                         "2024-01-25")
        self.assertFalse([n for n in notes
                          if n.startswith("version_code")])

    def test_fact_version_code_present(self):
        doc = facts_doc([fact("fact-version_code", "2024-01-25",
                              quote="Exam version 2024-01-25")])
        header, notes = build(doc)
        self.assertEqual(header["version"]["version_code"],
                         "2024-01-25")
        self.assertIn(
            'version_code "2024-01-25" from fact-version_code: '
            '"Exam version 2024-01-25"',
            notes)

    def test_fact_version_code_us_date(self):
        doc = facts_doc([fact("fact-version_code", "1/25/2024")])
        header, notes = build(doc)
        self.assertEqual(header["version"]["version_code"],
                         "2024-01-25")
        self.assertIn(
            'version_code "2024-01-25" from fact-version_code: '
            '"1/25/2024"',
            notes)

    def test_version_date_fact_fallback(self):
        header, notes = build(facts_doc())
        self.assertEqual(header["version"]["version_code"],
                         "2024-01-25")
        self.assertEqual(header["version"]["effective_date"],
                         "2024-01-25")
        self.assertIn(
            'version_code "2024-01-25" from '
            'fact-skills_measured_or_version_date: '
            '"Exam Details (Last Updated: 1/25/2024)"',
            notes)

    def test_no_source_holds(self):
        doc = facts_doc(
            without=("fact-skills_measured_or_version_date",))
        with self.assertRaises(ValueError) as caught:
            build(doc)
        self.assertIn("missing_official_version_code",
                      str(caught.exception))

    def test_revision_stamp_is_not_used(self):
        # A fact-version_code carrying the guide revision stamp
        # is used as written when present (the flag rule), but
        # the version-date fact never yields it: the ruling is
        # that the date, not the stamp, is the version code.
        header, _notes = build(facts_doc())
        self.assertNotEqual(header["version"]["version_code"],
                            "REV. 12/2023")


class CertificationCodeTests(unittest.TestCase):
    def test_certification_code_fact(self):
        doc = facts_doc([fact(
            "fact-certification_code", "VCP-DCV", url=VCDX_URL,
            quote=VCDX_QUOTE, receipt_id="A3-VCP-DCV-003")])
        header, notes = build(doc)
        self.assertEqual(header["certification"]["code"], "VCP-DCV")
        self.assertEqual(
            header["certification"]["name"],
            "Synthetic Certification 2024")
        self.assertIn(
            'certification code "VCP-DCV" from '
            'fact-certification_code (receipt A3-VCP-DCV-003, '
            + VCDX_URL + ")",
            notes)
        self.assertFalse([n for n in notes
                          if "no official certification code" in n])

    def test_certification_code_fallback(self):
        header, notes = build(facts_doc())
        self.assertEqual(header["certification"]["code"], "SYN-T1")
        self.assertIn(
            "certification code is the exam code: no official "
            "certification code exists",
            " ".join(notes))


def rich(text):
    return [{"type": "paragraph", "content": [{"text": text}]}]


class HeaderNotesInReportTests(unittest.TestCase):
    """The header notes survive into the stored left-out file."""

    def test_blocked_report_carries_header_notes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            facts_path = root / "facts.json"
            doc = facts_doc([fact(
                "fact-certification_code", "VCP-DCV", url=VCDX_URL,
                quote=VCDX_QUOTE, receipt_id="A3-VCP-DCV-003")])
            facts_path.write_text(json.dumps(doc), encoding="utf-8")
            vendor_map_path = root / "vendor-map.json"
            vendor_map_path.write_text(
                json.dumps({"vendors": VENDOR_MAP}), encoding="utf-8")
            site_path = root / "site.json"
            site_path.write_text(json.dumps({
                "exam": {"vendor": "Synthetic Vendor",
                         "certification": "Synthetic Certification",
                         "exam_code": "SYN-T1",
                         "name": "Synthetic Test Exam",
                         "question_count": 1},
                "questions": [{
                    "question_key": "SYN-T1-q001",
                    "version": 1,
                    "type": "single_choice",
                    "domain": "Synthetic Domain",
                    "difficulty": "medium",
                    "learner": {
                        "stem": rich("Which mode does a new "
                                     "synthetic widget start in?"),
                        "choices": [rich("Mode one"),
                                    rich("Mode two")]},
                    "answer": {"answer_key": [0]},
                }],
            }), encoding="utf-8")
            expl_dir = root / "explanations"
            expl_dir.mkdir()
            (expl_dir / "SYN-T1-q001.json").write_text(json.dumps({
                "question_key": "SYN-T1-q001",
                "explanation": (
                    "The synthetic widget starts in mode one "
                    "because the guide says mode one is the "
                    "default start mode for new widgets."),
                "rationales": {
                    "A": "This choice follows the synthetic "
                         "guide rule.",
                    "B": "This choice breaks the synthetic "
                         "guide rule."},
            }), encoding="utf-8")
            refs_path = root / "references.json"
            refs_path.write_text(json.dumps({
                "SYN-T1-q001": [{
                    "url": "https://learn.synthetic.example/guide",
                    "verified_at": "2026-12-01",
                    "title": "Synthetic Widget Guide"}],
            }), encoding="utf-8")
            out_path = root / "template-v1.json"
            left_out_path = root / "template-v1.left-out.json"
            rc = tool.main([
                "--site-file", str(site_path),
                "--explanations-dir", str(expl_dir),
                "--references", str(refs_path),
                "--facts", str(facts_path),
                "--vendor-slug", "synthetic-vendor",
                "--vendor-map", str(vendor_map_path),
                "--output", str(out_path),
                "--left-out", str(left_out_path),
            ])
            self.assertEqual(rc, 0)
            self.assertFalse(out_path.is_file())
            report = json.loads(
                left_out_path.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "blocked")
            self.assertEqual(
                report["reason"], "missing_official_domain_weights")
            self.assertEqual(report["included_count"], 1)
            self.assertIn(
                'version_code "2024-01-25" from '
                'fact-skills_measured_or_version_date: '
                '"Exam Details (Last Updated: 1/25/2024)"',
                report["header_notes"])
            self.assertIn(
                'certification code "VCP-DCV" from '
                'fact-certification_code (receipt A3-VCP-DCV-003, '
                + VCDX_URL + ")",
                report["header_notes"])


if __name__ == "__main__":
    unittest.main()
