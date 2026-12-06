"""Tests for ORDER-029 item 9: the Track B official hosts entries in
config/official_vendor_hosts.json (aws, cncf, fortinet, isaca, isc2,
linux-foundation, salesforce).

A researched key is graded researched_official only when every source
is an HTTPS URL on an exact official host of the exam vendor. Before
this change only "microsoft" and "vmware" were listed, so a Track B
row whose sources were all on docs.aws.amazon.com, isc2.org,
help.salesforce.com, docs.fortinet.com, isaca.org, cncf.io or
kubernetes.io graded researched_unverified.

Only the skill copy (scripts/researched_keys.py) reads this config.
The vendor copy (vendor/certpassly-exam-pipeline/scripts/
researched_keys.py) still hard-codes its hosts, as it did for vmware
under ORDER-016 L1 (patch p049); it needs a matching upstream patch
before the vendor pipeline grades these vendors the same way. This
test therefore checks the skill copy only, and says so, instead of
asserting a vendor copy that this config-only item does not change.

The linux-foundation entry covers the CKA exam, whose catalog vendor
is linux-foundation, not cncf. Its hosts are the Linux Foundation
official domains (linuxfoundation.org, training.linuxfoundation.org)
plus cncf.io and kubernetes.io, the official CNCF and Kubernetes
documentation hosts.

All fixtures are synthetic; no real exam text or key is used.
"""
from __future__ import annotations

import importlib.util
import sys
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


RK_SKILL = _load("researched_keys_skill_trackb",
                 ROOT / "scripts" / "researched_keys.py")

EXPECTED_HOSTS = {
    "aws": ("aws.amazon.com", "docs.aws.amazon.com"),
    "cncf": ("cncf.io", "www.cncf.io", "kubernetes.io",
             "www.kubernetes.io"),
    "fortinet": ("fortinet.com", "www.fortinet.com",
                 "docs.fortinet.com"),
    "isaca": ("isaca.org", "www.isaca.org"),
    "isc2": ("isc2.org", "www.isc2.org"),
    "linux-foundation": ("linuxfoundation.org",
                         "www.linuxfoundation.org",
                         "training.linuxfoundation.org",
                         "cncf.io", "www.cncf.io",
                         "kubernetes.io", "www.kubernetes.io"),
    "salesforce": ("salesforce.com", "www.salesforce.com",
                   "help.salesforce.com", "developer.salesforce.com",
                   "trailhead.salesforce.com",
                   "resources.docs.salesforce.com"),
}

# Lookalike or non-official hosts, one per vendor. None of these is
# an exact official host, so each must stay researched_unverified.
LOOKALIKE_HOSTS = {
    "aws": ("notaws.com", "evilamazon.com", "repost.aws.amazon.com",
            "community.aws.amazon.com"),
    "cncf": ("notcncf.com", "cncf.io.evil.com", "kubernetes.io.evil.com"),
    "fortinet": ("notfortinet.com", "blog.fortinet.com",
                 "support.fortinet.com"),
    "isaca": ("notisaca.com", "support.isaca.org"),
    "isc2": ("notisc2.com", "isc2.org.evil.com"),
    "linux-foundation": ("notlinuxfoundation.org",
                         "training.linuxfoundation.org.evil.com"),
    "salesforce": ("notsalesforce.com", "community.salesforce.com",
                   "trailblazers.salesforce.com"),
}


class TrackBHostsTests(unittest.TestCase):
    def test_config_lists_all_seven_new_vendors(self):
        for vendor, hosts in EXPECTED_HOSTS.items():
            with self.subTest(vendor=vendor):
                self.assertEqual(
                    tuple(RK_SKILL.OFFICIAL_VENDOR_HOSTS.get(vendor) or ()),
                    hosts)

    def test_each_official_host_grades_official(self):
        for vendor, hosts in EXPECTED_HOSTS.items():
            for host in hosts:
                with self.subTest(vendor=vendor, host=host):
                    srcs = [{"url": "https://%s/en-us/x" % host,
                             "quote": "q"}]
                    self.assertEqual(
                        RK_SKILL.researched_status(srcs, vendor),
                        "researched_official")

    def test_vendor_name_is_case_insensitive(self):
        for vendor, hosts in EXPECTED_HOSTS.items():
            with self.subTest(vendor=vendor):
                srcs = [{"url": "https://%s/en-us/x" % hosts[0],
                         "quote": "q"}]
                self.assertEqual(
                    RK_SKILL.researched_status(srcs, vendor.upper()),
                    "researched_official")

    def test_lookalike_hosts_are_unverified(self):
        for vendor, hosts in LOOKALIKE_HOSTS.items():
            for host in hosts:
                with self.subTest(vendor=vendor, host=host):
                    srcs = [{"url": "https://%s/en-us/x" % host,
                             "quote": "q"}]
                    self.assertEqual(
                        RK_SKILL.researched_status(srcs, vendor),
                        "researched_unverified")

    def test_http_on_an_official_host_is_unverified(self):
        for vendor, hosts in EXPECTED_HOSTS.items():
            with self.subTest(vendor=vendor):
                srcs = [{"url": "http://%s/en-us/x" % hosts[0],
                         "quote": "q"}]
                self.assertEqual(
                    RK_SKILL.researched_status(srcs, vendor),
                    "researched_unverified")

    def test_existing_vendors_are_unchanged(self):
        self.assertEqual(
            tuple(RK_SKILL.OFFICIAL_VENDOR_HOSTS.get("microsoft") or ()),
            ("learn.microsoft.com", "azure.microsoft.com"))
        self.assertEqual(
            tuple(RK_SKILL.OFFICIAL_VENDOR_HOSTS.get("vmware") or ()),
            ("www.broadcom.com", "docs.broadcom.com",
             "techdocs.broadcom.com", "knowledge.broadcom.com"))


if __name__ == "__main__":
    unittest.main()
