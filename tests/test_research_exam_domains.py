"""Research step for new exams (ORDER-027 item 3, skill 0.2.78).

The research script builds domains.json, the domain mapping and
facts.json from an official vendor guide, with a receipt per
source, for any vendor. A missing domain row then goes to ready
flagged domain_unmapped with domain Unassigned, not held.

All fixtures are synthetic: a fictional vendor (Acme Cloud) and
a fictional exam (ACM-100), with a local fixture guide file and
a local hosts config. No live fetch, no real exam text, keys,
receipts or secrets.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


RESEARCH = _load("research_exam_domains",
                 ROOT / "scripts" / "research_exam_domains.py")
MAPPER = _load("map_exam_domains_research",
               ROOT / "scripts" / "map_exam_domains.py")
DERIVE = _load("derive_domain_weights_research",
               ROOT / "scripts" / "derive_domain_weights.py")

GUIDE_URL = "https://docs.acmecloud.example/cert/associate/guide"
BLOG_URL = "https://acme-exam-blog.example/guide"

GUIDE_TEXT = """Acme Cloud Certified Associate
Exam code: ACM-100
Official name: Acme Cloud Certified Associate
Duration: 90 minutes
Passing score of 700
Number of questions: 40
Version date: 2026-01-15

Domain 1: Cloud Foundations (40%)
1.1 Describe cloud concepts
1.2 Identify Acme Cloud services
1.2.1 List compute services
1.2.2 List storage services
1.3 Not included in the exam: legacy billing

Domain 2: Security and Identity (35%)
2.1 Explain identity controls
2.2 Describe encryption at rest

