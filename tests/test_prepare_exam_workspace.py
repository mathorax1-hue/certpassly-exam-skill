"""Synthetic tests for raw-exam workspace preparation. No real owner PDF text."""
from __future__ import annotations

import hashlib
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "prepare_exam_workspace.py"
spec = importlib.util.spec_from_file_location("prepare_exam_workspace", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)


class PrepareWorkspaceTests(unittest.TestCase):
    def test_copies_pdf_and_writes_rights(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw" / "SYN-100"
            (raw / "source").mkdir(parents=True)
            blob = b"%PDF-1.4 synthetic fixture " + (b"x" * 500)
            pdf = raw / "source" / "SYN-100.pdf"
            pdf.write_bytes(blob)
            digest = hashlib.sha256(blob).hexdigest()
            (raw / "manifest.json").write_text(json.dumps({
                "exam_code": "SYN-100",
                "vendor_slug": "example",
                "owner_rights_statement": "The owner affirmed permission to use the supplied PDFs on 2026-11-11.",
                "pdf_files": [{"name": "SYN-100.pdf", "sha256": digest, "bytes": len(blob)}],
            }), encoding="utf-8")
            ws = Path(tmp) / "ws"
            report = tool.prepare(raw, ws, "SYN-100", None)
            self.assertEqual(report["files"][0]["sha256"], digest)
            self.assertTrue((ws / "owner-files" / "SYN-100" / "SYN-100.pdf").is_file())
            yaml_text = (ws / "config" / "pipeline.yaml").read_text(encoding="utf-8")
            self.assertIn("owner affirmed permission", yaml_text)
            self.assertIn("brand: CertPassly", yaml_text)
            self.assertIn("disclaimer:", yaml_text)

    def test_copies_review_corrections(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw" / "SYN-100"
            (raw / "source").mkdir(parents=True)
            (raw / "review").mkdir()
            blob = b"%PDF-1.4 synthetic fixture " + (b"x" * 500)
            pdf = raw / "source" / "SYN-100.pdf"
            pdf.write_bytes(blob)
            digest = hashlib.sha256(blob).hexdigest()
            (raw / "manifest.json").write_text(json.dumps({
                "exam_code": "SYN-100",
                "vendor_slug": "example",
                "owner_rights_statement": "The owner affirmed permission to use the supplied PDFs on 2026-11-11.",
                "pdf_files": [{"name": "SYN-100.pdf", "sha256": digest, "bytes": len(blob)}],
            }), encoding="utf-8")
            (raw / "review" / "owner-corrections.json").write_text(json.dumps({
                "schema_version": 1,
                "exam_code": "SYN-100",
                "corrections": [],
            }), encoding="utf-8")
            ws = Path(tmp) / "ws"
            report = tool.prepare(raw, ws, "SYN-100", None)
            self.assertEqual(report["review_files"], ["owner-corrections.json"])
            dest = ws / "review" / "owner-corrections.json"
            self.assertTrue(dest.is_file())
            self.assertEqual(json.loads(dest.read_text())["corrections"], [])

    def test_copies_ai_reads_subdir(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw" / "SYN-100"
            (raw / "source").mkdir(parents=True)
            (raw / "review" / "ai-reads").mkdir(parents=True)
            blob = b"%PDF-1.4 synthetic fixture " + (b"x" * 500)
            (raw / "source" / "SYN-100.pdf").write_bytes(blob)
            digest = hashlib.sha256(blob).hexdigest()
            (raw / "manifest.json").write_text(json.dumps({
                "exam_code": "SYN-100",
                "vendor_slug": "example",
                "owner_rights_statement": "The owner affirmed permission to use the supplied PDFs on 2026-11-11.",
                "pdf_files": [{"name": "SYN-100.pdf", "sha256": digest, "bytes": len(blob)}],
            }), encoding="utf-8")
            (raw / "review" / "ai-reads.json").write_text(json.dumps({
                "schema_version": 1, "exam_code": "SYN-100", "items": []
            }), encoding="utf-8")
            (raw / "review" / "ai-reads" / "q001.json").write_text(json.dumps({
                "question_key": "q001", "transcribed_text": "sample",
                "confidence": 0.5, "source": "ai_vision", "image_sha256": ""
            }), encoding="utf-8")
            ws = Path(tmp) / "ws"
            report = tool.prepare(raw, ws, "SYN-100", None)
            self.assertIn("ai-reads.json", report["review_files"])
            self.assertIn("ai-reads/q001.json", report["review_files"])
            self.assertTrue((ws / "review" / "ai-reads.json").is_file())
            self.assertTrue((ws / "review" / "ai-reads" / "q001.json").is_file())

    def test_copies_researched_keys_overlay_from_repo_docs(self):
        # The overlay lives under docs/ in raw-exam, never under
        # exams/. prepare copies it from the repo root
        # (raw_dir.parent.parent when raw_dir is exams/<exam>) into
        # the workspace at the same docs/ path. Synthetic file only.
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            raw = repo / "exams" / "SYN-100"
            (raw / "source").mkdir(parents=True)
            blob = b"%PDF-1.4 synthetic fixture " + (b"x" * 500)
            (raw / "source" / "SYN-100.pdf").write_bytes(blob)
            digest = hashlib.sha256(blob).hexdigest()
            (raw / "manifest.json").write_text(json.dumps({
                "exam_code": "SYN-100",
                "vendor_slug": "example",
                "owner_rights_statement": "The owner affirmed permission.",
                "pdf_files": [{"name": "SYN-100.pdf", "sha256": digest, "bytes": len(blob)}],
            }), encoding="utf-8")
            rk_dir = repo / "docs" / "musi" / "researched-keys"
            rk_dir.mkdir(parents=True)
            (rk_dir / "SYN-100.json").write_text(json.dumps({
                "exam": "SYN-100",
                "keys": [{"question_key": "q001", "key": ["yes", "no", "yes"],
                          "type": "yes_no_matrix",
                          "status": "researched, not owner-confirmed",
                          "sources": [{"url": "https://learn.example.com/docs/page",
                                       "quote": "The official page states the answer."}]}],
            }), encoding="utf-8")
            ws = Path(tmp) / "ws"
            report = tool.prepare(raw, ws, "SYN-100", None)
            dest = ws / "docs" / "musi" / "researched-keys" / "SYN-100.json"
            self.assertEqual(report["researched_keys"], str(dest))
            self.assertTrue(dest.is_file())
            self.assertEqual(json.loads(dest.read_text())["keys"][0]["question_key"], "q001")

    def test_missing_researched_keys_overlay_is_none(self):
        # No overlay at the repo docs path: prepare still succeeds
        # and reports researched_keys as None; nothing is copied.
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            raw = repo / "exams" / "SYN-100"
            (raw / "source").mkdir(parents=True)
            blob = b"%PDF-1.4 synthetic fixture " + (b"x" * 500)
            (raw / "source" / "SYN-100.pdf").write_bytes(blob)
            digest = hashlib.sha256(blob).hexdigest()
            (raw / "manifest.json").write_text(json.dumps({
                "exam_code": "SYN-100",
                "vendor_slug": "example",
                "owner_rights_statement": "The owner affirmed permission.",
                "pdf_files": [{"name": "SYN-100.pdf", "sha256": digest, "bytes": len(blob)}],
            }), encoding="utf-8")
            ws = Path(tmp) / "ws"
            report = tool.prepare(raw, ws, "SYN-100", None)
            self.assertIsNone(report["researched_keys"])
            self.assertFalse((ws / "docs").exists())

    def test_copies_reviewed_reads_from_repo_docs(self):
        # Reviewed reads live under docs/ in raw-exam, never under
        # exams/. prepare copies them from the repo root into the
        # workspace at the same docs/ path, so the export loader
        # finds them under the workspace root. Synthetic file only.
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            raw = repo / "exams" / "SYN-100"
            (raw / "source").mkdir(parents=True)
            blob = b"%PDF-1.4 synthetic fixture " + (b"x" * 500)
            (raw / "source" / "SYN-100.pdf").write_bytes(blob)
            digest = hashlib.sha256(blob).hexdigest()
            (raw / "manifest.json").write_text(json.dumps({
                "exam_code": "SYN-100",
                "vendor_slug": "example",
                "owner_rights_statement": "The owner affirmed permission.",
                "pdf_files": [{"name": "SYN-100.pdf", "sha256": digest, "bytes": len(blob)}],
            }), encoding="utf-8")
            reads_dir = repo / "docs" / "musi" / "reads" / "SYN-100"
            reads_dir.mkdir(parents=True)
            (reads_dir / "p-9_9.txt").write_text(
                "source: musi_review\nquestion_key: q001\nimage: p-9_9.jpg\n"
                "image_sha256: abc\nkind: exhibit_sample\n\nSample exhibit text.\n",
                encoding="utf-8")
            ws = Path(tmp) / "ws"
            report = tool.prepare(raw, ws, "SYN-100", None)
            dest = ws / "docs" / "musi" / "reads" / "SYN-100" / "p-9_9.txt"
            self.assertEqual(report["reviewed_reads"], ["p-9_9.txt"])
            self.assertTrue(dest.is_file())
            self.assertIn("source: musi_review", dest.read_text(encoding="utf-8"))

    def test_missing_reviewed_reads_is_empty(self):
        # No reads at the repo docs path: prepare still succeeds and
        # reports reviewed_reads as an empty list; nothing is copied.
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            raw = repo / "exams" / "SYN-100"
            (raw / "source").mkdir(parents=True)
            blob = b"%PDF-1.4 synthetic fixture " + (b"x" * 500)
            (raw / "source" / "SYN-100.pdf").write_bytes(blob)
            digest = hashlib.sha256(blob).hexdigest()
            (raw / "manifest.json").write_text(json.dumps({
                "exam_code": "SYN-100",
                "vendor_slug": "example",
                "owner_rights_statement": "The owner affirmed permission.",
                "pdf_files": [{"name": "SYN-100.pdf", "sha256": digest, "bytes": len(blob)}],
            }), encoding="utf-8")
            ws = Path(tmp) / "ws"
            report = tool.prepare(raw, ws, "SYN-100", None)
            self.assertEqual(report["reviewed_reads"], [])
            self.assertFalse((ws / "docs").exists())

    def test_copies_domain_list_from_repo_docs(self):
        # The official domain list lives under docs/ in raw-exam, never
        # under exams/. prepare copies it to <workspace>/domains.json,
        # the path the domain mapper reads. Synthetic file only.
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            raw = repo / "exams" / "SYN-100"
            (raw / "source").mkdir(parents=True)
            blob = b"%PDF-1.4 synthetic fixture " + (b"x" * 500)
            (raw / "source" / "SYN-100.pdf").write_bytes(blob)
            digest = hashlib.sha256(blob).hexdigest()
            (raw / "manifest.json").write_text(json.dumps({
                "exam_code": "SYN-100",
                "vendor_slug": "example",
                "owner_rights_statement": "The owner affirmed permission.",
                "pdf_files": [{"name": "SYN-100.pdf", "sha256": digest, "bytes": len(blob)}],
            }), encoding="utf-8")
            dom_dir = repo / "docs" / "musi" / "domains"
            dom_dir.mkdir(parents=True)
            (dom_dir / "SYN-100.json").write_text(json.dumps({
                "exam": "SYN-100",
                "domains": [
                    {"domain_key": "D1", "domain_name": "Architecture and Technologies"},
                    {"domain_key": "D4", "domain_name": "Troubleshooting and Repair"},
                    {"domain_key": "D7", "domain_name": "Monitoring and Alarms"},
                ],
            }), encoding="utf-8")
            ws = Path(tmp) / "ws"
            report = tool.prepare(raw, ws, "SYN-100", None)
            dest = ws / "domains.json"
            self.assertEqual(report["domain_list"], str(dest))
            self.assertTrue(dest.is_file())
            self.assertEqual(
                json.loads(dest.read_text())["domains"][0]["domain_name"],
                "Architecture and Technologies")

    def test_missing_domain_list_is_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            raw = repo / "exams" / "SYN-100"
            (raw / "source").mkdir(parents=True)
            blob = b"%PDF-1.4 synthetic fixture " + (b"x" * 500)
            (raw / "source" / "SYN-100.pdf").write_bytes(blob)
            digest = hashlib.sha256(blob).hexdigest()
            (raw / "manifest.json").write_text(json.dumps({
                "exam_code": "SYN-100",
                "vendor_slug": "example",
                "owner_rights_statement": "The owner affirmed permission.",
                "pdf_files": [{"name": "SYN-100.pdf", "sha256": digest, "bytes": len(blob)}],
            }), encoding="utf-8")
            ws = Path(tmp) / "ws"
            report = tool.prepare(raw, ws, "SYN-100", None)
            self.assertIsNone(report["domain_list"])
            self.assertFalse((ws / "domains.json").exists())

    def test_copied_domain_list_assigns_no_question(self):
        # After prepare copies the domain list, running the mapper with
        # no reviewed mapping file leaves every question domain_unmapped,
        # including q008 (the 2V0-21.23 case tied across D1, D4 and D7
        # by the old keyword trial).
        map_script = Path(__file__).resolve().parents[1] / "scripts" / "map_exam_domains.py"
        map_spec = importlib.util.spec_from_file_location("map_exam_domains", map_script)
        mapper = importlib.util.module_from_spec(map_spec)
        map_spec.loader.exec_module(mapper)
        with tempfile.TemporaryDirectory() as tmp:
            repo = Path(tmp) / "repo"
            raw = repo / "exams" / "SYN-100"
            (raw / "source").mkdir(parents=True)
            blob = b"%PDF-1.4 synthetic fixture " + (b"x" * 500)
            (raw / "source" / "SYN-100.pdf").write_bytes(blob)
            digest = hashlib.sha256(blob).hexdigest()
            (raw / "manifest.json").write_text(json.dumps({
                "exam_code": "SYN-100",
                "vendor_slug": "example",
                "owner_rights_statement": "The owner affirmed permission.",
                "pdf_files": [{"name": "SYN-100.pdf", "sha256": digest, "bytes": len(blob)}],
            }), encoding="utf-8")
            dom_dir = repo / "docs" / "musi" / "domains"
            dom_dir.mkdir(parents=True)
            (dom_dir / "SYN-100.json").write_text(json.dumps({
                "exam": "SYN-100",
                "domains": [
                    {"domain_key": "D1", "domain_name": "Architecture and Technologies"},
                    {"domain_key": "D4", "domain_name": "Troubleshooting and Repair"},
                    {"domain_key": "D7", "domain_name": "Monitoring and Alarms"},
                ],
            }), encoding="utf-8")
            ws = Path(tmp) / "ws"
            tool.prepare(raw, ws, "SYN-100", None)
            questions = Path(tmp) / "questions.json"
            questions.write_text(json.dumps({
                "exam": {"exam_code": "SYN-100"},
                "questions": [{"question_key": "q008"}, {"question_key": "q009"}],
            }), encoding="utf-8")
            out = Path(tmp) / "report.json"
            out_q = Path(tmp) / "mapped-questions.json"
            rc = mapper.main(["--questions", str(questions),
                              "--domains", str(ws / "domains.json"),
                              "--out", str(out), "--out-questions", str(out_q)])
            self.assertEqual(rc, 2)
            report = json.loads(out.read_text())
            self.assertEqual(report["mapped_count"], 0)
            self.assertEqual(report["unmapped_count"], 2)
            self.assertIn("q008", {row["question_key"] for row in report["unmapped"]})
            saved = json.loads(out_q.read_text())
            for q in saved["questions"]:
                self.assertNotIn("domain", q)

    def test_rejects_git_lfs_pointer(self):
        with tempfile.TemporaryDirectory() as tmp:
            raw = Path(tmp) / "raw" / "SYN-100"
            (raw / "source").mkdir(parents=True)
            pointer = b"version https://git-lfs.github.com/spec/v1\noid sha256:" + b"ab" * 32 + b"\nsize 12\n"
            (raw / "source" / "SYN-100.pdf").write_bytes(pointer)
            (raw / "manifest.json").write_text(json.dumps({
                "exam_code": "SYN-100",
                "vendor_slug": "example",
                "owner_rights_statement": "The owner affirmed permission.",
                "pdf_files": [{"name": "SYN-100.pdf", "sha256": "00", "bytes": 12}],
            }), encoding="utf-8")
            with self.assertRaises(SystemExit):
                tool.prepare(raw, Path(tmp) / "ws", "SYN-100", None)


if __name__ == "__main__":
    unittest.main()
