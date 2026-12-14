"""Tests for ORDER-010 receipt gates: p033 (export) and p034 (answer_research, build_bank).

(a) A key with a supporting receipt stays researched_official at the
export call site. (b) The same key without a receipt is not
researched_official at the export call site. (c) answer_research
verify() does not assign researched_official without a receipt.
(d) build_bank _researched_item does not treat an item as
researched_official without receipt evidence. The threading tests
prove the receipts dir travels from the runner to the export call
site and to the answer_research stage. All fixtures are synthetic;
no real exam text or key is used.
"""
import ast
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor" / "certpassly-exam-pipeline"
SCRIPTS = VENDOR / "scripts"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(SCRIPTS))

import capture_official_source as capture

RECEIPT_URL = "https://learn.microsoft.com/synthetic"
RECEIPT_QUOTE = "Synthetic proof quote"
RECEIPT_BLOB = b"<html><body>Synthetic proof quote</body></html>"
RECEIPT_HOSTS = ["learn.microsoft.com"]


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


def _make_receipt(folder, url=RECEIPT_URL, quote=RECEIPT_QUOTE,
                  blob=RECEIPT_BLOB, hosts=RECEIPT_HOSTS, ident="sample"):
    """Write one synthetic saved receipt plus its saved page bytes."""
    receipt = capture.receipt_from_bytes(url, blob, quote, hosts,
                                         mode="downloaded")
    return capture.save_private_capture(Path(folder), ident, blob, receipt)


def _sources(url=RECEIPT_URL, quote=RECEIPT_QUOTE):
    return [{"url": url, "quote": quote}]


RK_VENDOR = _load("researched_keys_vendor", SCRIPTS / "researched_keys.py")
RK_SKILL = _load("researched_keys_skill_gate",
                  ROOT / "scripts" / "researched_keys.py")


