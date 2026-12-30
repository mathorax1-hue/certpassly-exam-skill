"""Narrow review candidate; no actual issuer PDF or exam material in Git."""
from copy import deepcopy
from pathlib import Path
import sys
import pytest
sys.path.insert(0,str(Path(__file__).resolve().parents[1]/"scripts"))
import content_pack as cp
import vendor_syllabus as vs
import official_snapshots as osnap
BIND=cp.EXACT_SYLLABUS_SNAPSHOTS["pmi"]
TITLE=BIND["official_title"]

def fixture():
    lines=["July 2026 PMP® Certification Exam","EXAM CONTENT OUTLINE","summary",
           "Domain","Percentage of Items on the Exam","I.","People","33%","II.",
           "Process","41%","III.","Business Environment","26%","Total","100%"]
    for i, (name,count) in enumerate((("DOMAIN I PEOPLE—33%",8),
            ("DOMAIN II PROCESS—41%",10),("DOMAIN III BUSINESS ENVIRONMENT—26%",8)),1):
        lines.append(name)
        for n in range(1,count+1):
            lines.extend([f"Task {n}",f"Synthetic heading {i}.{n}","•","Synthetic detail"])
    lines.extend(["PMP CERTIFICATION ELIGIBILITY","REQUIREMENTS","Number of Scored Questions",
                  "Number of Pretest","(Unscored) Questions","Total Exam","Questions","170","10","180"])
    return {"lines":lines,"jsonld":[],"h1":None}

def test_current_scored_scope():
    rows=vs._pmi_current_eco(fixture(),TITLE)
    assert [(r["weight"],len(r["objectives"])) for r in rows]==[(33,8),(41,10),(26,8)]
    assert rows[0]["objectives"]==[f"Synthetic heading 1.{n}" for n in range(1,9)]
    assert "Synthetic detail" not in rows[0]["objectives"]

@pytest.mark.parametrize("old,new",[
    ("July 2026 PMP® Certification Exam","July 2025 PMP® Certification Exam"),
    ("33%","34%"),("DOMAIN I PEOPLE—33%","DOMAIN I PEOPLE—34%"),
    ("170","180"),("10","0"),("180","190"),("Task 1","Task 0"),
    ("Synthetic heading 1.2","Synthetic heading 1.1"),
    ("Synthetic heading 1.1","•"),("PMP CERTIFICATION ELIGIBILITY","PMP ELIGIBILITY"),
    ("Number of Scored Questions","Number of Questions")
])
def test_reject_scope_drift(old,new):
    doc=fixture()
    doc["lines"][doc["lines"].index(old)]=new
    with pytest.raises(ValueError):
        vs._pmi_current_eco(doc,TITLE)

def test_require_exact_identity_and_order():
    with pytest.raises(ValueError):
        vs._pmi_current_eco(fixture(),"Another credential")
    doc=fixture()
    doc["lines"].insert(doc["lines"].index("Task 8"),"DOMAIN IV FAKE—1%")
    with pytest.raises(ValueError):
        vs._pmi_current_eco(doc,TITLE)

@pytest.mark.parametrize("url", [
    "https://www.pmi.org", "https://pmi.org",
    "https://www.pmi.org/certifications/project-management-pmp/new-exam",
    BIND["url"].split("?")[0],BIND["url"]+"&evil=1",
    BIND["url"].replace("www.pmi.org","www.pmi.org.evil.example"),
    BIND["url"].replace("https://","http://"), BIND["url"]+"#frag"
])
def test_exact_url_not_blanket_host(url):
    assert cp.official(BIND["url"],"pmi").hostname=="www.pmi.org"
    with pytest.raises(ValueError):
        cp.official(url,"pmi")

@pytest.mark.parametrize("key,new",[("exam_code","PMI-RMP"),("official_code","RMP"),
    ("official_title","Wrong title"),("content_type","text/html"),("sha256","f"*64)])
def test_binding_rejects_wrong_metadata_before_file_access(tmp_path,key,new):
    entry={**{k:BIND[k] for k in ("exam_code","official_code","official_title","content_type","sha256")},
           "vendor":"pmi","url":BIND["url"],"final_url":BIND["url"],"path":"not-present",
           "captured_at":"2026-12-30T00:00:00Z","collector":"synthetic"}
    entry[key]=new
    with pytest.raises(ValueError,match="exact issuer scope binding"):
        osnap.validate_entry(entry,tmp_path)
