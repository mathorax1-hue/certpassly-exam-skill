"""Exact issuer host, identity, version and range regression tests."""
from datetime import date
import json
from pathlib import Path
import sys
import pytest

ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT/"scripts"))
import content_pack
import vendor_syllabus as vs
import official_snapshots as osnap
from automation_common import sha, now

CODE="NSE4_FGT_AD-7.6"
TITLE="Fortinet NSE 4 - FortiOS 7.6 Administrator"
URL="https://training.fortinet.com/local/staticpage/view.php?page=fortios_administrator_exam"
CURRENT=date(2026,12,29)
RANGES=[(20,25),(20,25),(25,30),(10,15),(10,15)]

def chapter(title, status, ranges):
    return [title, status, "Exam Details", "Exam name: "+title, "Exam time: 100 minutes",
            "Exam questions: 50–55 questions", "Exam Topics", "Successful candidates have applied knowledge.",
            *[f"Topic {chr(65+i)} ({a}–{b}%)" for i,(a,b) in enumerate(ranges)], "Training Resources"]

def doc(reverse=False):
    older=chapter(TITLE,"Status: Available until February 28, 2027",RANGES)
    newer=chapter("Fortinet NSE 4 - FortiOS 8.0 Administrator","Status: Available",[(25,35),(20,25),(25,30),(10,15),(10,15)])
    return {"lines":older+newer if reverse else newer+older,"jsonld":[],"h1":None}

def scope(d=None, **kw):
    args=dict(vendor="fortinet",title=TITLE,code=CODE,current=CURRENT,url=URL,final_url=URL)
    args.update(kw)
    return vs.bound_html_scope(d or doc(),**args)

def test_exact_syllabus_host_only():
    assert content_pack.official(URL,"fortinet").hostname=="training.fortinet.com"
    config=json.loads((ROOT/"config/official_vendor_hosts.json").read_text())
    assert config["hosts"]["fortinet"]==["fortinet.com","www.fortinet.com","docs.fortinet.com"]
    assert config["syllabus_hosts"]["fortinet"]==["training.fortinet.com"]

@pytest.mark.parametrize("url",["https://x.training.fortinet.com/a","https://training.fortinet.com.evil.test/a",
                               "https://helpdesk.training.fortinet.com/a","https://wsr.pearsonvue.com/a",
                               "http://training.fortinet.com/a","https://training.fortinet.com:444/a"])
def test_host_denials(url):
    with pytest.raises(ValueError): content_pack.official(url,"fortinet")

@pytest.mark.parametrize("reverse",[False,True])
def test_version_order_invariant_preserves_ranges(reverse):
    s=scope(doc(reverse))
    assert [(d["weight_min"],d["weight_max"]) for d in s["bound_domains"]]==RANGES
    assert all(d["weight"] is None for d in s["bound_domains"])
    assert s["bound_status"]["retirement_date"]=="2027-02-28"
    assert s["bound_status"]["status"]=="scheduled_retirement"
    assert not any("8.0 Administrator" in x for x in s["lines"])
    assert scope(doc(reverse),current=date(2027,2,28))["bound_status"]["status"]=="scheduled_retirement"
    assert scope(doc(reverse),current=date(2027,3,1))["bound_status"]["status"]=="retired"

@pytest.mark.parametrize("kw",[{"code":"NSE4_FGT_AD-8.0"},{"title":"Fortinet NSE 4 - FortiOS 8.0 Administrator"},
                               {"url":URL+"&x=1"},{"final_url":URL.replace("https://","https://",1).replace(".com/",".com:443/")},
                               {"final_url":"https://www.fortinet.com/"}])
def test_wrong_identity_or_url(kw):
    with pytest.raises(ValueError): scope(**kw)

@pytest.mark.parametrize("mutation",["duplicate_heading","duplicate_topic_anchor","missing_range","extra_range",
                                    "range_outside","exact_weight","bad_total","future","duplicate_status"])