class VendorResearchedKeysTests(unittest.TestCase):
    """p033: the vendor copy grades researched keys against receipts."""

    def test_key_with_supporting_receipt_is_official(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "receipts"
            folder.mkdir()
            _make_receipt(folder)
            self.assertEqual(
                RK_VENDOR.researched_status_with_receipt(
                    _sources(), "Microsoft", folder),
                "researched_official")

    def test_key_with_no_receipt_is_unverified(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "receipts"
            folder.mkdir()
            self.assertEqual(
                RK_VENDOR.researched_status_with_receipt(
                    _sources(), "Microsoft", folder),
                "researched_unverified")

    def test_key_with_no_receipts_dir_is_unverified(self):
        self.assertEqual(
            RK_VENDOR.researched_status_with_receipt(
                _sources(), "Microsoft", None),
            "researched_unverified")

    def test_key_with_tampered_saved_bytes_is_unverified(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "receipts"
            folder.mkdir()
            _make_receipt(folder)
            (folder / "sample.html").write_text("TAMPERED", encoding="utf-8")
            self.assertEqual(
                RK_VENDOR.researched_status_with_receipt(
                    _sources(), "Microsoft", folder),
                "researched_unverified")

    def test_receipt_found_without_skill_scripts_on_path(self):
        # The vendor loader finds verify_saved_receipts through the
        # vendored skill scripts folder when it is not importable.
        # This is the layout the tests and the vendored checkout use.
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp) / "receipts"
            folder.mkdir()
            _make_receipt(folder)
            saved_path = list(sys.path)
            saved_modules = {k: sys.modules[k] for k in
                             ("verify_saved_receipts", "capture_official_source")
                             if k in sys.modules}
            saved_env = os.environ.pop("CERTPASSLY_SKILL_ROOT", None)
            try:
                sys.path = [p for p in sys.path
                            if Path(p).resolve() != (ROOT / "scripts").resolve()
                            and p != str(ROOT / "scripts")]
                for k in saved_modules:
                    sys.modules.pop(k, None)
                self.assertEqual(
                    RK_VENDOR.researched_status_with_receipt(
                        _sources(), "Microsoft", folder),
                    "researched_official")
            finally:
                sys.path = saved_path
                sys.modules.update(saved_modules)
                if saved_env is not None:
                    os.environ["CERTPASSLY_SKILL_ROOT"] = saved_env
                else:
                    os.environ.pop("CERTPASSLY_SKILL_ROOT", None)


def _write_export_workspace(root):
    """Minimal synthetic workspace for build_technical_export.main."""
    out = root / "out" / "TEST" / "extracted"
    out.mkdir(parents=True)
    (root / "docs" / "musi" / "researched-keys").mkdir(parents=True)
    (root / "catalog.csv").write_text(
        "exam_code,vendor,certification,exam_name,sheet_label\n"
        "TEST,Microsoft,Synthetic Cert,Synthetic,TEST\n", encoding="utf-8")
    split = {"q001": {"question_key": "q001", "source_number": 1,
                      "stem": "Synthetic stem", "options": {},
                      "pages": [1]}}
    (out / "split.json").write_text(json.dumps(split), encoding="utf-8")
    (out / "visual_draft.json").write_text(
        json.dumps({"q001": {"rows": [{"id": "r1"}, {"id": "r2"}]}}),
        encoding="utf-8")
    (out / "ocr.json").write_text(
        json.dumps({"items": {"q001": {"question_key": "q001"}}}),
        encoding="utf-8")
    row = {"question_key": "TEST-q001", "key": ["yes", "no"],
           "type": "yes_no_matrix",
           "status": "researched, not owner-confirmed",
           "sources": _sources(), "confidence": "High"}
    (root / "docs" / "musi" / "researched-keys" / "TEST.json").write_text(
        json.dumps({"exam": "TEST", "keys": [row]}), encoding="utf-8")


BTE = _load("build_technical_export_receipt_gate",
            SCRIPTS / "build_technical_export.py")


class ExportCallSiteTests(unittest.TestCase):
    """p033 (a) and (b): the real export call site grades the key.

    export_one is stubbed so the test does not depend on the full
    fidelity machinery; the stub records the item main() hands it,
    which carries the _researched_key site_status from the call site.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root = self.base / "root"
        _write_export_workspace(self.root)
        self.captured = {}
        self._orig_export_one = BTE.export_one

        def fake_export_one(item, vis, ocr_item, exam, domain, min_conf,
                            fid_cfg=None, deny=None, reviewed=None,
                            out_dir=None):
            self.captured["item"] = dict(item)
            return None, {"question_key": "q001", "reason": "synthetic"}, {}, {}

        BTE.export_one = fake_export_one
        paths_mod = sys.modules["paths"]
        self._old_root = paths_mod.root()
        self._paths_mod = paths_mod

    def tearDown(self):
        BTE.export_one = self._orig_export_one
        self._paths_mod.set_root(self._old_root)
        self.tmp.cleanup()

    def _run(self, receipts_dir=None):
        argv = ["--exam", "TEST",
                "--out-dir", str(self.root / "out" / "TEST"),
                "--root", str(self.root)]
        if receipts_dir is not None:
            argv += ["--receipts-dir", str(receipts_dir)]
        return BTE.main(argv)

    def _site_status(self):
        return (self.captured.get("item") or {}).get(
            "_researched_key", {}).get("site_status")

    def test_key_with_receipt_is_official_at_call_site(self):
        receipts = self.base / "receipts"
        receipts.mkdir()
        _make_receipt(receipts)
        self.assertEqual(self._run(receipts), 0)
        self.assertEqual(self._site_status(), "researched_official")

    def test_key_without_receipts_dir_is_unverified_at_call_site(self):
        self.assertEqual(self._run(None), 0)
        self.assertEqual(self._site_status(), "researched_unverified")

    def test_key_with_empty_receipts_dir_is_unverified_at_call_site(self):
        receipts = self.base / "receipts"
        receipts.mkdir()
        self.assertEqual(self._run(receipts), 0)
        self.assertEqual(self._site_status(), "researched_unverified")

    def test_key_with_receipt_for_other_quote_is_unverified_at_call_site(self):
        receipts = self.base / "receipts"
        receipts.mkdir()
        _make_receipt(receipts, quote="A different synthetic line",
                      blob=b"<html><body>A different synthetic line</body></html>")
        self.assertEqual(self._run(receipts), 0)
        self.assertEqual(self._site_status(), "researched_unverified")


AR = _load("answer_research_receipt_gate", SCRIPTS / "answer_research.py")


class AnswerResearchTests(unittest.TestCase):
    """p034 (c): verify() needs a saved receipt record for the pick."""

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
        import hashlib
        (sources_dir / "synthetic.html").write_bytes(RECEIPT_BLOB)
        sidecar = {"url": RECEIPT_URL, "path": "synthetic.html",
                   "sha256": hashlib.sha256(RECEIPT_BLOB).hexdigest()}
        (sources_dir / "synthetic.html.json").write_text(
            json.dumps(sidecar), encoding="utf-8")
        item = {"kind": "text", "type": None, "stem": "Synthetic stem",
                "options": {"a": "First option", "b": "Second option"},
                "regions": [], "images": []}
        candidates = {"q001": {
            "item": item,
            "candidates": [{"url": RECEIPT_URL,
                            "saved_path": "sources/microsoft/synthetic.html",
                            "sha256": sidecar["sha256"],
                            "lines": [RECEIPT_QUOTE]}],
            "searched": [{"url": RECEIPT_URL,
                          "saved_path": "sources/microsoft/synthetic.html",
                          "sha256": sidecar["sha256"],
                          "result": "1 matching lines"}],
            "rejected": [], "notes": [], "proposed_boxes": []}}
        (self.out / "answer_research" / "candidates.json").write_text(
            json.dumps(candidates), encoding="utf-8")
        pick = {"q001": {"key": ["A"], "source_url": RECEIPT_URL,
                         "quote": RECEIPT_QUOTE, "confidence": "high"}}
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

    def test_pick_with_receipt_is_official(self):
        receipts = self.base / "receipts"
        receipts.mkdir()
        _make_receipt(receipts)
        result = self._verify(receipts)
        self.assertEqual(result["q001"]["status"], "researched_official")
        self.assertEqual(result["q001"]["key_source"], "researched_official")

    def test_pick_without_receipts_dir_is_unverified_not_official(self):
        result = self._verify(None)
        self.assertEqual(result["q001"]["status"], "researched_unverified")
        self.assertEqual(result["q001"]["key"], {"correct_option_ids": ["a"]})
        self.assertIn("receipt", result["q001"]["note"])

    def test_pick_with_empty_receipts_dir_is_unverified(self):
        receipts = self.base / "receipts"
        receipts.mkdir()
        result = self._verify(receipts)
        self.assertEqual(result["q001"]["status"], "researched_unverified")

    def test_pick_with_receipt_for_other_quote_is_unverified(self):
        receipts = self.base / "receipts"
        receipts.mkdir()
        _make_receipt(receipts, quote="A different synthetic line",
                      blob=b"<html><body>A different synthetic line</body></html>")
        result = self._verify(receipts)
        self.assertEqual(result["q001"]["status"], "researched_unverified")

    def test_pick_with_receipts_dir_from_env_is_official(self):
        receipts = self.base / "receipts"
        receipts.mkdir()
        _make_receipt(receipts)
        os.environ["CERTPASSLY_RECEIPTS_DIR"] = str(receipts)
        result = self._verify(None)
        self.assertEqual(result["q001"]["status"], "researched_official")


VSR = _load("verify_saved_receipts_gate", ROOT / "scripts" / "verify_saved_receipts.py")


def _make_pdf_blob(text):
    import fitz
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), text)
    return doc.tobytes()


@unittest.skipUnless(importlib.util.find_spec("fitz") is not None,
                     "PyMuPDF (fitz) is not installed")
class PdfReceiptAgreementTests(unittest.TestCase):
    """ORDER-011 item 4 (p037): a PDF receipt gets the same verdict
    from answer_research._receipt_supports and from
    verify_saved_receipts.verify_receipts. Both paths run the same
    extraction (capture_official_source.normalized_text, PyMuPDF
    when installed) and the same comparison on the receipt's own
    quote, so agreement is by construction; these tests pin it by
    showing the same receipt dir to both checks. All fixtures are
    synthetic; no real exam text or key is used."""

    PDF_URL = "https://learn.microsoft.com/synthetic.pdf"
    PDF_QUOTE = "Synthetic PDF proof quote"

    def _make_pdf_receipt(self, folder, quote=PDF_QUOTE, mode="downloaded"):
        blob = _make_pdf_blob(quote)
        receipt = capture.receipt_from_bytes(
            self.PDF_URL, blob, quote, RECEIPT_HOSTS,
            content_type="application/pdf", mode=mode)
        return capture.save_private_capture(Path(folder), "pdfsample", blob, receipt)

    def _both(self, folder, pick_quote=None):
        """(answer_research verdict, verify_saved_receipts verdict)
        for the same PDF receipt dir."""
        ar = AR._receipt_supports(
            self.PDF_URL, pick_quote if pick_quote is not None else self.PDF_QUOTE,
            folder)
        report = VSR.verify_receipts(Path(folder), RECEIPT_HOSTS)
        vsr = report["error_count"] == 0 and report["integrity_checked"] == 1
        return ar, vsr, report

    def test_pdf_receipt_supported_by_both_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self._make_pdf_receipt(folder)
            ar, vsr, report = self._both(folder)
            self.assertTrue(ar)
            self.assertTrue(vsr)
            self.assertEqual(
                report["status"],
                "stored_source_integrity_consistent_pending_semantic_review")

    def test_pdf_receipt_tampered_bytes_rejected_by_both_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self._make_pdf_receipt(folder)
            (folder / "pdfsample.pdf").write_bytes(b"TAMPERED")
            ar, vsr, report = self._both(folder)
            self.assertFalse(ar)
            self.assertFalse(vsr)
            self.assertTrue(any("SHA-256 mismatch" in e["reason"]
                                for e in report["errors"]))

    def test_pdf_receipt_quote_absent_rejected_by_both_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            record_path = self._make_pdf_receipt(folder)
            record = json.loads(record_path.read_text(encoding="utf-8"))
            record["quote"] = "A line that is not in the PDF"
            record_path.write_text(json.dumps(record), encoding="utf-8")
            ar, vsr, report = self._both(
                folder, pick_quote="A line that is not in the PDF")
            self.assertFalse(ar)
            self.assertFalse(vsr)
            self.assertTrue(any("proof quote absent" in e["reason"]
                                for e in report["errors"]))

    def test_pdf_receipt_local_file_mode_rejected_by_both_paths(self):
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self._make_pdf_receipt(folder, mode="local_file_unverified_origin")
            ar, vsr, report = self._both(folder)
            self.assertFalse(ar)
            self.assertFalse(vsr)
            self.assertTrue(any("unverified" in e["reason"]
                                for e in report["errors"]))

    def test_pdf_receipt_pick_quote_case_difference_agrees(self):
        # The pick quote differs from the receipt quote only by
        # case. _receipt_supports checks the receipt's own quote
        # against the PDF text (as verify_saved_receipts does), so
        # both paths still agree.
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self._make_pdf_receipt(folder)
            ar, vsr, _ = self._both(folder, pick_quote="Synthetic PDF Proof Quote")
            self.assertTrue(ar)
            self.assertTrue(vsr)

    def test_pdf_receipt_without_skill_module_fails_closed(self):
        # Standalone upstream checkout: the skill module cannot be
        # loaded, so answer_research must not mark the PDF receipt
        # official. The verifier itself still passes the receipt;
        # the disagreement is by design (fail closed), not a
        # text-check difference.
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self._make_pdf_receipt(folder)
            orig = AR._load_verify_saved_receipts
            try:
                AR._load_verify_saved_receipts = lambda: None
                ar, vsr, _ = self._both(folder)
            finally:
                AR._load_verify_saved_receipts = orig
            self.assertFalse(ar)
            self.assertTrue(vsr)


class _BlockImport:
    """Meta-path finder that makes importing the named modules fail.

    Used to simulate a checkout where the skill's
    verify_saved_receipts module cannot be loaded at all. Raising
    ImportError from find_spec propagates out of the import, so every
    loader that tries the name sees the module as missing.
    """

    def __init__(self, names):
        self.names = set(names)

    def find_spec(self, fullname, path=None, target=None):
        if fullname in self.names:
            raise ImportError("blocked for test: " + fullname)
        return None


@unittest.skipUnless(importlib.util.find_spec("fitz") is not None,
                     "PyMuPDF (fitz) is not installed")
class QuoteAgreementTests(unittest.TestCase):
    """ORDER-012 item 3 (p039): one quote comparison, both paths.

    The case/spacing test shows the SAME case/spacing-differing
    quote through answer_research._receipt_supports and through the
    export researched_status_with_receipt (vendor and skill copies),
    and all three agree it is official. The missing-module test
    shows the same receipt dir through both paths with the skill
    module unloadable, and all three agree it is NOT official. All
    fixtures are synthetic; no real exam text or key is used."""

    HTML_URL = "https://learn.microsoft.com/synthetic"
    HTML_QUOTE = "synthetic proof quote"
    HTML_BLOB = b"<html><body>synthetic proof quote</body></html>"
    PDF_URL = "https://learn.microsoft.com/synthetic.pdf"
    PDF_QUOTE = "Synthetic PDF proof quote"

    def _make_case_receipts(self, folder):
        """HTML + PDF receipts whose recorded quotes differ from the
        saved text only in case and spacing."""
        record_path = _make_receipt(folder, url=self.HTML_URL,
                                    quote=self.HTML_QUOTE, blob=self.HTML_BLOB)
        record = json.loads(record_path.read_text(encoding="utf-8"))
        record["quote"] = "Synthetic   Proof   Quote"
        record_path.write_text(json.dumps(record), encoding="utf-8")
        pdf_path = self._make_pdf_receipt(folder)
        pdf_record = json.loads(pdf_path.read_text(encoding="utf-8"))
        pdf_record["quote"] = "SYNTHETIC  PDF   PROOF  QUOTE"
        pdf_path.write_text(json.dumps(pdf_record), encoding="utf-8")

    def _make_pdf_receipt(self, folder, quote=PDF_QUOTE, mode="downloaded"):
        blob = _make_pdf_blob(quote)
        receipt = capture.receipt_from_bytes(
            self.PDF_URL, blob, quote, RECEIPT_HOSTS,
            content_type="application/pdf", mode=mode)
        return capture.save_private_capture(Path(folder), "pdfsample", blob, receipt)

    def test_case_spacing_quote_agrees_both_paths(self):
        # The recorded quotes differ from the saved text only in case
        # and spacing, and the source quotes differ from the recorded
        # quotes only in case and spacing too: the HTML source quote
        # is lowercase with extra spaces, the PDF source quote is the
        # saved-text case. Before p039 answer_research said True and
        # the export said researched_unverified for both.
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            self._make_case_receipts(folder)
            html_sources = [{"url": self.HTML_URL,
                             "quote": "synthetic   proof quote"}]
            pdf_sources = [{"url": self.PDF_URL,
                            "quote": "synthetic pdf proof quote"}]
            self.assertTrue(AR._receipt_supports(
                self.HTML_URL, "synthetic   proof quote", folder))
            self.assertTrue(AR._receipt_supports(
                self.PDF_URL, "synthetic pdf proof quote", folder))
            for sources in (html_sources, pdf_sources):
                self.assertEqual(
                    RK_VENDOR.researched_status_with_receipt(
                        sources, "Microsoft", folder),
                    "researched_official")
                self.assertEqual(
                    RK_SKILL.researched_status_with_receipt(
                        sources, "Microsoft", folder),
                    "researched_official")
            report = VSR.verify_receipts(folder, RECEIPT_HOSTS)
            self.assertEqual(report["error_count"], 0)
            self.assertEqual(report["integrity_checked"], 2)

    def test_missing_skill_module_fails_closed_both_paths(self):
        # Valid HTML + PDF receipts, so with the module loadable both
        # paths say official (the control). With the skill module
        # unloadable, answer_research must fail closed for HTML as
        # well as for PDF, and the export must stay unverified: no
        # module means researched_unverified, never
        # researched_official, on either path.
        with tempfile.TemporaryDirectory() as tmp:
            folder = Path(tmp)
            _make_receipt(folder, url=self.HTML_URL,
                          quote=self.HTML_QUOTE, blob=self.HTML_BLOB)
            self._make_pdf_receipt(folder)
            html_sources = [{"url": self.HTML_URL, "quote": self.HTML_QUOTE}]
            pdf_sources = [{"url": self.PDF_URL, "quote": self.PDF_QUOTE}]
            self.assertTrue(AR._receipt_supports(
                self.HTML_URL, self.HTML_QUOTE, folder))
            self.assertTrue(AR._receipt_supports(
                self.PDF_URL, self.PDF_QUOTE, folder))
            self.assertEqual(
                RK_VENDOR.researched_status_with_receipt(
                    html_sources, "Microsoft", folder),
                "researched_official")
            saved_modules = {k: sys.modules[k] for k in
                             ("verify_saved_receipts", "capture_official_source")
                             if k in sys.modules}
            saved_env = os.environ.pop("CERTPASSLY_SKILL_ROOT", None)
            blocker = _BlockImport({"verify_saved_receipts",
                                    "capture_official_source"})
            sys.meta_path.insert(0, blocker)
            try:
                for k in saved_modules:
                    sys.modules.pop(k, None)
                for url, quote, sources in (
                        (self.HTML_URL, self.HTML_QUOTE, html_sources),
                        (self.PDF_URL, self.PDF_QUOTE, pdf_sources)):
                    self.assertFalse(AR._receipt_supports(url, quote, folder))
                    self.assertEqual(
                        RK_VENDOR.researched_status_with_receipt(
                            sources, "Microsoft", folder),
                        "researched_unverified")
                    self.assertEqual(
                        RK_SKILL.researched_status_with_receipt(
                            sources, "Microsoft", folder),
                        "researched_unverified")
            finally:
                sys.meta_path.remove(blocker)
                sys.modules.update(saved_modules)
                if saved_env is not None:
                    os.environ["CERTPASSLY_SKILL_ROOT"] = saved_env
                else:
                    os.environ.pop("CERTPASSLY_SKILL_ROOT", None)


def _load_researched_item():
    """Exec only _has_receipt_evidence and _researched_item from
    build_bank.py. Importing the module would run the whole bank
    build; these two functions are the guarded path under test."""
    src = (SCRIPTS / "build_bank.py").read_text(encoding="utf-8")
    tree = ast.parse(src)
    funcs = [n for n in tree.body
             if isinstance(n, ast.FunctionDef)
             and n.name in ("_has_receipt_evidence", "_researched_item")]
    assert len(funcs) == 2, "build_bank must define both functions"
    ns = {
        "re": re,
        "VT": {}, "EXP": {},
        "BS": {"s1": {"url": RECEIPT_URL, "title": "Synthetic"}},
        "OUT": "/tmp/synthetic-out",
        "media_rows": [], "qma": [],
        "exam_key": "test", "ver": "test-v1",
        "dom_key": lambda d: "test-v1-d" + d,
        "top_key": lambda t: "test-v1-t" + t,
        "types": {"single_choice": {"enabled": True, "publishable": True}},
        "src_pdf": {"sha256": "a" * 64, "name": "synthetic.pdf"},
        "stems": {}, "review": [],
        "skill": lambda text: "1.1",
        "Q": SimpleNamespace(markers=lambda text: []),
    }
    exec(compile(ast.Module(body=funcs, type_ignores=[]),
                 str(SCRIPTS / "build_bank.py"), "exec"), ns)
    return ns["_researched_item"]


_RESEARCHED_ITEM = _load_researched_item()


class BuildBankTests(unittest.TestCase):
    """p034 (d): _researched_item needs receipt evidence fields."""

    def _item(self):
        return {"stem": "Synthetic stem",
                "options": {"a": "First option", "b": "Second option"},
                "marker": "Q1", "pages": [1]}

    def _ar(self, status="researched_official", **overrides):
        ar = {"status": status, "type": "single_choice",
              "key": {"correct_option_ids": ["a"]},
              "quote": RECEIPT_QUOTE, "source_url": RECEIPT_URL,
              "saved_path": "sources/microsoft/synthetic.html",
              "sha256": "b" * 64, "confidence": "high",
              "searched_urls": [RECEIPT_URL], "rejected_urls": []}
        ar.update(overrides)
        return ar

    def test_official_with_evidence_is_treated_as_official(self):
        q = _RESEARCHED_ITEM("q001", self._item(), self._ar())
        self.assertEqual(q["answer_key_status"], "researched_unverified")
        self.assertEqual(q["key_source"], "researched_official")
        self.assertFalse(q["scoring_excluded"])

    def test_official_without_evidence_is_answer_not_found(self):
        ar = self._ar()
        for field in ("saved_path", "sha256", "quote"):
            ar.pop(field)
        q = _RESEARCHED_ITEM("q001", self._item(), ar)
        self.assertEqual(q["answer_key_status"], "answer_not_found")
        self.assertIsNone(q["key_source"])
        self.assertTrue(q["scoring_excluded"])

    def test_official_with_bad_sha_is_answer_not_found(self):
        q = _RESEARCHED_ITEM("q001", self._item(),
                             self._ar(sha256="not-a-sha256"))
        self.assertEqual(q["answer_key_status"], "answer_not_found")
        self.assertIsNone(q["key_source"])
        self.assertTrue(q["scoring_excluded"])

    def test_unverified_status_with_evidence_is_answer_not_found(self):
        q = _RESEARCHED_ITEM("q001", self._item(),
                             self._ar(status="researched_unverified"))
        self.assertEqual(q["answer_key_status"], "answer_not_found")
        self.assertIsNone(q["key_source"])
        self.assertTrue(q["scoring_excluded"])


RP = _load("run_pipeline_receipt_gate", SCRIPTS / "run_pipeline.py")


class RunPipelineThreadingTests(unittest.TestCase):
    """p033/p034: run_pipeline threads the receipts dir to both stages."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        paths_mod = sys.modules["paths"]
        self._old_root = paths_mod.root()
        self._paths_mod = paths_mod
        paths_mod.set_root(str(self.base))
        self._orig_run_script = RP.run_script
        self._orig_load_research = RP.load_research

    def tearDown(self):
        RP.run_script = self._orig_run_script
        RP.load_research = self._orig_load_research
        self._paths_mod.set_root(self._old_root)
        self.tmp.cleanup()

    def test_stage_export_passes_receipts_dir(self):
        seen = {}
        RP.run_script = lambda args, logf, extra_env=None: seen.setdefault(
            "cmd", list(args))
        opts = SimpleNamespace(receipts_dir=str(self.base / "receipts"))
        RP.stage_export(opts, io.StringIO(), "TEST")
        self.assertIn("--receipts-dir", seen["cmd"])
        self.assertEqual(seen["cmd"][seen["cmd"].index("--receipts-dir") + 1],
                         str(self.base / "receipts"))

    def test_stage_export_without_receipts_dir_passes_nothing(self):
        seen = {}
        RP.run_script = lambda args, logf, extra_env=None: seen.setdefault(
            "cmd", list(args))
        opts = SimpleNamespace(receipts_dir=None)
        RP.stage_export(opts, io.StringIO(), "TEST")
        self.assertNotIn("--receipts-dir", seen["cmd"])

    def test_stage_answer_research_passes_receipts_dir(self):
        import answer_research as ar_mod
        seen = {}

        def fake_verify(*args, **kwargs):
            seen["kwargs"] = kwargs
            return {"q001": {"status": "researched_unverified"}}

        ar_mod.discover = lambda *a, **k: {"q001": {}}
        ar_mod.verify = fake_verify
        RP.load_research = lambda root, exam, logf: (
            "rpath", {"vendor_slug": "microsoft"})
        opts = SimpleNamespace(receipts_dir=str(self.base / "receipts"),
                               offline=True)
        RP.stage_answer_research(opts, io.StringIO(), "TEST")
        self.assertEqual(seen["kwargs"].get("receipts_dir"),
                         str(self.base / "receipts"))

    def test_stage_answer_research_without_receipts_dir_passes_none(self):
        import answer_research as ar_mod
        seen = {}

        def fake_verify(*args, **kwargs):
            seen["kwargs"] = kwargs
            return {"q001": {"status": "researched_unverified"}}

        ar_mod.discover = lambda *a, **k: {"q001": {}}
        ar_mod.verify = fake_verify
        RP.load_research = lambda root, exam, logf: (
            "rpath", {"vendor_slug": "microsoft"})
        opts = SimpleNamespace(receipts_dir=None, offline=True)
        RP.stage_answer_research(opts, io.StringIO(), "TEST")
        self.assertIsNone(seen["kwargs"].get("receipts_dir"))


FAKE_PIPELINE = """import json, sys
from pathlib import Path
argv = sys.argv[1:]
root = Path(argv[argv.index('--root') + 1])
exam = argv[argv.index('--exam') + 1]
log = root / 'pipeline_argv.log'
with open(log, 'a', encoding='utf-8') as fh:
    fh.write(json.dumps(argv) + '\\n')
stages = []
i = 0
while i < len(argv):
    if argv[i] == '--stage' and i + 1 < len(argv):
        stages.append(argv[i + 1])
        i += 2
    else:
        i += 1
out = root / 'out' / exam
(out / 'extracted').mkdir(parents=True, exist_ok=True)
if not stages or 'extract' in stages:
    split = {
        'q001': {'question_key': 'q001', 'source_number': 1, 'pages': [100],
                 'stem': '', 'options': {}, 'image_only': True,
                 'question_images': ['p-100_1.jpg'], 'answer_images': []},
    }
    (out / 'extracted' / 'split.json').write_text(json.dumps(split, indent=1), encoding='utf-8')
    ocr = {'tesseract': '5.3.4', 'items': {
        'q001': {'question_key': 'q001', 'confidence': None, 'images': []},
    }}
    (out / 'extracted' / 'ocr.json').write_text(json.dumps(ocr, indent=1), encoding='utf-8')
if not stages or 'export' in stages:
    site = {'exam': {'vendor': 'Test', 'certification': exam,
            'exam_code': exam, 'name': exam, 'question_count': 1},
            'questions': [{'question_key': exam + '-q001', 'version': 1,
            'type': 'single_choice', 'domain': 'Unassigned',
            'learner': {'stem': [{'type': 'paragraph',
            'content': [{'text': 'What is the capital?'}]}],
            'choices': [[{'type': 'paragraph', 'content': [{'text': 'North'}]}],
            [{'type': 'paragraph', 'content': [{'text': 'South'}]}]]},
            'answer': {'answer_key': [0], 'status': 'owner_key'}}]}
    (out / (exam + '.site-format.v2.json')).write_text(json.dumps(site, indent=2), encoding='utf-8')
    (out / 'validate-site.json').write_text(json.dumps({
        'exam': exam, 'pass': True, 'questions': len(site['questions']),
        'failures': [], 'held': [], 'import_ready': None}), encoding='utf-8')
"""


class RunThreePhaseThreadingTests(unittest.TestCase):
    """run_three_phase.py threads --receipts-dir to run_pipeline."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.ws = self.base / "ws"
        self.ws.mkdir(parents=True)
        self.upstream = self.base / "upstream"
        (self.upstream / "scripts").mkdir(parents=True)
        if (VENDOR / "scripts").is_dir():
            shutil.copytree(VENDOR / "scripts", self.upstream / "scripts",
                            dirs_exist_ok=True)
        (self.upstream / "scripts" / "run_pipeline.py").write_text(
            FAKE_PIPELINE, encoding="utf-8")
        self.receipts = self.base / "receipts"
        self.receipts.mkdir()
        _make_receipt(self.receipts)
        self.ensemble_path = self.base / "ensemble.json"
        self.ensemble_path.write_text(json.dumps({
            "images": 1, "held": 0,
            "results": [
                {"image": "p-100_1.jpg", "image_sha256": "sha100",
                 "text": "What is the capital of the test town?\\nA. North\\nB. South",
                 "tier": 1, "tier1_agreement": 0.99, "tier2_margin": 1.0,
                 "model_confidence": 95.0, "held": False, "hold_reason": "",
                 "votes": [], "timings": {}},
            ],
        }, indent=2), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, *extra):
        env = dict(os.environ)
        for key in ("CERTPASSLY_DEDUPE_SKILL_ROOT", "CERTPASSLY_SKILL_ROOT",
                    "CERTPASSLY_RECEIPTS_DIR"):
            env.pop(key, None)
        return subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "run_three_phase.py"),
             "--exam", "TEST-RGT", "--workspace", str(self.ws),
             "--upstream", str(self.upstream), *extra],
            capture_output=True, text=True, env=env)

    def _calls(self):
        calls = []
        log = self.ws / "pipeline_argv.log"
        if log.is_file():
            for line in log.read_text(encoding="utf-8").splitlines():
                calls.append(json.loads(line))
        return calls

    def _has_receipts_dir(self, argv):
        return ("--receipts-dir" in argv and
                argv[argv.index("--receipts-dir") + 1] == str(self.receipts))

    def test_full_run_threads_receipts_dir(self):
        r = self._run("--receipts-dir", str(self.receipts),
                      "--allow-host", "learn.microsoft.com")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = self._calls()
        self.assertEqual(len(calls), 1)
        self.assertTrue(self._has_receipts_dir(calls[0]), calls)

    def test_full_run_without_receipts_dir_passes_nothing(self):
        r = self._run()
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = self._calls()
        self.assertEqual(len(calls), 1)
        self.assertNotIn("--receipts-dir", calls[0])

    def test_ensemble_run_threads_receipts_dir_only_to_export_stages(self):
        r = self._run("--ocr", "ensemble",
                      "--ensemble-report", str(self.ensemble_path),
                      "--receipts-dir", str(self.receipts),
                      "--allow-host", "learn.microsoft.com")
        self.assertEqual(r.returncode, 0, r.stdout + r.stderr)
        calls = self._calls()
        self.assertEqual(len(calls), 2)
        self.assertNotIn("--receipts-dir", calls[0])
        self.assertTrue(self._has_receipts_dir(calls[1]), calls)


if __name__ == "__main__":
    unittest.main()
