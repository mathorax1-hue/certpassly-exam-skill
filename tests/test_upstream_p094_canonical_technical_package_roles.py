"""Technical package excludes private audit by role, not scanner hit."""
import json
from pathlib import Path
import subprocess
import sys
import unittest

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor/certpassly-exam-pipeline"
CASE = r"""
import contextlib, io, json, pathlib, sys, tempfile, zipfile
from types import SimpleNamespace
sys.path.insert(0, sys.argv[1])
import run_pipeline as pipe
from package_guard import scan_zip
mode=sys.argv[2]
settings={'brand_denylist':['denyfixture'],'policy':{'contact_patterns':{'email':r'[A-Za-z0-9]+@[A-Za-z0-9]+[.]invalid'}}}
pipe.site_settings.load=lambda:settings
pipe.config_load.load=lambda *args:{}
with tempfile.TemporaryDirectory() as work:
 root=pathlib.Path(work); pipe.paths.set_root(work); out=root/'out'/'MOCK-X'
 kept={'MOCK-X.site-format.v2.json':'{"name":"clean synthetic learner text"}',
       'validate-site.json':'{"pass":true}', 'questions-index.json':'{"questions":[]}',
       'phase-reports/public-summary.json':'{"run_status":"ok"}'}
 audit={n:'{"note":"fabricated@example.invalid"}' for n in
  ('phase-reports/change-report.json','phase-reports/research-worklist.json',
   'phase-reports/content-gate.json','diagnostic-unknown.json',
   'export/ocr-retry.json','export/fidelity.json','extracted/ocr.json',
   'extracted/items/q026.json','intake/files.json','review/evidence.json','questions.json','extract-completion.json')}
 if mode=='learner_deny':
  kept['MOCK-X.site-format.v2.json']='{"name":"fabricated@example.invalid"}'
 for n,value in kept.items()|audit.items():
  path=out/n;path.parent.mkdir(exist_ok=True,parents=True);path.write_text(value)
 (root/'run.log').write_text('fabricated@example.invalid')
 research=root/'research.json'
 research.write_text('{"vendor_slug":"mock"}')
 pipe.research_path=lambda *_: str(research) if mode=='research' else None
 dest=root/'fixture.zip'
 code=0
 with contextlib.redirect_stdout(io.StringIO()),contextlib.redirect_stderr(io.StringIO()):
  try:pipe.stage_package(SimpleNamespace(zip=str(dest),_native_package_witness=None),io.StringIO(),'MOCK-X')
  except SystemExit as exc:code=exc.code
 report=json.loads((root/'fixture.zip.scan.json').read_bytes())
 assert all((out/n).read_text()==value for n,value in audit.items())
 parts=set()
 if dest.is_file():
  with zipfile.ZipFile(dest) as z:
   parts={n.removeprefix('MOCK-X-package/MOCK-X/') for n in z.namelist() if not n.endswith('/')}
   assert set(kept)<=parts
   assert not (set(audit)&parts)
   assert all(z.read('MOCK-X-package/MOCK-X/'+n)==s.encode() for n,s in kept.items())
  assert scan_zip(dest,settings)['hits']==[]
 print(json.dumps({'exit':code,'hit_count':report['hit_count'],'zip_retained':dest.is_file(),'files':len(parts)}))
"""


class CanonicalPackageRolesTests(unittest.TestCase):
    def run_case(self, mode):
        task=subprocess.run([sys.executable,"-B","-c",CASE,str(VENDOR/"scripts"),mode],
                            capture_output=True,text=True,timeout=30)
        self.assertEqual(task.returncode,0,task.stderr)
        return json.loads(task.stdout)

    def test_privacy_audit_stays_out_and_retained_files_are_exact(self):
        result=self.run_case("technical")
        self.assertEqual(result,{"exit":0,"hit_count":0,"zip_retained":True,"files":5})

    def test_identical_contact_pattern_in_learner_bytes_still_blocks(self):
        result=self.run_case("learner_deny")
        self.assertEqual(result,{"exit":1,"hit_count":1,"zip_retained":False,"files":0})

    def test_research_archive_remains_under_existing_scanner(self):
        result=self.run_case("research")
        self.assertEqual(result["exit"],1)
        self.assertGreater(result["hit_count"],0)
        self.assertFalse(result["zip_retained"])


if __name__ == "__main__":
    unittest.main()
