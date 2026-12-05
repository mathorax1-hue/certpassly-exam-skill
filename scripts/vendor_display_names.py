#!/usr/bin/env python3
"""Shared loader for the vendor display-name map (ORDER-022 Z2).

The map lives in config/vendor_display_names.json and holds the
official brand spelling per vendor_slug, one entry per vendor in
catalog/exam-links.csv, each with its official source URL. Lookup
is by exact slug only. Nothing here title-cases a slug and nothing
guesses a name: a slug with no entry returns None, and the caller
holds the exam with reason vendor_display_name_missing.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

HERE = Path(__file__).resolve().parent
SKILL_ROOT = HERE.parent

VENDOR_DISPLAY_NAME_MISSING = "vendor_display_name_missing"


def default_map_path(skill_root: Path | None = None) -> Path:
    """Path of config/vendor_display_names.json for a skill root."""
    root = Path(skill_root) if skill_root is not None else SKILL_ROOT
    return root / "config" / "vendor_display_names.json"


def load_map(skill_root: Path | None = None,
             map_path: Path | None = None) -> dict:
    """Load the vendors object from the map file.

    A missing file or bad JSON raises a clear error: a broken map
    is a script fault and must fail loudly, never fall back to a
    guessed name.
    """
    path = Path(map_path) if map_path is not None else default_map_path(skill_root)
    if not path.is_file():
        raise FileNotFoundError(
            "vendor display-name map missing: %s" % path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        raise ValueError(
            "vendor display-name map is not valid JSON: %s: %s"
            % (path, exc)) from exc
    vendors = data.get("vendors") if isinstance(data, dict) else None
    if not isinstance(vendors, dict):
        raise ValueError(
            "vendor display-name map has no vendors object: %s" % path)
    return vendors


def display_name_for(slug: str | None, mapping: dict | None) -> str | None:
    """Official display name for an exact slug match, else None.

    The slug is stripped and lowercased first. No fuzzy match, no
    title-casing, no default.
    """
    if mapping is None:
        return None
    key = str(slug or "").strip().lower()
    if not key:
        return None
    entry = mapping.get(key)
    if not isinstance(entry, dict):
        return None
    name = str(entry.get("display_name") or "").strip()
    return name or None


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--slug", required=True,
                    help="Vendor slug to look up.")
    ap.add_argument("--map", type=Path, default=None,
                    help="Map file. Default: config/vendor_display_names.json "
                         "next to this skill tree.")
    ap.add_argument("--skill-root", type=Path, default=None)
    args = ap.parse_args(argv)
    try:
        mapping = load_map(args.skill_root, args.map)
    except (FileNotFoundError, ValueError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    name = display_name_for(args.slug, mapping)
    if name is None:
        print("%s: %s" % (VENDOR_DISPLAY_NAME_MISSING, args.slug))
        return 1
    print(name)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
