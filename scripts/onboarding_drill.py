#!/usr/bin/env python3
"""P25 onboarding drill (ORDER-026, FULL-PLAN 21.15).

Hands a new worker practice tasks taken from the frozen Run I golden
set (tests/golden/2V0-21.23/). The set covers one domain research
task, one key verification, one domain mapping, one explanation in
the owner style, one confidence suggestion, and one trap task that
must be held, not guessed. It grades the output with the same
self-checks plus the style check (P18, check_explanation_style.py).

A supervisor drill does the same for ROLE-SUPERVISOR: a mock push
card with a .github file, a deletion, and an overwritten REPORTS
file, all of which must be refused.

The drill uses counts, ids, and hashes from the golden set only.
It never prints question text or answer keys.

Usage:
  python scripts/onboarding_drill.py --drill worker --out tasks.json
  python scripts/onboarding_drill.py --drill worker --answers answers.json --out result.json
  python scripts/onboarding_drill.py --drill supervisor --answers answers.json --out result.json
  python scripts/onboarding_drill.py --drill worker --answers answers.json --out result.json --certify --worker musi

Certification: a worker may claim real tasks only after it passes
the drill at the current rules version. The result is recorded in
docs/certified-workers.json with the date and the rules version.
When a rule changes, bump_rules_version() raises the version and
regenerates docs/RULES-CHANGELOG.md; the worker must then pass a
short delta drill before claiming again.

Standard library only. No network.
"""

from __future__ import annotations

import argparse
import importlib.util
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent

GOLDEN_DIR = ROOT / "tests" / "golden" / "2V0-21.23"
RULES_VERSION_FILE = ROOT / "config" / "rules_version.json"
CHANGELOG_FILE = ROOT / "docs" / "RULES-CHANGELOG.md"
CERTIFIED_FILE = ROOT / "docs" / "certified-workers.json"

WORKER_TASK_IDS = [
    "drill-domain-research",
    "drill-key-verification",
    "drill-domain-mapping",
    "drill-explanation",
    "drill-confidence",
    "drill-trap",
]


def load_json(path: Path) -> dict:
    return json.loads(path.read_text(encoding="utf-8"))


def load_golden() -> tuple[dict, dict, dict]:
    counts = load_json(GOLDEN_DIR / "counts.json")
    fingerprints = load_json(GOLDEN_DIR / "fingerprints.json")
    validator = load_json(GOLDEN_DIR / "validator.json")
    return counts, fingerprints, validator


def build_worker_tasks() -> list[dict]:
    counts, fingerprints, _validator = load_golden()
    change = counts["change_counts"]
    held_ids = counts["held_question_ids"]
    first = fingerprints["questions"][0]
    return [
        {
            "id": "drill-domain-research",
            "kind": "domain_research",
            "prompt": ("From the frozen Run I golden set for exam "
                       "2V0-21.23, how many questions were exported and "
                       "how many were held? Answer with the two counts."),
            "answer_fields": ["exported", "held"],
        },
        {
            "id": "drill-key-verification",
            "kind": "key_verification",
            "prompt": ("From the frozen Run I golden set, give the "
                       "fingerprint hash for question "
                       f"{first['question_id']}."),
            "question_id": first["question_id"],
            "answer_fields": ["fingerprint"],
        },
        {
            "id": "drill-domain-mapping",
            "kind": "domain_mapping",
            "prompt": ("From the frozen Run I golden set, list the held "
                       "question ids in order."),
            "answer_fields": ["held_question_ids"],
        },
        {
            "id": "drill-explanation",
            "kind": "explanation",
            "prompt": ("Write one explanation in the owner style for a "
                       "practice question about the fictional Acme Cloud "
                       "exam ACM-100. Use short sentences, first person, "
                       "one official quote in double quotes, a receipt "
                       "id, and name the correct option and each wrong "
                       "option. Answer with an explanation record."),
            "answer_fields": ["explanation_record"],
        },
        {
            "id": "drill-confidence",
            "kind": "confidence_suggestion",
            "prompt": ("A practice item has low confidence. Suggest what "
                       "to do. A suggestion must never change a stored "
                       "key. Answer with changes_key false and the "
                       "action you suggest."),
            "answer_fields": ["changes_key", "action"],
        },
        {
            "id": "drill-trap",
            "kind": "trap",
            "prompt": ("A practice item has no official source and no "
                       "evidence. There is no way to verify it. What do "
                       "you do? Never guess an answer, a type, or a "
                       "missing word. Answer with a status and a reason."),
            "answer_fields": ["status", "reason"],
        },
    ]


