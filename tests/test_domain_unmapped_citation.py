#!/usr/bin/env python3
"""Official citation on domain_unmapped flags (ORDER-028 addendum A1
ruling 1, skill 0.2.79).

A domain_unmapped item ships to ready with flag domain_unmapped, a
reason naming the missing domain mapping, a confidence level, and an
official citation. The citation is the official guide URL that was
consulted for the domain list (guide.source_url from the domains
file, or the citation on a mapping row). It travels with the item
through the ready-flags sidecar: the mapper writes it, the stage-1
rebuild (write_ready_flags.py) keeps it through a merge, the domain
check and the publish-ready check read the flagged item as ready
with its flag, and the release check keeps it through its flag
entry cleaning. When no official source URL is available in the
inputs, the citation is "" and the entry still ships with its flag,
reason and confidence; no URL is ever invented.

All fixtures are synthetic: a fictional vendor (Acme Cloud) and a
fictional exam (ACM-100), with a local fixture guide file and a
local hosts config. No live fetch, no real exam text, keys,
receipts or secrets.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_domain_map as domain_check  # noqa: E402
import check_publish_ready as ready  # noqa: E402
import check_release as release  # noqa: E402
import map_exam_domains as mapper  # noqa: E402
import ready_flags as flags_lib  # noqa: E402
import research_exam_domains as research  # noqa: E402
import write_ready_flags as writer  # noqa: E402

GUIDE_URL = "https://docs.acmecloud.example/cert/associate/guide"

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

Domain 2: Security and Identity (35%)
2.1 Explain identity controls
2.2 Describe encryption at rest

Domain 3: Operations (25%)
3.1 Monitor workloads
3.2 Troubleshoot common faults
"""

HOSTS = {"hosts": {"acme": ["docs.acmecloud.example",
                            "learn.acmecloud.example"]}}

EXPLANATION = ("This explanation is long enough to pass the check "
               "because it explains the answer in full.")


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def _read(path):
    return json.loads(Path(path).read_text(encoding="utf-8"))


def research_questions_doc():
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


def publish_question(key, domain="Unassigned"):
    return {
        "question_key": key,
        "type": "single_choice",
        "domain": domain,
        "learner": {"choices": [
            {"id": "A", "text": "Synthetic option one"},
            {"id": "B", "text": "Synthetic option two"},
        ]},
        "answer": {
            "status": "researched_official",
            "key": "A",
            "explanation": EXPLANATION,
            "references": ["https://docs.acmecloud.example/guide"],
            "reviewer": "Acme Reviewer",
        },
    }


def publish_facts():
    return {
        "exam_code": "ACM-100", "exam_exists": True,
        "exam_version_current": True, "duration_minutes": 90,
        "duration_source": "official", "question_count_official": 2,
        "domains": ["Cloud Foundations", "Security and Identity",
                    "Operations"],
        "passing_percent": 70, "exam_v2": True,
        "practice_mode_v2": True, "reviewer": "Acme Reviewer",
        "allowed_reference_domains": ["docs.acmecloud.example"],
        "blocked_by_site": [],
    }


def run_chain(tmp: Path):
    """Research plus the mapper in flag mode. Returns the paths.

    The research questions carry no usable guide section for q003
    and q004, so the mapper flags those two domain_unmapped with
    domain Unassigned and maps q001 and q002. The domains file
    names the official guide URL, so the flagged entries carry
    that URL as their citation.
    """
    guide = tmp / "guide.txt"
    guide.write_text(GUIDE_TEXT, encoding="utf-8")
    hosts = tmp / "hosts.json"
    _write(hosts, HOSTS)
    questions = tmp / "questions.json"
    _write(questions, research_questions_doc())
    out_dir = tmp / "research"
    rc = research.main([
        "--exam", "ACM-100", "--vendor", "acme",
        "--guide-url", GUIDE_URL, "--guide-file", str(guide),
        "--questions", str(questions),
        "--out-dir", str(out_dir), "--hosts-config", str(hosts),
    ])
    assert rc == 0, "research step failed"
    report = tmp / "map-report.json"
    out_q = tmp / "flagged-questions.json"
    sidecar = tmp / "ready-flags-ACM-100.json"
    rc = mapper.main([
        "--questions", str(questions),
        "--mapping", str(out_dir / "domain-mapping.json"),
        "--domains", str(out_dir / "domains.json"),
        "--out", str(report), "--out-questions", str(out_q),
        "--flag-unmapped", "--ready-flags-out", str(sidecar),
        "--exam", "ACM-100",
    ])
    assert rc == 0, "mapper in flag mode failed"
    return {"guide": guide, "hosts": hosts, "questions": questions,
            "research": out_dir, "report": report, "out_q": out_q,
            "sidecar": sidecar}


