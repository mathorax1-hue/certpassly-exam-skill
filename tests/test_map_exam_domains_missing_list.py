"""ORDER-029 item 6: the domain mapper finds the official list.

Runs 47668675343 (SF-ADM) and the batch 1 reruns errored with
"domains.json not found": the runner called the mapper with only
<workspace>/domains.json, the copy prepare_exam_workspace.py
makes from docs/musi/domains/<exam>.json, and that docs file
exists for the pilot only. The runner now resolves the list from
every official place it can live (workspace copy, the docs file,
research/domains.json), and the mapper in --flag-unmapped mode
flags every question domain_unmapped with the missing list
recorded instead of erroring with 0 counts.

All fixtures are synthetic; no real exam text or domains.
"""
from __future__ import annotations

import importlib.util
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
SCRIPTS = SKILL / "scripts"

_RTP_SPEC = importlib.util.spec_from_file_location(
    "run_three_phase", SCRIPTS / "run_three_phase.py")
rtp = importlib.util.module_from_spec(_RTP_SPEC)
_RTP_SPEC.loader.exec_module(rtp)

EXAM = "TEST-DOM6"

DOMAINS = {
    "domains": [
        {"domain_key": "D1", "domain_name": "Acme Domain One",
         "guide": {"source_url": "https://docs.acme.example/guide"}},
        {"domain_key": "D2", "domain_name": "Acme Domain Two"},
    ],
    "guide": {"source_url": "https://docs.acme.example/guide"},
}


def _questions():
    return {
        "exam": {"exam_code": EXAM, "vendor": "Acme"},
        "questions": [
            {"question_key": EXAM + "-q001",
             "answer": {"status": "owner_key"}},
            {"question_key": EXAM + "-q002",
             "answer": {"status": "owner_key"}},
        ],
    }


def _run_mapper(base, domains_path, extra=None):
    questions = base / "site.json"
    questions.write_text(json.dumps(_questions()), encoding="utf-8")
    out = base / "domain-mapping.json"
    cmd = [sys.executable, str(SCRIPTS / "map_exam_domains.py"),
           "--questions", str(questions),
           "--domains", str(domains_path),
           "--out", str(out),
           "--out-questions", str(base / "site-out.json"),
           "--flag-unmapped",
           "--ready-flags-out", str(base / "ready-flags.json")]
    if extra:
        cmd.extend(extra)
    result = subprocess.run(cmd, capture_output=True, text=True)
    report = json.loads(out.read_text(encoding="utf-8")) \
        if out.is_file() else {}
    return result, report, base


class MapperDomainsFileTests(unittest.TestCase):
    """The mapper runs against a real domains file and maps."""

    def test_real_domains_file_maps_a_reviewed_question(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            domains = base / "domains.json"
            domains.write_text(json.dumps(DOMAINS), encoding="utf-8")
            mapping = base / "mapping.json"
            mapping.write_text(json.dumps([
                {"question_key": EXAM + "-q001",
                 "domain": "Acme Domain One"}]),
                encoding="utf-8")
            result, report, _ = _run_mapper(
                base, domains, ["--mapping", str(mapping)])
            self.assertEqual(result.returncode, 0)
            self.assertEqual(report["status"], "mapped_with_flags")
            self.assertEqual(report["official_domain_list"], "found")
            self.assertEqual(report["mapped_count"], 1)
            self.assertEqual(report["unmapped_count"], 1)
            self.assertEqual(report["flagged_count"], 1)
            out_questions = json.loads(
                (base / "site-out.json").read_text(encoding="utf-8"))
            by_key = {q["question_key"]: q
                      for q in out_questions["questions"]}
            self.assertEqual(by_key[EXAM + "-q001"]["domain"],
                             "Acme Domain One")
            self.assertEqual(by_key[EXAM + "-q002"]["domain"],
                             "Unassigned")
            sidecar = json.loads(
                (base / "ready-flags.json").read_text(encoding="utf-8"))
            self.assertEqual(
                [e["question_key"] for e in sidecar["items"]],
                [EXAM + "-q002"])
            self.assertEqual(sidecar["items"][0]["flags"],
                             ["domain_unmapped"])

    def test_missing_domains_file_flags_everything_instead_of_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            result, report, _ = _run_mapper(
                base, base / "no-such-domains.json")
            self.assertEqual(result.returncode, 0)
            self.assertEqual(report["status"], "mapped_with_flags")
            self.assertEqual(report["official_domain_list"], "missing")
            self.assertEqual(report["mapped_count"], 0)
            self.assertEqual(report["unmapped_count"], 2)
            self.assertEqual(report["flagged_count"], 2)
            self.assertFalse(report["promotion_blocker"])
            self.assertIn("official domain list could not be read",
                          report.get("note") or "")
            sidecar = json.loads(
                (base / "ready-flags.json").read_text(encoding="utf-8"))
            self.assertEqual(len(sidecar["items"]), 2)
            for entry in sidecar["items"]:
                self.assertEqual(entry["flags"], ["domain_unmapped"])
                self.assertTrue(entry["flag_reason"])
                # The fixture answers carry status owner_key, a
                # verified answer status, so the C4 fallback is 50.
                self.assertEqual(entry["confidence_pct"], 50)
                self.assertEqual(entry["confidence_source"],
                                 "c4_fallback")

    def test_missing_domains_file_without_flag_mode_still_errors(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            questions = base / "site.json"
            questions.write_text(json.dumps(_questions()),
                                 encoding="utf-8")
            out = base / "domain-mapping.json"
            result = subprocess.run(
                [sys.executable, str(SCRIPTS / "map_exam_domains.py"),
                 "--questions", str(questions),
                 "--domains", str(base / "no-such-domains.json"),
                 "--out", str(out)],
                capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "error")
            self.assertEqual(report["official_domain_list"], "missing")
            self.assertTrue(report["promotion_blocker"])


class FindDomainsFileTests(unittest.TestCase):
    """The runner resolves the list from every official place."""

    def test_workspace_copy_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ws = base / "ws"
            ws.mkdir()
            (ws / "domains.json").write_text("{}", encoding="utf-8")
            found = rtp._find_official_domains_file(ws, None, EXAM)
            self.assertEqual(found, ws / "domains.json")

    def test_docs_copy_found_when_workspace_copy_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ws = base / "ws"
            ws.mkdir()
            raw = base / "raw"
            exam_dir = raw / "exams" / EXAM
            exam_dir.mkdir(parents=True)
            docs_file = (raw / "docs" / "musi" / "domains"
                         / (EXAM + ".json"))
            docs_file.parent.mkdir(parents=True)
            docs_file.write_text("{}", encoding="utf-8")
            found = rtp._find_official_domains_file(ws, exam_dir, EXAM)
            self.assertEqual(found, docs_file)

    def test_research_file_found_when_docs_copy_missing(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ws = base / "ws"
            ws.mkdir()
            exam_dir = base / "raw" / "exams" / EXAM
            exam_dir.mkdir(parents=True)
            research = exam_dir / "research" / "domains.json"
            research.parent.mkdir(parents=True)
            research.write_text("{}", encoding="utf-8")
            found = rtp._find_official_domains_file(ws, exam_dir, EXAM)
            self.assertEqual(found, research)

    def test_none_when_no_list_exists_anywhere(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ws = base / "ws"
            ws.mkdir()
            exam_dir = base / "raw" / "exams" / EXAM
            exam_dir.mkdir(parents=True)
            found = rtp._find_official_domains_file(ws, exam_dir, EXAM)
            self.assertIsNone(found)


if __name__ == "__main__":
    unittest.main()
