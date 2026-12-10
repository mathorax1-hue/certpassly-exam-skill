"""Regression test for 0.2.81 patch p079: the vendor export must read
the "mappings" field that research_exam_domains.py writes.

research_exam_domains.py writes domain-mapping.json as
{"exam", "vendor", "mappings": [...], "unmapped": [...],
"needs_owner": [...]}, but _load_reviewed_domains and
_load_reviewed_out_of_scope in build_technical_export.py only
read the fields ("rows", "mapped", "mapping"). A research-shaped
file therefore loaded zero rows: every question kept the default
domain "Unassigned" and a domain_unmapped flag in its fidelity
row, even when valid reviewed rows existed. The runner mapper
reads "mappings" and fixed the site file afterwards, so the end
result was right, but the export-time domain and flag were wrong.

p079 adds "mappings" to both loaders. All fixtures are synthetic;
no real exam text, no real domain rows.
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
        {"domain_key": "D1", "domain_name": "Acme Cloud Foundations"},
        {"domain_key": "D2", "domain_name": "Acme Cloud Operations"},
    ],
}

ROWS = [
    {"question_key": "TEST-P079-q001",
     "domain": "Acme Cloud Foundations"},
    {"question_key": "TEST-P079-q002",
     "domain": "Acme Cloud Operations"},
]

RESEARCH_SHAPE = {
    "exam": "TEST-P079",
    "vendor": "acme",
    "mappings": ROWS,
    "unmapped": [],
    "needs_owner": [],
}


class MappingsFieldTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        (self.root / "review").mkdir(parents=True)
        (self.root / "domains.json").write_text(
            json.dumps(DOMAINS), encoding="utf-8")
        (self.root / "review" / "domain-mapping.json").write_text(
            json.dumps(RESEARCH_SHAPE), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_mappings_field_is_read(self):
        out = bte._load_reviewed_domains(str(self.root))
        self.assertEqual(out, {
            "TEST-P079-q001": "Acme Cloud Foundations",
            "TEST-P079-q002": "Acme Cloud Operations",
        })

    def test_mappings_field_unknown_domain_assigns_nothing(self):
        (self.root / "review" / "domain-mapping.json").write_text(
            json.dumps({
                "exam": "TEST-P079", "vendor": "acme",
                "mappings": [
                    {"question_key": "TEST-P079-q001",
                     "domain": "Not A Real Domain"},
                ],
                "unmapped": [], "needs_owner": [],
            }), encoding="utf-8")
        out = bte._load_reviewed_domains(str(self.root))
        self.assertNotIn("TEST-P079-q001", out)

    def test_mappings_field_out_of_scope_is_read(self):
        (self.root / "review" / "domain-mapping.json").write_text(
            json.dumps({
                "exam": "TEST-P079", "vendor": "acme",
                "mappings": [
                    {"question_key": "TEST-P079-q001",
                     "status": "held_out_of_scope",
                     "citation": "https://docs.acme.example/guide"},
                ],
                "unmapped": [], "needs_owner": [],
            }), encoding="utf-8")
        out = bte._load_reviewed_out_of_scope(str(self.root))
        self.assertEqual(out, {
            "TEST-P079-q001": "https://docs.acme.example/guide",
        })

    def test_other_fields_still_read(self):
        (self.root / "review" / "domain-mapping.json").write_text(
            json.dumps({"rows": ROWS}), encoding="utf-8")
        out = bte._load_reviewed_domains(str(self.root))
        self.assertEqual(out.get("TEST-P079-q001"),
                         "Acme Cloud Foundations")


if __name__ == "__main__":
    unittest.main()
