#!/usr/bin/env python3
"""Private backup of raw-exam inputs, review and corrections (P29).

Every day, this script copies exams/<code>/inputs/, review/,
research/ and the corrections file to a private backup store.
The store is not a public repo and no file in it ever gets a
public link. Old versions are kept, so an old version can be
restored. A missing path is listed in the report, never silently
dropped. The backup is private only; it never holds exam PDFs
for public use.

The schedule itself is documented here, not a cron in the repo:
run this script once a day for each exam.

Usage:
  python scripts/private_backup.py
    --exam-dir exams/ACM-100 --backup-dir /private/backups
    --out /private/backups/ACM-100-latest.json
Exit code 0 on success, 2 when the exam dir does not exist.
"""
from __future__ import annotations

import argparse
import json
import shutil
import sys
from datetime import datetime, timezone
from pathlib import Path

# Paths copied from the exam dir, in order. The corrections file
# is the owner corrections file at the exam root.
LISTED_PATHS = ("inputs", "review", "research", "owner-corrections.json")
SCHEDULE = "daily"


def _version_dir(backup_root: Path, exam_code: str) -> Path:
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%SZ")
    target = backup_root / exam_code / stamp
    suffix = 2
    while target.exists():
        target = backup_root / exam_code / ("%s-%d" % (stamp, suffix))
        suffix += 1
    return target


def run_backup(exam_dir: Path, backup_root: Path) -> dict:
    if not exam_dir.is_dir():
        raise FileNotFoundError("exam dir does not exist: %s" % exam_dir)
    target = _version_dir(backup_root, exam_dir.name)
    copied: list[str] = []
    missing: list[str] = []
    total_bytes = 0
    for rel in LISTED_PATHS:
        src = exam_dir / rel
        if not src.exists():
            missing.append(rel)
            continue
        dest = target / rel
        if src.is_dir():
            shutil.copytree(src, dest)
            for path in sorted(dest.rglob("*")):
                if path.is_file():
                    copied.append(str(path.relative_to(target)))
                    total_bytes += path.stat().st_size
        else:
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(src, dest)
            copied.append(rel)
            total_bytes += dest.stat().st_size
    report = {
        "exam_code": exam_dir.name,
        "schedule": SCHEDULE,
        "backup_path": str(target),
        "files_copied": len(copied),
        "bytes_copied": total_bytes,
        "copied": sorted(copied),
        "missing": sorted(missing),
        "public": False,
        "public_link": None,
        "note": "Private backup only. No file in it ever gets a public link.",
    }
    return report


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--exam-dir", required=True,
                        help="Exam dir, for example exams/ACM-100")
    parser.add_argument("--backup-dir", required=True,
                        help="Private backup store root (never a public repo)")
    parser.add_argument("--out", required=True,
                        help="Report JSON to write")
    args = parser.parse_args(argv)
    exam_dir = Path(args.exam_dir)
    if not exam_dir.is_dir():
        print("private_backup: exam dir does not exist: %s" % exam_dir,
              file=sys.stderr)
        return 2
    report = run_backup(exam_dir, Path(args.backup_dir))
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(
        "private_backup exam=%s schedule=%s files=%d bytes=%d missing=%s public=%s"
        % (report["exam_code"], report["schedule"], report["files_copied"],
           report["bytes_copied"], ",".join(report["missing"]) or "none",
           report["public"])
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
