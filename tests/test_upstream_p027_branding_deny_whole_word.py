"""Tests for upstream patch v1.3.1-p027-branding-deny-whole-word.

compile_deny matched brand terms as bare substrings, so it stripped real
stem text: the denylist term "dumps" matched inside "Dumpster diving",
and the stem line was removed as branding. Brand terms now match as whole
words only, the same guards site_settings._rx uses; contact patterns keep
their own regexes. All fixtures here are synthetic; no real exam text is
used.

Skipped unless a patched upstream checkout is available (CERTPASSLY_UPSTREAM
or skill/vendor/certpassly-exam-pipeline).
"""
import importlib.util
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "fidelity.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "fidelity.py").is_file():
        return vend
    return None


def _load(name):
    up = _upstream_dir()
    if up is None:
        return None
    os.environ["CERTPASSLY_SKILL_ROOT"] = str(up)
    sys.path.insert(0, str(up / "scripts"))
    spec = importlib.util.spec_from_file_location(name, up / "scripts" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


UP = _upstream_dir()
EXTRACT = _load("extract_owner_pdf") if UP is not None else None

S = {"brand_denylist": ["dumps", "exam dumps", "braindumps"],
     "policy": {"contact_patterns": {
         "email": r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}"}}}


class BrandingDenyTests(unittest.TestCase):
    def setUp(self):
        if EXTRACT is None:
            self.skipTest("no upstream checkout")
        self.deny = EXTRACT.compile_deny(S)

    def test_brand_term_inside_a_word_does_not_match(self):
        self.assertIsNone(self.deny.search("Dumpster diving is a technique"))
        self.assertIsNone(self.deny.search("a dumpster behind the building"))

    def test_brand_term_as_a_whole_word_matches(self):
        self.assertIsNotNone(self.deny.search("These dumps are illegal"))
        self.assertIsNotNone(self.deny.search("DUMPS for sale"))
        self.assertIsNotNone(self.deny.search("buying exam dumps."))
        self.assertIsNotNone(self.deny.search("free braindumps here"))

    def test_contact_patterns_still_match(self):
        self.assertIsNotNone(self.deny.search("contact me at a@example.com"))
        self.assertIsNone(self.deny.search("no contact here"))


if __name__ == "__main__":
    unittest.main()