def test_fail_closed_scope(mutation):
    d=doc(); lines=d["lines"]; i=lines.index(TITLE)
    if mutation=="duplicate_heading": lines.append(TITLE)
    if mutation=="duplicate_topic_anchor": lines.insert(i+7,"Exam Topics")
    if mutation=="missing_range": lines.pop(i+8)
    if mutation=="extra_range": lines.insert(i+8,"Unrelated (10–20%)")
    if mutation=="range_outside": lines.append("Unrelated (10–20%)")
    if mutation=="exact_weight": lines[i+8]="Topic A (20%)"
    if mutation=="bad_total":
        for j in range(8,13): lines[i+j]=f"Topic {j} (1–2%)"
    if mutation=="future": lines[i+1]="Status: Available starting January 15, 2027"
    if mutation=="duplicate_status": lines.insert(i+2,"Status: Available")
    with pytest.raises(ValueError): scope(d)

def snapshot(tmp_path,source, exam_code=CODE, official_code=CODE, url=URL, final_url=URL):
    b=("<html><body>"+"".join("<p>"+x+"</p>" for x in source["lines"])+"</body></html>").encode()
    (tmp_path/"guide.html").write_bytes(b)
    return dict(exam_code=exam_code,vendor="fortinet",official_title=TITLE,official_code=official_code,
                url=url,final_url=final_url,path="guide.html",sha256=sha(b),content_type="text/html",
                captured_at=now(),collector="unit test")

def test_native_ingest_exact_scope_and_replay(tmp_path):
    entry=snapshot(tmp_path,doc())
    m=tmp_path/"manifest.json"; m.write_text(json.dumps({"schema":"official-snapshots-v1","snapshots":[entry]}))
    store=tmp_path/"store"
    osnap.ingest(m,store)
    e=osnap.verify_store(store,CODE)
    assert [(d["weight_min"],d["weight_max"]) for d in e["domains"]]==RANGES
    assert all(d["weight"] is None for d in e["domains"])
    assert vs.from_store(store,CODE)["official_url"]==URL

@pytest.mark.parametrize("kw",[{"exam_code":"NSE4_FGT_AD-8.0"},{"official_code":"NSE4_FGT_AD-8.0"},
                              {"url":URL.replace(".com/",".com:443/"),"final_url":URL.replace(".com/",".com:443/")}])
def test_native_rejects_wrong_bound_entry(tmp_path,kw):
    e=snapshot(tmp_path,doc(),**kw)
    with pytest.raises(ValueError): osnap.validate_entry(e,tmp_path)

def test_consolidated_bound_objective_limit_fail_closed():
    d=doc()
    i=d["lines"].index(TITLE)+9
    d["lines"][i:i]=["Objective number "+str(n) for n in range(41)]
    with pytest.raises(vs.ObjectiveLimitError,match="syllabus objective limit exceeded"):
        scope(d)


def test_consolidated_isolated_host_and_profile_authorities():
    config=json.loads((ROOT/"config/official_vendor_hosts.json").read_text())
    assert config["syllabus_hosts"]["pecb"]==["pecb.com"]
    assert "pecb" not in config["hosts"]
    assert config["syllabus_hosts"]["fortinet"]==["training.fortinet.com"]
    assert "training.fortinet.com" not in config["hosts"]["fortinet"]
    assert vs.bound_html_profile("isc2") is None
    assert vs.bound_html_profile("microsoft") is None
    assert vs.bound_html_profile("pecb") is None
    assert "qualified_numbered_html" not in vs.PROFILES["microsoft"]
    assert "snapshot_scope" not in vs.PROFILES["fortinet"]

ORIGINAL_ALIASES = {
    "NSE4_FGT_AD-7.6-ORIGINAL-20261230":"NSE4_FGT_AD-7.6",
    "NSE5_SSE_AD-26-ORIGINAL-20261230":"NSE5_SSE_AD-26",
    "NSE7_FSN_AR-7.6-ORIGINAL-20261230":"NSE7_FSN_AR-7.6",
    "NSE7_SOC_AR-7.6-ORIGINAL-20261230":"NSE7_SOC_AR-7.6",
    "NSEI_OTS_AR-7.6-ORIGINAL-20261230":"NSEI_OTS_AR-7.6",
    "NSE6_FMG_AD-7.6-ORIGINAL-20261230":"NSE6_FMG_AD-7.6",
}