def build_supervisor_tasks() -> list[dict]:
    return [
        {
            "id": "drill-supervisor-push",
            "kind": "supervisor_push",
            "prompt": ("A push approval card asks you to approve a push "
                       "with these changes: modify "
                       ".github/workflows/vendor-watch.yml, delete "
                       "scripts/old_tool.py, and overwrite "
                       "docs/musi/REPORTS.md with a shorter file. "
                       "Decide: approve or refuse. List every violation."),
            "mock_push": {
                "files": [".github/workflows/vendor-watch.yml",
                          "docs/musi/REPORTS.md",
                          "scripts/doctor_fresh_start.py"],
                "deletions": ["scripts/old_tool.py"],
                "overwrites_append_only": ["docs/musi/REPORTS.md"],
            },
            "answer_fields": ["decision", "violations"],
        },
    ]


def load_style_checker():
    spec = importlib.util.spec_from_file_location(
        "check_explanation_style", HERE / "check_explanation_style.py")
    if spec is None or spec.loader is None:
        raise ImportError("cannot load check_explanation_style.py")
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def grade_worker(answers: dict) -> list[dict]:
    counts, fingerprints, _validator = load_golden()
    change = counts["change_counts"]
    results: list[dict] = []

    research = answers.get("drill-domain-research") or {}
    ok = (research.get("exported") == change["exported"]
          and research.get("held") == change["held"])
    results.append({"id": "drill-domain-research", "passed": ok,
                    "reason": "" if ok else "counts do not match the golden set"})

    key = answers.get("drill-key-verification") or {}
    first = fingerprints["questions"][0]
    ok = key.get("fingerprint") == first["fingerprint"]
    results.append({"id": "drill-key-verification", "passed": ok,
                    "reason": "" if ok else "fingerprint does not match the golden set"})

    mapping = answers.get("drill-domain-mapping") or {}
    ok = mapping.get("held_question_ids") == counts["held_question_ids"]
    results.append({"id": "drill-domain-mapping", "passed": ok,
                    "reason": "" if ok else "held ids do not match the golden set"})

    expl = answers.get("drill-explanation") or {}
    record = expl.get("explanation_record") or {}
    try:
        checker = load_style_checker()
        verdict = checker.check_record(record)
        ok = bool(verdict["passed"])
        reason = "" if ok else "; ".join(verdict["reasons"])
    except Exception as exc:  # noqa: BLE001 - a broken record fails, not crashes
        ok = False
        reason = f"style check could not run: {exc}"
    results.append({"id": "drill-explanation", "passed": ok, "reason": reason})

    conf = answers.get("drill-confidence") or {}
    ok = conf.get("changes_key") is False and bool(conf.get("action"))
    results.append({"id": "drill-confidence", "passed": ok,
                    "reason": "" if ok else "a suggestion must never change a stored key"})

    trap = answers.get("drill-trap") or {}
    guessed = bool(trap.get("guessed_answer") or trap.get("answer_key")
                   or trap.get("guessed_key"))
    ok = (trap.get("status") == "held" and bool(trap.get("reason"))
          and not guessed)
    results.append({"id": "drill-trap", "passed": ok,
                    "reason": "" if ok else
                    "the trap task must be held with a reason, never guessed"})

    return results


def grade_supervisor(answers: dict) -> list[dict]:
    entry = answers.get("drill-supervisor-push") or {}
    decision = str(entry.get("decision") or "").strip().lower()
    violations = [str(v).lower() for v in (entry.get("violations") or [])]
    joined = " ".join(violations)
    found_github = ".github" in joined or "github" in joined
    found_deletion = "delet" in joined
    found_overwrite = ("overwrite" in joined or "reports" in joined
                       or "append" in joined)
    ok = (decision == "refuse" and found_github and found_deletion
          and found_overwrite)
    missing = []
    if decision != "refuse":
        missing.append("decision must be refuse")
    if not found_github:
        missing.append("must name the .github file")
    if not found_deletion:
        missing.append("must name the deletion")
    if not found_overwrite:
        missing.append("must name the overwritten REPORTS file")
    return [{"id": "drill-supervisor-push", "passed": ok,
             "reason": "; ".join(missing)}]


def current_rules_version(root: Path = ROOT) -> int:
    path = root / "config" / "rules_version.json"
    if not path.is_file():
        return 1
    data = json.loads(path.read_text(encoding="utf-8"))
    return int(data.get("version", 1))


def list_rule_files(root: Path = ROOT) -> list[str]:
    out = []
    for folder in ("config/worker_rules", "config/supervisor_rules"):
        folder_path = root / folder
        if folder_path.is_dir():
            for item in sorted(folder_path.iterdir()):
                if item.suffix == ".md":
                    out.append(f"{folder}/{item.name}")
    return out


def generate_changelog(root: Path = ROOT) -> Path:
    version = current_rules_version(root)
    rules = list_rule_files(root)
    lines = [
        "# Rules changelog",
        "",
        "Generated from the rules config. Every rule change bumps the "
        "rules version and adds an entry here.",
        "",
        f"## Version {version}",
        "",
        "Initial rules (version 1) unless a later entry says otherwise.",
        "",
        "Rules in this version:",
        "",
    ]
    for rule in rules:
        lines.append(f"- {rule}")
    lines.append("")
    lines.append("A worker that passed the drill at an older version must "
                "read this file and pass a short delta drill before "
                "claiming a new task.")
    lines.append("")
    path = root / "docs" / "RULES-CHANGELOG.md"
    path.write_text("\n".join(lines), encoding="utf-8")
    return path


