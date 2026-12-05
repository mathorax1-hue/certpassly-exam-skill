"""Tests for ORDER-023 A5, patch p062: the vendor exam_header()
never writes the 'Vendor' placeholder.

The bug: exam_header() in the vendor build_technical_export.py
fell back to the literal string 'Vendor' when the catalog row
carried no vendor value, so a site file could ship a made-up
vendor name. With p062 a missing vendor reads "" and the exam
holds upstream with vendor_display_name_missing (the prepare
hold in scripts/prepare_exam_workspace.py), never with a
placeholder. All fixtures are synthetic; no real exam text is
used.

Skipped unless a patched upstream checkout is available
(CERTPASSLY_UPSTREAM or skill/vendor/certpassly-exam-pipeline).
"""
import inspect
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "build_technical_export.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "build_technical_export.py").is_file():
        return vend
    return None


def _load_bte():
    up = _upstream_dir()
    if up is None:
        return None
    sys.path.insert(0, str(up / "scripts"))
    import build_technical_export as bte
    return bte


BTE = _load_bte()

ROW = {"sheet_label": "SYN-100", "exam_code": "SYN-100",
       "certification": "Synthetic Certification",
       "exam_name": "Synthetic Exam"}


@unittest.skipUnless(BTE is not None, "needs a patched upstream checkout")
class NoVendorPlaceholderTests(unittest.TestCase):
    def test_missing_vendor_key_reads_empty(self):
        header = BTE.exam_header(dict(ROW), "SYN-100", 3)
        self.assertEqual(header["vendor"], "")
        self.assertNotEqual(header["vendor"], "Vendor")

    def test_empty_vendor_reads_empty(self):
        row = dict(ROW, vendor="")
        header = BTE.exam_header(row, "SYN-100", 3)
        self.assertEqual(header["vendor"], "")

    def test_blank_vendor_reads_empty(self):
        row = dict(ROW, vendor="   ")
        header = BTE.exam_header(row, "SYN-100", 3)
        self.assertEqual(header["vendor"], "")

    def test_present_vendor_is_kept_verbatim(self):
        row = dict(ROW, vendor="VMware")
        header = BTE.exam_header(row, "SYN-100", 3)
        self.assertEqual(header["vendor"], "VMware")

    def test_other_header_fields_unchanged(self):
        header = BTE.exam_header(dict(ROW, vendor="VMware"),
                                 "SYN-100", 3)
        self.assertEqual(header["certification"],
                         "Synthetic Certification")
        self.assertEqual(header["exam_code"], "SYN-100")
        self.assertEqual(header["name"], "Synthetic Exam")
        self.assertEqual(header["question_count"], 3)

    def test_exam_header_source_has_no_placeholder(self):
        source = inspect.getsource(BTE.exam_header)
        self.assertNotIn("or 'Vendor'", source)
        self.assertNotIn("'Vendor'", source)


if __name__ == "__main__":
    unittest.main()
