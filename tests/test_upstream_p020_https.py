"""Tests for the ORDER-009 Phase A item 7 amendment to patch p020.

The vendor copy of researched_keys.py (patched by p020, the copy the
runtime uses) must require scheme https in researched_status(), the
same _scheme() check the skill copy has. A plain http:// URL on an
official host must return researched_unverified, while the https://
form returns researched_official. A URL with no scheme is not
official either.

All fixtures here are synthetic example URLs; no real exam text is
used. Skipped unless a patched upstream checkout is available
(CERTPASSLY_UPSTREAM or skill/vendor/certpassly-exam-pipeline).
"""
import importlib.util
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "researched_keys.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "researched_keys.py").is_file():
        return vend
    return None


def _load():
    up = _upstream_dir()
    if up is None:
        return None
    sys.path.insert(0, str(up / "scripts"))
    spec = importlib.util.spec_from_file_location(
        "vendor_researched_keys", up / "scripts" / "researched_keys.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["vendor_researched_keys"] = mod
    spec.loader.exec_module(mod)
    return mod


RK = _load()


@unittest.skipUnless(RK is not None, "no upstream checkout")
class VendorHttpsOnlyTests(unittest.TestCase):
    """p020 amended: the vendor copy requires https in researched_status."""

    def test_http_on_official_host_is_unverified(self):
        for host in ("learn.microsoft.com", "azure.microsoft.com"):
            srcs = [{"url": "http://%s/en-us/example" % host, "quote": "q"}]
            self.assertEqual(
                RK.researched_status(srcs, "Microsoft"),
                "researched_unverified", host)

    def test_https_on_official_host_is_official(self):
        for host in ("learn.microsoft.com", "azure.microsoft.com"):
            srcs = [{"url": "https://%s/en-us/example" % host, "quote": "q"}]
            self.assertEqual(
                RK.researched_status(srcs, "Microsoft"),
                "researched_official", host)

    def test_url_without_scheme_is_unverified(self):
        srcs = [{"url": "learn.microsoft.com/en-us/example", "quote": "q"}]
        self.assertEqual(
            RK.researched_status(srcs, "Microsoft"), "researched_unverified")

    def test_one_http_source_makes_the_row_unverified(self):
        srcs = [
            {"url": "https://learn.microsoft.com/en-us/example", "quote": "q"},
            {"url": "http://azure.microsoft.com/en-us/example", "quote": "q"},
        ]
        self.assertEqual(
            RK.researched_status(srcs, "Microsoft"), "researched_unverified")

    def test_https_spoof_host_stays_unverified(self):
        srcs = [{"url": "https://notmicrosoft.com/en-us/example", "quote": "q"}]
        self.assertEqual(
            RK.researched_status(srcs, "Microsoft"), "researched_unverified")


if __name__ == "__main__":
    unittest.main()
