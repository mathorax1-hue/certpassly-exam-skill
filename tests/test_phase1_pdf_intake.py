"""Synthetic Phase 1 PDF evidence tests. No vendor content or online fixtures."""
import importlib.util
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

SCRIPT = Path(__file__).resolve().parents[1] / "scripts/phase1_pdf_intake.py"
spec = importlib.util.spec_from_file_location("pdf_intake", SCRIPT)
m = importlib.util.module_from_spec(spec)
spec.loader.exec_module(m)


def line(page, x, y, text):
    return [page, [x,y,x+10,y+9], text]


def screen(number, lines, *, width=842):
    return {"page":number,"width":width,"height":595,"native":lines}


def fixture():
    a = screen(1,[line(1,194,405,"37 out of 50"),line(1,206,446,"Which item is the hedge?"),
                  line(1,219,503,"Cash"),line(1,203,530,"Return to Questions")])
    b = screen(2,[line(2,219,34,"Forward"),line(2,219,77,"Invoice"),line(2,219,120,"Ledger"),
                  line(2,194,192,"38 out of 50")])
    src = {"name":"toy.pdf","sha256":"a"*64,"pages":[a,b]}
    key = {"file":"toy-feedback.pdf","source_sha256":"b"*64,"ordinal":42,"stem":"Which item is the hedge?",
           "key":"Forward","stem_spans":[{"page":3,"bbox":[72,90,150,105]}],
           "key_spans":[{"page":3,"bbox":[72,150,160,161]}]}
    return src,key


class ProfileTests(unittest.TestCase):
    def test_cross_page_exact_feedback(self):
        src,key = fixture()
        ledger,drafts = m.link(m.cfi_screens(src),[key])
        self.assertEqual(len(drafts),1)
        self.assertEqual(ledger[0]["choice"]["route"],"screen_cross_page")
        self.assertEqual([r["page"] for r in ledger[0]["choice"]["option_spans"]],[1,2,2,2])
        q = m.site_doc("TEST",drafts)["questions"][0]
        self.assertEqual(q["answer"]["answer_key"],[1])
        self.assertTrue(q["answer"]["scoring_excluded"])
        self.assertTrue(q["answer"]["reviewer_needed"])
        self.assertNotIn("answer_key",q["learner"])

    def test_missing_boundary_wrong_ordinal_or_page_size(self):
        for mode in ("boundary","ordinal","width","page","extra"):
            with self.subTest(mode=mode):
                src,key = fixture()
                p = src["pages"][1]
                if mode=="boundary": p["native"].pop()
                if mode=="ordinal": p["native"][-1][2]="39 out of 50"
                if mode=="width": p["width"]=860
                if mode=="page": p["page"]=3
                if mode=="extra": p["native"].insert(0,line(2,206,9,"Different prompt"))
                ledger,drafts=m.link(m.cfi_screens(src),[key])
                self.assertFalse(drafts)
                self.assertEqual(ledger[0]["disposition"],"choices_or_stem_incomplete")

    def test_wrong_stem_same_ordinal_held(self):
        src,key=fixture()
        key.update(stem="Different item",ordinal=37)
        ledger,drafts=m.link(m.cfi_screens(src),[key])
        self.assertFalse(drafts)
        self.assertEqual(ledger[0]["disposition"],"no_exact_explicit_feedback")

    def test_conflicting_keys_held(self):
        src,key=fixture()
        ledger,drafts=m.link(m.cfi_screens(src),[key,{**key,"key":"Invoice"}])
        self.assertFalse(drafts)
        self.assertEqual(ledger[0]["disposition"],"conflicting_explicit_feedback")

    def test_no_loose_numeric_match(self):
        src,key=fixture()
        src["pages"][0]["native"][2][2]="−1.00"
        key["key"]="1.00"
        ledger,drafts=m.link(m.cfi_screens(src),[key])
        self.assertFalse(drafts)
        self.assertEqual(ledger[0]["disposition"],"feedback_not_unique_displayed_choice")

    def test_six_choices_are_not_truncated(self):
        src,key=fixture()
        p=src["pages"][0]
        p["native"]=[line(1,194,95,"37 out of 50"),line(1,206,145,key["stem"])]
        p["native"] += [line(1,219,190+i*42,t) for i,t in enumerate(["Cash","Forward","A","B","C","D"])]
        self.assertEqual(len(m.cfi_screens(src)[0]["options"]),6)
        self.assertFalse(m.link(m.cfi_screens(src),[key])[1])

    def test_selecting_a_button_does_not_supply_key(self):
        src,key=fixture()
        record=m.cfi_screens(src)[0]
        record["selected"]="Forward"
        self.assertFalse(m.link([record],[])[1])

    def test_multiple_select_held(self):
        src,key=fixture()
        src["pages"][0]["native"][1][2]="Choose two choices"
        key["stem"]="Choose two choices"
        self.assertFalse(m.link(m.cfi_screens(src),[key])[1])


