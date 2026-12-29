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


# Geometry grammar fixtures: synthetic coordinate records only, no issuer
# question data. Native public-PDF extraction is tested separately.
def geometry_pdf(monkeypatch, rows, wrapper="zwsp"):
    def wrapped(raw):
        return ("\u200b"+raw+"\u200b" if wrapper=="zwsp" else "\u202d"+raw+"\u202c")
    blocks = {}
    for raw, block, bbox in rows:
        blocks.setdefault(block, []).append({"bbox":bbox,"spans":[{"text":wrapped(raw)}]})
    class Page:
        def get_text(self, kind):
            assert kind == "dict"
            return {"blocks":[{"lines": lines} for lines in blocks.values()]}
    class PDF(list):
        def __enter__(self): return self
        def __exit__(self, *args): pass
    monkeypatch.setattr(fitz,"open",lambda **kwargs:PDF([Page()]))
    return b"%PDF-synthetic"

def geo_rows(weight=40, end=True, continuation=None, same_row=True, nested=False):
    rows = [
        ("Blueprint",0,(45,10,110,28)),
        ("1. Signal clocks",1,(51,40,155,54)),
        ("60%",1 if same_row else 2,(180,40,206,54)),
        ("1.1 Measure a signal",3,(77,60,525,72)),
        ("2. Signal timing "+str(weight)+"%",5,(51,100,220,114)),
        ("2.1 Record timing",6,(77,120,245,132)),
    ]
    if continuation:
        rows.insert(4,continuation)
    if nested:
        rows[3]=("1.1.1 Measure signal",3,(77,60,525,72))
    if end: rows.append(("Learning Resources",7,(45,150,160,164)))
    return rows

def test_numbered_geometry_split_quote(monkeypatch):
    blob=geometry_pdf(monkeypatch,geo_rows())
    rows=vs.snapshot_domains(blob,"application/pdf","palo-alto","Security Service Edge Engineer")
    assert [(d["name"],d["weight"]) for d in rows]==[("Signal clocks",60),("Signal timing",40)]
    assert rows[0]["quote"]=="\u200b1. Signal clocks\u200b \u200b60%\u200b"

@pytest.mark.parametrize("kwargs",[
    {"weight":39},{"end":False},{"same_row":False},{"nested":True},
    {"continuation":("Detached heading",4,(45,80,150,92))},
    {"continuation":("Embedded\u202dformat",4,(96,72,150,84))},
])
def test_numbered_geometry_rejects_ambiguous_rows(monkeypatch,kwargs):
    blob=geometry_pdf(monkeypatch,geo_rows(**kwargs))
    with pytest.raises(ValueError):
        vs.snapshot_domains(blob,"application/pdf","palo-alto","Security Service Edge Engineer")

def test_numbered_geometry_wrap_requires_position(monkeypatch):
    rows=geo_rows(continuation=("continued signal clause",4,(96,72,200,84)))
    rows[1]=("1. Signal clocks 60%",1,(51,40,220,54))
    del rows[2]
    blob=geometry_pdf(monkeypatch,rows)
    got=vs.snapshot_domains(blob,"application/pdf","palo-alto","Network Security Professional")
    assert got[0]["objectives"]==["1.1 Measure a signal continued signal clause"]
    rows[3]=("Detached heading",4,(96,77,200,89))
    blob=geometry_pdf(monkeypatch,rows)
    with pytest.raises(ValueError,match="continuation"):
        vs.snapshot_domains(blob,"application/pdf","palo-alto","Network Security Professional")

@pytest.mark.parametrize("first",["1.\u202c \u202dSignal clocks 60%","1. Signal\u202dclocks 60%","1.\u202c \u202dSignal\u202c \u202dclocks 60%"])
def test_numbered_geometry_exact_direction_wrapper(monkeypatch,first):
    rows=geo_rows()
    rows[1]=(first,1,(51,40,220,54))
    del rows[2]
    blob=geometry_pdf(monkeypatch,rows,"ltr")
    if first=="1.\u202c \u202dSignal clocks 60%":
        got=vs.snapshot_domains(blob,"application/pdf","palo-alto","SD-WAN Engineer")
        assert got[0]["name"]=="Signal clocks"
        assert got[0]["quote"]=="\u202d"+first+"\u202c"
    else:
        with pytest.raises(ValueError,match="wrapper"):
            vs.snapshot_domains(blob,"application/pdf","palo-alto","SD-WAN Engineer")

def test_numbered_geometry_unknown_title_and_host(monkeypatch):
    blob=geometry_pdf(monkeypatch,geo_rows())
    with pytest.raises(ValueError,match="title"):
        vs.snapshot_domains(blob,"application/pdf","palo-alto","Unknown credential")
    with pytest.raises(ValueError,match="unapproved official URL"):
        content_pack.official("https://www.paloaltonetworks.com.evil.example/guide","palo-alto")
    with pytest.raises(ValueError,match="unapproved official URL"):
        content_pack.official("https://user@www.paloaltonetworks.com/guide","palo-alto")
    content_pack.official("https://www.paloaltonetworks.com/guide","palo-alto")


def test_exact_catalog_slug_reuses_legacy_numbered_grammar(monkeypatch):
    doc = numbered_doc()
    monkeypatch.setattr(vs,"document",lambda *args: doc)
    expected = vs.snapshot_domains(b"%PDF-synthetic","application/pdf","palo-alto-networks","Next-Generation Firewall Engineer")
    actual = vs.snapshot_domains(b"%PDF-synthetic","application/pdf","palo-alto","Next-Generation Firewall Engineer")
    assert actual == expected
    with pytest.raises(ValueError,match="title"):
        vs.snapshot_domains(b"%PDF-synthetic","application/pdf","palo-alto","Next-Generation Firewall Engineer II")
