"""ORDER-020 W3: the public summary lists every held item in one place.

A held_out_of_scope item (a reviewed domain-mapping row with
held_out_of_scope and the guide citation) is reported as
held_out_of_scope in held_items, never as domain_unmapped, so
domain_mapping reads "mapped" when every exported question is
mapped. A held_source_image item from the validate gate is listed
with stage validate_site (covered end to end in
test_run_three_phase_source_holds.py).

All fixtures are synthetic; no real exam text, keys or images.
"""
from __future__ import annotations

import json
import os
import shutil
import subprocess
import sys
import tempfile
import textwrap
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL = HERE.parent
RUN_THREE_PHASE = SKILL / "scripts" / "run_three_phase.py"
VENDOR = SKILL / "vendor" / "certpassly-exam-pipeline"

CITATION = ("task statement 2.2 is excluded by the current guide "
            "(guide PDF sha256 c42e7a55096ef6035de87e51dd915c0ae4b2f31f2d5c"
            "4d6ab2f4e8b78becd329)")

_FAKE_PIPELINE = textwrap.dedent('''
    import json, sys
    from pathlib import Path

    argv = sys.argv[1:]
    root = Path(argv[argv.index("--root") + 1])
    exam = argv[argv.index("--exam") + 1]
    out = root / "out" / exam
    (out / "export").mkdir(parents=True, exist_ok=True)

    def question(qid, stem):
        return {
            "question_key": qid, "version": 1, "type": "single_choice",
            "domain": "One Domain",
            "learner": {
                "stem": [{"type": "paragraph", "content": [{"text": stem}]}],
                "choices": [
                    [{"type": "paragraph", "content": [{"text": "First option"}]}],
                    [{"type": "paragraph", "content": [{"text": "Second option"}]}],
                ],
            },
            "answer": {"answer_key": [0], "status": "owner_key",
                       "scoring_excluded": False, "reviewer_needed": False},
            "difficulty": "easy",
        }

    site = {"exam": {"vendor": "Test", "certification": exam,
                     "exam_code": exam, "name": exam, "question_count": 2},
            "questions": [
                question("TEST-HI-q001", "A good text question one."),
                question("TEST-HI-q002", "A good text question two."),
            ]}
    (out / (exam + ".site-format.v2.json")).write_text(json.dumps(site), encoding="utf-8")
    (out / 'validate-site.json').write_text(json.dumps({
        'exam': exam, 'pass': True, 'questions': len(site['questions']),
        'failures': [], 'held': [], 'import_ready': None}), encoding='utf-8')
    cannot = [{"question_key": "TEST-HI-q003",
               "reason": "held_out_of_scope; " + %r,
               "ocr_confidence": None}]
    (out / "export" / "cannot-convert.json").write_text(json.dumps(cannot), encoding="utf-8")
    index = {"questions": [{"id": "TEST-HI-q001"}, {"id": "TEST-HI-q002"}]}
    (out / "questions-index.json").write_text(json.dumps(index), encoding="utf-8")
''' % CITATION)


class PublicSummaryHeldItemsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="w3-"))
        self.ws = self.tmp / "ws"
        self.ws.mkdir()
        self.upstream = self.tmp / "upstream"
        (self.upstream / "scripts").mkdir(parents=True)
        (self.upstream / "scripts" / "run_pipeline.py").write_text(
            _FAKE_PIPELINE, encoding="utf-8")
        cfg = self.upstream / "config"
        cfg.mkdir()
        shutil.copy2(VENDOR / "config" / "pipeline.example.yaml",
                     cfg / "pipeline.example.yaml")
        (self.ws / "domains.json").write_text(
            json.dumps({"domains": [{"name": "One Domain"}]}),
            encoding="utf-8")
        review = self.ws / "review"
        review.mkdir()
        (review / "domain-mapping.json").write_text(
            json.dumps([
                {"question_key": "TEST-HI-q001", "domain": "One Domain"},
                {"question_key": "TEST-HI-q002", "domain": "One Domain"},
                {"question_key": "TEST-HI-q003",
                 "status": "held_out_of_scope", "citation": CITATION},
            ]), encoding="utf-8")

    def tearDown(self):
        shutil.rmtree(self.tmp, ignore_errors=True)

    def test_held_out_of_scope_is_not_domain_unmapped(self):
        env = dict(os.environ)
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        result = subprocess.run(
            [sys.executable, str(RUN_THREE_PHASE), "--exam", "TEST-HI",
             "--workspace", str(self.ws), "--upstream", str(self.upstream)],
            capture_output=True, text=True, env=env, cwd=str(SKILL),
            timeout=300)
        out = self.ws / "out" / "TEST-HI"
        summary = json.loads(
            (out / "phase-reports" / "public-summary.json").read_text(
                encoding="utf-8"))
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(summary["run_status"], "ok")
        self.assertEqual(summary["domain_mapping"], "mapped")
        self.assertEqual(summary["domain_unmapped_count"], 0)
        self.assertEqual(summary["held_out_of_scope_count"], 1)
        # Step 6: ORDER-027 t436u overrules the t52u reading this
        # test first encoded. An out-of-scope item is verified,
        # so it goes to ready with a flag (out_of_scope), not
        # held: the audit names 2V0-21.23 q022 and q077 as the
        # pilot examples. The intersection's out-of-scope
        # carve-out keeps it flagged; only unverified export-held
        # items (CPQ q029, AP-204 q022) return to held. The held
        # list is empty; the flag lives in flagged_items. The
        # sidecar check below still proves the ready set flags it.
        # t160 union with t134 reporting: export-held flagged
        # items are counted in flagged_total_count, flagged_count
        # counts shipped flagged only. q003 is out of scope and
        # not in the site file, so held 0 by the t436u carve-out,
        # shipped flagged 0, total flagged 1.
        self.assertEqual(summary["held_count"], 0)
        self.assertEqual(summary["held_items"], [])
        self.assertEqual(summary["flagged_count"], 0)
        self.assertEqual(summary["flagged_shipped_count"], 0)
        self.assertEqual(summary["flagged_total_count"], 1)
        self.assertEqual(summary["flagged_items"], [
            {"id": "TEST-HI-q003",
             "flags": ["out_of_scope"],
             "flag": "out_of_scope",
             "reason": "Topic is excluded by the current official "
                       "guide. The question is verified, but it is "
                       "outside the current guide, so a reviewer must "
                       "confirm it belongs in the ready set.",
             # C4 fallback: only the PDF supports it, so the floor
             # is 30, never 50 (no independent check verifies it).
             "confidence_pct": 30,
             "confidence_source": "fallback",
             "stage": "export",
             "fix_hint": "Exam ruling: out of scope; stays held, never public"},
        ])
        sidecar = json.loads(
            (out / "review" / "ready-flags-TEST-HI.json").read_text(
                encoding="utf-8"))
        sidecar_items = sidecar.get("items") or []
        q003 = [e for e in sidecar_items
                if e.get("question_key") == "TEST-HI-q003"]
        self.assertEqual(len(q003), 1)
        self.assertIn("out_of_scope", q003[0].get("flags") or [])
        domain = json.loads(
            (out / "phase-reports" / "domain-mapping.json").read_text(
                encoding="utf-8"))
        self.assertEqual(domain["status"], "mapped")
        self.assertEqual(domain["unmapped_count"], 0)
        self.assertEqual(domain["held_out_of_scope"], [
            {"question_key": "TEST-HI-q003", "citation": CITATION},
        ])


if __name__ == "__main__":
    unittest.main()
