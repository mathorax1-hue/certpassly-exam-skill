#!/usr/bin/env python3
"""Measure LFS bytes per run (FULL-PLAN section 21.7, P17).

Reads a run directory's LFS manifest or a fixture LFS log and
reports total LFS bytes, per-file bytes, and the blob oids. The
report feeds the PDF cache work: the cache key is the blob oid, so
a run that reuses the same oids can reuse the cached PDFs.

Inputs, in order of preference:

- <run-dir>/lfs-manifest.json, JSON with this shape:
    {"files": [{"path": "exams/ACM-100/source/guide.pdf",
                "oid": "sha256:<hex>", "size": 12345}]}
  "size" may also be named "size_bytes".

- <run-dir>/lfs-fetch.log, one line per fetched file:
    oid=sha256:<hex> size=12345 path=exams/ACM-100/source/guide.pdf

The script never fetches the network and never touches git. It
only reads the manifest or log the runner already wrote.

Usage:
  python scripts/measure_lfs.py --run-dir <run dir> --out <report.json>

Exit code 0 when a report is written, 2 when neither a manifest
nor a log is found in the run directory.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from pathlib import Path

LOG_RE = re.compile(
    r"oid=(?P<oid>sha256:[0-9a-fA-F]+)\s+size=(?P<size>\d+)\s+path=(?P<path>\S+)"
)


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def parse_manifest(path: Path) -> list[dict] | None:
    data = load_json(path)
    if not isinstance(data, dict):
        return None
    rows = data.get("files")
    if not isinstance(rows, list):
        return None
    files: list[dict] = []
    for row in rows:
        if not isinstance(row, dict):
            continue
        fpath = str(row.get("path") or "").strip()
        oid = str(row.get("oid") or "").strip()
        size = row.get("size", row.get("size_bytes"))
        if not fpath or not oid:
            continue
        try:
            size_int = int(size)
        except (TypeError, ValueError):
            continue
        files.append({"path": fpath, "oid": oid, "size_bytes": size_int})
    return files


def parse_log(path: Path) -> list[dict] | None:
    try:
        text = path.read_text(encoding="utf-8")
    except OSError:
        return None
    files: list[dict] = []
    for line in text.splitlines():
        match = LOG_RE.search(line)
        if not match:
            continue
        files.append({
            "path": match.group("path"),
            "oid": match.group("oid"),
            "size_bytes": int(match.group("size")),
        })
    return files or None


def measure(run_dir: Path) -> tuple[dict | None, str | None]:
    """Measure LFS bytes in a run directory.

    Returns (report, source) where source names the input file used,
    or (None, None) when no manifest or log is present.
    """
    manifest = run_dir / "lfs-manifest.json"
    log = run_dir / "lfs-fetch.log"
    files: list[dict] | None = None
    source: str | None = None
    if manifest.is_file():
        files = parse_manifest(manifest)
        source = "lfs-manifest.json"
    if files is None and log.is_file():
        files = parse_log(log)
        source = "lfs-fetch.log"
    if files is None:
        return None, None
    files = sorted(files, key=lambda row: row["path"])
    total = sum(row["size_bytes"] for row in files)
    report = {
        "run_dir": str(run_dir),
        "source": source,
        "total_lfs_bytes": total,
        "file_count": len(files),
        "files": files,
        "oids": sorted({row["oid"] for row in files}),
    }
    return report, source


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--run-dir", required=True, type=Path,
                    help="run directory holding lfs-manifest.json "
                    "or lfs-fetch.log")
    ap.add_argument("--out", required=True, type=Path,
                    help="report JSON to write")
    args = ap.parse_args(argv)

    if not args.run_dir.is_dir():
        print("FAIL: run directory does not exist: %s" % args.run_dir,
              file=sys.stderr)
        return 2
    report, _source = measure(args.run_dir)
    if report is None:
        print("FAIL: no lfs-manifest.json or lfs-fetch.log in %s"
              % args.run_dir, file=sys.stderr)
        return 2
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n",
                        encoding="utf-8")
    print("files=%d total_lfs_bytes=%d source=%s"
          % (report["file_count"], report["total_lfs_bytes"],
             report["source"]))
    print("report: %s" % args.out)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
