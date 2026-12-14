"""Regression tests for 0.2.81 patch p079: the runner path must map
valid reviewed rows, in the shape research_exam_domains.py writes
and in either key form, and missing inputs must stay explicit.

Two gaps the reproduction found (synthetic ACM-100 only):
1. A reviewed row keyed with the bare key ("q001") did not map
   the site question "ACM-100-q001": the skill mapper matched
   exact keys only, while the vendor export already tries both
   forms. The mapper now tries the exact site key first, then
   the bare key (the site key with the "<exam>-" prefix stripped).
   t84u CX-05: when both forms name a row they must agree. Two
   rows naming different domains for one question contradict
   each other, so neither is trusted and the run errors; identical
   rows collapse to the one domain. No domain is ever guessed.
2. Missing inputs are explicit (already the 0.2.80 item 6
   behaviour, proved here through the runner path): with no
   domains file and no reviewed rows, every question is flagged
   domain_unmapped, the report records official_domain_list
   "missing" with the exact read error, and the run still exits 0.

All fixtures are synthetic; no real exam text, no real domains.
"""
from __future__ import annotations

import importlib.util
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "scripts"
EXAM = "ACM-100"

_MAPPER_SPEC = importlib.util.spec_from_file_location(
    "map_exam_domains", SCRIPTS / "map_exam_domains.py")
mapper = importlib.util.module_from_spec(_MAPPER_SPEC)
_MAPPER_SPEC.loader.exec_module(mapper)

DOMAINS = {
    "exam": EXAM, "vendor": "acme",
    "guide": {"source_url": "https://docs.acme.example/guide"},
    "domains": [
        {"domain_key": "D1", "domain_name": "Acme Cloud Foundations"},
        {"domain_key": "D2", "domain_name": "Acme Cloud Operations"},
    ],
}

ALLOWED = {"Acme Cloud Foundations", "Acme Cloud Operations"}


def _questions():
    return [
        {"question_key": EXAM + "-q001",
         "answer": {"status": "owner_key"}},
        {"question_key": EXAM + "-q002",
         "answer": {"status": "owner_key"}},
    ]


class MapperBareKeyTests(unittest.TestCase):
    """A bare-key row maps the exam-prefixed site question."""

    def test_bare_key_row_maps_prefixed_question(self):
        mapping = {"q001": "Acme Cloud Foundations",
                   "q002": "Acme Cloud Operations"}
        report, out = mapper.apply_mapping(
            _questions(), mapping, ALLOWED, exam=EXAM)
        self.assertEqual(report["status"], "mapped")
        self.assertEqual(report["mapped_count"], 2)
        by_key = {q["question_key"]: q for q in out}
        self.assertEqual(by_key[EXAM + "-q001"]["domain"],
                         "Acme Cloud Foundations")
        self.assertEqual(by_key[EXAM + "-q002"]["domain"],
                         "Acme Cloud Operations")

    def test_conflicting_exact_and_bare_keys_are_both_rejected(self):
        # t84u CX-05: the old rule ("the exact form always wins")
        # is replaced by the alias contract. When the exact key
        # and the bare key name different domains for one
        # question, they contradict each other, so neither is
        # trusted: the question stays unmapped and the run
        # errors. The other question still maps.
        mapping = {EXAM + "-q001": "Acme Cloud Foundations",
                   "q001": "Acme Cloud Operations",
                   "q002": "Acme Cloud Operations"}
        report, out = mapper.apply_mapping(
            _questions(), mapping, ALLOWED, exam=EXAM)
        self.assertEqual(report["status"], "error")
        self.assertTrue(report["promotion_blocker"])
        self.assertTrue(report["errors"])
        by_key = {q["question_key"]: q for q in out}
        self.assertNotIn(by_key[EXAM + "-q001"].get("domain"),
                         {"Acme Cloud Foundations",
                          "Acme Cloud Operations"})
        self.assertEqual(by_key[EXAM + "-q002"]["domain"],
                         "Acme Cloud Operations")

    def test_identical_exact_and_bare_keys_collapse(self):
        # t84u CX-05: when the exact key and the bare key name
        # the same domain, they are one row under two keys and
        # collapse to that domain.
        mapping = {EXAM + "-q001": "Acme Cloud Foundations",
                   "q001": "Acme Cloud Foundations",
                   "q002": "Acme Cloud Operations"}
        report, out = mapper.apply_mapping(
            _questions(), mapping, ALLOWED, exam=EXAM)
        self.assertEqual(report["status"], "mapped")
        by_key = {q["question_key"]: q for q in out}
        self.assertEqual(by_key[EXAM + "-q001"]["domain"],
                         "Acme Cloud Foundations")

    def test_bare_key_row_without_exam_stays_unmapped(self):
        mapping = {"q001": "Acme Cloud Foundations"}
        report, out = mapper.apply_mapping(
            _questions(), mapping, ALLOWED)
        self.assertEqual(report["mapped_count"], 0)
        self.assertEqual(report["unmapped_count"], 2)

    def test_bare_key_row_naming_unknown_domain_fails(self):
        mapping = {"q001": "Not A Real Domain"}
        report, _ = mapper.apply_mapping(
            _questions(), mapping, ALLOWED, exam=EXAM)
        self.assertEqual(report["status"], "error")
        self.assertTrue(report["errors"])
        self.assertEqual(report["mapped_count"], 0)


