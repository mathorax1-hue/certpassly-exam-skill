#!/usr/bin/env python3
"""Vendor-neutrality audit for the skill tree (ORDER-025 addendum A2 item 1).

A second vendor must build with no VMware-specific code paths. This
script scans the skill tree for hard-coded vendor terms and fails when
one appears where it does not belong:

- scripts/: no vendor term at all. Builder code never hard-codes a
  vendor name, a VMware-only branch, or a VMware host check. Vendor
  data lives in config, and the code looks it up by vendor slug.
- config/: only the two config data files may name a vendor:
  config/official_vendor_hosts.json (the official-hosts config) and
  config/vendor_display_names.json (the vendor display-name lookup,
  keyed by slug). Any other config file naming a vendor is a failure.
- tests/ and docs/: reported only, never a failure. Test fixtures
  legitimately use the pilot (VMware) as example data, and
  docs/ENGINEERING-HISTORY.md records past pilot work. A grep for the
  vendor terms across the tree returns only config data and test
  fixtures after the fix.

Terms (case-insensitive): VMware, Broadcom, VCP, vSphere, vCenter,
ESXi. VCP and ESXi match on word boundaries only, so a word that
merely contains those letters is not flagged.

CLI: --root <skill root> --report <report json>. Exit 0 when scripts/
is clean and config/ names a vendor only in the two allowlisted
files; exit 1 on a violation; exit 2 on a real error.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

TERMS = [
    ("vmware", re.compile(r"vmware", re.IGNORECASE)),
    ("broadcom", re.compile(r"broadcom", re.IGNORECASE)),
    ("vcp", re.compile(r"\bvcp\b", re.IGNORECASE)),
    ("vsphere", re.compile(r"vsphere", re.IGNORECASE)),
    ("vcenter", re.compile(r"vcenter", re.IGNORECASE)),
    ("esxi", re.compile(r"\besxi\b", re.IGNORECASE)),
]

# Config files that may name a vendor (config data, not code paths).
CONFIG_ALLOWLIST = {
    "config/official_vendor_hosts.json",
    "config/vendor_display_names.json",
}

# Directories scanned, relative to the skill root.
SCAN_DIRS = ("scripts", "config", "tests", "docs")

# File suffixes skipped (generated or binary).
SKIP_SUFFIXES = {".pyc"}
SKIP_DIRS = {"__pycache__", ".git", ".venv", ".pytest_cache", ".ruff_cache"}

# This script itself names the terms it searches for; it is the audit
# tool, not a vendor-specific code path, so it is skipped.
SELF_FILE = "scripts/check_vendor_neutral.py"


def _find_terms(text: str) -> list[str]:
    found = []
    for name, pattern in TERMS:
        if pattern.search(text):
            found.append(name)
    return found


def audit(root: Path) -> dict:
    """Scan the tree. Returns the audit report dict."""
    violations: list[dict] = []
    info: list[dict] = []
    scanned = 0
    for dirname in SCAN_DIRS:
        top = root / dirname
        if not top.is_dir():
            continue
        for path in sorted(top.rglob("*")):
            if not path.is_file():
                continue
            if path.suffix in SKIP_SUFFIXES:
                continue
            if any(part in SKIP_DIRS for part in path.parts):
                continue
            rel = str(path.relative_to(root))
            if rel == SELF_FILE:
                continue
            try:
                text = path.read_text(encoding="utf-8", errors="strict")
            except (OSError, UnicodeDecodeError):
                continue
            scanned += 1
            terms = _find_terms(text)
            if not terms:
                continue
            entry = {"file": rel, "terms": sorted(terms)}
            if dirname == "scripts":
                # No vendor term in builder code, ever.
                violations.append(
                    {**entry, "reason": "vendor term in builder code"})
            elif dirname == "config":
                if rel not in CONFIG_ALLOWLIST:
                    violations.append(
                        {**entry,
                         "reason": "vendor term in config outside the "
                         "official-hosts and display-name data files"})
                else:
                    info.append({**entry, "reason": "config data"})
            else:
                # tests/ and docs/: fixtures and pilot history.
                info.append(
                    {**entry,
                     "reason": "test fixture or pilot history"})
    return {
        "scanned_files": scanned,
        "violations": violations,
        "info": info,
        "violation_count": len(violations),
        "status": "failed" if violations else "passed",
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(
        description="Vendor-neutrality audit: no hard-coded vendor "
        "terms in builder code.")
    ap.add_argument("--root", type=Path, default=None,
                    help="Skill root (default: parent of this script's dir).")
    ap.add_argument("--report", type=Path, default=None,
                    help="Write the audit report JSON here.")
    args = ap.parse_args(argv)
    root = args.root or Path(__file__).resolve().parent.parent
    if not (root / "scripts").is_dir():
        print("vendor_neutral: no scripts/ under %s" % root, file=sys.stderr)
        return 2
    report = audit(root)
    if args.report:
        args.report.parent.mkdir(parents=True, exist_ok=True)
        args.report.write_text(json.dumps(report, indent=2),
                               encoding="utf-8")
    if report["violations"]:
        print("vendor_neutral: FAILED (%d violations, %d files scanned)"
              % (report["violation_count"], report["scanned_files"]))
        for v in report["violations"]:
            print("  %s: %s (%s)"
                  % (v["file"], ", ".join(v["terms"]), v["reason"]))
        return 1
    print("vendor_neutral: passed (%d files scanned, %d config/test/docs "
          "mentions, 0 in builder code)"
          % (report["scanned_files"], len(report["info"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
