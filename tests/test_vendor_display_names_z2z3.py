#!/usr/bin/env python3
"""ORDER-022 Z2/Z3: vendor display names from a config map and
official exam facts in the v2 file.

All fixtures are synthetic. The fact values mirror the official
Broadcom exam guide receipts in the Z2/Z3 design (section 2.4
and section 4): the same fact ids, texts and receipt sha256, so
the rebuilt header for 2V0-21.23 can be asserted exactly. No real
exam PDF text is used. The Run H rebuild on the stored inputs
(107 real questions) is the self-check in the implementation
report, not this file: the skill test suite must stay
self-contained for CI.
"""
from __future__ import annotations

import contextlib
import hashlib
import importlib.util
import io
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
GUIDE_SHA = "c42e7a55096ef6035de87e51dd915c0ae4b2f31f2d5c4d6ab2f4e8b78becd329"
GUIDE_URL = "https://docs.broadcom.com/doc/vmw-vcp-dcv-8-exam-guide"

EXPECTED_EXAM = {
    "vendor": "VMware",
    "certification": "VMware Certified Professional - Data Center Virtualization 2024",
    "exam_code": "2V0-21.23",
    "name": "VMware vSphere 8.x Professional",
    "version": "2024-01-25",
    "duration": 135,
    "passing_score": 300,
    "question_count": 107,
    "last_vendor_update": "2024-01-25",
}

OLD_EXAM = {
    "vendor": "Vmware",
    "certification": "2V0-21.23",
    "exam_code": "2V0-21.23",
    "name": "2V0-21.23",
    "question_count": 107,
}

EXPECTED_SLUGS = {
    "acams", "anthropic", "apmg-international", "aws", "cfi",
    "cisco", "comptia", "ec-council", "fortinet", "hpe", "huawei",
    "iapp", "isaca", "isc2", "juniper", "linux-foundation",
    "microsoft", "nokia", "nutanix", "palo-alto", "pecb",
    "peoplecert", "pmi", "salesforce", "vmware",
}


def _load(name, rel):
    path = ROOT / rel
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


prep = _load("prepare_exam_workspace_z2z3", "scripts/prepare_exam_workspace.py")
aef = _load("add_exam_facts_z2z3", "scripts/add_exam_facts.py")
vdn = _load("vendor_display_names_z2z3", "scripts/vendor_display_names.py")
r3p = _load("run_three_phase_z2z3", "scripts/run_three_phase.py")
vss = _load("verify_site_schemas_z2z3", "scripts/verify_site_schemas.py")


def _fact(fact_id, text, quote):
    return {"id": fact_id, "text": text,
            "receipt": {"url": GUIDE_URL, "sha256": GUIDE_SHA,
                        "quote": quote}}


def facts_doc(with_certification=True):
    facts = [
        _fact("fact-official_name", "VMware vSphere 8.x Professional",
              "The VMware vSphere 8.x Professional exam (2V0-21.23), which leads to the VMware Certified Professional - Data Center Virtualization 2024 certification, is a 70-item exam with a passing score of 300 using a scaled method."),
        _fact("fact-code", "2V0-21.23",
              "The VMware vSphere 8.x Professional exam (2V0-21.23), which leads to the VMware Certified Professional - Data Center Virtualization 2024 certification, is a 70-item exam with a passing score of 300 using a scaled method."),
        _fact("fact-vendor", "VMware",
              "The VMware vSphere 8.x Professional exam (2V0-21.23), which leads to the VMware Certified Professional - Data Center Virtualization 2024 certification, is a 70-item exam with a passing score of 300 using a scaled method."),
        _fact("fact-skills_measured_or_version_date",
              "Exam Details (Last Updated: 1/25/2024)",
              "Exam Details (Last Updated: 1/25/2024)"),
        _fact("fact-duration",
              "Candidates are given an exam time of 135 minutes, which includes adequate time to complete the exam for non-native English speakers.",
              "Candidates are given an exam time of 135 minutes, which includes adequate time to complete the exam for non-native English speakers."),
        _fact("fact-passing_score",
              "The VMware vSphere 8.x Professional exam (2V0-21.23), which leads to the VMware Certified Professional - Data Center Virtualization 2024 certification, is a 70-item exam with a passing score of 300 using a scaled method.",
              "The VMware vSphere 8.x Professional exam (2V0-21.23), which leads to the VMware Certified Professional - Data Center Virtualization 2024 certification, is a 70-item exam with a passing score of 300 using a scaled method."),
    ]
    if with_certification:
        facts.append(_fact(
            "fact-related_certification",
            "VMware Certified Professional - Data Center Virtualization 2024",
            "The VMware vSphere 8.x Professional exam (2V0-21.23), which leads to the VMware Certified Professional - Data Center Virtualization 2024 certification, is a 70-item exam with a passing score of 300 using a scaled method."))
    return {"facts": facts}


