#!/usr/bin/env python3
"""Research sidecar wiring (ORDER-028 item B, skill 0.2.79).

The research step builds domains, the domain mapping and exam
facts, and the mapper in --flag-unmapped mode writes domain
Unassigned for a missing domain row. This file wires the flag
through the checks that read the ready-flags sidecar: a flagged
domain_unmapped item is ready with its flag, never held and
never a blocker, in check_domain_map.py, check_publish_ready.py,
promote_ready_exam.py and check_release.py, and the runner calls
the mapper with --flag-unmapped and keeps the flags through the
stage-1 sidecar rebuild (write_ready_flags.py --domain-mapping).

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

import check_domain_map as domain_check  # noqa: E402
import check_publish_ready as ready  # noqa: E402
import check_release as release  # noqa: E402
import map_exam_domains as mapper  # noqa: E402
import promote_ready_exam as promote  # noqa: E402
import ready_flags as flags_lib  # noqa: E402
import research_exam_domains as research  # noqa: E402
import write_ready_flags as writer  # noqa: E402

_RTP_SPEC = importlib.util.spec_from_file_location(
    "run_three_phase", ROOT / "scripts" / "run_three_phase.py")
rtp = importlib.util.module_from_spec(_RTP_SPEC)
_RTP_SPEC.loader.exec_module(rtp)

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

    The research questions carry no guide section for q003 and
    q004, so the mapper flags those two domain_unmapped with
    domain Unassigned and maps q001 and q002.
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


def sidecar_with(keys):
    return {"exam": "ACM-100", "rule": "t436u", "schema_version": 1,
            "items": [
                flags_lib.build_entry(
                    key, ["domain_unmapped"],
                    "Domain is not mapped to an official domain.",
                    50, "c4_fallback", "researched_unverified")
                for key in keys]}


class CheckDomainMapFlagTests(unittest.TestCase):
    def test_flagged_items_are_ready_not_blocked(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            paths = run_chain(tmp_path)
            out = tmp_path / "domain-check.json"
            rc = domain_check.main([
                "--questions", str(paths["out_q"]),
                "--mapping", str(paths["research"] / "domain-mapping.json"),
                "--domains", str(paths["research"] / "domains.json"),
                "--ready-flags", str(paths["sidecar"]),
                "--output", str(out),
            ])
            self.assertEqual(rc, 0)
            report = _read(out)
            self.assertEqual(report["status"], "mapped_with_flags")
            self.assertEqual(report["mapped_count"], 2)
            self.assertEqual(report["unmapped_count"], 0)
            self.assertEqual(report["flagged_count"], 2)
            self.assertEqual(
                sorted(f["question_key"] for f in report["flagged"]),
                ["q003", "q004"])
            self.assertFalse(report["promotion_blocker"])
            self.assertFalse(report["promotion_blocked"])

    def test_unflagged_item_still_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            paths = run_chain(tmp_path)
            partial = tmp_path / "partial-sidecar.json"
            _write(partial, sidecar_with(["q003"]))
            out = tmp_path / "domain-check.json"
            rc = domain_check.main([
                "--questions", str(paths["out_q"]),
                "--mapping", str(paths["research"] / "domain-mapping.json"),
                "--domains", str(paths["research"] / "domains.json"),
                "--ready-flags", str(partial),
                "--output", str(out),
            ])
            self.assertEqual(rc, 1)
            report = _read(out)
            self.assertEqual(report["status"], "domain_unmapped")
            self.assertEqual(report["unmapped_count"], 1)
            self.assertEqual(report["unmapped"][0]["question_key"],
                             "q004")
            self.assertEqual(report["flagged_count"], 1)
            self.assertTrue(report["promotion_blocker"])

    def test_no_sidecar_keeps_old_behavior(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            paths = run_chain(tmp_path)
            out = tmp_path / "domain-check.json"
            rc = domain_check.main([
                "--questions", str(paths["out_q"]),
                "--mapping", str(paths["research"] / "domain-mapping.json"),
                "--domains", str(paths["research"] / "domains.json"),
                "--output", str(out),
            ])
            self.assertEqual(rc, 1)
            report = _read(out)
            self.assertEqual(report["status"], "domain_unmapped")
            self.assertEqual(report["unmapped_count"], 2)
            self.assertEqual(report["flagged_count"], 0)
            self.assertTrue(report["promotion_blocker"])

    def test_missing_official_list_but_all_flagged_is_ready(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            paths = run_chain(tmp_path)
            all_flagged = tmp_path / "all-sidecar.json"
            _write(all_flagged,
                   sidecar_with(["q001", "q002", "q003", "q004"]))
            out = tmp_path / "domain-check.json"
            rc = domain_check.main([
                "--questions", str(paths["out_q"]),
                "--mapping", str(paths["research"] / "domain-mapping.json"),
                "--domains", str(tmp_path / "no-such-domains.json"),
                "--ready-flags", str(all_flagged),
                "--output", str(out),
            ])
            self.assertEqual(rc, 0)
            report = _read(out)
            self.assertEqual(report["status"], "mapped_with_flags")
            self.assertEqual(report["unmapped_count"], 0)
            self.assertEqual(report["flagged_count"], 4)
            self.assertFalse(report["promotion_blocker"])

    def test_missing_official_list_with_unflagged_still_blocks(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            paths = run_chain(tmp_path)
            out = tmp_path / "domain-check.json"
            rc = domain_check.main([
                "--questions", str(paths["out_q"]),
                "--mapping", str(paths["research"] / "domain-mapping.json"),
                "--domains", str(tmp_path / "no-such-domains.json"),
                "--ready-flags", str(paths["sidecar"]),
                "--output", str(out),
            ])
            self.assertEqual(rc, 1)
            report = _read(out)
            self.assertEqual(report["status"], "domain_unmapped")
            self.assertEqual(report["unmapped_count"], 2)
            self.assertEqual(report["flagged_count"], 2)
            self.assertTrue(report["promotion_blocker"])

    def test_missing_mapping_file_flags_only_flagged_items(self):
        # The mapping file is gone, so the mapped rows are gone
        # too: q001 and q002 are unmapped and still block, while
        # the sidecar-flagged q003 and q004 are flagged, not held.
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            paths = run_chain(tmp_path)
            out = tmp_path / "domain-check.json"
            rc = domain_check.main([
                "--questions", str(paths["out_q"]),
                "--mapping", str(tmp_path / "no-such-mapping.json"),
                "--domains", str(paths["research"] / "domains.json"),
                "--ready-flags", str(paths["sidecar"]),
                "--output", str(out),
            ])
            self.assertEqual(rc, 1)
            report = _read(out)
            self.assertEqual(report["status"], "domain_unmapped")
            self.assertEqual(report["mapped_count"], 0)
            self.assertEqual(report["unmapped_count"], 2)
            self.assertEqual(
                sorted(u["question_key"] for u in report["unmapped"]),
                ["q001", "q002"])
            self.assertEqual(report["flagged_count"], 2)
            self.assertTrue(report["promotion_blocker"])


class CheckPublishReadyFlagTests(unittest.TestCase):
    def _v2(self):
        return {"exam": {"exam_code": "ACM-100"},
                "questions": [publish_question("ACM-100-q001"),
                              publish_question("ACM-100-q002")]}

    def test_flagged_unassigned_passes_domains_match(self):
        flags = sidecar_with(["ACM-100-q001", "ACM-100-q002"])
        report = ready.build_report(self._v2(), publish_facts(), {},
                                    ready_flags=flags)
        checks = {c["check"]: c for c in report["exam_checks"]}
        self.assertTrue(checks["domains_match"]["pass"])
        self.assertIn("flagged domain_unmapped",
                      checks["domains_match"]["detail"])
        self.assertEqual(report["counts"]["held"], 0)
        self.assertEqual(report["counts"]["ready_with_flag"], 2)
        self.assertEqual(report["counts"]["flagged_by_reason"],
                         {"domain_unmapped": 2})
        for item in report["items"]:
            self.assertEqual(item["status"], "ready_with_flag")
            self.assertEqual(item["flagged_reasons"],
                             ["domain_unmapped"])
        # A flagged item is not publish ready: a reviewer must
        # confirm it first. The domains check itself passes.
        self.assertEqual(report["verdict"]["exam_checks_failed"], [])
        self.assertFalse(report["verdict"]["publish_ready"])

    def test_unflagged_unassigned_fails_domains_match(self):
        report = ready.build_report(self._v2(), publish_facts(), {})
        checks = {c["check"]: c for c in report["exam_checks"]}
        self.assertFalse(checks["domains_match"]["pass"])
        self.assertIn("Unassigned",
                      checks["domains_match"]["detail"])
        self.assertIn("domains_match",
                      report["verdict"]["exam_checks_failed"])

    def test_topic_mismatch_skipped_for_unassigned(self):
        question = publish_question("ACM-100-q001")
        flags = sidecar_with(["ACM-100-q001"])
        topics = {"ACM-100-q001": "Cloud Foundations"}
        result = ready.check_item(question, publish_facts(), {},
                                  explanation_topics=topics,
                                  ready_flags=flags)
        self.assertNotIn("topic_mismatch", result["reasons"])
        self.assertEqual(result["status"], "ready_with_flag")
        self.assertEqual(result["flagged_reasons"],
                         ["domain_unmapped"])

    def test_mapped_item_with_stale_flag_is_not_flagged(self):
        question = publish_question("ACM-100-q001",
                                    domain="Cloud Foundations")
        flags = sidecar_with(["ACM-100-q001"])
        result = ready.check_item(question, publish_facts(), {},
                                  ready_flags=flags)
        self.assertEqual(result["status"], "ready")
        self.assertEqual(result["flagged_reasons"], [])


class WriterKeepsMapperFlagsTests(unittest.TestCase):
    def test_stage_one_rebuild_keeps_mapper_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            paths = run_chain(tmp_path)
            rc = writer.main([
                "--exam", "ACM-100",
                "--site-file", str(paths["out_q"]),
                "--domain-mapping", str(paths["report"]),
                "--output", str(paths["sidecar"]),
                "--mark-site",
            ])
            self.assertEqual(rc, 0)
            sidecar = _read(paths["sidecar"])
            by_key = {i["question_key"]: i
                      for i in sidecar["items"]}
            self.assertEqual(sorted(by_key), ["q003", "q004"])
            for key in ("q003", "q004"):
                self.assertEqual(by_key[key]["flags"],
                                 ["domain_unmapped"])
                self.assertEqual(by_key[key]["confidence_pct"], 50)
                self.assertEqual(by_key[key]["confidence_source"],
                                 "c4_fallback")
                self.assertTrue(by_key[key]["reviewer_needed"])
            site = _read(paths["out_q"])
            by_q = {q["question_key"]: q
                    for q in site["questions"]}
            self.assertTrue(
                by_q["q003"]["answer"]["reviewer_needed"])
            self.assertTrue(
                by_q["q004"]["answer"]["reviewer_needed"])

    def test_rebuild_without_domain_mapping_drops_mapper_flags(self):
        # Guards the old behavior: without the report the writer
        # rebuilds from the other reports only, so a caller that
        # forgets --domain-mapping loses the mapper flags.
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            paths = run_chain(tmp_path)
            rc = writer.main([
                "--exam", "ACM-100",
                "--site-file", str(paths["out_q"]),
                "--output", str(paths["sidecar"]),
                "--mark-site",
            ])
            self.assertEqual(rc, 0)
            sidecar = _read(paths["sidecar"])
            self.assertEqual(sidecar["items"], [])

    def test_runner_writer_passes_domain_mapping(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ws = tmp_path / "ws"
            reports = ws / "phase-reports"
            reports.mkdir(parents=True)
            domain_report = reports / "domain-mapping.json"
            _write(domain_report, {"status": "mapped_with_flags",
                                   "flagged": []})
            site = ws / "site.json"
            _write(site, {"exam": {"exam_code": "ACM-100"},
                          "questions": []})
            seen = []

            def fake_run_cmd(cmd, cwd=None, allowed=(0,)):
                seen.append([str(c) for c in cmd])
                return 0

            real = rtp.run_cmd
            rtp.run_cmd = fake_run_cmd
            try:
                args = type("Args", (), {"python": sys.executable})()
                got = rtp._run_ready_flags_writer(
                    args, ws, "ACM-100", reports, site)
            finally:
                rtp.run_cmd = real
            self.assertEqual(len(seen), 1)
            cmd = seen[0]
            self.assertIn("--domain-mapping", cmd)
            self.assertIn(str(domain_report),
                          cmd[cmd.index("--domain-mapping") + 1:])
            self.assertIsNone(got)

    def test_runner_writer_without_report_omits_domain_mapping(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            ws = tmp_path / "ws"
            reports = ws / "phase-reports"
            reports.mkdir(parents=True)
            site = ws / "site.json"
            _write(site, {"exam": {"exam_code": "ACM-100"},
                          "questions": []})
            seen = []

            def fake_run_cmd(cmd, cwd=None, allowed=(0,)):
                seen.append([str(c) for c in cmd])
                return 0

            real = rtp.run_cmd
            rtp.run_cmd = fake_run_cmd
            try:
                args = type("Args", (), {"python": sys.executable})()
                rtp._run_ready_flags_writer(
                    args, ws, "ACM-100", reports, site)
            finally:
                rtp.run_cmd = real
            self.assertEqual(len(seen), 1)
            self.assertNotIn("--domain-mapping", seen[0])


def assert_unmapped_promotion_blocked_then_complete(test, rc, args, paths, out):
    """H5B-021: diagnostic flags never authorize promotion of unmapped items."""
    test.assertEqual(rc, 2)
    decision = _read(out)
    test.assertEqual(decision["status"], "not_promoted")
    test.assertIn("held exam or invalid canonical metadata", decision["blockers"])
    ready_root = Path(args[args.index("--ready-root") + 1])
    test.assertFalse((ready_root / "exams" / "ACM-100").exists())

    # Complete the synthetic metadata and retain the earlier sidecar checks.
    site_path = paths["out_q"]
    doc = _read(site_path)
    doc["exam"] = dict(exam_code="ACM-100", vendor="Acme Cloud",
                       certification="Acme Cloud Associate", name="Acme Cloud Associate")
    for question in doc["questions"]:
        question["version"] = 1
        if question.get("domain") == "Unassigned":
            question["domain"] = "Operations"
    _write(site_path, doc)
    sha = hashlib.sha256(site_path.read_bytes()).hexdigest()
    importer = Path(args[args.index("--import-gate") + 1])
    data = _read(importer)
    data["site_file_sha256"] = sha
    _write(importer, data)
    integrity = Path(args[args.index("--package-integrity") + 1])
    data = _read(integrity)
    data["site_sha256"] = sha
    _write(integrity, data)
    return promote.main(args)


class PromoteAndReleaseFlagTests(unittest.TestCase):
    def _promote_inputs(self, tmp_path, paths):
        sha = hashlib.sha256(
            (paths["out_q"]).read_bytes()).hexdigest()
        worklist = tmp_path / "worklist.json"
        _write(worklist, {"held": [], "answer_not_found": [],
                          "missing_exam_facts": []})
        content = tmp_path / "content-gate.json"
        _write(content, {"status": "passed"})
        importer = tmp_path / "import-gate.json"
        _write(importer, {"status": "passed",
                          "site_file_sha256": sha})
        return worklist, content, importer

    def test_promote_excused_by_mapper_sidecar(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            paths = run_chain(tmp_path)
            worklist, content, importer = self._promote_inputs(
                tmp_path, paths)
            out = tmp_path / "promotion.json"
            _write(tmp_path / "package-integrity.json", {
                "status": "pass", "failures": [],
                "site_sha256": hashlib.sha256(
                    paths["out_q"].read_bytes()).hexdigest()})
            promotion_args = [
                "--exam", "ACM-100",
                "--site-file", str(paths["out_q"]),
                "--ready-root", str(tmp_path / "ready-exams-dry"),
                "--raw-commit", "a" * 40,
                "--worklist", str(worklist),
                "--content-gate", str(content),
                "--import-gate", str(importer),
                "--domain-gate", str(paths["report"]),
                "--ready-flags", str(paths["sidecar"]),
                "--package-integrity",
                str(tmp_path / "package-integrity.json"),
                "--output", str(out),
                "--promote",
            ]
            rc = promote.main(promotion_args)
            rc = assert_unmapped_promotion_blocked_then_complete(
                self, rc, promotion_args, paths, out)
            self.assertEqual(rc, 0)
            decision = _read(out)
            self.assertEqual(decision["status"], "promoted")
            self.assertEqual(decision["blockers"], [])

    def test_release_g32_hold_is_set_aside_for_flagged_item(self):
        flags = {"q001": {"question_key": "ACM-100-q001",
                          "flags": ["domain_unmapped"],
                          "flag_reason": "Domain is not mapped.",
                          "confidence_pct": 50,
                          "confidence_source": "c4_fallback",
                          "reviewer_needed": True,
                          "answer_status": "researched_unverified"}}
        report = {"exam_code": "ACM-100", "gate_count": 1, "gates": [
            {"gate": "G32", "family": "versions", "status": "hold",
             "item": "ACM-100-q001",
             "reason": "domain_unmapped: 1 v2 question(s) whose "
                       "domain matches no ExamDomain name"}]}
        verdict = release.compute_verdict(
            report, [], {"exam_v2": True, "defects_open": []},
            flags, {"flagged_ready": 1, "clean_ready": 0,
                    "ready_total": 1, "flagged_items": [flags["q001"]],
                    "flagged_not_in_ready": []})
        self.assertTrue(verdict["publish_ready"])
        self.assertEqual(verdict["blockers"], [])
        self.assertEqual(verdict["flagged_ready_count"], 1)
        self.assertEqual(
            verdict["flagged_items"][0]["question_key"],
            "ACM-100-q001")
        self.assertEqual(verdict["flagged_items"][0]["gates"],
                         ["G32"])

    def test_release_finds_sidecar_from_chain(self):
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
            self.assertEqual(full["clean_ready"], 2)
            self.assertFalse(any(b.startswith("G32")
                                 for b in full["blockers"]))
            g32 = [g for g in full["gates"] if g["gate"] == "G32"]
            self.assertEqual(len(g32), 1)
            self.assertEqual(g32[0]["status"], "hold")
            flagged_keys = sorted(
                f["question_key"] for f in full["flagged_items"])
            self.assertEqual(flagged_keys, ["q003", "q004"])


class FullChainProofTests(unittest.TestCase):
    """One proof: research, mapper, writer, checks, promote.

    An exam with no domain mapping for two of four questions:
    the research step runs, the mapper flags the two items with
    domain Unassigned, the stage-1 rebuild keeps the flags, and
    every check reads the flag instead of holding the item.
    """

    def test_flagged_items_are_ready_end_to_end(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            paths = run_chain(tmp_path)
            # The writer rebuild (stage 1, no --merge) keeps them.
            rc = writer.main([
                "--exam", "ACM-100",
                "--site-file", str(paths["out_q"]),
                "--domain-mapping", str(paths["report"]),
                "--output", str(paths["sidecar"]),
                "--mark-site",
            ])
            self.assertEqual(rc, 0)
            sidecar = _read(paths["sidecar"])
            self.assertEqual(
                sorted(i["question_key"] for i in sidecar["items"]),
                ["q003", "q004"])
            # The domain check reads the rebuilt sidecar.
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
            self.assertEqual(_read(out)["status"],
                             "mapped_with_flags")
            # The publish-ready check reads the same sidecar.
            # The mapped questions keep the mapper domain; the
            # flagged ones keep Unassigned.
            site = _read(paths["out_q"])
            for question in site["questions"]:
                key = question["question_key"]
                mapped_domain = question.get("domain")
                question.update(publish_question("ACM-100-" + key))
                question["question_key"] = key
                question["domain"] = mapped_domain
            report = ready.build_report(
                site, publish_facts(), {},
                ready_flags=str(paths["sidecar"]))
            self.assertEqual(report["counts"]["held"], 0)
            self.assertEqual(report["counts"]["ready_with_flag"], 2)
            self.assertEqual(
                report["verdict"]["exam_checks_failed"], [])
            # H5B-021 still blocks promotion until every domain is assigned.
            worklist = tmp_path / "worklist.json"
            _write(worklist, {"held": [], "answer_not_found": [],
                              "missing_exam_facts": []})
            content = tmp_path / "content-gate.json"
            _write(content, {"status": "passed"})
            sha = hashlib.sha256(
                (paths["out_q"]).read_bytes()).hexdigest()
            importer = tmp_path / "import-gate.json"
            _write(importer, {"status": "passed",
                              "site_file_sha256": sha})
            promo_out = tmp_path / "promotion.json"
            _write(tmp_path / "package-integrity.json", {
                "status": "pass", "failures": [],
                "site_sha256": sha})
            promotion_args = [
                "--exam", "ACM-100",
                "--site-file", str(paths["out_q"]),
                "--ready-root", str(tmp_path / "ready-exams-dry"),
                "--raw-commit", "a" * 40,
                "--worklist", str(worklist),
                "--content-gate", str(content),
                "--import-gate", str(importer),
                "--domain-gate", str(paths["report"]),
                "--ready-flags", str(paths["sidecar"]),
                "--package-integrity",
                str(tmp_path / "package-integrity.json"),
                "--output", str(promo_out),
                "--promote",
            ]
            rc = promote.main(promotion_args)
            rc = assert_unmapped_promotion_blocked_then_complete(
                self, rc, promotion_args, paths, promo_out)
            self.assertEqual(rc, 0)
            self.assertEqual(_read(promo_out)["status"], "promoted")


if __name__ == "__main__":
    unittest.main()
