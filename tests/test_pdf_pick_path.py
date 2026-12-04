"""Tests for ORDER-012 item 4 (p038): the PDF pick path.

(a) verify() drives a PDF pick through the quote check to the receipt
gate: a synthetic PDF source (fitz-built, quote present in the
extracted text, quote NOT in the raw bytes) plus a supporting receipt
reaches researched_official. (b) The same PDF pick with no supporting
receipt stays researched_unverified: never official, never guessed.
(c) fetch_sources.ensure() saves a PDF source as raw bytes, so the
saved sha256 is the hash of the fetched bytes and page_text() can
find the quote in it. (d) page_text() on an HTML source is unchanged,
and on a PDF without the skill module it fails closed (empty text,
quote check rejects the pick). All fixtures are synthetic; no real
exam text or key is used.
"""
import hashlib
import http.server
import importlib.util
import json
import os
import sys
import tempfile
import threading
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor" / "certpassly-exam-pipeline"
SCRIPTS = VENDOR / "scripts"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(SCRIPTS))

import capture_official_source as capture

PDF_URL = "https://learn.microsoft.com/synthetic.pdf"
PDF_QUOTE = "Synthetic PDF proof quote"
PDF_HOSTS = ["learn.microsoft.com"]
HTML_URL = "https://learn.microsoft.com/synthetic"
HTML_QUOTE = "Synthetic proof quote"
HTML_BLOB = b"<html><body>Synthetic proof quote</body></html>"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


AR = _load("answer_research_pdf_pick", SCRIPTS / "answer_research.py")
FS = _load("fetch_sources_pdf_pick", SCRIPTS / "fetch_sources.py")


def _make_pdf_blob(text):
    import fitz
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), text)
    return doc.tobytes()


def _make_pdf_receipt(folder, url=PDF_URL, quote=PDF_QUOTE, blob=None):
    blob = blob if blob is not None else _make_pdf_blob(quote)
    receipt = capture.receipt_from_bytes(
        url, blob, quote, PDF_HOSTS,
        content_type="application/pdf", mode="downloaded")
    return capture.save_private_capture(Path(folder), "pdfsample", blob, receipt)


@unittest.skipUnless(importlib.util.find_spec("fitz") is not None,
                     "PyMuPDF (fitz) is not installed")
