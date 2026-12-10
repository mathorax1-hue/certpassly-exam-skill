"""Regression test for t84u follow-up p082: the vendor export must read
objective_id rows in _load_reviewed_domains.

The staged mapping rows name the domain by objective_id (M2-12),
and the staged domain lists name objectives by objective_id under
an "objectives" list (M2-11). The vendor loader read only domain,
domain_name and name, and only the "domains" and "names" lists, so
an objective_id row resolved to nothing: the export kept the
default domain "Unassigned" for every mapped question, even though
the rows were reviewed. The runner mapper reads objective_id first
(item 7, CX-05) and rejects a row whose objective_id and domain
disagree; the vendor loader must do the same, or the two paths
disagree about which rows are reviewed.

All fixtures are synthetic; no real exam text, no real domain rows.
Set CERTPASSLY_UPSTREAM to a vendor checkout to run against it
(for example a pristine checkout for the fail-before check).
The mappings-field test needs p079 as well: p079 precedes p082
in patch order, so a vendor tree built with all patches has it,
but a tree built from skill main's patch set alone does not.
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _vendor_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "build_technical_export.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "build_technical_export.py").is_file():
        return vend
    return None


VENDOR = _vendor_dir()
if VENDOR is not None:
    sys.path.insert(0, str(VENDOR / "scripts"))
    import build_technical_export as bte


DOMAINS_OBJECTIVES = {
    "objectives": [
        {"objective_id": "TEST-P082-D1",
         "title": "Acme Cloud Foundations", "weight_percent": 60},
        {"objective_id": "TEST-P082-D2",
         "title": "Acme Cloud Operations", "weight_percent": 40},
    ],
}

DOMAINS_OLD_SHAPE = {
    "domains": [
        {"domain_key": "D1", "domain_name": "Acme Cloud Foundations"},
        {"domain_key": "D2", "domain_name": "Acme Cloud Operations"},
    ],
}

ROWS_OBJECTIVE_ID = [
    {"question_key": "TEST-P082-q001", "objective_id": "TEST-P082-D1"},
    {"question_key": "TEST-P082-q002", "objective_id": "TEST-P082-D2"},
]

ROWS_AGREEING = [
    {"question_key": "TEST-P082-q001", "objective_id": "TEST-P082-D1",
     "domain": "TEST-P082-D1"},
]

ROWS_CONTRADICTING = [
    {"question_key": "TEST-P082-q001", "objective_id": "TEST-P082-D1",
     "domain": "TEST-P082-D2"},
]

ROWS_OLD_SHAPE = [
    {"question_key": "TEST-P082-q001",
     "domain": "Acme Cloud Foundations"},
    {"question_key": "TEST-P082-q002",
     "domain": "Acme Cloud Operations"},
]

ROWS_UNKNOWN_OBJECTIVE = [
    {"question_key": "TEST-P082-q001", "objective_id": "TEST-P082-D9"},
]


@unittest.skipUnless(VENDOR is not None, "no upstream checkout")
class VendorObjectiveIdTests(unittest.TestCase):
    """p082: _load_reviewed_domains reads objective_id."""

    def _write_root(self, domains, rows):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        (root / "review").mkdir(parents=True)
        (root / "domains.json").write_text(
            json.dumps(domains), encoding="utf-8")
        (root / "review" / "domain-mapping.json").write_text(
            json.dumps(rows), encoding="utf-8")
        return root

    def test_objective_id_rows_resolve(self):
        root = self._write_root(DOMAINS_OBJECTIVES, ROWS_OBJECTIVE_ID)
        out = bte._load_reviewed_domains(str(root))
        self.assertEqual(out, {
            "TEST-P082-q001": "TEST-P082-D1",
            "TEST-P082-q002": "TEST-P082-D2",
        })

    def test_objective_id_rows_resolve_from_mappings_field(self):
        root = self._write_root(DOMAINS_OBJECTIVES, {
            "exam": "TEST-P082", "vendor": "acme",
            "mappings": ROWS_OBJECTIVE_ID,
            "unmapped": [], "needs_owner": [],
        })
        out = bte._load_reviewed_domains(str(root))
        self.assertEqual(out, {
            "TEST-P082-q001": "TEST-P082-D1",
            "TEST-P082-q002": "TEST-P082-D2",
        })

    def test_objective_id_and_domain_agreeing_resolves(self):
        root = self._write_root(DOMAINS_OBJECTIVES, ROWS_AGREEING)
        out = bte._load_reviewed_domains(str(root))
        self.assertEqual(out, {"TEST-P082-q001": "TEST-P082-D1"})

    def test_contradictory_objective_id_and_domain_rejected(self):
        root = self._write_root(DOMAINS_OBJECTIVES, ROWS_CONTRADICTING)
        with self.assertRaises(ValueError):
            bte._load_reviewed_domains(str(root))

    def test_old_domain_field_still_works(self):
        root = self._write_root(DOMAINS_OLD_SHAPE, ROWS_OLD_SHAPE)
        out = bte._load_reviewed_domains(str(root))
        self.assertEqual(out, {
            "TEST-P082-q001": "Acme Cloud Foundations",
            "TEST-P082-q002": "Acme Cloud Operations",
        })

    def test_unknown_objective_id_assigns_nothing(self):
        root = self._write_root(DOMAINS_OBJECTIVES, ROWS_UNKNOWN_OBJECTIVE)
        out = bte._load_reviewed_domains(str(root))
        self.assertEqual(out, {})


if __name__ == "__main__":
    unittest.main()