def fact_texts(with_certification=True):
    return {f["id"]: f["text"]
            for f in facts_doc(with_certification)["facts"]}


def rich(text):
    return [{"type": "paragraph", "content": [{"text": text}]}]


def site_question(key):
    return {
        "question_key": key, "version": 1, "type": "single_choice",
        "domain": "Synthetic Domain",
        "learner": {"stem": rich("Which mode does a new synthetic widget start in?"),
                    "choices": [rich("Mode one"), rich("Mode two"),
                                rich("Mode three")]},
        "answer": {"answer_key": [0], "status": "owner_key"},
    }


def rebuilt_exam():
    """The 2V0-21.23 exam block rebuilt by the fixed code path."""
    row = prep.catalog_row(
        "2V0-21.23", {"vendor_slug": "vmware", "source_sheet_row": "71"},
        None, None, fact_texts())
    doc = {"exam": {"vendor": row["vendor"],
                    "certification": row["certification"],
                    "exam_code": row["exam_code"],
                    "name": row["exam_name"],
                    "question_count": 107},
           "questions": [site_question("2V0-21.23-q001")]}
    doc, _report = aef.apply_exam_facts(
        doc, {f["id"]: f for f in facts_doc()["facts"]})
    return doc


def make_raw_exam(base, exam, slug, with_facts=True,
                  with_certification=True):
    """Synthetic raw-exam folder: the raw dir IS the exam folder."""
    raw = base / "raw" / "exams" / exam
    (raw / "source").mkdir(parents=True)
    blob = b"%PDF-1.4 synthetic fixture " + (b"x" * 500)
    (raw / "source" / (exam + ".pdf")).write_bytes(blob)
    digest = hashlib.sha256(blob).hexdigest()
    (raw / "manifest.json").write_text(json.dumps({
        "exam_code": exam,
        "vendor_slug": slug,
        "owner_rights_statement": "The owner affirmed permission.",
        "pdf_files": [{"name": exam + ".pdf", "sha256": digest,
                       "bytes": len(blob)}],
    }), encoding="utf-8")
    if with_facts:
        research = raw / "research"
        research.mkdir(parents=True)
        (research / "facts.json").write_text(
            json.dumps(facts_doc(with_certification), indent=2),
            encoding="utf-8")
    return raw


def write_links(path, rows):
    import csv
    with path.open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=["exam_code", "vendor_slug",
                                           "vendor"])
        w.writeheader()
        for row in rows:
            w.writerow(row)


class HeaderFromMapTests(unittest.TestCase):
    def test_header_comes_from_config_map_not_input(self):
        # A links file that carries a wrong vendor column must not
        # supply the display name: the map wins.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            links = base / "exam-links.csv"
            write_links(links, [{"exam_code": "2V0-21.23",
                                 "vendor_slug": "vmware",
                                 "vendor": "WrongName"}])
            row = prep.catalog_row(
                "2V0-21.23",
                {"vendor_slug": "vmware", "source_sheet_row": "71"},
                links, None, fact_texts())
            self.assertEqual(row["vendor"], "VMware")
            self.assertEqual(
                row["certification"],
                "VMware Certified Professional - Data Center Virtualization 2024")
            self.assertEqual(row["exam_name"],
                             "VMware vSphere 8.x Professional")
        # The Template v1 metadata must ignore a poisoned site
        # file value, for both the old title-cased spelling and a
        # wrong name, when the run is a catalog exam.
        for poisoned in ("Vmware", "WrongName"):
            with tempfile.TemporaryDirectory() as tmp:
                base = Path(tmp)
                ws = base / "ws"
                ws.mkdir()
                import csv
                with (ws / "catalog.csv").open(
                        "w", newline="", encoding="utf-8") as fh:
                    w = csv.DictWriter(fh, fieldnames=["vendor", "vendor_slug"])
                    w.writeheader()
                    w.writerow({"vendor": "", "vendor_slug": "vmware"})
                raw = make_raw_exam(base, "2V0-21.23", "vmware")
                site = base / "site.json"
                site.write_text(json.dumps({
                    "exam": {"vendor": poisoned,
                             "certification": "2V0-21.23",
                             "exam_code": "2V0-21.23",
                             "name": "2V0-21.23",
                             "question_count": 107},
                    "questions": []}), encoding="utf-8")
                metadata = r3p._template_metadata(
                    site, "2V0-21.23", None, None, None,
                    raw_dir=raw, workspace=ws, skill_root=ROOT,
                    facts_path=raw / "research" / "facts.json",
                    catalog_exam=True)
                self.assertEqual(metadata["vendor"], "VMware")
                self.assertEqual(metadata["vendor_slug"], "vmware")
                self.assertEqual(
                    metadata["certification"],
                    "VMware Certified Professional - Data Center Virtualization 2024")
                self.assertEqual(metadata["exam_name"],
                                 "VMware vSphere 8.x Professional")
                self.assertIsNone(metadata["held_reason"])


