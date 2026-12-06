#!/usr/bin/env python3
"""Package an exam's media files (FULL-PLAN section 21.10, P20).

Copies each exam's media files into an output directory with a
manifest whose paths match the /storage/<code>/media links, ready
for whoever places the files on the site. The manifest is the
contract: a storage URL in a question must match a manifest entry
exactly, and a manifest entry must match a file in the package.

Rules, from the plan:

- A missing file is listed in the manifest under "missing", never
  silently dropped. The expected list comes from
  <exam-dir>/media-list.json when present:
    {"media": ["q001-diagram.png", "sub/q002-chart.png"]}
  Paths are relative to <exam-dir>/media.
- Exam PDFs never get a public link and must not be in the package.
  Any *.pdf found under the exam directory is listed under
  "excluded_pdfs" and is never copied and never given a storage URL.
- Only files under <exam-dir>/media are packaged. Nothing else is
  copied.

Usage:
  python scripts/package_media.py --exam-dir <exam dir> --code <CODE> \\
      --out-dir <output dir>

Exit code 0 when the package and manifest are written, even when
files are missing (missing files are reported, not fatal). Exit
code 2 when the exam directory or the media directory is absent.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import shutil
import sys
from pathlib import Path


def load_json(path: Path):
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        return None


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def storage_url(code: str, rel: str) -> str:
    return "/storage/%s/media/%s" % (code, rel.replace("\\", "/"))


def package(exam_dir: Path, code: str, out_dir: Path) -> dict:
    """Package the media files of one exam.

    Returns the manifest dict. Files are copied to
    <out-dir>/media/<relative path> and the manifest is written to
    <out-dir>/manifest.json by the caller (main) or read here.
    """
    media_dir = exam_dir / "media"
    media_out = out_dir / "media"
    media_out.mkdir(parents=True, exist_ok=True)

    # Exam PDFs anywhere under the exam directory are excluded.
    excluded_pdfs: list[str] = []
    for path in sorted(exam_dir.rglob("*.pdf")):
        excluded_pdfs.append(str(path.relative_to(exam_dir)))
    for path in sorted(exam_dir.rglob("*.PDF")):
        rel = str(path.relative_to(exam_dir))
        if rel not in excluded_pdfs:
            excluded_pdfs.append(rel)
    excluded_pdfs = sorted(excluded_pdfs)

    expected: list[str] = []
    list_file = exam_dir / "media-list.json"
    list_data = load_json(list_file) if list_file.is_file() else None
    if isinstance(list_data, dict):
        for item in list_data.get("media") or []:
            rel = str(item).strip().replace("\\", "/")
            if rel:
                expected.append(rel)

    packaged: list[dict] = []
    seen: set[str] = set()
    if media_dir.is_dir():
        for path in sorted(media_dir.rglob("*")):
            if not path.is_file():
                continue
            if path.suffix.lower() == ".pdf":
                continue
            rel = str(path.relative_to(media_dir)).replace("\\", "/")
            seen.add(rel)
            dest = media_out / path.relative_to(media_dir)
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.copyfile(path, dest)
            packaged.append({
                "path": "media/" + rel,
                "storage_url": storage_url(code, rel),
                "sha256": sha256_file(path),
                "size_bytes": path.stat().st_size,
            })

    missing: list[dict] = []
    for rel in expected:
        if rel not in seen:
            missing.append({
                "path": "media/" + rel,
                "storage_url": storage_url(code, rel),
                "reason": "file not found in exam media directory",
            })

    manifest = {
        "exam": code,
        "files": packaged,
        "missing": missing,
        "excluded_pdfs": excluded_pdfs,
        "file_count": len(packaged),
        "missing_count": len(missing),
        "excluded_pdf_count": len(excluded_pdfs),
    }
    return manifest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--exam-dir", required=True, type=Path,
                    help="exam directory holding media/ and "
                    "optionally media-list.json")
    ap.add_argument("--code", required=True,
                    help="exam code, used in the /storage/<code>/media links")
    ap.add_argument("--out-dir", required=True, type=Path,
                    help="output directory for the package and manifest")
    args = ap.parse_args(argv)

    if not args.exam_dir.is_dir():
        print("FAIL: exam directory does not exist: %s" % args.exam_dir,
              file=sys.stderr)
        return 2
    if not (args.exam_dir / "media").is_dir():
        print("FAIL: no media directory in exam directory: %s"
              % args.exam_dir, file=sys.stderr)
        return 2

    manifest = package(args.exam_dir, args.code, args.out_dir)
    out_manifest = args.out_dir / "manifest.json"
    out_manifest.write_text(json.dumps(manifest, indent=2) + "\n",
                            encoding="utf-8")
    print("files=%d missing=%d excluded_pdfs=%d"
          % (manifest["file_count"], manifest["missing_count"],
             manifest["excluded_pdf_count"]))
    print("manifest: %s" % out_manifest)
    if manifest["missing"]:
        for row in manifest["missing"]:
            print("MISSING (listed, not dropped): %s" % row["path"])
    if manifest["excluded_pdfs"]:
        for rel in manifest["excluded_pdfs"]:
            print("EXCLUDED PDF (never in the package): %s" % rel)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
