"""Regression test for ORDER-016 S2 (patch p047): reviewed domain rows
must reach the export.

Run B (public run 47494569939) had a reviewed 101-row domain map, but
no question got its domain: export_one held every question
domain_unmapped because it was given a single default domain
("Unassigned") and never read review/domain-mapping.json, and the
mapper then ran on an empty site file. The fix loads the reviewed
rows in the export and gives each question its reviewed official
domain before holding; a row naming an unknown domain assigns
nothing, and a question with no row stays domain_unmapped.

All fixtures are synthetic; no real exam text, no real domain rows.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor" / "certpassly-exam-pipeline"
sys.path.insert(0, str(VENDOR / "scripts"))

import build_technical_export as bte

DOMAINS = {
    "domains": [
        {"domain_key": "D1", "domain_name": "Architecture and Technologies"},
        {"domain_key": "D4", "domain_name": "Installing Configuring and Setup"},
    ],
}

ROWS = [
    {"question_key": "TEST-P047-q001",
     "domain": "Architecture and Technologies"},
    {"question_key": "TEST-P047-q002",
     "domain": "Installing Configuring and Setup"},
    # A row naming a domain that is not in the official list.
    {"question_key": "TEST-P047-q003", "domain": "Not A Real Domain"},
    # A row with no domain.
    {"question_key": "TEST-P047-q004", "domain": ""},
]


class ReviewedDomainsExportTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "review").mkdir(parents=True)
        (self.root / "domains.json").write_text(
            json.dumps(DOMAINS), encoding="utf-8")
        (self.root / "review" / "domain-mapping.json").write_text(
            json.dumps(ROWS), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_valid_rows_are_returned(self):
        out = bte._load_reviewed_domains(str(self.root))
        self.assertEqual(out, {
            "TEST-P047-q001": "Architecture and Technologies",
            "TEST-P047-q002": "Installing Configuring and Setup",
        })

    def test_unknown_domain_row_assigns_nothing(self):
        out = bte._load_reviewed_domains(str(self.root))
        self.assertNotIn("TEST-P047-q003", out)

    def test_row_without_a_domain_assigns_nothing(self):
        out = bte._load_reviewed_domains(str(self.root))
        self.assertNotIn("TEST-P047-q004", out)

    def test_missing_mapping_file_returns_empty(self):
        (self.root / "review" / "domain-mapping.json").unlink()
        self.assertEqual(bte._load_reviewed_domains(str(self.root)), {})

    def test_missing_domains_file_returns_empty(self):
        (self.root / "domains.json").unlink()
        self.assertEqual(bte._load_reviewed_domains(str(self.root)), {})

    def test_dict_shaped_mapping_file_is_read(self):
        (self.root / "review" / "domain-mapping.json").write_text(
            json.dumps({"rows": ROWS}), encoding="utf-8")
        out = bte._load_reviewed_domains(str(self.root))
        self.assertEqual(out.get("TEST-P047-q001"),
                         "Architecture and Technologies")


class ReviewedDomainForTests(unittest.TestCase):
    """The map rows are keyed with the exam prefix ("<EXAM>-qNNN")
    while the export keys are bare ("qNNN"). The lookup must try
    both forms, or no row ever matches and every question stays
    domain_unmapped. This is the defect the first local Run C run
    caught: the loader returned 107 rows, but the bare-key lookup
    matched none of them, so 101 items stayed domain_unmapped and
    only the 8 OCR items exported (their domains came from the
    mapper, which reads the site file where keys carry the prefix).
    """

    def test_bare_key_matches_a_prefixed_row(self):
        rows = {"TEST-P047-q001": "Architecture and Technologies"}
        self.assertEqual(
            bte._reviewed_domain_for(rows, "TEST-P047", "q001", "Unassigned"),
            "Architecture and Technologies")

    def test_bare_key_matches_a_bare_row(self):
        rows = {"q001": "Architecture and Technologies"}
        self.assertEqual(
            bte._reviewed_domain_for(rows, "TEST-P047", "q001", "Unassigned"),
            "Architecture and Technologies")

    def test_no_row_keeps_the_default_domain(self):
        rows = {"TEST-P047-q001": "Architecture and Technologies"}
        self.assertEqual(
            bte._reviewed_domain_for(rows, "TEST-P047", "q999", "Unassigned"),
            "Unassigned")

    def test_empty_mapping_keeps_the_default_domain(self):
        self.assertEqual(
            bte._reviewed_domain_for({}, "TEST-P047", "q001", "Unassigned"),
            "Unassigned")
        self.assertEqual(
            bte._reviewed_domain_for(None, "TEST-P047", "q001", "Unassigned"),
            "Unassigned")


if __name__ == "__main__":
    unittest.main()
