#!/usr/bin/env python3
"""P24 doctor for a fresh start (ORDER-026, FULL-PLAN 21.14).

One command that checks that access, repos, config, secrets presence
(not values), tests, and the golden set (P13) are ready, then prints
the next action. Offline check mode only. It never prints a secret
value. It only reports each secret name as present or missing.

Usage:
  python scripts/doctor_fresh_start.py --check
  python scripts/doctor_fresh_start.py --check --root <repo root>

Exit 0 when every check passes, 1 when any check fails, 2 on a
real error such as a missing repo root. Standard library only.
No network. No writes.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SECRET_NAMES = ["GITHUB_TOKEN"]

REQUIRED_DOCS = [
    "docs/START-HERE.md",
    "docs/ROLE-SUPERVISOR.md",
    "docs/ROLE-WORKER.md",
    "docs/SELF-SCHEDULE.md",
    "docs/RULES-CHANGELOG.md",
    "docs/certified-workers.json",
]

REQUIRED_GOLDEN = [
    "tests/golden/2V0-21.23/counts.json",
    "tests/golden/2V0-21.23/fingerprints.json",
    "tests/golden/2V0-21.23/validator.json",
]


def check_python() -> tuple[bool, str]:
    ok = sys.version_info >= (3, 11)
    return ok, f"python {sys.version_info.major}.{sys.version_info.minor}"


def check_file(root: Path, rel: str) -> tuple[bool, str]:
    path = root / rel
    if path.is_file():
        return True, "present"
    return False, f"missing file: {rel}"


def check_dir_nonempty(root: Path, rel: str) -> tuple[bool, str]:
    path = root / rel
    if not path.is_dir():
        return False, f"missing dir: {rel}"
    files = [p for p in path.iterdir() if p.suffix == ".md"]
    if not files:
        return False, f"no rule files in {rel}"
    names = sorted(p.name for p in files)
    return True, f"{len(files)} rule files: {', '.join(names)}"


def check_json(root: Path, rel: str) -> tuple[bool, str]:
    path = root / rel
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return False, f"missing file: {rel}"
    except (OSError, ValueError) as exc:
        return False, f"cannot parse {rel}: {exc}"
    if isinstance(data, dict) and "tools" in data:
        return True, f"valid JSON, {len(data['tools'])} tools"
    if isinstance(data, dict) and "change_counts" in data:
        counts = data["change_counts"]
        return True, (
            f"valid JSON, exported {counts.get('exported')}, "
            f"held {counts.get('held')}"
        )
    if isinstance(data, dict) and "question_count" in data:
        return True, f"valid JSON, {data['question_count']} fingerprints"
    if isinstance(data, dict) and "exam_code" in data:
        return True, f"valid JSON, exam {data['exam_code']}"
    if isinstance(data, dict) and "workers" in data:
        return True, f"valid JSON, {len(data['workers'])} certified workers"
    if isinstance(data, dict) and "version" in data:
        return True, f"valid JSON, rules version {data['version']}"
    return True, "valid JSON"


def check_secret_presence(names: list[str], env: dict) -> list[tuple[str, bool, str]]:
    out = []
    for name in names:
        present = name in env and bool(env[name])
        out.append((f"secret {name}", present,
                    "present" if present else "missing (set it before dispatch)"))
    return out


def run_checks(root: Path, env: dict) -> list[tuple[str, bool, str]]:
    checks: list[tuple[str, bool, str]] = []
    ok, detail = check_python()
    checks.append(("python version", ok, detail))
    for rel in ("README.md", "SKILL.md", "pyproject.toml"):
        ok, detail = check_file(root, rel)
        checks.append((f"file {rel}", ok, detail))
    for rel in REQUIRED_DOCS:
        ok, detail = check_file(root, rel)
        checks.append((f"doc {rel}", ok, detail))
    for rel in ("config/worker_rules", "config/supervisor_rules"):
        ok, detail = check_dir_nonempty(root, rel)
        checks.append((f"rules {rel}", ok, detail))
    ok, detail = check_json(root, "config/rules_version.json")
    checks.append(("rules version", ok, detail))
    ok, detail = check_json(root, "config/tool-registry.json")
    checks.append(("tool registry", ok, detail))
    for rel in REQUIRED_GOLDEN:
        ok, detail = check_json(root, rel)
        checks.append((f"golden {rel}", ok, detail))
    scripts_dir = root / "scripts"
    style = scripts_dir / "check_explanation_style.py"
    checks.append(("style check script", style.is_file(),
                   "present" if style.is_file() else "missing file"))
    checks.extend(check_secret_presence(SECRET_NAMES, env))
    return checks


def next_action(checks: list[tuple[str, bool, str]]) -> str:
    failed = [name for name, ok, _ in checks if not ok]
    if not failed:
        return ("All checks passed. Next action: read docs/START-HERE.md "
                "and take the onboarding drill "
                "(python scripts/onboarding_drill.py --drill worker).")
    if any("secret" in name for name in failed):
        return ("Next action: set the missing secret by name only, "
                "then run the doctor again. Do not paste a secret value "
                "into any file or chat message.")
    return (f"Next action: fix the failed checks first: {', '.join(failed)}. "
            "Then run the doctor again.")


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--check", action="store_true",
                    help="offline check mode (the only mode)")
    ap.add_argument("--root", type=Path, default=None,
                    help="repo root (default: parent of scripts dir)")
    args = ap.parse_args(argv)
    root = args.root or Path(__file__).resolve().parent.parent
    if not (root / "README.md").is_file():
        print(f"ERROR: repo root not found at {root}", file=sys.stderr)
        return 2
    import os
    checks = run_checks(root, dict(os.environ))
    for name, ok, detail in checks:
        print(f"{'PASS' if ok else 'FAIL'} {name}: {detail}")
    print(next_action(checks))
    return 0 if all(ok for _, ok, _ in checks) else 1


if __name__ == "__main__":
    raise SystemExit(main())