class PdfPickVerifyTests(unittest.TestCase):
    """p038 (a) and (b): verify() on a PDF pick."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root = self.base / "root"
        self.out = self.root / "out" / "TEST"
        (self.out / "extracted").mkdir(parents=True)
        (self.out / "authoring").mkdir(parents=True)
        (self.out / "answer_research").mkdir(parents=True)
        sources_dir = self.root / "sources" / "microsoft"
        sources_dir.mkdir(parents=True)
        self.pdf_blob = _make_pdf_blob(PDF_QUOTE)
        # The quote is in the extracted text but NOT in the raw
        # bytes: fitz Flate-compresses the content stream. This is
        # what made the old page_text() (UTF-8 read) reject the pick.
        self.assertNotIn(PDF_QUOTE.encode(), self.pdf_blob)
        self.assertIn(
            PDF_QUOTE,
            capture.normalized_text(self.pdf_blob, "application/pdf"))
        (sources_dir / "synthetic.pdf").write_bytes(self.pdf_blob)
        sidecar = {"url": PDF_URL, "path": "synthetic.pdf",
                   "sha256": hashlib.sha256(self.pdf_blob).hexdigest()}
        (sources_dir / "synthetic.pdf.json").write_text(
            json.dumps(sidecar), encoding="utf-8")
        item = {"kind": "text", "type": None, "stem": "Synthetic stem",
                "options": {"a": "First option", "b": "Second option"},
                "regions": [], "images": []}
        candidates = {"q001": {
            "item": item,
            "candidates": [{"url": PDF_URL,
                            "saved_path": "sources/microsoft/synthetic.pdf",
                            "sha256": sidecar["sha256"],
                            "lines": [PDF_QUOTE]}],
            "searched": [{"url": PDF_URL,
                          "saved_path": "sources/microsoft/synthetic.pdf",
                          "sha256": sidecar["sha256"],
                          "result": "1 matching lines"}],
            "rejected": [], "notes": [], "proposed_boxes": []}}
        (self.out / "answer_research" / "candidates.json").write_text(
            json.dumps(candidates), encoding="utf-8")
        pick = {"q001": {"key": ["A"], "source_url": PDF_URL,
                         "quote": PDF_QUOTE, "confidence": "high"}}
        (self.out / "authoring" / "answer_research.json").write_text(
            json.dumps(pick), encoding="utf-8")
        paths_mod = sys.modules["paths"]
        self._old_root = paths_mod.root()
        self._paths_mod = paths_mod
        paths_mod.set_root(str(self.root))
        self._old_env = os.environ.pop("CERTPASSLY_RECEIPTS_DIR", None)

    def tearDown(self):
        self._paths_mod.set_root(self._old_root)
        if self._old_env is not None:
            os.environ["CERTPASSLY_RECEIPTS_DIR"] = self._old_env
        else:
            os.environ.pop("CERTPASSLY_RECEIPTS_DIR", None)
        self.tmp.cleanup()

    def _verify(self, receipts_dir=None):
        return AR.verify(str(self.out), "microsoft", "TEST",
                         root=str(self.root), receipts_dir=receipts_dir)

    def test_pdf_pick_with_receipt_is_official(self):
        receipts = self.base / "receipts"
        receipts.mkdir()
        _make_pdf_receipt(receipts, blob=self.pdf_blob)
        result = self._verify(receipts)
        self.assertEqual(result["q001"]["status"], "researched_official")
        self.assertEqual(result["q001"]["key_source"], "researched_official")
        self.assertEqual(result["q001"]["key"],
                         {"correct_option_ids": ["a"]})
        self.assertEqual(result["q001"]["sha256"],
                         hashlib.sha256(self.pdf_blob).hexdigest())

    def test_pdf_pick_without_receipts_dir_is_unverified_not_official(self):
        result = self._verify(None)
        self.assertEqual(result["q001"]["status"], "researched_unverified")
        self.assertEqual(result["q001"]["key"],
                         {"correct_option_ids": ["a"]})
        self.assertIn("receipt", result["q001"]["note"])

    def test_pdf_pick_with_empty_receipts_dir_is_unverified(self):
        receipts = self.base / "receipts"
        receipts.mkdir()
        result = self._verify(receipts)
        self.assertEqual(result["q001"]["status"], "researched_unverified")

    def test_pdf_pick_with_receipt_for_other_quote_is_unverified(self):
        receipts = self.base / "receipts"
        receipts.mkdir()
        _make_pdf_receipt(receipts, quote="A different synthetic line")
        result = self._verify(receipts)
        self.assertEqual(result["q001"]["status"], "researched_unverified")


@unittest.skipUnless(importlib.util.find_spec("fitz") is not None,
                     "PyMuPDF (fitz) is not installed")
class PdfPageTextTests(unittest.TestCase):
    """p038 (d): page_text() extracts a PDF and fails closed."""

    def test_page_text_finds_quote_in_pdf_bytes(self):
        blob = _make_pdf_blob(PDF_QUOTE)
        self.assertNotIn(PDF_QUOTE.encode(), blob)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "synthetic.pdf"
            path.write_bytes(blob)
            self.assertIn(AR.norm(PDF_QUOTE), AR.page_text({"path": str(path)}))

    def test_page_text_on_pdf_without_skill_module_is_empty(self):
        # Standalone upstream checkout: the skill module cannot be
        # loaded, so the quote check must fail closed, never guess.
        blob = _make_pdf_blob(PDF_QUOTE)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "synthetic.pdf"
            path.write_bytes(blob)
            orig = AR._load_verify_saved_receipts
            try:
                AR._load_verify_saved_receipts = lambda: None
                self.assertEqual(AR.page_text({"path": str(path)}), "")
            finally:
                AR._load_verify_saved_receipts = orig


class HtmlPageTextTests(unittest.TestCase):
    """p038 (d): page_text() on an HTML source is unchanged."""

    def test_page_text_finds_quote_in_html(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "synthetic.html"
            path.write_bytes(HTML_BLOB)
            self.assertIn(AR.norm(HTML_QUOTE),
                          AR.page_text({"path": str(path)}))


@unittest.skipUnless(importlib.util.find_spec("fitz") is not None,
                     "PyMuPDF (fitz) is not installed")
class PdfFetchSourcesTests(unittest.TestCase):
    """p038 (c): ensure() saves a PDF source as raw bytes."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.pdf_blob = _make_pdf_blob(PDF_QUOTE)
        self.assertNotIn(PDF_QUOTE.encode(), self.pdf_blob)

        class Handler(http.server.BaseHTTPRequestHandler):
            blob = self.pdf_blob

            def log_message(self, *args):
                pass

            def do_GET(self):
                self.send_response(200)
                self.send_header("Content-Type", "application/pdf")
                self.send_header("Content-Length", str(len(self.blob)))
                self.end_headers()
                self.wfile.write(self.blob)

        self.server = http.server.ThreadingHTTPServer(
            ("127.0.0.1", 0), Handler)
        self.thread = threading.Thread(target=self.server.serve_forever,
                                       daemon=True)
        self.thread.start()
        self.url = (f"http://127.0.0.1:{self.server.server_address[1]}"
                    "/synthetic.pdf")
        paths_mod = sys.modules["paths"]
        self._old_root = paths_mod.root()
        self._paths_mod = paths_mod
        paths_mod.set_root(str(self.base))

    def tearDown(self):
        self.server.shutdown()
        self.server.server_close()
        self.thread.join(timeout=5)
        self._paths_mod.set_root(self._old_root)
        self.tmp.cleanup()

    def test_ensure_saves_pdf_raw_bytes(self):
        meta = FS.ensure(self.url, "microsoft", offline=False, renderer=None)
        saved = Path(meta["path"])
        self.assertEqual(saved.suffix, ".pdf")
        # The saved bytes are exactly the fetched bytes: the sidecar
        # sha256 is the hash of the raw PDF, and the quote is found
        # in the extracted text, not in the raw bytes.
        self.assertEqual(saved.read_bytes(), self.pdf_blob)
        self.assertEqual(meta["sha256"],
                         hashlib.sha256(self.pdf_blob).hexdigest())
        self.assertEqual(meta["method"], "plain fetch (PDF, raw bytes)")
        self.assertIsNone(meta["text_path"])
        sidecar = json.loads(
            Path(str(saved) + ".json").read_text(encoding="utf-8"))
        self.assertEqual(sidecar["sha256"], meta["sha256"])
        # The saved copy is reused and page_text() finds the quote.
        again = FS.find_saved("microsoft", self.url, root=str(self.base))
        self.assertIsNotNone(again)
        self.assertEqual(again["sha256"], meta["sha256"])
        self.assertIn(AR.norm(PDF_QUOTE), AR.page_text(again))


if __name__ == "__main__":
    unittest.main()
