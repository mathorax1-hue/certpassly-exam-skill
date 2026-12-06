#!/usr/bin/env python3
"""Monthly restore drill from the private backup (P42).

Restores a copy of the private backup (P29) to a throwaway
folder and opens each file type to confirm it reads: inputs,
review, corrections and facts. The drill never touches the
live repo. The result (pass or fail, with file counts) is
recorded in a report file. A failed drill opens a task to fix
the backup, written as a task record in the report.

A file reads clean when it is non-empty and readable; a JSON
file must also parse as JSON. An empty file or a JSON file
that does not parse fails the drill, with its reason listed.

The --backup-dir may be one backup version dir, or the backup
store root holding exam and version dirs; the drill picks the
latest version dir it finds.

Usage:
  python scripts/restore_drill.py
    --backup-dir /private/backups --out <report.json>
Exit code 0 when the drill passes, 1 when it fails, 2 when
no backup version is found.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
import tempfile
from pathlib import Path

# A dir counts as a backup version dir when it holds at least
# one of these listed paths.
MARKERS = ("inputs", "review", "research", "owner-corrections.json")


def _is_version_dir(path: Path) -> bool:
    return any((path / marker).exists() for marker in MARKERS)


def find_version_dir(backup_dir: Path) -> Path | None:
    if not backup_dir.is_dir():
        return None
    if _is_version_dir(backup_dir):
        return backup_dir
    candidates: list[Path] = []
    for level in (1, 2, 3):
        roots = [backup_dir]
        for _ in range(level - 1):
            roots = [child for root in roots for child in root.iterdir()
                     if child.is_dir()]
        for root in roots:
            for child in sorted(root.iterdir()):
                if child.is_dir() and _is_version_dir(child):
                    candidates.append(child)
        if candidates:
            break
    if not candidates:
        return None
    return sorted(candidates)[-1]


def _file_type(rel: Path) -> str:
    parts = rel.parts
    name = rel.name
    if "owner-corrections" in name or "correction" in name:
        return "corrections"
    if "fact" in name:
        return "facts"
    if parts[0] == "inputs":
        return "inputs"
    if parts[0] == "review":
        return "review"
    if parts[0] == "research":
        return "research"
    return "other"


def _check_file(path: Path) -> str | None:
    """Return None when the file reads clean, else the reason."""
    try:
        data = path.read_bytes()
    except OSError as exc:
        return "unreadable: %s" % exc
    if not data:
        return "empty file"
    if path.suffix == ".json":
        try:
            json.loads(data.decode("utf-8"))
        except (UnicodeDecodeError, json.JSONDecodeError) as exc:
            return "broken json: %s" % exc
    else:
        try:
            data.decode("utf-8")
        except UnicodeDecodeError:
            # A non-text file (for example a media file) only needs
            # to read as bytes, which it already did above.
            pass
    return None


def run_drill(backup_dir: Path) -> dict:
    version_dir = find_version_dir(backup_dir)
    if version_dir is None:
        raise FileNotFoundError(
            "no backup version found under: %s" % backup_dir)
    counts: dict[str, int] = {}
    broken: list[dict] = []
    checked = 0
    throwaway = Path(tempfile.mkdtemp(prefix="restore-drill-"))
    try:
        restored = throwaway / "restored"
        shutil.copytree(version_dir, restored)
        for path in sorted(restored.rglob("*")):
            if not path.is_file():
                continue
            rel = path.relative_to(restored)
            kind = _file_type(rel)
            counts[kind] = counts.get(kind, 0) + 1
            checked += 1
            reason = _check_file(path)
            if reason is not None:
                broken.append({"file": str(rel), "type": kind,
                               "reason": reason})
    finally:
        shutil.rmtree(throwaway, ignore_errors=True)
    passed = not broken
    report: dict = {
        "status": "pass" if passed else "fail",
        "backup_version": str(version_dir),
        "files_checked": checked,
        "counts": counts,
        "broken": broken,
        "live_repo_touched": False,
        "throwaway_removed": True,
        "note": "Drill restores to a throwaway folder only. "
                "It never touches the live repo.",
    }
    if not passed:
        report["task"] = {
            "action": "fix the backup",
            "reason": "restore drill failed",
            "broken_files": [item["file"] for item in broken],
            "status": "open",
        }
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--backup-dir", required=True,
                        help="Backup version dir or backup store root")
    parser.add_argument("--out", required=True, help="Report JSON to write")
    args = parser.parse_args(argv)
    backup_dir = Path(args.backup_dir)
    try:
        report = run_drill(backup_dir)
    except FileNotFoundError as exc:
        print("restore_drill: %s" % exc, file=sys.stderr)
        return 2
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print("restore_drill status=%s files_checked=%d broken=%d"
          % (report["status"], report["files_checked"], len(report["broken"])))
    for item in report["broken"]:
        print("restore_drill broken: %s: %s" % (item["file"], item["reason"]))
    if "task" in report:
        print("restore_drill task opened: fix the backup")
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