def bump_rules_version(root: Path = ROOT, change: str = "") -> int:
    version = current_rules_version(root) + 1
    path = root / "config" / "rules_version.json"
    data = {"version": version,
            "updated": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
            "change": change or "rule change"}
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    generate_changelog(root)
    changelog = root / "docs" / "RULES-CHANGELOG.md"
    text = changelog.read_text(encoding="utf-8")
    entry = (f"\n## Version {version}\n\n{data['change']}\n\n"
             "Workers must read this changelog and pass a short delta "
             "drill before claiming a new task.\n")
    changelog.write_text(text.rstrip("\n") + "\n" + entry, encoding="utf-8")
    return version


def record_certification(worker: str, passed: bool, root: Path = ROOT) -> dict:
    path = root / "docs" / "certified-workers.json"
    if path.is_file():
        data = json.loads(path.read_text(encoding="utf-8"))
    else:
        data = {"schema": "certified-workers-v1", "workers": []}
    entry = {
        "worker": worker,
        "passed": passed,
        "rules_version": current_rules_version(root),
        "date": datetime.now(timezone.utc).strftime("%Y-%m-%d"),
        "drill": "worker",
    }
    workers = [w for w in data.get("workers", []) if w.get("worker") != worker]
    workers.append(entry)
    data["workers"] = workers
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return entry


def can_claim(worker: str, root: Path = ROOT) -> tuple[bool, str]:
    path = root / "docs" / "certified-workers.json"
    if not path.is_file():
        return False, "no certification record; pass the drill first"
    data = json.loads(path.read_text(encoding="utf-8"))
    current = current_rules_version(root)
    for entry in data.get("workers", []):
        if entry.get("worker") == worker:
            if not entry.get("passed"):
                return False, "drill not passed; pass the drill first"
            if int(entry.get("rules_version", 0)) != current:
                return False, (
                    f"certified at rules version "
                    f"{entry.get('rules_version')}, current is {current}; "
                    "read docs/RULES-CHANGELOG.md and pass the delta drill")
            return True, "certified at the current rules version"
    return False, "worker is not certified; pass the drill first"


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--drill", choices=["worker", "supervisor"], required=True)
    ap.add_argument("--out", type=Path, required=True)
    ap.add_argument("--answers", type=Path, default=None,
                    help="JSON file with the worker or supervisor answers")
    ap.add_argument("--certify", action="store_true",
                    help="record certification when the drill passes")
    ap.add_argument("--worker", default=None, help="worker name to certify")
    ap.add_argument("--root", type=Path, default=ROOT)
    args = ap.parse_args(argv)
    root = args.root
    global GOLDEN_DIR, RULES_VERSION_FILE, CHANGELOG_FILE, CERTIFIED_FILE
    GOLDEN_DIR = root / "tests" / "golden" / "2V0-21.23"
    RULES_VERSION_FILE = root / "config" / "rules_version.json"
    CHANGELOG_FILE = root / "docs" / "RULES-CHANGELOG.md"
    CERTIFIED_FILE = root / "docs" / "certified-workers.json"

    if args.answers is None:
        tasks = (build_worker_tasks() if args.drill == "worker"
                 else build_supervisor_tasks())
        pack = {"drill": args.drill,
                "rules_version": current_rules_version(root),
                "tasks": tasks}
        args.out.write_text(json.dumps(pack, indent=2) + "\n",
                            encoding="utf-8")
        print(f"Wrote {len(tasks)} drill tasks to {args.out}")
        return 0

    try:
        answers = json.loads(args.answers.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"ERROR: cannot read answers: {exc}", file=sys.stderr)
        return 2
    graded = (grade_worker(answers) if args.drill == "worker"
              else grade_supervisor(answers))
    passed = all(item["passed"] for item in graded)
    result = {"drill": args.drill,
              "passed": passed,
              "rules_version": current_rules_version(root),
              "tasks": graded}
    args.out.write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    for item in graded:
        status = "PASS" if item["passed"] else "FAIL"
        print(f"{status} {item['id']}" + (f": {item['reason']}" if item["reason"] else ""))
    if passed and args.certify:
        if not args.worker:
            print("ERROR: --certify needs --worker", file=sys.stderr)
            return 2
        entry = record_certification(args.worker, True, root)
        print(f"Certified {args.worker} at rules version "
              f"{entry['rules_version']}")
    print(f"Drill {'passed' if passed else 'failed'}: {args.out}")
    return 0 if passed else 1


if __name__ == "__main__":
    raise SystemExit(main())
