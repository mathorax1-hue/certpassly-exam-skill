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

t114 MM-16: the acceptance caller runs main in strict mode with a
site file (--strict --site-file <site v2>). A site file without
--strict is refused (exit 2): a binding check that exits 0 while
listing misbound assets is not a check. In strict mode every
question /storage/ URL must match a manifest entry and every
manifest entry must be referenced by the site file, so packaged
media is source-bound in both directions.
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


def question_storage_urls(site_doc: dict) -> list[str]:
    """Storage URLs a site-format v2 document references.

    Reads learner.media[].url for every question and returns the
    URLs that start with /storage/. A question URL that does not
    start with /storage/ is not a package binding and is ignored
    here; check_site_gates G92 judges URL shapes.
    """
    urls: list[str] = []
    questions = site_doc.get("questions") if isinstance(site_doc, dict) else None
    if not isinstance(questions, list):
        return urls
    for question in questions:
        if not isinstance(question, dict):
            continue
        learner = question.get("learner")
        if not isinstance(learner, dict):
            continue
        media = learner.get("media")
        if not isinstance(media, list):
            continue
        for item in media:
            if not isinstance(item, dict):
                continue
            url = item.get("url")
            if isinstance(url, str) and url.startswith("/storage/"):
                urls.append(url)
    return urls


def check_bindings(storage_urls: list[str], manifest: dict) -> dict:
    """Check question storage URLs against the package manifest.

    Every URL must match a manifest entry's storage_url exactly,
    and every manifest entry must be backed by a packaged file
    (the manifest's "files" list). Returns bound URLs, misbound
    URLs (referenced but not in the manifest), and manifest entries
    with no packaged file. A misbound asset means a question links
    to media the package does not contain.
    """
    entries = manifest.get("files") if isinstance(manifest, dict) else None
    by_url = {}
    if isinstance(entries, list):
        for row in entries:
            if isinstance(row, dict) and isinstance(row.get("storage_url"), str):
                by_url[row["storage_url"]] = row
    bound: list[str] = []
    misbound: list[str] = []
    for url in storage_urls:
        if url in by_url:
            bound.append(url)
        else:
            misbound.append(url)
    return {"bound": bound, "misbound": misbound,
            "bound_count": len(bound), "misbound_count": len(misbound)}


def check_source_bound(manifest: dict, storage_urls: list[str]) -> dict:
    """Check packaged media are source-bound in both directions.

    Every question storage URL must match a manifest entry (bound),
    and every manifest entry must be referenced by at least one
    question URL (source-bound): a packaged file no question
    references is not bound to a source. Returns bound and unbound
    manifest entries plus misbound URLs.
    """
    entries = manifest.get("files") if isinstance(manifest, dict) else None
    by_url = {}
    if isinstance(entries, list):
        for row in entries:
            if isinstance(row, dict) and isinstance(row.get("storage_url"), str):
                by_url[row["storage_url"]] = row
    referenced = set(storage_urls)
    unbound = [url for url in sorted(by_url) if url not in referenced]
    return {"bound": sorted(by_url),
            "unbound": unbound,
            "bound_count": len(by_url) - len(unbound),
            "unbound_count": len(unbound)}


def package(exam_dir: Path, code: str, out_dir: Path,
            strict: bool = False) -> dict:
    """Package the media files of one exam.

    Returns the manifest dict. Files are copied to
    <out-dir>/media/<relative path> and the manifest is written to
    <out-dir>/manifest.json by the caller (main) or read here.

    Default mode keeps the old contract: a missing file is listed
    under "missing", never silently dropped, and the run still
    exits 0. In strict mode a missing, corrupt or misbound asset
    fails: a listed file that is not found raises ValueError, and
    a copied file whose bytes do not hash to the source hash
    raises ValueError, so a broken package can never pass as
    complete. The binding check (question URLs against the
    manifest) is check_bindings above; main runs it in strict mode
    when a site file is supplied.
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
            source_hash = sha256_file(path)
            if sha256_file(dest) != source_hash:
                raise ValueError(
                    "copied file does not match source bytes: %s" % rel)
            packaged.append({
                "path": "media/" + rel,
                "storage_url": storage_url(code, rel),
                "sha256": source_hash,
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
    if strict and missing:
        raise ValueError(
            "strict mode: %d listed media file(s) missing: %s"
            % (len(missing),
               ", ".join(row["path"] for row in missing)))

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
    ap.add_argument("--strict", action="store_true",
                    help="fail on a missing, corrupt or misbound asset "
                    "instead of listing it and exiting 0")
    ap.add_argument("--site-file", type=Path, default=None,
                    help="site-format v2 file; in strict mode every "
                    "/storage/ URL it references must match a manifest entry "
                    "and every manifest entry must be referenced by the site "
                    "file (source-bound media)")
    args = ap.parse_args(argv)

    if args.site_file is not None and not args.strict:
        # A site-file binding check without strict mode is meaningless:
        # the run would exit 0 while listing misbound assets as notes.
        print("FAIL: --site-file requires --strict: a binding check "
              "must fail on a misbound or unbound asset",
              file=sys.stderr)
        return 2

    if not args.exam_dir.is_dir():
        print("FAIL: exam directory does not exist: %s" % args.exam_dir,
              file=sys.stderr)
        return 2
    if not (args.exam_dir / "media").is_dir():
        print("FAIL: no media directory in exam directory: %s"
              % args.exam_dir, file=sys.stderr)
        return 2

    try:
        manifest = package(args.exam_dir, args.code, args.out_dir,
                           strict=args.strict)
    except ValueError as exc:
        print("FAIL: %s" % exc, file=sys.stderr)
        return 1
    if args.strict and args.site_file is not None:
        site_doc = load_json(args.site_file)
        if not isinstance(site_doc, dict):
            print("FAIL: site file is not a JSON object: %s" % args.site_file,
                  file=sys.stderr)
            return 1
        urls = question_storage_urls(site_doc)
        bindings = check_bindings(urls, manifest)
        if bindings["misbound"]:
            print("FAIL: %d question storage URL(s) have no manifest entry: %s"
                  % (bindings["misbound_count"],
                     ", ".join(bindings["misbound"])), file=sys.stderr)
            return 1
        # t114 MM-16: strict mode also requires source-bound media:
        # every packaged file must be referenced by the site file.
        # An unreferenced file is not bound to any source question.
        source_bound = check_source_bound(manifest, urls)
        if source_bound["unbound"]:
            print("FAIL: %d packaged media file(s) are not referenced by "
                  "the site file: %s"
                  % (source_bound["unbound_count"],
                     ", ".join(source_bound["unbound"])), file=sys.stderr)
            return 1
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