FAKE_PIPELINE = """import json, sys
from pathlib import Path
argv = sys.argv[1:]
root = Path(argv[argv.index('--root') + 1])
exam = argv[argv.index('--exam') + 1]
out = root / 'out' / exam
out.mkdir(parents=True, exist_ok=True)
site = {'exam': {'vendor': 'Acme', 'certification': exam,
        'exam_code': exam, 'name': exam, 'question_count': 2},
        'questions': [
            {'question_key': exam + '-q001', 'version': 1,
             'type': 'single_choice', 'domain': 'Unassigned',
             'learner': {'stem': [{'type': 'paragraph',
             'content': [{'text': 'Synthetic stem one.'}]}]},
             'answer': {'answer_key': [0], 'status': 'owner_key'}},
            {'question_key': exam + '-q002', 'version': 1,
             'type': 'single_choice', 'domain': 'Unassigned',
             'learner': {'stem': [{'type': 'paragraph',
             'content': [{'text': 'Synthetic stem two.'}]}]},
             'answer': {'answer_key': [0], 'status': 'owner_key'}},
        ]}
(out / (exam + '.site-format.v2.json')).write_text(
    json.dumps(site, indent=2), encoding='utf-8')
(out / 'validate-site.json').write_text(json.dumps({
    'exam': exam, 'pass': True, 'questions': len(site['questions']),
    'failures': [], 'held': [], 'import_ready': None}), encoding='utf-8')
"""

FAKE_PIPELINE_EMPTY = """import json, sys
from pathlib import Path
argv = sys.argv[1:]
root = Path(argv[argv.index('--root') + 1])
exam = argv[argv.index('--exam') + 1]
out = root / 'out' / exam
out.mkdir(parents=True, exist_ok=True)
site = {'exam': {'vendor': 'Acme', 'certification': exam,
        'exam_code': exam, 'name': exam, 'question_count': 0},
        'questions': []}
(out / (exam + '.site-format.v2.json')).write_text(
    json.dumps(site, indent=2), encoding='utf-8')
(out / 'validate-site.json').write_text(json.dumps({
    'exam': exam, 'pass': True, 'questions': len(site['questions']),
    'failures': [], 'held': [{'id': exam + '-q001', 'reason': 'held_source_image'}], 'import_ready': None}), encoding='utf-8')
"""

RESEARCH_MAPPING = {
    "exam": EXAM, "vendor": "acme",
    "mappings": [
        {"question_key": EXAM + "-q001",
         "domain": "Acme Cloud Foundations",
         "domain_key": "D1", "source": "guide_section",
         "citation": "https://docs.acme.example/guide"},
        {"question_key": EXAM + "-q002",
         "domain": "Acme Cloud Operations",
         "domain_key": "D2", "source": "guide_section",
         "citation": "https://docs.acme.example/guide"},
    ],
    "unmapped": [],
    "needs_owner": [],
}

BARE_MAPPING = [
    {"question_key": "q001", "domain": "Acme Cloud Foundations"},
    {"question_key": "q002", "domain": "Acme Cloud Operations"},
]