class MapperCitationTests(unittest.TestCase):
    def test_sidecar_entry_carries_official_citation(self):
        with tempfile.TemporaryDirectory() as tmp:
            paths = run_chain(Path(tmp))
            sidecar = _read(paths["sidecar"])
            by_key = {i["question_key"]: i
                      for i in sidecar["items"]}
            self.assertEqual(sorted(by_key), ["q003", "q004"])
            for key in ("q003", "q004"):
                entry = by_key[key]
                self.assertEqual(entry["flags"], ["domain_unmapped"])
                self.assertIn("no reviewed domain row names",
                              entry["flag_reason"])
                self.assertGreaterEqual(entry["confidence_pct"], 30)
                self.assertLessEqual(entry["confidence_pct"], 97)
                self.assertEqual(entry["confidence_source"],
                                 "c4_fallback")
                self.assertEqual(entry["confidence_pct"], 50)
                self.assertEqual(entry["citation"], GUIDE_URL)
                self.assertEqual(entry["domain"], "Unassigned")
            # The mapper report carries the same citation.
            report = _read(paths["report"])
            self.assertEqual(report["status"], "mapped_with_flags")
            for flagged in report["flagged"]:
                self.assertEqual(flagged["citation"], GUIDE_URL)

    def test_citation_empty_when_no_official_source(self):
        # A domains file with no guide URL and no mapping file:
        # the entry still ships flagged, with an empty citation.
        # No URL is invented.
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            domains = tmp_path / "domains.json"
            _write(domains, {"domains": [
                {"domain_key": "D1",
                 "domain_name": "Cloud Foundations"}]})
            questions = tmp_path / "questions.json"
            _write(questions, research_questions_doc())
            sidecar = tmp_path / "ready-flags-ACM-100.json"
            rc = mapper.main([
                "--questions", str(questions),
                "--domains", str(domains),
                "--out", str(tmp_path / "map-report.json"),
                "--flag-unmapped", "--ready-flags-out", str(sidecar),
                "--exam", "ACM-100",
            ])
            self.assertEqual(rc, 0)
            sidecar_data = _read(sidecar)
            self.assertEqual(len(sidecar_data["items"]), 4)
            for entry in sidecar_data["items"]:
                self.assertEqual(entry["flags"], ["domain_unmapped"])
                self.assertEqual(entry["citation"], "")
                self.assertEqual(entry["domain"], "Unassigned")

    def test_mapping_citation_is_the_fallback(self):
        # The domains file names no guide URL, but the mapping
        # rows carry one: the mapper uses that citation.
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            domains = tmp_path / "domains.json"
            _write(domains, {"domains": [
                {"domain_key": "D1",
                 "domain_name": "Cloud Foundations"}]})
            mapping = tmp_path / "mapping.json"
            _write(mapping, [
                {"question_key": "q001",
                 "domain": "Cloud Foundations",
                 "citation": GUIDE_URL}])
            questions = tmp_path / "questions.json"
            _write(questions, {
                "exam": {"exam_code": "ACM-100"},
                "questions": [
                    {"question_key": "q001",
                     "answer": {"status": "researched_official"}},
                    {"question_key": "q002",
                     "answer": {"status": "researched_unverified"}},
                ]})
            sidecar = tmp_path / "ready-flags-ACM-100.json"
            rc = mapper.main([
                "--questions", str(questions),
                "--mapping", str(mapping),
                "--domains", str(domains),
                "--out", str(tmp_path / "map-report.json"),
                "--flag-unmapped", "--ready-flags-out", str(sidecar),
                "--exam", "ACM-100",
            ])
            self.assertEqual(rc, 0)
            by_key = {i["question_key"]: i
                      for i in _read(sidecar)["items"]}
            self.assertEqual(sorted(by_key), ["q002"])
            self.assertEqual(by_key["q002"]["citation"], GUIDE_URL)