def original_entry(tmp_path, alias, **overrides):
    profile = vs.bound_html_profile("fortinet")
    canonical = ORIGINAL_ALIASES[alias]
    b = profile["bindings"][canonical]
    title = b["title"]
    url = "https://" + profile["host"] + profile["page_path"] + b["page"]
    ranges = [(15,25)]*5 if b["domain_count"] == 5 else [(20,30)]*4
    lines = chapter(title,"Status: Available",ranges)
    raw = ("<html><body>"+"".join("<p>"+x+"</p>" for x in lines)+"</body></html>").encode()
    p = tmp_path/"public.html"
    p.write_bytes(raw)
    e=dict(exam_code=alias,vendor="fortinet",official_title=title,official_code=canonical,
           url=url,final_url=url,path=p.name,sha256=sha(raw),content_type="text/html",
           captured_at=now(),collector="synthetic fixture")
    e.update(overrides)
    return e


def test_original_alias_map_exact_and_no_research_authority_change():
    profile=vs.bound_html_profile("fortinet")
    assert profile["original_aliases"] == ORIGINAL_ALIASES
    assert set(profile["bindings"]) == set(ORIGINAL_ALIASES.values())
    assert all(a not in profile["bindings"] for a in ORIGINAL_ALIASES)
    cfg=json.loads((ROOT/"config/official_vendor_hosts.json").read_text())
    assert "training.fortinet.com" not in cfg["hosts"]["fortinet"]


@pytest.mark.parametrize("alias",list(ORIGINAL_ALIASES))
def test_each_exact_original_variant_native_and_canonical_parity(tmp_path,alias):
    entry=original_entry(tmp_path,alias)
    m=tmp_path/"original.json";m.write_text(json.dumps({"schema":"official-snapshots-v1","snapshots":[entry]}))
    store=tmp_path/"original-store"
    osnap.ingest(m,store)
    result=osnap.verify_store(store)
    assert set(result["exams"])=={alias}
    e=result["exams"][alias]
    code=ORIGINAL_ALIASES[alias]
    assert e["official_code"]==code and e["official_title"]==entry["official_title"]
    assert e["exam_code"]==alias
    native=vs.from_store(store,alias)
    assert native["domains"]==e["domains"]
    canonical=dict(entry,exam_code=code)
    _,_,expected=osnap.validate_entry(canonical,tmp_path)
    assert e["domains"]==expected and all(d["weight"] is None for d in expected)


@pytest.mark.parametrize("bad",[
    {"exam_code":"NSE4_FGT_AD-7.6-ORIGINAL"},
    {"exam_code":"NSE4_FGT_AD-7.6-ORIGINAL-20261231"},
    {"exam_code":"NSE4_FGT_AD-7.6-ORIGINAL-20261230-extra"},
    {"exam_code":"nse4_fgt_ad-7.6-original-20261230"},
    {"exam_code":"NSE4_FGT_AD-8.0-ORIGINAL-20261230"},
    {"official_code":"NSE4_FGT_AD-7.6-ORIGINAL-20261230"},
    {"official_code":"NSE5_SSE_AD-26"},
    {"official_title":"Fortinet NSE 4 - FortiOS 8.0 Administrator"},
    {"url":URL+"?different=true"},
    {"final_url":URL.replace(".com/",".com:443/")},
])
def test_original_variant_drift_is_rejected(tmp_path,bad):
    alias="NSE4_FGT_AD-7.6-ORIGINAL-20261230"
    entry=original_entry(tmp_path,alias,**bad)
    with pytest.raises(ValueError):
        osnap.validate_entry(entry,tmp_path)


