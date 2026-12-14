#!/usr/bin/env python3
"""Verify evidence provenance: actual approved objects by SHA-256 and size.

Problem (t114 M2-13, Codex section 14, Dot section 15): the
Track A evidence packet records pointer hashes and extracted
records, but a valid pointer hash leaves the actual object
unproved. A reconstructed pointer hashes correctly even when its
object is unavailable, and an extracted record is not the source
page. This checker verifies the real objects.

Input: a provenance manifest JSON (written by the evidence owner
beside the evidence packet; the appends themselves remain MUSI-2's):

    {
      "schema_version": 1,
      "objects": [
        {"id": "short-code-...", "private_path": "objects/<file>",
         "sha256": "<64 hex>", "size_bytes": 12345}
      ],
      "source_pages": [
        {"id": "cisa-source-page", "private_path": "pages/<file>",
         "sha256": "<64 hex>", "size_bytes": 678,
         "source_url": "https://<approved official host>/..."}
      ]
    }

"objects" are approved stored objects (for example resolved source
PDFs behind a pointer). "source_pages" are source pages verified
separately from objects: the CISA source page is one such entry,
with its captured bytes under the private root and its official
URL. A source page is verified only when its bytes match AND its
URL is on an approved official host.

The checker is offline: it never fetches anything and never opens
a signed URL. private_path is resolved under --private-root and
must stay inside it (no absolute path, no ".." escape). Every
item must exist with the recorded size and SHA-256; any missing
object or source page fails the run with exit 1. No historical
signed URL is opened or reproduced here.

Usage:
  python scripts/check_evidence_provenance.py --manifest <manifest.json> \\
      --private-root <private dir> [--allow-host <host> ...]

Exit 0 only when every listed object and source page verifies.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from capture_official_source import validate_url

SHA = re.compile(r"^[a-f0-9]{64}$")


def sha256_file(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as handle:
        for chunk in iter(lambda: handle.read(65536), b""):
            digest.update(chunk)
    return digest.hexdigest()


def resolve_private_path(private_root: Path, rel: str) -> Path | None:
    """Resolve a manifest path under the private root, or None.

    Returns None for an absolute path, an empty path, or any path
    that escapes the root. Symlinks are not followed out of the
    root either: the resolved target must stay inside it.
    """
    if not isinstance(rel, str) or not rel.strip():
        return None
    candidate = Path(rel)
    if candidate.is_absolute():
        return None
    target = (private_root / candidate).resolve()
    try:
        target.relative_to(private_root.resolve())
    except ValueError:
        return None
    return target


def check_item(item: dict, private_root: Path,
               allowed_hosts: list[str], is_source_page: bool) -> dict:
    """Verify one manifest item; returns its result row."""
    item_id = item.get("id") if isinstance(item, dict) else None
    base = {"id": item_id,
            "kind": "source_page" if is_source_page else "object"}
    if not isinstance(item, dict):
        return {**base, "status": "failed",
                "errors": ["manifest item is not an object"]}
    errors: list[str] = []
    if not isinstance(item_id, str) or not item_id.strip():
        errors.append("id missing")
    target = resolve_private_path(private_root, item.get("private_path"))
    if target is None:
        errors.append("private_path is absolute, empty, or escapes "
                      "the private root")
    elif not target.is_file() or target.is_symlink():
        errors.append("object missing or unsafe: %s"
                      % item.get("private_path"))
    else:
        size = item.get("size_bytes")
        if not isinstance(size, int) or size < 0:
            errors.append("size_bytes missing or not a non-negative integer")
        elif target.stat().st_size != size:
            errors.append("size mismatch: file is %d bytes, manifest "
                          "records %d" % (target.stat().st_size, size))
        digest = item.get("sha256")
        if not isinstance(digest, str) or not SHA.fullmatch(digest):
            errors.append("sha256 missing or malformed")
        elif sha256_file(target) != digest:
            errors.append("SHA-256 mismatch: stored bytes do not hash "
                          "to the recorded digest")
    if is_source_page:
        url = item.get("source_url")
        try:
            validate_url(url, allowed_hosts)
        except (ValueError, TypeError, AttributeError) as exc:
            errors.append("source URL not on an approved official host: %s"
                          % exc)
    return {**base, "status": "failed" if errors else "verified",
            "errors": errors}


def check_manifest(manifest: dict, private_root: Path,
                   allowed_hosts: list[str]) -> dict:
    """Verify every object and source page in a manifest dict."""
    items: list[dict] = []
    errors: list[dict] = []
    if not isinstance(manifest, dict):
        return {"status": "failed", "objects_checked": 0,
                "objects_verified": 0, "source_pages_checked": 0,
                "source_pages_verified": 0, "items": [],
                "errors": [{"id": None,
                            "reason": "manifest is not an object"}]}
    objects = manifest.get("objects") or []
    pages = manifest.get("source_pages") or []
    if not isinstance(objects, list) or not isinstance(pages, list):
        return {"status": "failed", "objects_checked": 0,
                "objects_verified": 0, "source_pages_checked": 0,
                "source_pages_verified": 0, "items": [],
                "errors": [{"id": None,
                            "reason": "objects/source_pages must be lists"}]}
    seen: set[str] = set()
    for item in objects:
        row = check_item(item, private_root, allowed_hosts, False)
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            if item["id"] in seen:
                row["errors"].append("duplicate id: %s" % item["id"])
                row["status"] = "failed"
            seen.add(item["id"])
        items.append(row)
    for item in pages:
        row = check_item(item, private_root, allowed_hosts, True)
        if isinstance(item, dict) and isinstance(item.get("id"), str):
            if item["id"] in seen:
                row["errors"].append("duplicate id: %s" % item["id"])
                row["status"] = "failed"
            seen.add(item["id"])
        items.append(row)
    for row in items:
        for reason in row["errors"]:
            errors.append({"id": row["id"], "reason": reason})
    verified_objects = sum(1 for r in items
                           if r["kind"] == "object" and r["status"] == "verified")
    verified_pages = sum(1 for r in items
                         if r["kind"] == "source_page" and r["status"] == "verified")
    return {
        "status": "verified" if not errors else "failed",
        "objects_checked": len(objects),
        "objects_verified": verified_objects,
        "source_pages_checked": len(pages),
        "source_pages_verified": verified_pages,
        "items": items,
        "errors": errors,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--manifest", required=True, type=Path,
                    help="provenance manifest JSON")
    ap.add_argument("--private-root", required=True, type=Path,
                    help="private storage root the manifest paths "
                    "resolve under")
    ap.add_argument("--allow-host", action="append", default=[],
                    help="exact official hostname for source page URLs, "
                    "repeatable")
    args = ap.parse_args(argv)
    if not args.manifest.is_file():
        print(f"ERROR: manifest not found: {args.manifest}", file=sys.stderr)
        return 2
    if not args.private_root.is_dir():
        print(f"ERROR: private root is not a directory: {args.private_root}",
              file=sys.stderr)
        return 2
    try:
        manifest = json.loads(args.manifest.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError) as exc:
        print(f"ERROR: manifest unreadable: {exc}", file=sys.stderr)
        return 2
    report = check_manifest(manifest, args.private_root, args.allow_host)
    print(json.dumps(report, indent=2))
    if report["status"] != "verified":
        print("FAIL: %d of %d items did not verify"
              % (len(report["errors"]),
                 report["objects_checked"] + report["source_pages_checked"]),
              file=sys.stderr)
        return 1
    print("verified: %d objects, %d source pages"
          % (report["objects_verified"], report["source_pages_verified"]))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
