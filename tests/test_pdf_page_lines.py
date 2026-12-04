"""Tests for ORDER-013 Phase 3 (p041): PDF page text in page_lines().

page_lines() used to read every saved source as UTF-8 text, so a PDF
source (raw bytes, Flate-compressed streams) yielded no lines and
rank()/discover() never offered a candidate from a PDF, even though
page_text() (p038) already extracted the quote for verify(). p041
extracts PDF text with PyMuPDF, one line per extracted line, so
rank() can score a real PDF source.

(a) A quote line on the PDF is found by page_lines() and ranked by
rank(). (b) A quote that is not on the PDF is not found: no line
matches it and rank() returns nothing for it. (c) A non-UTF-8 text
page and a corrupt PDF do not crash: the first still yields lines,
the second yields none. (d) The HTML path is unchanged, and the lines
offered agree with page_text(), so discovery and the quote check
cannot drift apart. All fixtures are synthetic; no real exam text or
key is used.
"""
import importlib.util
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor" / "certpassly-exam-pipeline"
SCRIPTS = VENDOR / "scripts"
sys.path.insert(0, str(SCRIPTS))


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


AR = _load("answer_research_pdf_lines", SCRIPTS / "answer_research.py")

QUOTE_LINE = ("Identity access control settings manage who can sign in "
              "to cloud resources.")
OTHER_LINE = "The synthetic guide describes identity access for users."
ITEM = {"kind": "text", "type": None,
        "stem": "Which synthetic setting controls access for cloud identities",
        "options": {"a": "Identity access control",
                    "b": "Network firewall rule"},
        "regions": [], "images": []}
ABSENT_QUOTE = "Storage encryption at rest for archived records."


def _make_pdf_blob(lines):
    import fitz
    doc = fitz.open()
    page = doc.new_page()
    y = 72
    for line in lines:
        page.insert_text((72, y), line)
        y += 20
    return doc.tobytes()


def _write(tmp, name, blob):
    path = Path(tmp) / name
    path.write_bytes(blob)
    return {"path": str(path)}


@unittest.skipUnless(importlib.util.find_spec("fitz") is not None,
                     "PyMuPDF (fitz) is not installed")
class PdfPageLinesTests(unittest.TestCase):
    """p041 (a) and (b): lines and ranking from a real PDF."""

    def test_page_lines_finds_quote_line_in_pdf(self):
        blob = _make_pdf_blob([OTHER_LINE, QUOTE_LINE])
        # The quote is in the extracted text but NOT in the raw
        # bytes: fitz Flate-compresses the content stream. This is
        # what made the old page_lines() (UTF-8 read) find nothing.
        self.assertNotIn(QUOTE_LINE.encode(), blob)
        with tempfile.TemporaryDirectory() as tmp:
            lines = AR.page_lines(_write(tmp, "synthetic.pdf", blob))
            self.assertIn(QUOTE_LINE, lines)

    def test_rank_finds_quote_line_in_pdf(self):
        blob = _make_pdf_blob([OTHER_LINE, QUOTE_LINE])
        with tempfile.TemporaryDirectory() as tmp:
            ranked = AR.rank(_write(tmp, "synthetic.pdf", blob), ITEM)
            self.assertIn(QUOTE_LINE, ranked)

    def test_quote_not_on_pdf_is_not_found(self):
        blob = _make_pdf_blob(
            ["Ocean tides follow lunar cycles each month.",
             "Harbour guides record tide times for sailors."])
        with tempfile.TemporaryDirectory() as tmp:
            meta = _write(tmp, "synthetic.pdf", blob)
            lines = AR.page_lines(meta)
            self.assertNotIn(ABSENT_QUOTE, lines)
            self.assertFalse(
                [l for l in lines if ABSENT_QUOTE.lower() in l.lower()])
            self.assertEqual(AR.rank(meta, ITEM), [])

    def test_page_lines_agree_with_page_text(self):
        # The lines offered to rank() come from the same extraction
        # the quote check uses, so a line found here is found there.
        blob = _make_pdf_blob([OTHER_LINE, QUOTE_LINE])
        with tempfile.TemporaryDirectory() as tmp:
            meta = _write(tmp, "synthetic.pdf", blob)
            text = AR.page_text(meta)
            for line in AR.page_lines(meta):
                self.assertIn(AR.norm(line), text)


class NonPdfPageLinesTests(unittest.TestCase):
    """p041 (c) and (d): no crash on odd bytes, HTML unchanged."""

    def test_non_utf8_text_page_does_not_crash(self):
        blob = b"Synthetic plain text line one\n\xff\xfe binary \x80\x81\nline three here"
        with tempfile.TemporaryDirectory() as tmp:
            lines = AR.page_lines(_write(tmp, "synthetic.txt", blob))
            self.assertIn("Synthetic plain text line one", lines)
            self.assertIn("line three here", lines)

    def test_html_page_lines_unchanged(self):
        blob = (b"<html><body><p>Synthetic proof quote for ranking here</p>"
                b"<p>Second synthetic paragraph for the page</p></body></html>")
        with tempfile.TemporaryDirectory() as tmp:
            lines = AR.page_lines(_write(tmp, "synthetic.html", blob))
            self.assertIn("Synthetic proof quote for ranking here", lines)
            self.assertIn("Second synthetic paragraph for the page", lines)


@unittest.skipUnless(importlib.util.find_spec("fitz") is not None,
                     "PyMuPDF (fitz) is not installed")
class CorruptPdfPageLinesTests(unittest.TestCase):
    """p041 (c): a corrupt PDF fails closed with no lines, no crash."""

    def test_corrupt_pdf_returns_no_lines(self):
        blob = b"%PDF-1.4\n%garbage that is not a real pdf at all\n%%EOF\n"
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(
                AR.page_lines(_write(tmp, "synthetic.pdf", blob)), [])

    def test_pdf_without_pymupdf_returns_no_lines(self):
        # Standalone checkout without PyMuPDF: discover() finds no
        # candidates from a PDF and the item stays answer_not_found,
        # never guessed. Simulate the missing import by blocking it.
        import builtins
        blob = _make_pdf_blob([QUOTE_LINE])
        real_import = builtins.__import__

        def blocked_import(name, *args, **kwargs):
            if name == "fitz":
                raise ImportError("no module named 'fitz'")
            return real_import(name, *args, **kwargs)

        with tempfile.TemporaryDirectory() as tmp:
            builtins.__import__ = blocked_import
            try:
                self.assertEqual(
                    AR.page_lines(_write(tmp, "synthetic.pdf", blob)), [])
            finally:
                builtins.__import__ = real_import


if __name__ == "__main__":
    unittest.main()