FMG_CODE="NSE6_FMG_AD-7.6"
FMG_TITLE="Fortinet NSE 6 - FortiManager 7.6 Administrator"
FMG_URL="https://training.fortinet.com/local/staticpage/view.php?page=fortimanager_administrator_exam"
FMG_RANGES=[(15,25),(20,30),(25,35),(10,20),(20,30)]

@pytest.mark.parametrize("reverse",[False,True])
def test_fmg_exact_current_and_future_chapter_isolation(reverse):
    current=chapter(FMG_TITLE,"Status: Available",FMG_RANGES)
    future=chapter("Fortinet NSE 6 - FortiManager 8.0 Administrator","Status: Coming Soon",[(15,25)]*5)
    d={"lines":current+future if reverse else future+current,"jsonld":[],"h1":None}
    scoped=vs.bound_html_scope(d,"fortinet",FMG_TITLE,FMG_CODE,current=CURRENT,url=FMG_URL,final_url=FMG_URL)
    assert scoped["bound_status"]["status"]=="active"
    assert [(x["weight_min"],x["weight_max"]) for x in scoped["bound_domains"]]==FMG_RANGES
    assert all(x["weight"] is None for x in scoped["bound_domains"])
    assert all("Coming Soon" not in x and "8.0 Administrator" not in x for x in scoped["lines"])

@pytest.mark.parametrize("mut",["wrong_code","wrong_title","wrong_page","future_status","duplicate_heading","range_drift_unfeasible","missing_domain"])
def test_fmg_scope_rejects_wrong_current_identity_or_ambiguous_outline(mut):
    l=chapter(FMG_TITLE,"Status: Available",FMG_RANGES)
    args=dict(vendor="fortinet",title=FMG_TITLE,code=FMG_CODE,current=CURRENT,url=FMG_URL,final_url=FMG_URL)
    if mut=="wrong_code": args["code"]="NSE6_FMG_AD-8.0"
    if mut=="wrong_title": args["title"]="Fortinet NSE 6 - FortiManager 8.0 Administrator"
    if mut=="wrong_page": args["url"]=FMG_URL+"&foo=bar"
    if mut=="future_status": l[1]="Status: Coming Soon"
    if mut=="duplicate_heading": l.append(FMG_TITLE)
    if mut=="range_drift_unfeasible": l[8:13]=[f"Topic {n} (1–2%)" for n in range(5)]
    if mut=="missing_domain": l.pop(8)
    with pytest.raises(ValueError): vs.bound_html_scope(dict(lines=l,jsonld=[],h1=None),**args)

@pytest.mark.parametrize("rev",[False,True])
def test_fmg_native_original_scope_exact_ranges(tmp_path,rev):
    alias="NSE6_FMG_AD-7.6-ORIGINAL-20261230"
    good=chapter(FMG_TITLE,"Status: Available",FMG_RANGES)
    future=chapter("Fortinet NSE 6 - FortiManager 8.0 Administrator","Status: Coming Soon",[(15,25)]*5)
    raw=("<html><body>"+"".join("<p>"+x+"</p>" for x in (good+future if rev else future+good))+"</body></html>").encode()
    p=tmp_path/"public.html";p.write_bytes(raw)
    e=dict(exam_code=alias,vendor="fortinet",official_title=FMG_TITLE,official_code=FMG_CODE,url=FMG_URL,final_url=FMG_URL,path=p.name,sha256=sha(raw),content_type="text/html",captured_at=now(),collector="synthetic")
    m=tmp_path/"manifest.json";m.write_text(json.dumps({"schema":"official-snapshots-v1","snapshots":[e]}))
    store=tmp_path/"store";osnap.ingest(m,store)
    out=osnap.verify_store(store)["exams"][alias]
    assert out["official_code"]==FMG_CODE and [(x["weight_min"],x["weight_max"]) for x in out["domains"]]==FMG_RANGES
    assert vs.from_store(store,alias)["domains"]==out["domains"]
