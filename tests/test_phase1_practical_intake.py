"""Synthetic coverage for written practical tasks, never a subprocess from PDF content."""
import copy
import json
import os
from pathlib import Path
import subprocess
import sys
import tempfile
import unittest

from jsonschema import Draft202012Validator, ValidationError

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import phase1_practical_intake as p

SHA="2"*64


def row(page, y, string):
    return {"page":page,"bbox":[60,y,280,y+8],"text":string}


def page(n, images=()):
    return {"page":n,"height":100,"images":list(images)}


def material():
    return [
        row(1,82,"Question: 1"),
        row(2,10,"Write a short triage note."),
        row(2,20,"  Retain only facts you can support."),
        row(2,35,"Answer: reviewer solution starts here."),
        row(2,43,"must not appear in prompt"),
        row(2,64,"Question: 2"),
        row(2,75,"Answer: source omits the prompt."),
    ]


class SplitTests(unittest.TestCase):
    def test_cross_page_and_hide_solution(self):
        a,b=p.split(SHA,material(),[page(1),page(2)])
        self.assertEqual(a["disposition"],"bounded_prompt_draft")
        self.assertEqual(a["heading"]["page"],1)
        self.assertEqual([t["page"] for t in a["prompt_lines"]],[2,2])
        self.assertTrue(a["prompt_lines"][1]["text"].startswith("  "))
        self.assertNotIn("reviewer solution",json.dumps(a))
        self.assertNotIn("must not appear",json.dumps(a))
        self.assertEqual(b["disposition"],"unresolved_boundary")
        self.assertEqual(b["prompt_lines"],[])
        self.assertIn("native_prompt_missing",b["hold_reasons"])

    def test_unbounded_is_never_staged_as_prompt(self):
        cards=p.split(SHA,[row(1,1,"Question: 1"),row(1,8,"Cannot delimit me.")],[page(1)])
        self.assertEqual(cards[0]["prompt_lines"],[])
        self.assertIn("solution_boundary_not_found",cards[0]["hold_reasons"])

    def test_same_number_never_merges(self):
        rows=material()
        rows[5]["text"]="Question: 1"
        cards=p.split(SHA,rows,[page(1),page(2)])
        self.assertEqual(len({c["review_id"] for c in cards}),2)
        self.assertTrue(all(c["disposition"]=="unresolved_boundary" for c in cards))
        self.assertTrue(all("repeated_source_number" in c["hold_reasons"] for c in cards))

    def test_media_is_not_learner_asset(self):
        ims=[{"bbox":[70,11,170,37],"crop_sha256":"3"*64}]
        a,b=p.split(SHA,material(),[page(1),page(2,ims)])
        self.assertEqual(a["image_evidence"][0]["role"],"unclassified_private")
        self.assertIn("media_roles_not_verified",a["hold_reasons"])
        self.assertFalse(b["image_evidence"])

    def test_hold_missing_asset(self):
        rows=material()
        rows[1]["text"]="Open the attached workbook."
        a,_=p.split(SHA,rows,[page(1),page(2)])
        self.assertIn("referenced_asset_not_verified",a["hold_reasons"])
        self.assertFalse(a["can_import"])

    def test_schema_rejects_upgrading_authority(self):
        cards=p.split(SHA,material(),[page(1),page(2)])
        packet={"version":1,"source_kind":"pinned_cka_administration","synthetic":False,"cards":cards,
                "coverage":"test","is_phase1_pass":False,"can_import":False,"can_execute":False,"can_publish":False}
        validator=Draft202012Validator(json.loads(p.SCHEMA.read_bytes()))
        validator.validate(packet)
        for field in ("can_import","can_publish","can_execute","is_phase1_pass"):
            with self.subTest(field=field),self.assertRaises(ValidationError):
                validator.validate({**packet,field:True})
        tampered=copy.deepcopy(packet)
        tampered["cards"][0]["can_execute"]=True
        with self.assertRaises(ValidationError): validator.validate(tampered)
        tampered=copy.deepcopy(packet)
        tampered["cards"][0]["answer_key"]="manufactured"
        with self.assertRaises(ValidationError): validator.validate(tampered)


class CliTests(unittest.TestCase):
    def cli(self, root, profile):
        return [sys.executable,str(ROOT/"scripts/phase1_practical_intake.py"),"--profile",profile,
                "--private-root",str(root),"--run","fixture","--ocr","off"]

    def test_generated_defensive_fixture_schema_and_readback(self):
        try:
            import pymupdf
        except ImportError:
            self.skipTest("optional PDF dependency")
        with tempfile.TemporaryDirectory() as d:
            report=json.loads(subprocess.check_output(self.cli(d,"synthetic-defensive")))
            path=Path(d)/"fixture/private-practical-review.json"
            self.assertEqual(report["private_packet_sha256"],p.pdf.digest(path.read_bytes()))
            self.assertEqual(report["counts"],{"bounded_prompt_draft":1})
            self.assertTrue(report["synthetic"])
            self.assertFalse(report["can_execute"])
            self.assertEqual(os.stat(path).st_mode & 0o777,0o600)

    def test_original_access_review_remains_private_and_nonexecuting(self):
        import hashlib
        with tempfile.TemporaryDirectory() as work:
            root=Path(work)
            args=[sys.executable,str(ROOT/"scripts"/"phase1_practical_intake.py"),"--profile","synthetic-defensive",
                  "--defensive-scenario","access-review","--private-root",str(root),"--run","access",
                  "--ocr","off","--workers","1"]
            out=subprocess.run(args,capture_output=True,text=True)
            self.assertEqual(out.returncode,0,out.stdout)
            receipt=json.loads(out.stdout)
            source=root/"access-generated"/"original-defensive-access-review.pdf"
            manifest=json.loads((source.parent/"manifest.json").read_bytes())
            self.assertEqual(hashlib.sha256(source.read_bytes()).hexdigest(),manifest["pdf_files"][0]["sha256"])
            bundle=(root/"access"/"private-practical-review.json").read_bytes()
            self.assertEqual(hashlib.sha256(bundle).hexdigest(),receipt["private_packet_sha256"])
            c=json.loads(bundle)["cards"][0]
            actual=" ".join(x["text"] for x in c["prompt_lines"])
            self.assertIn("External editor",actual)
            self.assertNotIn("private reviewer notes",actual)
            self.assertIn("human_review_required",c["hold_reasons"])
            self.assertIn("rubric_not_approved",c["hold_reasons"])
            self.assertIn("rights_for_learner_use_unverified",c["hold_reasons"])
            self.assertFalse(c["can_execute"])
            self.assertFalse(c["can_import"])
            self.assertFalse(receipt["can_publish"])

    def test_defensive_profile_refuses_supplied_pdf(self):
        with tempfile.TemporaryDirectory() as d:
            ans=subprocess.run(self.cli(d,"synthetic-defensive")+["--source-dir",d],capture_output=True)
            self.assertEqual(ans.returncode,2)
            self.assertFalse(list(Path(d).iterdir()))

    def test_real_profile_refuses_other_or_unpinned_source(self):
        with tempfile.TemporaryDirectory() as d:
            manifest=Path(d)/"manifest.json"
            for exam in ("OTHER","CKA"):
                manifest.write_text(json.dumps({"exam_code":exam,"pdf_files":[{"name":"a.pdf","sha256":SHA}]}))
                ans=subprocess.run(self.cli(d,"cka-numbered")+["--source-dir",d,"--manifest",str(manifest)],
                                   capture_output=True)
                self.assertEqual(ans.returncode,2)
                self.assertFalse((Path(d)/"fixture").exists())