class IntakeTests(unittest.TestCase):
    def test_manifest_mismatch_and_symlink_fail(self):
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            src=root/"a.pdf"
            src.write_bytes(b"mock")
            man=root/"manifest.json"
            man.write_text(json.dumps({"pdf_files":[{"name":"a.pdf","sha256":"a"*64,"bytes":4}]}))
            with self.assertRaises(ValueError): list(m.verify_sources(man,root))
            src.rename(root/"owner.pdf")
            src.symlink_to(root/"owner.pdf")
            with self.assertRaises(OSError): list(m.verify_sources(man,root))

    def test_audit_cli_cold_then_warm(self):
        try:
            import pymupdf as fitz
        except ImportError:
            self.skipTest("optional pdf dependency unavailable")
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            doc=fitz.open()
            doc.new_page().insert_text((72,95),"Synthetic regression text")
            b=doc.tobytes()
            (root/"a.pdf").write_bytes(b)
            man=root/"manifest.json"
            man.write_text(json.dumps({"exam_code":"TOY","pdf_files":[{"name":"a.pdf","sha256":m.digest(b),"bytes":len(b)}]}))
            cmd=[sys.executable,str(SCRIPT),"--manifest",str(man),"--source-dir",str(root),
                 "--private-root",str(root),"--ocr","off","--run"]
            cold=json.loads(subprocess.check_output(cmd+["cold"]))
            warm=json.loads(subprocess.check_output(cmd+["warm"]))
            self.assertEqual(cold["cache_hits"],0)
            self.assertEqual(warm["cache_hits"],1)
            self.assertEqual(cold["page_evidence_sha256"],warm["page_evidence_sha256"])
            self.assertFalse(warm["phase1_pass"])
            self.assertFalse(warm["promotion"])
            self.assertFalse((root/"warm"/"DO-NOT-IMPORT.review-only.site-v2.json").exists())
            self.assertEqual((root/"cold"/"receipt.json").stat().st_mode & 0o777,0o600)
            self.assertEqual(subprocess.run(cmd+["cold"],capture_output=True).returncode,2)
            cache_file=next((root/"pdf-evidence-cache").glob("*.json"))
            wrapped=json.loads(cache_file.read_bytes())
            wrapped["record"]["pages"][0]["native"]=[]
            cache_file.write_bytes(m.payload(wrapped))
            self.assertEqual(subprocess.run(cmd+["tampered"],capture_output=True).returncode,2)
            self.assertFalse((root/"tampered"/"receipt.json").exists())

    def test_image_crop_saved_by_digest_and_cache_checks_it(self):
        try:
            import pymupdf as fitz
        except ImportError:
            self.skipTest("optional pdf dependency unavailable")
        with tempfile.TemporaryDirectory() as d:
            root=Path(d)
            with fitz.open() as figure:
                p=figure.new_page(width=145,height=90)
                p.draw_rect(fitz.Rect(10,10,110,70),fill=(1,0,0))
                png=p.get_pixmap().tobytes("png")
            with fitz.open() as doc:
                p=doc.new_page(width=250,height=220)
                p.insert_image(fitz.Rect(20,20,165,110),stream=png)
                b=doc.tobytes()
            (root/"a.pdf").write_bytes(b)
            man=root/"manifest.json"
            man.write_text(json.dumps({"exam_code":"TOY","pdf_files":[{"name":"a.pdf","sha256":m.digest(b),"bytes":len(b)}]}))
            cmd=[sys.executable,str(SCRIPT),"--manifest",str(man),"--source-dir",str(root),
                 "--private-root",str(root),"--ocr","off","--save-image-crops","--run"]
            cold=json.loads(subprocess.check_output(cmd+["cold"]))
            self.assertEqual(cold["image_crop_placements"],1)
            asset,=list((root/"pdf-evidence-images").glob("*.png"))
            self.assertEqual(m.digest(asset.read_bytes()),asset.stem)
            asset.write_bytes(b"unverified crop")
            self.assertEqual(subprocess.run(cmd+["tampered"],capture_output=True).returncode,2)
            self.assertFalse((root/"tampered"/"receipt.json").exists())