class VendorHoldTests(unittest.TestCase):
    def _hold_case(self, exam, slug):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            links = base / "exam-links.csv"
            write_links(links, [{"exam_code": exam, "vendor_slug": slug,
                                 "vendor": ""}])
            raw = make_raw_exam(base, exam, slug, with_facts=False)
            ws = base / "ws"
            report = prep.prepare(raw, ws, exam, links)
            hold_path = ws / "vendor-hold.json"
            self.assertTrue(hold_path.is_file())
            hold = json.loads(hold_path.read_text(encoding="utf-8"))
            self.assertEqual(hold["reason"], "vendor_display_name_missing")
            self.assertEqual(hold["vendor_slug"], slug)
            self.assertEqual(hold["exam"], exam)
            import csv
            with (ws / "catalog.csv").open(newline="", encoding="utf-8") as fh:
                row = next(csv.DictReader(fh))
            self.assertEqual(row["vendor"], "")
            self.assertEqual(row["vendor_slug"], slug)
            self.assertEqual(report["vendor_hold"]["reason"],
                             "vendor_display_name_missing")
            # The run records the hold in the public summary and
            # exits 0 without building.
            ws2 = base / "ws2"
            upstream = base / "upstream"
            upstream.mkdir()
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                rc = r3p.main(["--exam", exam, "--workspace", str(ws2),
                               "--upstream", str(upstream),
                               "--raw-dir", str(raw),
                               "--exam-links", str(links)])
            self.assertEqual(rc, 0)
            summary = json.loads(
                (ws2 / "out" / exam / "phase-reports"
                 / "public-summary.json").read_text(encoding="utf-8"))
            self.assertEqual(summary["run_status"], "held")
            self.assertIn({"id": exam,
                           "reason": "vendor_display_name_missing",
                           "stage": "prepare",
                           "fix_hint": hold["fix_hint"]},
                          summary["held_items"])
            self.assertFalse(
                (ws2 / "out" / exam / (exam + ".site-format.v2.json")
                 ).is_file())

    def test_slug_with_no_entry_holds_unknown(self):
        self._hold_case("WINDOWS-11-PRO", "unknown")

    def test_slug_with_no_entry_holds_synthetic(self):
        self._hold_case("NO-SUCH-EXAM", "no-such-vendor")

    def test_synthetic_slug_without_catalog_does_not_hold(self):
        # A fixture run with no exam-links catalog keeps the old
        # path (vendor empty, gap recorded, no hold file), so the
        # existing synthetic pipeline tests keep working.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            raw = make_raw_exam(base, "SYN-100", "example",
                                 with_facts=False)
            ws = base / "ws"
            report = prep.prepare(raw, ws, "SYN-100", None)
            self.assertFalse((ws / "vendor-hold.json").is_file())
            self.assertIsNone(report["vendor_hold"])


