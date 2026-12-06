#!/usr/bin/env python3
"""Duplicate page check (ORDER-026 P40, FULL-PLAN section 22.15).

Compares the text of vendor, certification and exam pages
(draft.md) and flags pairs above the similarity threshold in
config/page_checks.yaml. Each flagged pair gets a note saying what
each page is for, so the pages keep their own purpose. A flag is a
review item only: it never deletes a page and never blocks a build.
The script only reads the pages and writes one report JSON.

Similarity is the difflib ratio over normalized word tokens, so
two pages with the same words in the same order score near 1.0
and two pages about different subjects score low. The threshold
comes from config; when the config file is missing the default
is 0.70.

Page purpose comes from seo.json "purpose" when present, else
from the page folder name (for example "study-guide" becomes
"study guide page").

Usage:
  python scripts/duplicate_page_check.py --pages <pages dir>
    --out <report.json> [--config <page_checks.yaml>]
Exit code 0 when the check ran. A flag never changes the exit
code. Exit code 2 when the pages dir is missing or unreadable.
"""
from __future__ import annotations

import argparse
import difflib
import json
import re
import sys
from pathlib import Path

DEFAULT_THRESHOLD = 0.70
WORD_RE = re.compile(r"[a-z0-9]+")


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


def load_threshold(config_path: Path | None) -> float:
    path = config_path or default_config_path()
    try:
        config = load_page_checks(path)
        value = config.get("duplicate_page_check", {}).get(
            "similarity_threshold", DEFAULT_THRESHOLD)
        return float(value)
    except (OSError, ValueError, TypeError, AttributeError):
        return DEFAULT_THRESHOLD


def normalize_tokens(text: str) -> list:
    return WORD_RE.findall(text.lower())


def similarity(text_a: str, text_b: str) -> float:
    tokens_a = normalize_tokens(text_a)
    tokens_b = normalize_tokens(text_b)
    if not tokens_a and not tokens_b:
        return 1.0
    if not tokens_a or not tokens_b:
        return 0.0
    return difflib.SequenceMatcher(a=tokens_a, b=tokens_b).ratio()


def page_purpose(page_dir: Path) -> str:
    seo_path = page_dir / "seo.json"
    try:
        seo = json.loads(seo_path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        seo = None
    if isinstance(seo, dict) and seo.get("purpose"):
        return str(seo["purpose"])
    return page_dir.name.replace("-", " ").replace("_", " ") + " page"


def collect_pages(pages_dir: Path) -> list:
    pages = []
    for draft in sorted(pages_dir.rglob("draft.md")):
        page_dir = draft.parent
        try:
            text = draft.read_text(encoding="utf-8")
        except OSError:
            continue
        pages.append({"path": str(draft), "folder": page_dir.name,
                      "purpose": page_purpose(page_dir), "text": text})
    return pages


def run_duplicate_check(pages_dir: Path, threshold: float) -> dict:
    pages = collect_pages(pages_dir)
    flags = []
    pairs_checked = 0
    for i in range(len(pages)):
        for j in range(i + 1, len(pages)):
            pairs_checked += 1
            score = similarity(pages[i]["text"], pages[j]["text"])
            if score >= threshold:
                flags.append({
                    "page_a": pages[i]["path"],
                    "page_b": pages[j]["path"],
                    "score": round(score, 4),
                    "threshold": threshold,
                    "purpose_a": pages[i]["purpose"],
                    "purpose_b": pages[j]["purpose"],
                    "note": ("Both pages are similar (score %.2f), but each "
                             "keeps its own purpose: %s is the %s and %s "
                             "is the %s. Review the pair and keep the pages "
                             "distinct; do not delete either page."
                             % (score, pages[i]["path"], pages[i]["purpose"],
                                pages[j]["path"], pages[j]["purpose"])),
                })
    return {
        "pages_dir": str(pages_dir),
        "pages_checked": len(pages),
        "pairs_checked": pairs_checked,
        "threshold": threshold,
        "flags": flags,
        "deleted": [],
        "blocks_build": False,
    }


def main(argv=None) -> int:
    ap = argparse.ArgumentParser(description="Flag near-duplicate pages.")
    ap.add_argument("--pages", required=True, help="Dir holding page folders with draft.md")
    ap.add_argument("--out", required=True, help="Report JSON to write")
    ap.add_argument("--config", default=None,
                    help="page_checks.yaml (default config/page_checks.yaml)")
    args = ap.parse_args(argv)
    pages_dir = Path(args.pages)
    if not pages_dir.is_dir():
        print("duplicate_page_check: pages dir %s is not a directory"
              % pages_dir, file=sys.stderr)
        return 2
    threshold = load_threshold(Path(args.config) if args.config else None)
    report = run_duplicate_check(pages_dir, threshold)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("duplicate_page_check: %d pages, %d pairs checked, %d flags"
          % (report["pages_checked"], report["pairs_checked"],
             len(report["flags"])))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