class RunnerDomainMappingTests(unittest.TestCase):
    """The runner path maps valid rows and keeps missing inputs explicit."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.ws = self.base / "ws"
        self.ws.mkdir(parents=True)
        self.upstream = self.base / "upstream"
        (self.upstream / "scripts").mkdir(parents=True)
        (self.upstream / "scripts" / "run_pipeline.py").write_text(
            FAKE_PIPELINE, encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _reports(self) -> Path:
        return self.ws / "out" / EXAM / "phase-reports"

    def _site(self) -> dict:
        path = self.ws / "out" / EXAM / (EXAM + ".site-format.v2.json")
        return json.loads(path.read_text(encoding="utf-8"))

    def _load(self, name: str) -> dict:
        return json.loads(
            (self._reports() / name).read_text(encoding="utf-8"))

    def _run(self) -> subprocess.CompletedProcess:
        env = dict(os.environ)
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "run_three_phase.py"),
             "--exam", EXAM, "--workspace", str(self.ws),
             "--upstream", str(self.upstream)],
            capture_output=True, text=True, env=env)

    def _with_mapping(self, doc):
        review = self.ws / "review"
        review.mkdir(parents=True, exist_ok=True)
        (review / "domain-mapping.json").write_text(
            json.dumps(doc), encoding="utf-8")

    def _with_domains(self):
        (self.ws / "domains.json").write_text(
            json.dumps(DOMAINS), encoding="utf-8")

    def test_runner_maps_research_shape_mapping(self):
        self._with_domains()
        self._with_mapping(RESEARCH_MAPPING)
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = self._load("domain-mapping.json")
        self.assertEqual(report["status"], "mapped")
        self.assertEqual(report["mapped_count"], 2)
        self.assertEqual(report["unmapped_count"], 0)
        self.assertEqual(report["official_domain_list"], "found")
        site = self._site()
        by_key = {q["question_key"]: q for q in site["questions"]}
        self.assertEqual(by_key[EXAM + "-q001"]["domain"],
                         "Acme Cloud Foundations")
        self.assertEqual(by_key[EXAM + "-q002"]["domain"],
                         "Acme Cloud Operations")
        summary = self._load("public-summary.json")
        self.assertEqual(summary["domain_mapping"], "mapped")
        self.assertEqual(summary["domain_unmapped_count"], 0)

    def test_runner_maps_bare_key_rows(self):
        self._with_domains()
        self._with_mapping(BARE_MAPPING)
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = self._load("domain-mapping.json")
        self.assertEqual(report["status"], "mapped")
        self.assertEqual(report["mapped_count"], 2)
        self.assertEqual(report["unmapped_count"], 0)
        site = self._site()
        by_key = {q["question_key"]: q for q in site["questions"]}
        self.assertEqual(by_key[EXAM + "-q001"]["domain"],
                         "Acme Cloud Foundations")
        self.assertEqual(by_key[EXAM + "-q002"]["domain"],
                         "Acme Cloud Operations")

    def test_runner_missing_inputs_flag_with_missing_list(self):
        # No domains file and no reviewed rows anywhere: every
        # question is flagged domain_unmapped, the report records
        # the missing list with the exact read error, and the run
        # still exits 0. No domain is invented.
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = self._load("domain-mapping.json")
        self.assertEqual(report["status"], "mapped_with_flags")
        self.assertEqual(report["official_domain_list"], "missing")
        self.assertEqual(report["mapped_count"], 0)
        self.assertEqual(report["unmapped_count"], 2)
        self.assertEqual(report["flagged_count"], 2)
        self.assertFalse(report["promotion_blocker"])
        self.assertIn("official domain list could not be read",
                      report.get("note") or "")
        self.assertTrue(all(row["reason"] == "domain_unmapped"
                            for row in report["unmapped"]))
        site = self._site()
        by_key = {q["question_key"]: q for q in site["questions"]}
        for key in (EXAM + "-q001", EXAM + "-q002"):
            self.assertEqual(by_key[key]["domain"], "Unassigned")
        sidecar = self.ws / "out" / EXAM / "review" / (
            "ready-flags-%s.json" % EXAM)
        self.assertTrue(sidecar.is_file())
        flags = json.loads(sidecar.read_text())
        by_flag = {i["question_key"]: i for i in flags["items"]}
        for key in (EXAM + "-q001", EXAM + "-q002"):
            self.assertIn("domain_unmapped", by_flag[key]["flags"])
            self.assertTrue(by_flag[key]["flag_reason"])


    def test_runner_zero_questions_with_missing_list_is_error(self):
        # CKA run 47709112304: 0 questions, domains file could
        # not be read, report said "mapped". The runner tolerates
        # the mapper exit 2, so the run still exits 0, but the
        # domain-mapping report and the summary must say "error",
        # never "mapped", with the missing input named.
        (self.upstream / "scripts" / "run_pipeline.py").write_text(
            FAKE_PIPELINE_EMPTY, encoding="utf-8")
        result = self._run()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = self._load("domain-mapping.json")
        self.assertEqual(report["status"], "error")
        self.assertEqual(report["official_domain_list"], "missing")
        self.assertEqual(report["question_count"], 0)
        self.assertEqual(report["mapped_count"], 0)
        self.assertIn("official domain list could not be read",
                      report.get("note") or "")
        self.assertIn("0 questions", report.get("note") or "")
        self.assertTrue(report["promotion_blocker"])
        summary = self._load("public-summary.json")
        self.assertEqual(summary["domain_mapping"], "error")
        self.assertEqual(summary["domain_unmapped_count"], 0)


class ZeroQuestionTests(unittest.TestCase):
    """A 0-question run must not report a "mapped" status.

    CKA run 47709112304 reported status "mapped" with
    official_domain_count 0, question_count 0 and mapped_count 0
    while its note said the domains file could not be read.
    "mapped" is vacuous with nothing to map, and it hid the
    missing input. A 0-question run reports status "error" and
    names the missing input explicitly: the list could not be
    read (when it could not), 0 questions, nothing mapped.
    """

    def test_empty_questions_with_missing_list_is_error(self):
        report, out = mapper.apply_mapping(
            [], {}, set(), exam=EXAM, domains_missing=True)
        self.assertEqual(report["status"], "error")
        self.assertEqual(report["question_count"], 0)
        self.assertEqual(report["mapped_count"], 0)
        self.assertEqual(report["unmapped_count"], 0)
        self.assertIn("could not be read", report["reason"])
        self.assertIn("0 questions", report["reason"])
        self.assertIn("nothing mapped", report["reason"])
        self.assertTrue(report["promotion_blocker"])
        self.assertEqual(out, [])

    def test_empty_questions_with_list_present_is_error(self):
        report, out = mapper.apply_mapping(
            [], {}, ALLOWED, exam=EXAM, domains_missing=False)
        self.assertEqual(report["status"], "error")
        self.assertEqual(report["question_count"], 0)
        self.assertEqual(report["mapped_count"], 0)
        self.assertIn("nothing was mapped", report["reason"])
        self.assertTrue(report["promotion_blocker"])
        self.assertEqual(out, [])

    def test_cli_empty_site_file_with_missing_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            questions = base / "site.json"
            questions.write_text(json.dumps({
                "exam": {"exam_code": EXAM, "vendor": "Acme"},
                "questions": [],
            }), encoding="utf-8")
            out = base / "domain-mapping.json"
            result = subprocess.run(
                [sys.executable, str(SCRIPTS / "map_exam_domains.py"),
                 "--questions", str(questions),
                 "--domains", str(base / "no-such-domains.json"),
                 "--out", str(out),
                 "--flag-unmapped"],
                capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "error")
            self.assertEqual(report["official_domain_list"], "missing")
            self.assertEqual(report["question_count"], 0)
            self.assertEqual(report["mapped_count"], 0)
            self.assertIn("official domain list could not be read",
                          report.get("note") or "")
            self.assertIn("0 questions", report.get("note") or "")
            self.assertTrue(report["promotion_blocker"])

    def test_cli_missing_questions_file_with_missing_list(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            out = base / "domain-mapping.json"
            result = subprocess.run(
                [sys.executable, str(SCRIPTS / "map_exam_domains.py"),
                 "--questions", str(base / "no-such-site.json"),
                 "--domains", str(base / "no-such-domains.json"),
                 "--out", str(out),
                 "--flag-unmapped"],
                capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "error")
            self.assertEqual(report["official_domain_list"], "missing")
            self.assertEqual(report["question_count"], 0)
            self.assertEqual(report["mapped_count"], 0)
            self.assertIn("official domain list could not be read",
                          report["reason"])
            self.assertIn("0 questions", report["reason"])
            self.assertIn("nothing mapped", report["reason"])
            self.assertTrue(report["promotion_blocker"])

    def test_cli_missing_questions_file_with_list_present(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            domains = base / "domains.json"
            domains.write_text(json.dumps(DOMAINS), encoding="utf-8")
            out = base / "domain-mapping.json"
            result = subprocess.run(
                [sys.executable, str(SCRIPTS / "map_exam_domains.py"),
                 "--questions", str(base / "no-such-site.json"),
                 "--domains", str(domains),
                 "--out", str(out),
                 "--flag-unmapped"],
                capture_output=True, text=True)
            self.assertEqual(result.returncode, 2)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "error")
            self.assertEqual(report["official_domain_list"], "found")
            self.assertEqual(report["question_count"], 0)
            self.assertEqual(report["mapped_count"], 0)
            self.assertIn("0 questions", report["reason"])
            self.assertIn("nothing mapped", report["reason"])
            self.assertTrue(report["promotion_blocker"])


if __name__ == "__main__":
    unittest.main()