class RebuiltHeaderTests(unittest.TestCase):
    def test_run_h_rebuilt_header(self):
        doc = rebuilt_exam()
        self.assertEqual(doc["exam"], EXPECTED_EXAM)
        self.assertNotIn("domains", doc["exam"])
        self.assertNotIn("slug", doc["exam"])
        self.assertEqual(doc["exam"]["question_count"], 107)

    def test_validate_site_passes_on_new_header(self):
        doc = rebuilt_exam()
        with tempfile.TemporaryDirectory() as tmp:
            site = Path(tmp) / "site.json"
            site.write_text(json.dumps(doc, indent=2), encoding="utf-8")
            report = vss.check(site)
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["failures"], [])
        self.assertEqual(report["schema_errors"], [])

    def test_questions_do_not_change(self):
        doc = {"exam": dict(OLD_EXAM),
               "questions": [site_question("2V0-21.23-q001"),
                             site_question("2V0-21.23-q002")]}
        before = json.loads(json.dumps(doc["questions"]))
        facts = {f["id"]: f for f in facts_doc()["facts"]}
        doc, report = aef.apply_exam_facts(doc, facts)
        self.assertEqual(doc["questions"], before)
        self.assertEqual(doc["exam"]["question_count"], 107)
        self.assertEqual(sorted(report["added"]),
                         ["duration", "last_vendor_update",
                          "passing_score", "version"])

    def test_schema_validation_zero_errors(self):
        doc = rebuilt_exam()
        schema = json.loads(
            (ROOT / "docs" / "musi" / "site-types" / "04ff67b84"
             / "question.schema.json").read_text(encoding="utf-8"))
        errors: list = []
        vss._validate(doc["exam"], schema["$defs"]["exam"], schema,
                      "$.exam", errors)
        self.assertEqual(errors, [])
        # Negative control: a domains entry without a weight must
        # fail, so the check above is not vacuous.
        bad = dict(doc["exam"])
        bad["domains"] = [{"name": "Architecture and Technologies"}]
        bad_errors: list = []
        vss._validate(bad, schema["$defs"]["exam"], schema,
                      "$.exam", bad_errors)
        self.assertTrue(bad_errors)
        self.assertTrue(any("weight" in e for e in bad_errors))


class NoTitleCasingTests(unittest.TestCase):
    def test_no_title_casing_remains(self):
        text = (ROOT / "scripts" / "prepare_exam_workspace.py").read_text(
            encoding="utf-8")
        self.assertNotIn(".title()", text)
        for slug, expected in (
                ("acams", "ACAMS"), ("aws", "AWS"), ("isc2", "ISC2"),
                ("palo-alto", "Palo Alto Networks"), ("hpe", "HPE"),
                ("ec-council", "EC-Council"),
                ("apmg-international", "APMG International")):
            with self.subTest(slug=slug):
                mapping = vdn.load_map(ROOT)
                self.assertEqual(vdn.display_name_for(slug, mapping),
                                 expected)

    def test_loader_never_guesses(self):
        mapping = vdn.load_map(ROOT)
        self.assertIsNone(vdn.display_name_for("unknown", mapping))
        self.assertIsNone(vdn.display_name_for("no-such-vendor", mapping))
        self.assertIsNone(vdn.display_name_for("", mapping))
        self.assertIsNone(vdn.display_name_for(None, mapping))
        self.assertEqual(vdn.display_name_for(" VMware ", mapping),
                         "VMware")