Domain 3: Operations (25%)
3.1 Monitor workloads
3.2 Troubleshoot common faults
"""

HOSTS = {"hosts": {"acme": ["docs.acmecloud.example",
                            "learn.acmecloud.example"]}}


def questions_doc():
    return {
        "exam": {"exam_code": "ACM-100"},
        "questions": [
            {"question_key": "q001", "guide_section": "1",
             "answer": {"status": "researched_unverified",
                        "reviewer_needed": False}},
            {"question_key": "q002", "guide_section": "2",
             "answer": {"status": "researched_official",
                        "reviewer_needed": False}},
            {"question_key": "q003",
             "answer": {"status": "researched_unverified",
                        "reviewer_needed": False}},
            {"question_key": "q004", "guide_section": "9",
             "answer": {"status": "researched_unverified",
                        "reviewer_needed": False}},
        ],
    }


class ResearchExamDomainsTests(unittest.TestCase):
    def _setup(self, tmp: Path):
        guide = tmp / "guide.txt"
        guide.write_text(GUIDE_TEXT, encoding="utf-8")
        hosts = tmp / "hosts.json"
        hosts.write_text(json.dumps(HOSTS), encoding="utf-8")
        questions = tmp / "questions.json"
        questions.write_text(json.dumps(questions_doc()), encoding="utf-8")
        out_dir = tmp / "research"
        return guide, hosts, questions, out_dir

    def _run_ok(self, tmp: Path):
        guide, hosts, questions, out_dir = self._setup(tmp)
        rc = RESEARCH.main([
            "--exam", "ACM-100", "--vendor", "acme",
            "--guide-url", GUIDE_URL, "--guide-file", str(guide),
            "--questions", str(questions),
            "--out-dir", str(out_dir), "--hosts-config", str(hosts),
        ])
        self.assertEqual(rc, 0)
        return out_dir

    def test_builds_domains_facts_and_mapping_from_fixture(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = self._run_ok(Path(tmp))
            domains = json.loads((out_dir / "domains.json").read_text())
            self.assertEqual(domains["exam"], "ACM-100")
            self.assertEqual(domains["vendor"], "acme")
            self.assertEqual(domains["guide"]["source_url"], GUIDE_URL)
            self.assertEqual(len(domains["domains"]), 3)
            by_key = {d["domain_key"]: d for d in domains["domains"]}
            self.assertEqual(by_key["D1"]["domain_name"], "Cloud Foundations")
            self.assertEqual(by_key["D1"]["weight"], 40)
            self.assertEqual(by_key["D2"]["weight"], 35)
            self.assertEqual(by_key["D3"]["weight"], 25)
            d1_objectives = by_key["D1"]["objectives"]
            self.assertEqual(len(d1_objectives), 5)
            legacy = [o for o in d1_objectives if o["number"] == "1.3"][0]
            self.assertFalse(legacy["testable"])
            self.assertEqual(by_key["D2"]["objectives"][0]["number"], "2.1")

            facts = json.loads((out_dir / "facts.json").read_text())
            by_id = {f["id"]: f for f in facts["facts"]}
            self.assertEqual(by_id["fact-code"]["text"], "Exam code: ACM-100")
            self.assertEqual(by_id["fact-duration"]["text"], "Duration: 90 minutes")
            self.assertEqual(by_id["fact-passing_score"]["text"],
                             "Passing score of 700")
            self.assertEqual(by_id["fact-official_name"]["text"],
                             "Official name: Acme Cloud Certified Associate")
            self.assertEqual(by_id["fact-question_count_or_official_range"]["text"],
                             "Number of questions: 40")
            self.assertEqual(by_id["fact-skills_measured_or_version_date"]["text"],
                             "Version date: 2026-01-15")
            for fact in facts["facts"]:
                self.assertEqual(fact["status"], "verified")
                self.assertEqual(fact["receipt"]["source_url"], GUIDE_URL)

            mapping = json.loads((out_dir / "domain-mapping.json").read_text())
            rows = {r["question_key"]: r for r in mapping["mappings"]}
            self.assertEqual(rows["q001"]["domain"], "Cloud Foundations")
            self.assertEqual(rows["q001"]["domain_key"], "D1")
            self.assertEqual(rows["q001"]["source"], "guide_section")
            self.assertEqual(rows["q002"]["domain"], "Security and Identity")
            self.assertEqual(len(mapping["mappings"]), 2)
            unmapped = {r["question_key"]: r for r in mapping["unmapped"]}
            self.assertEqual(set(unmapped), {"q003", "q004"})
            self.assertTrue(all(r["reason"] == "domain_unmapped"
                                for r in mapping["unmapped"]))
            self.assertTrue(all(r["needs_owner"] for r in mapping["unmapped"]))
            # No domain was invented for the question whose guide
            # section names no official domain.
            self.assertNotIn("q004", rows)
            self.assertIn("q004", " ".join(mapping["needs_owner"]))

    def test_receipt_records_url_date_and_hash(self):
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = self._run_ok(Path(tmp))
            report = json.loads((out_dir / "research-report.json").read_text())
            self.assertEqual(report["status"], "ok")
            self.assertEqual(report["domain_count"], 3)
            self.assertEqual(report["mapped_count"], 2)
            self.assertEqual(report["unmapped_count"], 2)
            self.assertEqual(len(report["receipts"]), 1)
            receipt = report["receipts"][0]
            self.assertEqual(receipt["source_url"], GUIDE_URL)
            self.assertEqual(receipt["sha256"],
                             hashlib.sha256(GUIDE_TEXT.encode("utf-8")).hexdigest())
            self.assertTrue(receipt["fetched_at"])
            self.assertEqual(receipt["fetched_timezone"], "Asia/Karachi")
            saved = out_dir / "receipts" / (receipt["receipt_id"] + ".source.json")
            self.assertTrue(saved.is_file())
            self.assertEqual(json.loads(saved.read_text())["sha256"],
                             receipt["sha256"])

    def test_domains_file_feeds_derive_domain_weights(self):
        # The research domains.json is the shape derive_domain_weights
        # reads: official weights pass through unchanged.
        with tempfile.TemporaryDirectory() as tmp:
            out_dir = self._run_ok(Path(tmp))
            weights_path = Path(tmp) / "weights.json"
            config = DERIVE.load_config(ROOT / "config" / "domain_weights.yaml")
            data = json.loads((out_dir / "domains.json").read_text())
            doc = DERIVE.derive_weights(data, config)
            weights_path.write_text(json.dumps(doc, indent=2) + "\n",
                                    encoding="utf-8")
            weights = {name: entry["weight_percentage"]
                       for name, entry in doc["weights"].items()}
            self.assertEqual(weights, {"Cloud Foundations": 40,
                                       "Security and Identity": 35,
                                       "Operations": 25})
            self.assertTrue(all(entry["weight_source"] == "official"
                                for entry in doc["weights"].values()))

    def test_unofficial_host_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            guide, hosts, questions, out_dir = self._setup(tmp_path)
            rc = RESEARCH.main([
                "--exam", "ACM-100", "--vendor", "acme",
                "--guide-url", BLOG_URL, "--guide-file", str(guide),
                "--questions", str(questions),
                "--out-dir", str(out_dir), "--hosts-config", str(hosts),
            ])
            self.assertEqual(rc, 2)
            self.assertFalse((out_dir / "domains.json").is_file())

    def test_http_url_is_rejected(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            guide, hosts, questions, out_dir = self._setup(tmp_path)
            rc = RESEARCH.main([
                "--exam", "ACM-100", "--vendor", "acme",
                "--guide-url", "http://docs.acmecloud.example/guide",
                "--guide-file", str(guide),
                "--out-dir", str(out_dir), "--hosts-config", str(hosts),
            ])
            self.assertEqual(rc, 2)
            self.assertFalse((out_dir / "domains.json").is_file())

    def test_missing_hosts_config_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            guide, hosts, questions, out_dir = self._setup(tmp_path)
            rc = RESEARCH.main([
                "--exam", "ACM-100", "--vendor", "acme",
                "--guide-url", GUIDE_URL, "--guide-file", str(guide),
                "--out-dir", str(out_dir),
                "--hosts-config", str(tmp_path / "no-such-hosts.json"),
            ])
            self.assertEqual(rc, 2)
            self.assertFalse((out_dir / "domains.json").is_file())

    def test_unknown_vendor_fails_closed(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            guide, hosts, questions, out_dir = self._setup(tmp_path)
            rc = RESEARCH.main([
                "--exam", "ACM-100", "--vendor", "notavendor",
                "--guide-url", GUIDE_URL, "--guide-file", str(guide),
                "--out-dir", str(out_dir), "--hosts-config", str(hosts),
            ])
            self.assertEqual(rc, 2)
            self.assertFalse((out_dir / "domains.json").is_file())

    def test_guide_with_no_domains_is_needs_owner(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            guide, hosts, questions, out_dir = self._setup(tmp_path)
            empty = tmp_path / "empty.txt"
            empty.write_text("Acme Cloud Certified Associate\nExam code: ACM-100\n",
                             encoding="utf-8")
            rc = RESEARCH.main([
                "--exam", "ACM-100", "--vendor", "acme",
                "--guide-url", GUIDE_URL, "--guide-file", str(empty),
                "--out-dir", str(out_dir), "--hosts-config", str(hosts),
            ])
            self.assertEqual(rc, 1)
            report = json.loads((out_dir / "research-report.json").read_text())
            self.assertEqual(report["status"], "needs_owner")
            self.assertFalse((out_dir / "domains.json").is_file())

    def test_is_official_url_needs_exact_host(self):
        hosts = RESEARCH.load_official_vendor_hosts(
            Path(__file__).resolve().parent / "nope.json")
        self.assertEqual(hosts, {})
        real = {"acme": ("docs.acmecloud.example",)}
        self.assertTrue(RESEARCH.is_official_url(
            "https://docs.acmecloud.example/guide", "acme", real))
        self.assertFalse(RESEARCH.is_official_url(
            "https://notdocs.acmecloud.example/guide", "acme", real))
        self.assertFalse(RESEARCH.is_official_url(
            "https://docs.acmecloud.example.evil.example/guide", "acme", real))
        self.assertFalse(RESEARCH.is_official_url(
            "https://docs.acmecloud.example/guide", "other", real))


class MissingDomainFlagTests(unittest.TestCase):
    """A missing domain row flags the item ready, never holds it."""

    def test_missing_domain_row_produces_flagged_ready_item(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            guide, hosts, questions, out_dir = ResearchExamDomainsTests()._setup(tmp_path)
            rc = RESEARCH.main([
                "--exam", "ACM-100", "--vendor", "acme",
                "--guide-url", GUIDE_URL, "--guide-file", str(guide),
                "--questions", str(questions),
                "--out-dir", str(out_dir), "--hosts-config", str(hosts),
            ])
            self.assertEqual(rc, 0)
            domains = out_dir / "domains.json"
            mapping = out_dir / "domain-mapping.json"
            report = tmp_path / "map-report.json"
            out_q = tmp_path / "flagged-questions.json"
            sidecar = tmp_path / "ready-flags-ACM-100.json"
            rc = MAPPER.main([
                "--questions", str(questions),
                "--mapping", str(mapping),
                "--domains", str(domains),
                "--out", str(report), "--out-questions", str(out_q),
                "--flag-unmapped", "--ready-flags-out", str(sidecar),
                "--exam", "ACM-100",
            ])
            self.assertEqual(rc, 0)
            map_report = json.loads(report.read_text())
            self.assertEqual(map_report["status"], "mapped_with_flags")
            self.assertEqual(map_report["mapped_count"], 2)
            self.assertEqual(map_report["unmapped_count"], 2)
            self.assertEqual(map_report["flagged_count"], 2)
            self.assertFalse(map_report["promotion_blocker"])
            saved = json.loads(out_q.read_text())
            by_key = {q["question_key"]: q for q in saved["questions"]}
            self.assertEqual(by_key["q001"]["domain"], "Cloud Foundations")
            self.assertEqual(by_key["q002"]["domain"], "Security and Identity")
            # Flagged items keep the Unassigned label, never a guessed domain.
            self.assertEqual(by_key["q003"]["domain"], "Unassigned")
            self.assertEqual(by_key["q004"]["domain"], "Unassigned")
            self.assertTrue(by_key["q003"]["answer"]["reviewer_needed"])
            self.assertTrue(by_key["q004"]["answer"]["reviewer_needed"])
            # The mapped items were not flagged and keep reviewer_needed false.
            self.assertFalse(by_key["q001"]["answer"]["reviewer_needed"])
            flags = json.loads(sidecar.read_text())
            self.assertEqual(flags["exam"], "ACM-100")
            self.assertEqual(len(flags["items"]), 2)
            by_flag = {i["question_key"]: i for i in flags["items"]}
            for qid in ("q003", "q004"):
                item = by_flag[qid]
                self.assertEqual(item["flags"], ["domain_unmapped"])
                self.assertIn("not mapped to an official domain",
                              item["flag_reason"])
                self.assertTrue(30 <= item["confidence_pct"] <= 97)
                self.assertEqual(item["confidence_source"], "c4_fallback")
                self.assertEqual(item["confidence_pct"], 50)
                self.assertTrue(item["reviewer_needed"])
                self.assertEqual(item["answer_status"], "researched_unverified")
                self.assertEqual(item["domain"], "Unassigned")
            self.assertNotIn("q001", by_flag)
            self.assertNotIn("q002", by_flag)

    def test_flag_confidence_prefers_z7_over_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            guide, hosts, questions, out_dir = ResearchExamDomainsTests()._setup(tmp_path)
            confidence = tmp_path / "confidence.json"
            confidence.write_text(json.dumps({"q003": 82}), encoding="utf-8")
            rc = RESEARCH.main([
                "--exam", "ACM-100", "--vendor", "acme",
                "--guide-url", GUIDE_URL, "--guide-file", str(guide),
                "--questions", str(questions),
                "--out-dir", str(out_dir), "--hosts-config", str(hosts),
            ])
            self.assertEqual(rc, 0)
            report = tmp_path / "map-report.json"
            sidecar = tmp_path / "ready-flags-ACM-100.json"
            rc = MAPPER.main([
                "--questions", str(questions),
                "--mapping", str(out_dir / "domain-mapping.json"),
                "--domains", str(out_dir / "domains.json"),
                "--out", str(report),
                "--flag-unmapped", "--ready-flags-out", str(sidecar),
                "--exam", "ACM-100",
                "--confidence-file", str(confidence),
            ])
            self.assertEqual(rc, 0)
            flags = json.loads(sidecar.read_text())
            by_flag = {i["question_key"]: i for i in flags["items"]}
            self.assertEqual(by_flag["q003"]["confidence_pct"], 82)
            self.assertEqual(by_flag["q003"]["confidence_source"], "z7")
            self.assertEqual(by_flag["q004"]["confidence_pct"], 50)
            self.assertEqual(by_flag["q004"]["confidence_source"], "c4_fallback")

    def test_default_mode_still_holds_unmapped(self):
        # The old behaviour is unchanged without --flag-unmapped.
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            guide, hosts, questions, out_dir = ResearchExamDomainsTests()._setup(tmp_path)
            rc = RESEARCH.main([
                "--exam", "ACM-100", "--vendor", "acme",
                "--guide-url", GUIDE_URL, "--guide-file", str(guide),
                "--questions", str(questions),
                "--out-dir", str(out_dir), "--hosts-config", str(hosts),
            ])
            self.assertEqual(rc, 0)
            report = tmp_path / "map-report.json"
            out_q = tmp_path / "mapped-questions.json"
            rc = MAPPER.main([
                "--questions", str(questions),
                "--mapping", str(out_dir / "domain-mapping.json"),
                "--domains", str(out_dir / "domains.json"),
                "--out", str(report), "--out-questions", str(out_q),
            ])
            self.assertEqual(rc, 2)
            map_report = json.loads(report.read_text())
            self.assertEqual(map_report["status"], "domain_unmapped")
            self.assertTrue(map_report["promotion_blocker"])
            saved = json.loads(out_q.read_text())
            self.assertNotIn("Unassigned", json.dumps(saved))


if __name__ == "__main__":
    unittest.main()