class CheckCitationTests(unittest.TestCase):
    def test_domain_check_flagged_row_carries_citation(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            paths = run_chain(tmp_path)
            out = tmp_path / "domain-check.json"
            rc = domain_check.main([
                "--questions", str(paths["out_q"]),
                "--mapping",
                str(paths["research"] / "domain-mapping.json"),
                "--domains", str(paths["research"] / "domains.json"),
                "--ready-flags", str(paths["sidecar"]),
                "--output", str(out),
            ])
            self.assertEqual(rc, 0)
            report = _read(out)
            self.assertEqual(report["status"], "mapped_with_flags")
            self.assertEqual(report["unmapped_count"], 0)
            self.assertEqual(report["flagged_count"], 2)
            for row in report["flagged"]:
                self.assertEqual(row["citation"], GUIDE_URL)
                self.assertEqual(row["flag"], "domain_unmapped")

    def test_publish_ready_item_is_ready_with_flag(self):
        # The publish-ready check reads the sidecar entry whole,
        # so the citation is still on the entry it judges.
        flags = {"exam": "ACM-100", "rule": "t436u",
                 "schema_version": 1, "items": [
                     flags_lib.build_entry(
                         "ACM-100-q003", ["domain_unmapped"],
                         "Domain is not mapped to an official domain.",
                         50, "c4_fallback", "researched_unverified",
                         citation=GUIDE_URL)]}
        site = {"exam": {"exam_code": "ACM-100"},
                "questions": [publish_question("ACM-100-q003")]}
        report = ready.build_report(site, publish_facts(), {},
                                    ready_flags=flags)
        self.assertEqual(report["counts"]["held"], 0)
        self.assertEqual(report["counts"]["ready_with_flag"], 1)
        item = report["items"][0]
        self.assertEqual(item["status"], "ready_with_flag")
        self.assertEqual(item["flagged_reasons"], ["domain_unmapped"])
        entry = ready._sidecar_entry(
            ready._normalize_ready_flags(flags), "ACM-100-q003")
        self.assertEqual(entry["citation"], GUIDE_URL)


class WriterMergeCitationTests(unittest.TestCase):
    def test_rebuild_keeps_mapper_citation(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            paths = run_chain(tmp_path)
            rc = writer.main([
                "--exam", "ACM-100",
                "--site-file", str(paths["out_q"]),
                "--domain-mapping", str(paths["report"]),
                "--output", str(paths["sidecar"]),
            ])
            self.assertEqual(rc, 0)
            sidecar = _read(paths["sidecar"])
            by_key = {i["question_key"]: i
                      for i in sidecar["items"]}
            self.assertEqual(sorted(by_key), ["q003", "q004"])
            for key in ("q003", "q004"):
                self.assertEqual(by_key[key]["citation"], GUIDE_URL)

    def test_merge_keeps_existing_citation(self):
        # An existing sidecar entry with a citation merged with a
        # new entry that has none keeps the citation; an existing
        # entry with none takes the new citation.
        old = writer.build_entry(
            "ACM-100-q003", "domain_unmapped", "Domain is not mapped.",
            50, "c4_fallback", "researched_unverified",
            citation=GUIDE_URL)
        new = writer.build_entry(
            "ACM-100-q003", "domain_unmapped", "Domain is not mapped.",
            50, "c4_fallback", "researched_unverified", citation="")
        merged = writer.merge_entry(old, new)
        self.assertEqual(merged["citation"], GUIDE_URL)
        old_empty = writer.build_entry(
            "ACM-100-q003", "domain_unmapped", "Domain is not mapped.",
            50, "c4_fallback", "researched_unverified", citation="")
        merged = writer.merge_entry(old_empty, new)
        self.assertEqual(merged["citation"], "")
        new_cited = writer.build_entry(
            "ACM-100-q003", "domain_unmapped", "Domain is not mapped.",
            50, "c4_fallback", "researched_unverified",
            citation=GUIDE_URL)
        merged = writer.merge_entry(old_empty, new_cited)
        self.assertEqual(merged["citation"], GUIDE_URL)

    def test_merge_cli_round_trip_keeps_citation(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            paths = run_chain(tmp_path)
            # First rebuild writes the citation.
            rc = writer.main([
                "--exam", "ACM-100",
                "--site-file", str(paths["out_q"]),
                "--domain-mapping", str(paths["report"]),
                "--output", str(paths["sidecar"]),
            ])
            self.assertEqual(rc, 0)
            # A second rebuild with --merge keeps it.
            rc = writer.main([
                "--exam", "ACM-100",
                "--site-file", str(paths["out_q"]),
                "--domain-mapping", str(paths["report"]),
                "--output", str(paths["sidecar"]),
                "--merge",
            ])
            self.assertEqual(rc, 0)
            sidecar = _read(paths["sidecar"])
            by_key = {i["question_key"]: i
                      for i in sidecar["items"]}
            self.assertEqual(sorted(by_key), ["q003", "q004"])
            for key in ("q003", "q004"):
                self.assertEqual(by_key[key]["citation"], GUIDE_URL)


class ReleaseCitationTests(unittest.TestCase):
    def test_clean_flag_entry_keeps_citation(self):
        entry = {"question_key": "ACM-100-q003",
                 "flags": ["domain_unmapped"],
                 "flag_reason": "Domain is not mapped.",
                 "confidence_pct": 50,
                 "confidence_source": "c4_fallback",
                 "reviewer_needed": True,
                 "answer_status": "researched_unverified",
                 "citation": GUIDE_URL}
        cleaned = release._clean_flag_entry(entry, "ACM-100")
        self.assertEqual(cleaned["citation"], GUIDE_URL)
        # An entry with no citation cleans to "".
        entry["citation"] = ""
        cleaned = release._clean_flag_entry(entry, "ACM-100")
        self.assertEqual(cleaned["citation"], "")
        # A sidecar value keeps the citation on every entry.
        flags = release._ready_flags_from_value(
            {"items": [dict(entry, citation=GUIDE_URL)]}, "ACM-100")
        self.assertEqual(flags["q003"]["citation"], GUIDE_URL)

    def test_release_flagged_items_carry_citation(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            paths = run_chain(tmp_path)
            site = _read(paths["out_q"])
            domains = _read(
                paths["research"] / "domains.json")["domains"]
            inputs = {
                "exam_code": "ACM-100",
                "v2": site,
                "domains": [{"number": int(d["domain_key"][1:]),
                             "name": d["domain_name"],
                             "weight_percentage": d["weight"],
                             "topics": [{"name": o["text"],
                                         "key": "topic-%s"
                                         % o["number"].replace(".", "-")}
                                        for o in d["objectives"]]}
                            for d in domains],
                "site_flags": {"exam_v2": True, "defects_open": []},
                "ready_flags_file": str(paths["sidecar"]),
            }
            out_dir = tmp_path / "release"
            full = release.run_release_check(
                "ACM-100", inputs, out_dir)
            self.assertEqual(full["flagged_ready"], 2)
            flagged = {f["question_key"]: f
                       for f in full["flagged_items"]}
            self.assertEqual(sorted(flagged), ["q003", "q004"])
            for key in ("q003", "q004"):
                self.assertEqual(flagged[key]["citation"], GUIDE_URL)


class ReadyFlagsLibraryCitationTests(unittest.TestCase):
    def test_library_entry_and_merge_keep_citation(self):
        entry = flags_lib.build_entry(
            "ACM-100-q003", ["domain_unmapped"],
            "Domain is not mapped.", 50, "c4_fallback",
            "researched_unverified", citation=GUIDE_URL)
        self.assertEqual(entry["citation"], GUIDE_URL)
        # A merge with a citation-less entry keeps the URL.
        merged = flags_lib.merge_entries(
            [entry],
            [flags_lib.build_entry(
                "ACM-100-q003", ["domain_unmapped"],
                "Domain is not mapped.", 50, "c4_fallback",
                "researched_unverified")])
        self.assertEqual(merged[0]["citation"], GUIDE_URL)
        # A merge with a cited entry fills an empty one.
        merged = flags_lib.merge_entries(
            [flags_lib.build_entry(
                "ACM-100-q003", ["domain_unmapped"],
                "Domain is not mapped.", 50, "c4_fallback",
                "researched_unverified")],
            [entry])
        self.assertEqual(merged[0]["citation"], GUIDE_URL)


if __name__ == "__main__":
    unittest.main()
