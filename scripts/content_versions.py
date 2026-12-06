#!/usr/bin/env python3
"""P34 exam content versions, changelog and one-step rollback
(ORDER-026 item 13, FULL-PLAN 22.8).

Every published exam content version is recorded with its version
number, date, skill sha, raw head, and change list, in a changelog
file per exam. A one-step rollback restores the previous version's
files in one command and records the rollback in the changelog.
Rollback never deletes the newer version; it stays in history.

Layout under the exam dir:
  content/                  live exam content files
  versions/<version>/      snapshot of content/ at that version
  versions/changelog.json  one entry per version and per rollback

Record takes a snapshot of content/ into versions/<version>/ and
appends a version entry to the changelog. Rollback copies the named
version snapshot back over content/ and appends a rollback entry.
The newer version snapshot stays in place. Versions are recorded in
order: a version must be new, and a rollback target must exist.

Changes fixture (JSON): a list of change strings, or an object with a
"changes" list.

CLI: exit 0 on success, 2 on a real error (missing content dir,
version already recorded, unknown rollback target, bad JSON). A
rollback is one command and one step; it restores the named version
in full.

No question text, no answer keys, no real receipts and no secrets in
this script or its tests. Standard library only. No network. No AI.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

CHANGELOG_NAME = "changelog.json"
VERSIONS_DIR = "versions"
CONTENT_DIR = "content"


def _today() -> str:
    return datetime.now(timezone.utc).date().isoformat()


def _load_json(path: Path, what: str):
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"cannot read {what}: {exc}") from exc
    except ValueError as exc:
        raise ValueError(f"bad JSON in {what}: {exc}") from exc
    return data


def _changelog_path(exam_dir: Path) -> Path:
    return exam_dir / VERSIONS_DIR / CHANGELOG_NAME


def load_changelog(exam_dir: Path) -> dict:
    """Load the changelog, or start an empty one."""
    path = _changelog_path(exam_dir)
    if not path.is_file():
        return {"exam": exam_dir.name, "entries": []}
    data = _load_json(path, "changelog")
    if not isinstance(data, dict) or not isinstance(data.get("entries"), list):
        raise ValueError("changelog must hold an object with an entries list")
    return data


def save_changelog(exam_dir: Path, changelog: dict) -> None:
    path = _changelog_path(exam_dir)
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(changelog, indent=2) + "\n", encoding="utf-8")


def _snapshot(src: Path, dest: Path) -> list[str]:
    """Copy a content tree to a snapshot dir. Returns relative file list."""
    if dest.exists():
        raise ValueError(f"snapshot already exists: {dest}")
    files: list[str] = []
    for item in sorted(src.rglob("*")):
        if item.is_file():
            files.append(str(item.relative_to(src)))
    shutil.copytree(src, dest)
    return files


def _restore(snapshot: Path, content: Path) -> list[str]:
    """Replace the content tree with a snapshot. Returns file list."""
    if content.exists():
        shutil.rmtree(content)
    shutil.copytree(snapshot, content)
    return sorted(str(p.relative_to(content))
                  for p in content.rglob("*") if p.is_file())


def _changes_list(changes_path: Path) -> list[str]:
    data = _load_json(changes_path, "changes")
    raw = data.get("changes") if isinstance(data, dict) else data
    if not isinstance(raw, list) or not all(isinstance(c, str) for c in raw):
        raise ValueError("changes must be a list of strings, or an object "
                         "with a changes list of strings")
    return raw


def _versions(changelog: dict) -> list[str]:
    return [e["version"] for e in changelog["entries"]
            if e.get("kind") == "version"]


def record(exam_dir: Path, version: str, skill_sha: str, raw_head: str,
           changes: list[str]) -> dict:
    """Record a new version: snapshot content and append a changelog entry."""
    content = exam_dir / CONTENT_DIR
    if not content.is_dir():
        raise ValueError(f"no content dir to snapshot: {content}")
    changelog = load_changelog(exam_dir)
    if version in _versions(changelog):
        raise ValueError(f"version already recorded: {version}")
    snapshot_dir = exam_dir / VERSIONS_DIR / version
    files = _snapshot(content, snapshot_dir)
    entry = {
        "kind": "version",
        "version": version,
        "date": _today(),
        "skill_sha": skill_sha,
        "raw_head": raw_head,
        "changes": changes,
        "files": files,
    }
    changelog["entries"].append(entry)
    changelog["exam"] = exam_dir.name
    save_changelog(exam_dir, changelog)
    return entry


def rollback(exam_dir: Path, to_version: str) -> dict:
    """Restore a version snapshot to content in one step, and log it."""
    changelog = load_changelog(exam_dir)
    if to_version not in _versions(changelog):
        raise ValueError(f"no such recorded version: {to_version}")
    snapshot_dir = exam_dir / VERSIONS_DIR / to_version
    if not snapshot_dir.is_dir():
        raise ValueError(f"snapshot missing for version: {to_version}")
    current = _versions(changelog)[-1]
    files = _restore(snapshot_dir, exam_dir / CONTENT_DIR)
    entry = {
        "kind": "rollback",
        "from_version": current,
        "to_version": to_version,
        "date": _today(),
        "files": files,
        "note": "newer version stays in history; nothing was deleted",
    }
    changelog["entries"].append(entry)
    save_changelog(exam_dir, changelog)
    return entry


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="command", required=True)
    rec = sub.add_parser("record", help="record a new content version")
    rec.add_argument("--exam-dir", type=Path, required=True)
    rec.add_argument("--version", required=True)
    rec.add_argument("--skill-sha", required=True)
    rec.add_argument("--raw-head", required=True)
    rec.add_argument("--changes", type=Path, required=True,
                     help="JSON list of change strings")
    rb = sub.add_parser("rollback", help="restore a version in one step")
    rb.add_argument("--exam-dir", type=Path, required=True)
    rb.add_argument("--to", required=True, dest="to_version")
    args = ap.parse_args(argv)
    try:
        if args.command == "record":
            if not args.changes.is_file():
                print(f"ERROR: changes not found: {args.changes}",
                      file=sys.stderr)
                return 2
            changes = _changes_list(args.changes)
            entry = record(args.exam_dir, args.version, args.skill_sha,
                           args.raw_head, changes)
            print(f"recorded version {entry['version']} "
                  f"({len(entry['files'])} files, {len(changes)} changes)")
        else:
            entry = rollback(args.exam_dir, args.to_version)
            print(f"rolled back from {entry['from_version']} to "
                  f"{entry['to_version']} ({len(entry['files'])} files); "
                  f"newer version stays in history")
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
