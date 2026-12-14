"""Shared alias fixtures for the runner mapper and the vendor export.

t114 CX-05: the runner load_reviewed_mapping / apply_mapping in
scripts/map_exam_domains.py and the vendor _load_reviewed_domains /
_reviewed_domain_for / _check_reviewed_domain_keys in
build_technical_export.py must agree on one exact exam-scoped alias
contract. A mapping key is bare ("q001", an alias for
"<exam>-q001") or full ("<exam>-q001"). objective_id is read
first; the old field names work only when they do not contradict
it. Bare and full rows for one question must agree; differing
aliases fail. A key carrying another exam's prefix (including an
ALT-run form) is a foreign-exam alias and is rejected. A question
claimed both as mapped and out of scope is a contradiction.
Duplicate claims with different domains fail; identical rows
collapse.

The same fixture constants feed both reader paths, so a passing
run proves the two readers agree instead of each proving its own
shape. All fixtures are synthetic; no real exam text, keys or
domain rows. The vendor half is skipped unless a vendor checkout
is available (CERTPASSLY_UPSTREAM or skill/vendor/).
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import map_exam_domains as mapper  # noqa: E402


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
    import build_technical_export as bte  # noqa: E402

EXAM = "TEST-T84"
ALLOWED = {"TEST-T84-D1", "TEST-T84-D2"}

DOMAINS_OBJECTIVES = {
    "objectives": [
        {"objective_id": "TEST-T84-D1",
         "title": "Acme Cloud Foundations", "weight_percent": 60},
        {"objective_id": "TEST-T84-D2",
         "title": "Acme Cloud Operations", "weight_percent": 40},
    ],
}

# One objective-only row: no domain / domain_name / name field.
ROWS_OBJECTIVE_ONLY = [
    {"question_key": "TEST-T84-q001", "objective_id": "TEST-T84-D1"},
    {"question_key": "TEST-T84-q002", "objective_id": "TEST-T84-D2"},
]

# Bare and full rows for one question, agreeing.
ROWS_MATCHING_ALIASES = [
    {"question_key": "q001", "objective_id": "TEST-T84-D1"},
    {"question_key": "TEST-T84-q001", "objective_id": "TEST-T84-D1"},
]

# Bare and full rows for one question, differing (the MUSI-2
# negative fixture shape: bare q120 names D1, full SAA-C03-q120
# names D2; both readers must reject both rows).
ROWS_DIFFERING_ALIASES = [
    {"question_key": "q001", "objective_id": "TEST-T84-D1"},
    {"question_key": "TEST-T84-q001", "objective_id": "TEST-T84-D2"},
]

# An ALT-run key collides on the bare form with a local row.
ROWS_ALT_COLLISION = [
    {"question_key": "q001", "objective_id": "TEST-T84-D1"},
    {"question_key": "TEST-T84-ALT-q001", "objective_id": "TEST-T84-D2"},
]

# A row keyed for another exam entirely.
ROWS_FOREIGN_ALIAS = [
    {"question_key": "OTHER-q001", "objective_id": "TEST-T84-D1"},
    {"question_key": "TEST-T84-q001", "objective_id": "TEST-T84-D1"},
]

# One question claimed both mapped and out of scope (same key form,
# so the loader itself catches it; the bare/full mix is covered
# separately through apply_mapping / _check_reviewed_domain_keys).
ROWS_MAPPED_AND_OUT_OF_SCOPE = [
    {"question_key": "TEST-T84-q001", "objective_id": "TEST-T84-D1"},
    {"question_key": "TEST-T84-q001", "status": "held_out_of_scope",
     "citation": "guide rule 1"},
]

# One question claimed twice with different domains.
ROWS_DUPLICATE_CLAIMS = [
    {"question_key": "TEST-T84-q001", "objective_id": "TEST-T84-D1"},
    {"question_key": "TEST-T84-q001", "objective_id": "TEST-T84-D2"},
]

# Identical duplicate rows collapse to the one domain.
ROWS_IDENTICAL_DUPLICATES = [
    {"question_key": "TEST-T84-q001", "objective_id": "TEST-T84-D1"},
    {"question_key": "TEST-T84-q001", "objective_id": "TEST-T84-D1"},
]

# objective_id and domain contradict each other on one row.
ROWS_CONTRADICTING_FIELDS = [
    {"question_key": "TEST-T84-q001", "objective_id": "TEST-T84-D1",
     "domain": "TEST-T84-D2"},
]


def _write_mapping_file(rows):
    tmp = tempfile.NamedTemporaryFile(
        "w", suffix=".json", delete=False, encoding="utf-8")
    json.dump(rows, tmp)
    tmp.close()
    return Path(tmp.name)


def _write_vendor_root(domains, rows):
    tmp = tempfile.TemporaryDirectory()
    root = Path(tmp.name)
    (root / "review").mkdir(parents=True)
    (root / "domains.json").write_text(
        json.dumps(domains), encoding="utf-8")
    (root / "review" / "domain-mapping.json").write_text(
        json.dumps(rows), encoding="utf-8")
    return tmp, root


class RunnerAliasFixtures(unittest.TestCase):
    """The runner path honours the shared alias contract."""

    def test_objective_only_row_loads(self):
        mapping, out_of_scope, errors = mapper.load_reviewed_mapping(
            _write_mapping_file(ROWS_OBJECTIVE_ONLY))
        self.assertEqual(errors, [])
        self.assertEqual(mapping, {
            "TEST-T84-q001": "TEST-T84-D1",
            "TEST-T84-q002": "TEST-T84-D2",
        })
        self.assertEqual(out_of_scope, {})

    def test_matching_aliases_collapse(self):
        mapping, _oos, errors = mapper.load_reviewed_mapping(
            _write_mapping_file(ROWS_MATCHING_ALIASES))
        self.assertEqual(errors, [])
        report, questions = mapper.apply_mapping(
            [{"question_key": "TEST-T84-q001"}], mapping, ALLOWED,
            exam=EXAM)
        self.assertEqual(report["status"], "mapped")
        self.assertEqual(report["errors"], [])
        self.assertEqual(questions[0]["domain"], "TEST-T84-D1")

    def test_differing_aliases_fail(self):
        mapping, _oos, errors = mapper.load_reviewed_mapping(
            _write_mapping_file(ROWS_DIFFERING_ALIASES))
        self.assertEqual(errors, [])
        report, questions = mapper.apply_mapping(
            [{"question_key": "TEST-T84-q001"}], mapping, ALLOWED,
            exam=EXAM)
        self.assertEqual(report["status"], "error")
        self.assertTrue(report["promotion_blocker"])
        self.assertNotIn(questions[0].get("domain"), ALLOWED)

    def test_alt_collision_fails(self):
        mapping, _oos, errors = mapper.load_reviewed_mapping(
            _write_mapping_file(ROWS_ALT_COLLISION))
        self.assertEqual(errors, [])
        report, _questions = mapper.apply_mapping(
            [{"question_key": "TEST-T84-q001"}], mapping, ALLOWED,
            exam=EXAM)
        self.assertEqual(report["status"], "error")
        self.assertTrue(report["promotion_blocker"])
        self.assertTrue(any("foreign-exam alias" in e
                            for e in report["errors"]), report["errors"])

    def test_foreign_exam_alias_rejected(self):
        mapping, _oos, errors = mapper.load_reviewed_mapping(
            _write_mapping_file(ROWS_FOREIGN_ALIAS))
        self.assertEqual(errors, [])
        report, _questions = mapper.apply_mapping(
            [{"question_key": "TEST-T84-q001"}], mapping, ALLOWED,
            exam=EXAM)
        self.assertEqual(report["status"], "error")
        self.assertTrue(report["promotion_blocker"])
        self.assertTrue(any("foreign-exam alias" in e
                            for e in report["errors"]), report["errors"])

    def test_mapped_and_out_of_scope_alias_rejected(self):
        mapping, out_of_scope, errors = mapper.load_reviewed_mapping(
            _write_mapping_file(ROWS_MAPPED_AND_OUT_OF_SCOPE))
        self.assertTrue(any("both as mapped and out-of-scope" in e
                            for e in errors), errors)
        self.assertEqual(mapping, {})
        self.assertEqual(out_of_scope, {})
        # The bare/full mix is also caught where the exam is known.
        mapping, out_of_scope, _e = mapper.load_reviewed_mapping(
            _write_mapping_file([
                {"question_key": "TEST-T84-q001",
                 "objective_id": "TEST-T84-D1"},
                {"question_key": "q001", "status": "held_out_of_scope",
                 "citation": "guide rule 1"}]))
        report, _questions = mapper.apply_mapping(
            [{"question_key": "TEST-T84-q001"}], mapping, ALLOWED,
            out_of_scope=out_of_scope, exam=EXAM)
        self.assertEqual(report["status"], "error")

    def test_duplicate_claims_rejected(self):
        mapping, _oos, errors = mapper.load_reviewed_mapping(
            _write_mapping_file(ROWS_DUPLICATE_CLAIMS))
        self.assertTrue(any("conflicting reviewed rows" in e
                            for e in errors), errors)
        self.assertEqual(mapping, {})
        mapping, _oos, errors = mapper.load_reviewed_mapping(
            _write_mapping_file(ROWS_IDENTICAL_DUPLICATES))
        self.assertEqual(errors, [])
        self.assertEqual(mapping, {"TEST-T84-q001": "TEST-T84-D1"})

    def test_objective_id_domain_contradiction_rejected(self):
        _m, _o, errors = mapper.load_reviewed_mapping(
            _write_mapping_file(ROWS_CONTRADICTING_FIELDS))
        self.assertTrue(any("conflicting domain names" in e
                            for e in errors), errors)


@unittest.skipUnless(VENDOR is not None, "no upstream checkout")
class VendorAliasFixtures(unittest.TestCase):
    """The vendor path honours the same shared alias contract."""

    def test_objective_only_row_loads(self):
        tmp, root = _write_vendor_root(
            DOMAINS_OBJECTIVES, ROWS_OBJECTIVE_ONLY)
        with tmp:
            self.assertEqual(
                bte._load_reviewed_domains(str(root)), {
                    "TEST-T84-q001": "TEST-T84-D1",
                    "TEST-T84-q002": "TEST-T84-D2",
                })

    def test_matching_aliases_collapse(self):
        tmp, root = _write_vendor_root(
            DOMAINS_OBJECTIVES, ROWS_MATCHING_ALIASES)
        with tmp:
            loaded = bte._load_reviewed_domains(str(root))
        self.assertEqual(
            bte._reviewed_domain_for(loaded, EXAM, "q001", "Unassigned"),
            "TEST-T84-D1")

    def test_differing_aliases_fail(self):
        tmp, root = _write_vendor_root(
            DOMAINS_OBJECTIVES, ROWS_DIFFERING_ALIASES)
        with tmp:
            loaded = bte._load_reviewed_domains(str(root))
        with self.assertRaises(ValueError):
            bte._reviewed_domain_for(loaded, EXAM, "q001", "Unassigned")

    def test_alt_collision_fails(self):
        tmp, root = _write_vendor_root(
            DOMAINS_OBJECTIVES, ROWS_ALT_COLLISION)
        with tmp:
            loaded = bte._load_reviewed_domains(str(root))
        with self.assertRaises(ValueError):
            bte._check_reviewed_domain_keys(loaded, {}, EXAM)

    def test_foreign_exam_alias_rejected(self):
        tmp, root = _write_vendor_root(
            DOMAINS_OBJECTIVES, ROWS_FOREIGN_ALIAS)
        with tmp:
            loaded = bte._load_reviewed_domains(str(root))
        with self.assertRaises(ValueError):
            bte._check_reviewed_domain_keys(loaded, {}, EXAM)

    def test_mapped_and_out_of_scope_alias_rejected(self):
        tmp, root = _write_vendor_root(
            DOMAINS_OBJECTIVES, ROWS_MAPPED_AND_OUT_OF_SCOPE)
        with tmp:
            loaded = bte._load_reviewed_domains(str(root))
            oos = bte._load_reviewed_out_of_scope(str(root))
        with self.assertRaises(ValueError):
            bte._check_reviewed_domain_keys(loaded, oos, EXAM)

    def test_duplicate_claims_rejected(self):
        tmp, root = _write_vendor_root(
            DOMAINS_OBJECTIVES, ROWS_DUPLICATE_CLAIMS)
        with tmp:
            with self.assertRaises(ValueError):
                bte._load_reviewed_domains(str(root))
        tmp, root = _write_vendor_root(
            DOMAINS_OBJECTIVES, ROWS_IDENTICAL_DUPLICATES)
        with tmp:
            self.assertEqual(
                bte._load_reviewed_domains(str(root)),
                {"TEST-T84-q001": "TEST-T84-D1"})

    def test_objective_id_domain_contradiction_rejected(self):
        tmp, root = _write_vendor_root(
            DOMAINS_OBJECTIVES, ROWS_CONTRADICTING_FIELDS)
        with tmp:
            with self.assertRaises(ValueError):
                bte._load_reviewed_domains(str(root))


if __name__ == "__main__":
    unittest.main()
