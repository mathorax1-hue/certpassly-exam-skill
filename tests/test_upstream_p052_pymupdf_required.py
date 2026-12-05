"""Regression test for ORDER-017 T2 (patch p052): PyMuPDF is required on
the runner.

Run C (public run 47500037401, skill 0.2.62) reported 6 receipt
errors, all "proof quote absent from saved source", on the 6
*-20261205 .source.json files. The quotes ARE verbatim from the
saved PDFs under PyMuPDF, and the PDFs hash to their recorded
sha256. The cause is the PDF text extractor: the runner installs
only "pip install -q -e ./upstream", and the upstream install did
not declare PyMuPDF, so verify_saved_receipts.py fell back to a
small stdlib extractor that cannot reconstruct these 6 quotes from
the PDF bytes. With fitz blocked the local verifier gives exactly
the same 6 errors; with fitz present it gives 0 errors on 152
receipts.

The fix declares PyMuPDF==1.28.2 in the upstream requirements.txt
and pyproject.toml dependencies, the same two places p050 used for
jsonschema. The skill already pins PyMuPDF==1.28.2 as its own pdf
extra, so the version is already decided. With the fix the original
6 quotes pass unchanged, so no quote needs shortening.

All fixtures are synthetic; no real exam text or key is used.
"""
from __future__ import annotations

import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor" / "certpassly-exam-pipeline"


def _read_text(path: Path) -> str:
    return path.read_text(encoding="utf-8")


class PymupdfRequiredTests(unittest.TestCase):
    def test_requirements_declares_pymupdf(self):
        text = _read_text(VENDOR / "requirements.txt")
        self.assertIn("PyMuPDF==1.28.2", text)

    def test_pyproject_declares_pymupdf(self):
        text = _read_text(VENDOR / "pyproject.toml")
        self.assertIn("PyMuPDF==1.28.2", text)

    def test_fitz_is_importable(self):
        import fitz

        self.assertEqual(fitz.__version__, "1.28.2")


if __name__ == "__main__":
    unittest.main()
