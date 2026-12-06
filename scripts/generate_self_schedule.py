#!/usr/bin/env python3
"""P26 self-schedule generator (ORDER-026, FULL-PLAN 21.16).

Renders docs/SELF-SCHEDULE.md from the rules config
(config/worker_rules/ and config/supervisor_rules/) plus a template
(config/self_schedule_template.md), so the doc always reflects the
current rules.

Usage:
  python scripts/generate_self_schedule.py
  python scripts/generate_self_schedule.py --out docs/SELF-SCHEDULE.md
  python scripts/generate_self_schedule.py --root <repo root>

Standard library only. No network.
"""

from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def read_rules_version(root: Path) -> int:
    path = root / "config" / "rules_version.json"
    if not path.is_file():
        return 1
    data = json.loads(path.read_text(encoding="utf-8"))
    return int(data.get("version", 1))


def collect_rules(root: Path) -> list[tuple[str, str]]:
    """Return (rule id, title) pairs from the rules config, sorted."""
    found: list[tuple[str, str]] = []
    for folder in ("config/worker_rules", "config/supervisor_rules"):
        folder_path = root / folder
        if not folder_path.is_dir():
            continue
        for item in sorted(folder_path.iterdir()):
            if item.suffix != ".md":
                continue
            text = item.read_text(encoding="utf-8")
            rule_id = ""
            title = item.stem
            for line in text.splitlines():
                match = re.match(r"#\s+([A-Z]+-[A-Z]+-\d+)\s*[-:]\s*(.*)",
                                 line)
                if match:
                    rule_id = match.group(1)
                    title = match.group(2).strip() or item.stem
                    break
                match = re.match(r"#\s+(.*)", line)
                if match and not rule_id:
                    title = match.group(1).strip()
            found.append((rule_id or item.stem, title))
    found.sort()
    return found


def render(root: Path) -> str:
    template_path = root / "config" / "self_schedule_template.md"
    if not template_path.is_file():
        raise FileNotFoundError(f"missing template: {template_path}")
    template = template_path.read_text(encoding="utf-8")
    version = read_rules_version(root)
    rules = collect_rules(root)
    rules_text = "\n".join(f"- {rule_id}: {title}" for rule_id, title in rules)
    return (template
            .replace("{{RULES_VERSION}}", str(version))
            .replace("{{RULES_LIST}}", rules_text))


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--root", type=Path, default=ROOT)
    ap.add_argument("--out", type=Path, default=None,
                    help="output path (default: <root>/docs/SELF-SCHEDULE.md)")
    args = ap.parse_args(argv)
    out = args.out or (args.root / "docs" / "SELF-SCHEDULE.md")
    try:
        text = render(args.root)
    except (OSError, ValueError) as exc:
        print(f"ERROR: cannot render schedule: {exc}", file=sys.stderr)
        return 2
    out.write_text(text, encoding="utf-8")
    print(f"Wrote {out} from the rules config "
          f"(rules version {read_rules_version(args.root)})")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
