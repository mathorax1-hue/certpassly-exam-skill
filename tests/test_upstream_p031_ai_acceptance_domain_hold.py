"""Tests for ORDER-008 Phase B patch p031 (skill 0.2.52).

p031: AI acceptance cleared every hold, including the domain hold, so
an AI-accepted item exported with domain Unassigned on a real-domain
run. On the 0.2.52 tree before this patch, the 4A0-AI1 real-domain
re-emit exported 5 (the AI items) with domain Unassigned, against
p016 ("never write domain Unassigned into the site file"). The retry
path (_adopt_recovered) and the owner-correction path
(only_ocr_or_coverage_reasons) already keep the domain hold; the AI
path is now the same. _ai_acceptance_hold returns the domain hold
when the question's domain is still Unassigned and None otherwise.
The AI record still says accepted: the read was accepted, only the
domain gate still blocks export.

All fixtures here are synthetic; no real exam text is used. Skipped
unless a patched upstream checkout is available (CERTPASSLY_UPSTREAM
or skill/vendor/certpassly-exam-pipeline).
"""
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "build_technical_export.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "build_technical_export.py").is_file():
        return vend
    return None


UP = _upstream_dir()


def _load(name):
    if UP is None:
        return None
    sys.path.insert(0, str(UP / "scripts"))
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        name, UP / "scripts" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


BTE = _load("build_technical_export") if UP is not None else None


@unittest.skipUnless(BTE is not None, "no upstream checkout")
class AiAcceptanceDomainHoldTests(unittest.TestCase):
    def test_unassigned_domain_keeps_domain_hold(self):
        q = {"question_key": "q001", "domain": "Unassigned"}
        hold = {"question_key": "q001",
                "reason": "OCR words below 90: TEST fixture word (50.0)"}
        out = BTE._ai_acceptance_hold(q, hold)
        self.assertIsNotNone(out)
        self.assertEqual(out["reason"], "domain_unmapped")
        self.assertEqual(out["recovered_from"],
                         "OCR words below 90: TEST fixture word (50.0)")
        self.assertEqual(out["question_key"], "q001")
        # The input hold is not mutated.
        self.assertEqual(hold["reason"],
                         "OCR words below 90: TEST fixture word (50.0)")

    def test_mapped_domain_clears_hold(self):
        q = {"question_key": "q001", "domain": "TEST-FIXTURE-DOMAIN"}
        hold = {"question_key": "q001",
                "reason": "OCR words below 90: TEST fixture word (50.0)"}
        self.assertIsNone(BTE._ai_acceptance_hold(q, hold))
        # A question with no domain key at all is not Unassigned either.
        self.assertIsNone(BTE._ai_acceptance_hold({"question_key": "q001"}, hold))

    def test_unassigned_domain_without_hold_still_held(self):
        q = {"question_key": "q001", "domain": "Unassigned"}
        out = BTE._ai_acceptance_hold(q, None)
        self.assertIsNotNone(out)
        self.assertEqual(out["reason"], "domain_unmapped")
        self.assertNotIn("recovered_from", out)


if __name__ == "__main__":
    unittest.main()
