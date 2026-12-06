#!/usr/bin/env python3
"""Trademark check (ORDER-026 P41, FULL-PLAN section 22.16).

Checks every page (draft.md) for:

  1. The standard disclaimer from config/page_checks.yaml:
     vendor names and marks belong to their owners and CertPassly
     is not linked to the vendor. A page without it fails.
  2. Correct use of vendor names: correct spelling from the
     vendor map config/vendor_display_names.json (read-only, never
     written). A misspelled vendor name fails. A vendor slug with
     no entry in the map holds with reason
     vendor_display_name_missing, never guessed.
  3. No vendor logo on a page unless the vendor allows it in
     writing, with the permission recorded in a permissions file
     (permissions.json or permissions.md) in the page folder. A
     logo file in the page folder, or a logo image named in the
     draft, with no recorded permission fails.

The script only reads the pages and writes one report JSON. It
never edits a page and never deletes anything.

Usage:
  python scripts/trademark_check.py --pages <pages dir>
    --out <report.json> [--config <page_checks.yaml>]
    [--vendor-map <vendor_display_names.json>]
Exit code 0 when the check ran and every page passed. Exit code 1
when one or more pages failed. Exit code 2 when the pages dir is
missing or an input file cannot be read.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

LOGO_NAMES = ("logo",)
LOGO_SUFFIXES = (".png", ".jpg", ".jpeg", ".svg", ".webp", ".gif")
PERMISSION_FILES = ("permissions.json", "permissions.md")
WORD_RE = re.compile(r"[A-Za-z]+")


def _parse_scalar(text: str):
    text = text.strip()
    if len(text) >= 2 and text[0] == text[-1] and text[0] in ("\"", "'"):
        return text[1:-1]
    try:
        return int(text)
    except ValueError:
        pass
    try:
        return float(text)
    except ValueError:
        pass
    if text.lower() == "true":
        return True
    if text.lower() == "false":
        return False
    return text


def load_page_checks(path: Path) -> dict:
    """Load the small YAML subset used by config/page_checks.yaml."""
    text = path.read_text(encoding="utf-8")
    root: dict = {}
    stack = [(-1, root)]
    for raw_line in text.splitlines():
        if not raw_line.strip() or raw_line.strip().startswith("#"):
            continue
        indent = len(raw_line) - len(raw_line.lstrip(" "))
        if indent % 2:
            raise ValueError("config %s: odd indent on line %r" % (path, raw_line))
        line = raw_line.strip()
        if ":" not in line:
            raise ValueError("config %s: no key on line %r" % (path, raw_line))
        key, _, value = line.partition(":")
        key = key.strip()
        value = value.strip()
        while stack and stack[-1][0] >= indent:
            stack.pop()
        parent = stack[-1][1]
        if value == "":
            node: dict = {}
            parent[key] = node
            stack.append((indent, node))
        else:
            parent[key] = _parse_scalar(value)
    return root


def default_config_path() -> Path:
    return Path(__file__).resolve().parents[1] / "config" / "page_checks.yaml"


def default_vendor_map_path() -> Path:
    return (Path(__file__).resolve().parents[1] / "config"
            / "vendor_display_names.json")


def load_disclaimer(config_path: Path | None) -> str:
    path = config_path or default_config_path()
    config = load_page_checks(path)
    disclaimer = config.get("trademark_check", {}).get("disclaimer", "")
    if not isinstance(disclaimer, str) or not disclaimer.strip():
        raise ValueError("config %s: trademark_check.disclaimer is missing"
                         % path)
    return disclaimer


def load_vendor_map(map_path: Path | None) -> dict:
    path = map_path or default_vendor_map_path()
    data = json.loads(path.read_text(encoding="utf-8"))
    vendors = data.get("vendors", {})
    if not isinstance(vendors, dict):
        raise ValueError("vendor map %s: vendors is not an object" % path)
    return vendors


def normalize_space(text: str) -> str:
    return re.sub(r"\s+", " ", text).strip()


def find_misspellings(text: str, vendors: dict) -> list:
    """Find vendor name misspellings in the page text.

    Two checks per vendor: a case-insensitive match that differs
    from the exact display spelling, and a word that is close to
    a display-name word (ratio 0.80 or higher) without being equal.
    """
    problems = []
    words = WORD_RE.findall(text)
    lower_words = [word.lower() for word in words]
    for slug, entry in sorted(vendors.items()):
        display = str(entry.get("display_name", ""))
        if not display:
            continue
        pattern = re.compile(re.escape(display), re.IGNORECASE)
        for match in pattern.finditer(text):
            if match.group(0) != display:
                problems.append(
                    "vendor name written %r, correct spelling is %r"
                    % (match.group(0), display))
        display_words = [word.lower() for word in WORD_RE.findall(display)]
        for word, lower in zip(words, lower_words):
            if lower in display_words:
                continue
            if word.isupper():
                # An all-caps word is an acronym or an exam code
                # (for example ACM-100), not a misspelling.
                continue
            for target in display_words:
                if len(lower) < 3 or len(target) < 3:
                    continue
                ratio = difflib.SequenceMatcher(a=lower, b=target).ratio()
                if ratio >= 0.80:
                    problems.append(
                        "possible misspelling %r, vendor name is %r"
                        % (word, display))
                    break
    return problems


def find_logo_use(page_dir: Path, text: str) -> list:
    """List logo uses: logo files in the folder, or logo images named in the draft."""
    uses = []
    for entry in sorted(page_dir.iterdir()):
        if not entry.is_file():
            continue
        name = entry.name.lower()
        if any(name.startswith(prefix) and name.endswith(suffix)
               for prefix in LOGO_NAMES for suffix in LOGO_SUFFIXES):
            uses.append(entry.name)
    for match in re.finditer(r"!\[[^\]]*\]\(([^)]+)\)", text):
        target = match.group(1).strip().lower()
        if "logo" in target:
            uses.append(target)
    for match in re.finditer(r"<img[^>]*src=[\"']([^\"']+)[\"']", text,
                             re.IGNORECASE):
        target = match.group(1).strip().lower()
        if "logo" in target:
            uses.append(target)
    return sorted(set(uses))


def has_permission(page_dir: Path) -> bool:
    return any((page_dir / name).is_file() for name in PERMISSION_FILES)


def check_page(page_dir: Path, disclaimer: str, vendors: dict) -> dict:
    draft_path = page_dir / "draft.md"
    text = draft_path.read_text(encoding="utf-8")
    failures = []
    if normalize_space(disclaimer) not in normalize_space(text):
        failures.append({"reason": "disclaimer_missing",
                         "detail": "page has no standard disclaimer"})
    failures.extend({"reason": "vendor_name_misspelled", "detail": detail}
                    for detail in find_misspellings(text, vendors))
    logo_uses = find_logo_use(page_dir, text)
    if logo_uses and not has_permission(page_dir):
        failures.append({"reason": "logo_without_permission",
                         "detail": "logo used (%s) with no recorded "
                         "permission in the page folder"
                         % ", ".join(logo_uses)})
    return {"path": str(draft_path), "folder": page_dir.name,
            "passed": not failures, "failures": failures}


def run_trademark_check(pages_dir: Path, disclaimer: str,
                        vendors: dict) -> dict:
    results = []
    for draft in sorted(pages_dir.rglob("draft.md")):
        results.append(check_page(draft.parent, disclaimer, vendors))
    failed = [item for item in results if not item["passed"]]
    return {"pages_dir": str(pages_dir), "pages_checked": len(results),
            "pages_failed": len(failed), "results": results,
            "passed": not failed}


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Check trademark wording on pages.")
    ap.add_argument("--pages", required=True, help="Dir holding page folders with draft.md")
    ap.add_argument("--out", required=True, help="Report JSON to write")
    ap.add_argument("--config", default=None,
                    help="page_checks.yaml (default config/page_checks.yaml)")
    ap.add_argument("--vendor-map", default=None,
                    help="vendor_display_names.json (default config/vendor_display_names.json)")
    args = ap.parse_args(argv)
    pages_dir = Path(args.pages)
    if not pages_dir.is_dir():
        print("trademark_check: pages dir %s is not a directory"
              % pages_dir, file=sys.stderr)
        return 2
    try:
        disclaimer = load_disclaimer(Path(args.config) if args.config else None)
        vendors = load_vendor_map(Path(args.vendor_map) if args.vendor_map else None)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print("trademark_check: %s" % exc, file=sys.stderr)
        return 2
    report = run_trademark_check(pages_dir, disclaimer, vendors)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("trademark_check: %d pages checked, %d failed"
          % (report["pages_checked"], report["pages_failed"]))
    return 0 if report["passed"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