class MapCompletenessTests(unittest.TestCase):
    def test_map_completeness_against_catalog(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            links = base / "exam-links.csv"
            write_links(links, [
                {"exam_code": "2V0-21.23", "vendor_slug": "vmware",
                 "vendor": ""},
                {"exam_code": "CAMS", "vendor_slug": "acams",
                 "vendor": ""},
                {"exam_code": "AZ-900", "vendor_slug": "microsoft",
                 "vendor": ""},
                {"exam_code": "WINDOWS-11-PRO", "vendor_slug": "unknown",
                 "vendor": ""},
                {"exam_code": "NO-SUCH-EXAM",
                 "vendor_slug": "no-such-vendor", "vendor": ""},
            ])
            import csv
            slugs = set()
            with links.open(newline="", encoding="utf-8") as fh:
                for row in csv.DictReader(fh):
                    slugs.add(row["vendor_slug"])
            mapping = vdn.load_map(ROOT)
            for slug in slugs - {"unknown"}:
                if slug == "no-such-vendor":
                    continue
                with self.subTest(slug=slug):
                    self.assertIsNotNone(
                        vdn.display_name_for(slug, mapping))
            self.assertIsNone(vdn.display_name_for("unknown", mapping))
            self.assertIsNone(
                vdn.display_name_for("no-such-vendor", mapping))
        # The map holds exactly the 25 catalog vendor slugs from
        # the design, no more and no fewer.
        self.assertEqual(set(vdn.load_map(ROOT)), EXPECTED_SLUGS)


class DomainsLeftOutTests(unittest.TestCase):
    def test_domains_left_out(self):
        doc = rebuilt_exam()
        self.assertNotIn("domains", doc["exam"])
        facts = {f["id"]: f for f in facts_doc()["facts"]}
        _doc, report = aef.apply_exam_facts(
            {"exam": dict(OLD_EXAM), "questions": []}, facts)
        self.assertIn("domains", report["left_out"])
        self.assertIn("no weight", report["left_out"]["domains"])
        # The Template v1 half of this expectation (status blocked
        # with reason missing_official_domain_weights) belongs to
        # the Z1 builder, which owns the Template v1 shape; this
        # test pins the shared v2 half only.


class MissingFactsTests(unittest.TestCase):
    def test_missing_facts_gap_recorded(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            raw = make_raw_exam(base, "2V0-21.23", "vmware",
                                 with_facts=True,
                                 with_certification=False)
            ws = base / "ws"
            report = prep.prepare(raw, ws, "2V0-21.23", None)
            self.assertTrue(report["certification_name_missing_facts"])
            self.assertIn("fact-related_certification",
                          report["missing_facts"])
            import csv
            with (ws / "catalog.csv").open(newline="",
                                           encoding="utf-8") as fh:
                row = next(csv.DictReader(fh))
            self.assertEqual(row["certification"], "")
            self.assertEqual(row["exam_name"],
                             "VMware vSphere 8.x Professional")
            self.assertEqual(row["vendor"], "VMware")


class CatalogNeverReadsSiteVendorTests(unittest.TestCase):
    """ORDER-023 A5: Z2 scoping. On a catalog run _template_metadata
    never reads the site-file vendor value; the display name comes
    from the config map by slug only. The site-file fallback
    survives only for runs with no catalog."""

    def _catalog_ws(self, base, slug):
        import csv
        ws = base / "ws"
        ws.mkdir()
        with (ws / "catalog.csv").open(
                "w", newline="", encoding="utf-8") as fh:
            w = csv.DictWriter(fh, fieldnames=["vendor", "vendor_slug"])
            w.writeheader()
            w.writerow({"vendor": "", "vendor_slug": slug})
        return ws

    def test_missing_site_file_on_catalog_run_still_resolves(self):
        # The site file does not exist at all. If the catalog path
        # read it, this call would fail or return no vendor.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ws = self._catalog_ws(base, "vmware")
            raw = make_raw_exam(base, "2V0-21.23", "vmware")
            metadata = r3p._template_metadata(
                base / "no-such-site.json", "2V0-21.23", None, None,
                None, raw_dir=raw, workspace=ws, skill_root=ROOT,
                facts_path=raw / "research" / "facts.json",
                catalog_exam=True)
            self.assertEqual(metadata["vendor"], "VMware")
            self.assertEqual(metadata["vendor_slug"], "vmware")
            self.assertIsNone(metadata["held_reason"])

    def test_site_vendor_cannot_rescue_missing_slug(self):
        # A plausible site-file vendor must not rescue a slug with
        # no map entry: the hold still fires and vendor stays "".
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ws = self._catalog_ws(base, "no-such-vendor")
            raw = make_raw_exam(base, "NO-SUCH-EXAM", "no-such-vendor")
            site = base / "site.json"
            site.write_text(json.dumps({
                "exam": {"vendor": "VMware",
                         "certification": "NO-SUCH-EXAM",
                         "exam_code": "NO-SUCH-EXAM",
                         "name": "NO-SUCH-EXAM",
                         "question_count": 1},
                "questions": []}), encoding="utf-8")
            metadata = r3p._template_metadata(
                site, "NO-SUCH-EXAM", None, None, None,
                raw_dir=raw, workspace=ws, skill_root=ROOT,
                facts_path=raw / "research" / "facts.json",
                catalog_exam=True)
            self.assertEqual(metadata["vendor"], "")
            self.assertEqual(metadata["held_reason"],
                             "vendor_display_name_missing")

    def test_no_catalog_run_still_uses_site_file(self):
        # The legacy fallback survives only for runs with no
        # catalog: with catalog_exam False the site-file vendor is
        # used when the map has no name for the slug.
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ws = self._catalog_ws(base, "")
            raw = make_raw_exam(base, "SYN-100", "example",
                                 with_facts=False)
            site = base / "site.json"
            site.write_text(json.dumps({
                "exam": {"vendor": "SiteVendor",
                         "certification": "SYN-100",
                         "exam_code": "SYN-100",
                         "name": "SYN-100",
                         "question_count": 1},
                "questions": []}), encoding="utf-8")
            metadata = r3p._template_metadata(
                site, "SYN-100", None, None, None,
                raw_dir=raw, workspace=ws, skill_root=ROOT,
                facts_path=None, catalog_exam=False)
            self.assertEqual(metadata["vendor"], "SiteVendor")
            self.assertIsNone(metadata["held_reason"])


if __name__ == "__main__":
    unittest.main()
