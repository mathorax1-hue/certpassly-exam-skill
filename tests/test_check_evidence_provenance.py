"""Evidence provenance checker tests (t114 M2-13).

The checker verifies actual approved objects by SHA-256 and size
using private storage, and verifies the CISA source page
separately. All fixtures are synthetic: fake object bytes and a
fake source page in temp directories. No real object, no real
source page, and no signed URL is used here.
"""
from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
spec = importlib.util.spec_from_file_location(
    "check_evidence_provenance",
    SCRIPTS / "check_evidence_provenance.py")
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

HOST = ["docs.acmecloud.example"]
PAGE_URL = "https://docs.acmecloud.example/cert/associate/guide"
PAGE_BYTES = b"<html><body>Acme Cloud Certified Associate guide.</body></html>"
OBJECT_BYTES = b"approved-object-bytes-for-synthetic-short-code"


def _digest(blob: bytes) -> str:
    return hashlib.sha256(blob).hexdigest()


def _manifest(objects=None, pages=None):
    return {"schema_version": 1,
            "objects": objects or [],
            "source_pages": pages or []}


def _object_entry(item_id, rel, blob):
    return {"id": item_id, "private_path": rel,
            "sha256": _digest(blob), "size_bytes": len(blob)}


def _page_entry(item_id, rel, blob, url=PAGE_URL):
    entry = _object_entry(item_id, rel, blob)
    entry["source_url"] = url
    return entry


class CheckEvidenceProvenanceTests(unittest.TestCase):
    def _run(self, manifest, root):
        manifest_path = root / "manifest.json"
        manifest_path.write_text(json.dumps(manifest), encoding="utf-8")
        code = tool.main(["--manifest", str(manifest_path),
                          "--private-root", str(root),
                          "--allow-host", "docs.acmecloud.example"])
        return code

    def test_stored_pointer_with_no_object_fails(self):
        # A pointer whose object is absent must fail: the hash
        # alone does not prove the object.
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = _manifest(objects=[
                _object_entry("short-code-abc", "objects/abc.bin",
                              OBJECT_BYTES)])
            code = self._run(manifest, root)
            self.assertEqual(code, 1)

    def test_successful_exact_byte_restore_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "objects").mkdir()
            (root / "objects" / "abc.bin").write_bytes(OBJECT_BYTES)
            manifest = _manifest(objects=[
                _object_entry("short-code-abc", "objects/abc.bin",
                              OBJECT_BYTES)])
            code = self._run(manifest, root)
            self.assertEqual(code, 0)

    def test_hash_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "objects").mkdir()
            (root / "objects" / "abc.bin").write_bytes(b"different bytes")
            manifest = _manifest(objects=[
                _object_entry("short-code-abc", "objects/abc.bin",
                              OBJECT_BYTES)])
            code = self._run(manifest, root)
            self.assertEqual(code, 1)

    def test_size_mismatch_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "objects").mkdir()
            (root / "objects" / "abc.bin").write_bytes(OBJECT_BYTES)
            entry = _object_entry("short-code-abc", "objects/abc.bin",
                                  OBJECT_BYTES)
            entry["size_bytes"] = len(OBJECT_BYTES) + 10
            manifest = _manifest(objects=[entry])
            code = self._run(manifest, root)
            self.assertEqual(code, 1)

    def test_path_escape_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = _manifest(objects=[
                _object_entry("short-code-abc", "../outside.bin",
                              OBJECT_BYTES)])
            code = self._run(manifest, root)
            self.assertEqual(code, 1)
            manifest = _manifest(objects=[
                _object_entry("short-code-abc", "/etc/passwd",
                              OBJECT_BYTES)])
            code = self._run(manifest, root)
            self.assertEqual(code, 1)

    def test_source_page_missing_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            manifest = _manifest(pages=[
                _page_entry("cisa-source-page", "pages/cisa.html",
                            PAGE_BYTES)])
            code = self._run(manifest, root)
            self.assertEqual(code, 1)

    def test_source_page_verified_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pages").mkdir()
            (root / "pages" / "cisa.html").write_bytes(PAGE_BYTES)
            manifest = _manifest(pages=[
                _page_entry("cisa-source-page", "pages/cisa.html",
                            PAGE_BYTES)])
            code = self._run(manifest, root)
            self.assertEqual(code, 0)

    def test_source_page_non_official_host_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "pages").mkdir()
            (root / "pages" / "cisa.html").write_bytes(PAGE_BYTES)
            manifest = _manifest(pages=[
                _page_entry("cisa-source-page", "pages/cisa.html",
                            PAGE_BYTES,
                            url="https://blog.example.com/acme-guide")])
            code = self._run(manifest, root)
            self.assertEqual(code, 1)

    def test_duplicate_id_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "objects").mkdir()
            (root / "objects" / "abc.bin").write_bytes(OBJECT_BYTES)
            (root / "objects" / "def.bin").write_bytes(OBJECT_BYTES)
            manifest = _manifest(objects=[
                _object_entry("short-code-abc", "objects/abc.bin",
                              OBJECT_BYTES),
                _object_entry("short-code-abc", "objects/def.bin",
                              OBJECT_BYTES)])
            code = self._run(manifest, root)
            self.assertEqual(code, 1)

    def test_check_manifest_reports_counts(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            (root / "objects").mkdir()
            (root / "objects" / "abc.bin").write_bytes(OBJECT_BYTES)
            manifest = _manifest(objects=[
                _object_entry("short-code-abc", "objects/abc.bin",
                              OBJECT_BYTES)])
            report = tool.check_manifest(manifest, root, HOST)
            self.assertEqual(report["status"], "verified")
            self.assertEqual(report["objects_checked"], 1)
            self.assertEqual(report["objects_verified"], 1)
            self.assertEqual(report["source_pages_checked"], 0)


if __name__ == "__main__":
    unittest.main()
