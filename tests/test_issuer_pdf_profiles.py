"""Synthetic layout regression fixtures. No issuer questions or PDF copies."""
import json
from pathlib import Path
import sys
from datetime import datetime, timezone

import pytest
import fitz

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import content_pack
import official_snapshots as osnap
import vendor_syllabus as vs
from automation_common import sha

def table_pdf(unnamed=False, end=True, weights=(60, 40), names=("Signal clocks", "Signal timing")):
    from io import BytesIO
    from reportlab.pdfgen.canvas import Canvas
    stream = BytesIO()
    c = Canvas(stream, pagesize=(612, 792))
    c.setFont("Helvetica", 10)
    c.drawString(30, 750, "Synthetic Signals")
    c.drawString(35, 700, "Percentage")
    c.drawString(35, 688, "of Exam")
    c.drawString(96, 700, "Sections/Objectives")
    for i, (weight, name) in enumerate(zip(weights, names)):
        y = 660 - i * 70
        c.drawString(35, y, f"{weight}%")
        c.drawString(110 if unnamed else 96, y, name)
        c.circle(103, y-12+3, 1.5, stroke=0, fill=1)
        c.drawString(110, y-12, "Measure the signal.")
        c.drawString(110, y-24, "Record an additional detail.")
    if end:
        c.drawString(32, 450, "Sample questions")
        c.drawString(32, 430, "Non-syllabus material.")
    c.save()
    return stream.getvalue()

def numbered_doc(lines=None):
    rows = ["Blueprint", "Introductory prose", "1. Signal clocks 60%", "1.1 Measure the signal",
            "1.1.1 Compare clocks", "2. Signal timing 40%", "2.1 Record timing",
            "Learning Resources", "Unrelated footer"]
    return {"lines": ["\u200b"+line+"\u200b" for line in (rows if lines is None else lines)]}

def test_weighted_rows_and_exact_quotes():
    blob = table_pdf()
    rows = vs.snapshot_domains(blob, "application/pdf", "hpe")
    assert [(r["name"], r["weight"]) for r in rows] == [("Signal clocks", 60), ("Signal timing", 40)]
    assert all(r["objectives"] == ["Measure the signal. Record an additional detail."] for r in rows)
    assert all(r["quote"] in osnap.normalized_text(blob, "application/pdf") for r in rows)

@pytest.mark.parametrize("kwargs",[
    {"unnamed":True}, {"end":False}, {"weights":(60,39)}, {"names":("Signal clocks","Signal clocks")},
    {"weights":(101, -1)},
])
def test_weighted_rows_fail_closed(kwargs):
    with pytest.raises(ValueError):
        vs.snapshot_domains(table_pdf(**kwargs), "application/pdf", "hpe")

def test_numbered_boundary_and_preserved_quote():
    rows = vs._numbered_blueprint(numbered_doc(), vs.PROFILES["palo-alto-networks"])
    assert [(r["name"], r["weight"]) for r in rows] == [("Signal clocks",60),("Signal timing",40)]
    assert rows[0]["quote"] == "\u200b1. Signal clocks 60%\u200b"
    assert rows[0]["objectives"] == ["1.1 Measure the signal", "1.1.1 Compare clocks"]
    assert rows[1]["objectives"] == ["2.1 Record timing"]

@pytest.mark.parametrize("lines",[
    ["Blueprint","1. Signal clocks 60%","1.1 Measure","2. Signal timing 39%","2.1 Record","Learning Resources"],
    ["Blueprint","1. Signal clocks 60%","1.1 Measure","1. Signal timing 40%","1.2 Record","Learning Resources"],
    ["Blueprint","1. Signal clocks 60%","1.1 Measure","2. Signal clocks 40%","2.1 Record","Learning Resources"],
    ["Blueprint","1. Signal clocks 60%","1.1 Measure","2. Signal timing 40%","1.2 Record","Learning Resources"],
    ["Blueprint","1. Signal clocks 60%","1.1.1 Measure","2. Signal timing 40%","2.1 Record","Learning Resources"],
    ["Blueprint","1. Signal clocks 60%","1.1 Measure","2. Signal\u200b timing 40%","2.1 Record","Learning Resources"],
    ["Blueprint","1. Signal clocks 60%","1.1 Measure","2. Signal timing 40%","2.1 Record"],
    ["Blueprint","Blueprint","1. Signal clocks 100%","1.1 Measure","Learning Resources"],
    ["Blueprint","1. Signal clocks 60%","1.1 Measure","2. Signal timing 40%","2.1 Record","Unrelated footer","Learning Resources"],
])
def test_numbered_blueprint_fail_closed(lines):
    with pytest.raises(ValueError):
        vs._numbered_blueprint(numbered_doc(lines),vs.PROFILES["palo-alto-networks"])

@pytest.mark.parametrize("url,vendor",[
    ("https://certification-learning.hpe.com.evil.example/guide","hpe"),
    ("http://certification-learning.hpe.com/guide","hpe"),
    ("https://user@www.paloaltonetworks.com/guide","palo-alto-networks"),
    ("https://www.paloaltonetworks.com/guide","hpe"),
])
def test_candidate_host_scope(url,vendor):
    with pytest.raises(ValueError,match="unapproved official URL"):
        content_pack.official(url,vendor)

def test_native_ingest_verify_and_tamper(tmp_path):
    blob = table_pdf()
    (tmp_path/"source.pdf").write_bytes(blob)
    url="https://certification-learning.hpe.com/guide"
    manifest={"schema":"official-snapshots-v1","snapshots":[{
        "exam_code":"SYN-100","vendor":"hpe","official_title":"Synthetic Signals","official_code":"SYN-100",
        "url":url,"final_url":url,"path":"source.pdf","sha256":sha(blob),"content_type":"application/pdf",
        "captured_at":datetime.now(timezone.utc).isoformat(),"collector":"synthetic fixture"}]}
    mf=tmp_path/"manifest.json"
    mf.write_text(json.dumps(manifest))
    store=tmp_path/"store"
    osnap.ingest(mf,store,expected_manifest_sha256=sha(mf.read_bytes()))
    bundle=osnap.verify_store(store)
    rows=bundle["exams"]["SYN-100"]["domains"]
    rows[0]["name"],rows[1]["name"]=rows[1]["name"],rows[0]["name"]
    (store/"evidence.json").write_text(json.dumps(bundle))
    with pytest.raises(ValueError,match="stored syllabus differs from snapshot"):
        osnap.verify_store(store)
