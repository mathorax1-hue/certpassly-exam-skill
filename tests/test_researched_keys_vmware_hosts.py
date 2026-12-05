"""Tests for ORDER-016 L1: the vmware/broadcom official hosts entry in
OFFICIAL_VENDOR_HOSTS (patch p049 for the vendor copy, direct edit for
the skill copy).

A researched key is graded researched_official only when every source
is an HTTPS URL on an exact official host of the exam vendor. Before
this change only "microsoft" was listed, so a VMware row whose sources
were all on techdocs.broadcom.com graded researched_unverified. The
vmware entry lists the four official Broadcom hosts from the exam's
official-hosts.json (Phase 2): www.broadcom.com, docs.broadcom.com,
techdocs.broadcom.com and knowledge.broadcom.com.

All fixtures are synthetic; no real exam text or key is used.
"""
from __future__ import annotations

import importlib.util
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor" / "certpassly-exam-pipeline"
sys.path.insert(0, str(ROOT / "scripts"))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


RK_SKILL = _load("researched_keys_skill_l1",
                 ROOT / "scripts" / "researched_keys.py")
RK_VENDOR = _load("researched_keys_vendor_l1",
                  VENDOR / "scripts" / "researched_keys.py")

VMWARE_HOSTS = ("www.broadcom.com", "docs.broadcom.com",
                "techdocs.broadcom.com", "knowledge.broadcom.com")


class VmwareHostsTests(unittest.TestCase):
    def test_vmware_entry_lists_the_four_broadcom_hosts(self):
        for rk in (RK_SKILL, RK_VENDOR):
            self.assertEqual(
                tuple(rk.OFFICIAL_VENDOR_HOSTS.get("vmware") or ()),
                VMWARE_HOSTS)

    def test_vmware_official_hosts_are_official(self):
        for rk in (RK_SKILL, RK_VENDOR):
            for host in VMWARE_HOSTS:
                srcs = [{"url": "https://%s/en-us/x" % host, "quote": "q"}]
                self.assertEqual(rk.researched_status(srcs, "vmware"),
                                 "researched_official", host)

    def test_vmware_vendor_name_is_case_insensitive(self):
        for rk in (RK_SKILL, RK_VENDOR):
            srcs = [{"url": "https://techdocs.broadcom.com/en-us/x",
                     "quote": "q"}]
            self.assertEqual(rk.researched_status(srcs, "VMware"),
                             "researched_official")

    def test_vmware_com_is_not_official(self):
        for rk in (RK_SKILL, RK_VENDOR):
            srcs = [{"url": "https://www.vmware.com/en-us/x", "quote": "q"}]
            self.assertEqual(rk.researched_status(srcs, "vmware"),
                             "researched_unverified")

    def test_spoof_broadcom_hosts_are_unverified(self):
        for rk in (RK_SKILL, RK_VENDOR):
            for host in ("notbroadcom.com", "eviltechdocs.com",
                         "community.broadcom.com"):
                srcs = [{"url": "https://%s/en-us/x" % host, "quote": "q"}]
                self.assertEqual(rk.researched_status(srcs, "vmware"),
                                 "researched_unverified", host)

    def test_http_on_a_vmware_host_is_unverified(self):
        for rk in (RK_SKILL, RK_VENDOR):
            srcs = [{"url": "http://techdocs.broadcom.com/en-us/x",
                     "quote": "q"}]
            self.assertEqual(rk.researched_status(srcs, "vmware"),
                             "researched_unverified")


if __name__ == "__main__":
    unittest.main()
