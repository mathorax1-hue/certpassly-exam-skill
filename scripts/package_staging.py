"""Deterministic package staging packer (t183 Builder, Main operates).

Assembles pinned input files into a staging directory with a sha256
inventory. Same inputs always produce byte-identical staging and
inventory, so two clean assemblies can be compared by digest. Refuses
zero inventory, missing or tampered inputs, duplicate paths, secret
shaped file names, and any output path inside ready-exams: staging is
not publication, and nothing here promotes or publishes.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

SECRET_NAME = re.compile(
    r"(secret|token|password|credential|\.pem$|\.key$|id_rsa)", re.I)


def _sha256(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def assemble(inputs, out_dir):
    """Stage inputs into out_dir. inputs: [{path, source, sha256}].

    Every input pin is verified before anything is written. Returns
    the inventory dict; also writes inventory.json into out_dir.
    """
    out_dir = Path(out_dir)
    if "ready-exams" in out_dir.parts:
        raise ValueError("staging output must not be inside ready-exams")
    if not inputs:
        raise ValueError("zero inventory: nothing to stage")
    paths = [item["path"] for item in inputs]
    if len(set(paths)) != len(paths):
        raise ValueError("duplicate staging paths are not allowed")
    staged = []
    for item in sorted(inputs, key=lambda i: i["path"]):
        rel = item["path"]
        if rel.startswith("/") or ".." in Path(rel).parts:
            raise ValueError("unsafe staging path: %s" % rel)
        if SECRET_NAME.search(rel):
            raise ValueError("secret shaped file must not be staged: %s" % rel)
        data = Path(item["source"]).read_bytes()
        digest = _sha256(data)
        if digest != item["sha256"]:
            raise ValueError(
                "pin mismatch for %s: expected %s got %s"
                % (rel, item["sha256"], digest))
        staged.append((rel, data, digest))
    if out_dir.exists() and any(out_dir.iterdir()):
        raise ValueError("staging output is not empty: %s" % out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    files = []
    for rel, data, digest in staged:
        target = out_dir / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_bytes(data)
        files.append({"path": rel, "sha256": digest, "bytes": len(data)})
    inventory = {"schema": 1, "files": files,
                 "digest": _sha256(json.dumps(files, sort_keys=True)
                                   .encode("utf-8"))}
    (out_dir / "inventory.json").write_text(
        json.dumps(inventory, indent=1, sort_keys=True) + "\n",
        encoding="utf-8")
    return inventory


def verify_staging(out_dir):
    """Recompute every staged file hash against inventory.json."""
    out_dir = Path(out_dir)
    inventory = json.loads(
        (out_dir / "inventory.json").read_text(encoding="utf-8"))
    if not inventory.get("files"):
        raise ValueError("zero inventory in staging")
    for entry in inventory["files"]:
        data = (out_dir / entry["path"]).read_bytes()
        if _sha256(data) != entry["sha256"] or len(data) != entry["bytes"]:
            raise ValueError("staged file tampered: %s" % entry["path"])
    digest = _sha256(json.dumps(inventory["files"], sort_keys=True)
                     .encode("utf-8"))
    if digest != inventory["digest"]:
        raise ValueError("inventory digest mismatch")
    return inventory
