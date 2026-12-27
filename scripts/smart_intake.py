#!/usr/bin/env python3
"""Hash-bound PDF identity checks and non-destructive intake reconciliation.

  python scripts/smart_intake.py check --manifest MANIFEST --source-dir DIR
  python scripts/smart_intake.py prepare --catalog CATALOG --mapping MAPPING --output PRIVATE_NEW_DIR

Catalog entries contain exam_code, manifest and source_dir. Mapping entries are
explicit and bind every source PDF by SHA-256. Original files are never changed.
Exit codes: 0 admitted/prepared; 2 rejected or identity mismatch.
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from automation_common import ident, load, new_dir, now, policy_reason, safe_code, sha, write
import fleet_recovery as fr

KINDS = {"swap", "version_reconciliation", "identity_alias"}
MAPPING_FIELDS = {"declared_exam", "target_exam", "kind", "source_sha256",
                  "header_code", "header_name", "reason", "evidence"}


def read_sources(manifest_path, source_dir, cached=None):
    manifest_path, source_dir = Path(manifest_path), Path(source_dir)
    manifest = load(manifest_path)
    code = safe_code(manifest.get("exam_code"))
    files = manifest.get("pdf_files")
    if not isinstance(files, list) or not files:
        raise ValueError("manifest has no PDFs")
    sources = []
    seen = set()
    for i, f in enumerate(files):
        name = f.get("name")
        if not isinstance(name, str) or Path(name).name != name or "\\" in name or name in seen or name in ("", ".", ".."):
            raise ValueError("unsafe or duplicate source name")
        seen.add(name)
        p = source_dir / name
        if p.is_symlink() or not p.is_file():
            raise ValueError("source must be a regular file")
        data = p.read_bytes()
        h = sha(data)
        if h != f.get("sha256") or len(data) != f.get("bytes"):
            raise ValueError("source bytes differ from manifest")
        if cached is not None and i in cached:
            if cached[i].get("sha256") != h:
                raise ValueError("cached extraction hash differs")
            pages = cached[i]["pages"]
        else:
            import pymupdf
            pages = []
            with pymupdf.open(stream=data, filetype="pdf") as doc:
                if doc.needs_pass or not len(doc):
                    raise ValueError("encrypted or empty PDF")
                for pi in range(min(2, len(doc))):
                    t = doc[pi].get_text("text")
                    pages.append({"page": pi + 1, "native": t, "text": t})
        sources.append({"name": name, "sha256": h, "bytes": len(data),
                        "headers": fr.header_metadata(pages), "data": data})
    return manifest, code, sources


def check(manifest_path, source_dir, catalog=None, cached=None, alias=None):
    manifest, code, sources = read_sources(manifest_path, source_dir, cached)
    findings = []
    reason = policy_reason(code)
    if reason:
        findings.append({"kind": "policy_hold", "reason": reason})
    for s in sources:
        headers = s["headers"]
        found = headers.get("exam code", [])
        if alias is not None:
            ok = alias_matches(alias, code, s["sha256"], headers)
        else:
            ok = not fr.identity_holds(code, headers, source_name=s["name"], vendor=manifest.get("vendor_slug"))
        if not found:
            findings.append({"kind": "header_missing", "source": s["name"],
                             "reason": "PDF has no explicit exam-code header"})
        elif not ok:
            kind = "source_exam_code_mismatch"
            actual = found[0] if len(found) == 1 else None
            if actual:
                strip_version = lambda x: re.sub(r"[-.]?\d+(?:\.\d+)+$", "", ident(x))
                if strip_version(actual) == strip_version(code) and strip_version(code) != ident(code):
                    kind = "version_mismatch"
                elif re.search(r"\.\d+$", actual) and re.sub(r"\d+$", "", actual) == re.sub(r"\d+$", "", code):
                    kind = "version_mismatch"
                if catalog:
                    matches = [c for c in catalog if ident(c) == ident(actual)]
                    if len(matches) == 1:
                        kind = "matches_another_catalog_exam" if kind != "version_mismatch" else kind
            findings.append({"kind": kind, "source": s["name"], "declared": code, "found": found})
    blocking = [f for f in findings if f["kind"] != "header_missing"]
    return {"exam_code": code, "status": "held" if blocking else "pass", "findings": findings,
            "sources": [{k: s[k] for k in ("name", "sha256", "bytes", "headers")} for s in sources]}


def alias_matches(alias, code, source_hash, headers):
    return (isinstance(alias, dict) and ident(alias.get("target_exam")) == ident(code)
            and source_hash in alias.get("source_sha256", [])
            and headers.get("exam code") == [alias.get("header_code")]
            and headers.get("exam name") == [alias.get("header_name")])


def validate_mapping(mapping):
    if not isinstance(mapping, dict) or set(mapping) != {"schema", "entries"} or mapping["schema"] != "intake-mapping-v1":
        raise ValueError("invalid intake mapping")
    if not isinstance(mapping["entries"], list):
        raise ValueError("invalid intake mapping entries")
    result = {}
    targets = set()
    for e in mapping["entries"]:
        if not isinstance(e, dict) or set(e) != MAPPING_FIELDS or e["kind"] not in KINDS:
            raise ValueError("invalid intake mapping entry")
        a, b = safe_code(e["declared_exam"]), safe_code(e["target_exam"])
        if a in result or ident(b) in targets:
            raise ValueError("duplicate intake mapping")
        reason = policy_reason(a, b, e["header_code"], e["header_name"])
        if reason:
            raise ValueError(reason)
        if (not isinstance(e["source_sha256"], list) or not e["source_sha256"]
                or any(not isinstance(h, str) or not re.fullmatch(r"[a-f0-9]{64}", h) for h in e["source_sha256"])):
            raise ValueError("mapping must bind source hashes")
        for k in ("header_code", "header_name", "reason", "evidence"):
            if not isinstance(e[k], str) or not e[k].strip():
                raise ValueError("mapping field missing: " + k)
        if e["kind"] == "identity_alias" and a != b:
            raise ValueError("identity alias must retain its catalog identifier")
        if e["kind"] != "identity_alias" and a == b:
            raise ValueError("reconciliation must change the exam identifier")
        result[a] = e
        targets.add(ident(b))
    return result


def prepare(catalog, mapping, output):
    """Create a separate intake workspace for every mapped catalog entry."""
    entries = validate_mapping(mapping)
    if not isinstance(catalog, list):
        raise ValueError("catalog must be a list")
    by_code = {}
    for c in catalog:
        code = safe_code(c["exam_code"])
        if code in by_code:
            raise ValueError("duplicate catalog entry")
        by_code[code] = c
    prepared = []
    for declared, e in entries.items():
        if declared not in by_code:
            raise ValueError("mapped exam missing from catalog: " + declared)
        target = e["target_exam"]
        if target != declared and target in by_code and target not in entries:
            raise ValueError("target exam already exists in catalog: " + target)
        c = by_code[declared]
        manifest, _, sources = read_sources(c["manifest"], c["source_dir"])
        if manifest["exam_code"] != declared:
            raise ValueError("catalog and manifest disagree")
        if [s["sha256"] for s in sources] != e["source_sha256"]:
            raise ValueError("mapping source hash mismatch")
        for s in sources:
            if not alias_matches(e, target, s["sha256"], s["headers"]):
                raise ValueError("mapping does not match PDF header")
            if e["kind"] != "identity_alias":
                if fr.identity_holds(target, s["headers"], source_name=s["name"], vendor=manifest.get("vendor_slug")):
                    raise ValueError("target exam does not match PDF header")
            if e["kind"] == "identity_alias":
                filename = re.sub(r"\s*\(\d+\s+Questions\)\.pdf$|\.pdf$", "", s["name"], flags=re.I)
                norm = lambda x: re.findall(r"[a-z0-9]+", x.casefold())
                if norm(filename) != norm(e["header_name"]):
                    raise ValueError("alias filename does not match PDF credential")
        prepared.append((c, e, manifest, sources))

    out = new_dir(output)
    records = []
    for c, e, manifest, sources in prepared:
        target = e["target_exam"]
        folder = out / target
        original = Path(c["manifest"]).read_bytes()
        write(folder / "original-manifest.json", original)
        derived = copy.deepcopy(manifest)
        derived["exam_code"] = target
        derived["intake_reconciliation"] = {
            "declared_exam": e["declared_exam"], "target_exam": target, "kind": e["kind"],
            "original_manifest_sha256": sha(original), "reason": e["reason"], "evidence": e["evidence"]}
        for s in sources:
            write(folder / "source" / s["name"], s["data"])
        write(folder / "manifest.json", derived)
        alias_path = None
        if e["kind"] == "identity_alias":
            alias_path = folder / "identity-alias.json"
            write(alias_path, e)
        records.append({"declared_exam": e["declared_exam"], "exam_code": target, "kind": e["kind"],
                        "manifest": str(folder / "manifest.json"), "source_dir": str(folder / "source"),
                        "identity_alias": str(alias_path) if alias_path else None,
                        "source_sha256": e["source_sha256"]})
    result = {"schema": "prepared-intake-v1", "created_at": now(), "entries": records,
              "originals_modified": False}
    write(out / "intake.json", result)
    return result


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="action", required=True)
    c = sub.add_parser("check")
    c.add_argument("--manifest", required=True)
    c.add_argument("--source-dir", required=True)
    c.add_argument("--identity-alias")
    p = sub.add_parser("prepare")
    p.add_argument("--catalog", required=True)
    p.add_argument("--mapping", required=True)
    p.add_argument("--output", required=True)
    args = ap.parse_args(argv)
    try:
        if args.action == "check":
            result = check(args.manifest, args.source_dir,
                           alias=load(args.identity_alias) if args.identity_alias else None)
            print(json.dumps(result, ensure_ascii=False))
            return 0 if result["status"] == "pass" else 2
        result = prepare(load(args.catalog), load(args.mapping), args.output)
        print(json.dumps({"status": "prepared", "exams": [e["exam_code"] for e in result["entries"]]}))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(json.dumps({"status": "failed", "error": type(e).__name__, "reason": str(e)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
