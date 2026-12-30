import copy
import pytest
import cisco_wlcor_scope as scope
import content_pack

def entry():
    return dict(exam_code=scope.EXAM, vendor=scope.VENDOR, official_code=scope.CODE,
                official_title=scope.TITLE, url=scope.URL, final_url=scope.URL,
                sha256=scope.SHA256, content_type=scope.MIME)

def pages():
    p = [[(72, scope.TITLE + " (" + scope.CODE + ")")], [(72, "120-minute exam")], [(72, scope.BOUNDARY)]]
    for n, (name, weight, ids) in enumerate(scope.DOMAINS, 1):
        p.append([(72, str(weight) + "%"), (108, f"{n}.0"), (144, name)])
        for ident in ids:
            x = 144 if ident.count(".") == 2 else 108
            p.append([(x, ident), (x+36, "Objective text")])
            if ident in {"3.2", "4.5"}:
                p.append([(144, "continued text")])
    return [p[:33], p[33:]]

def test_exact_identity_and_total():
    assert scope.is_entry(entry())
    assert not scope.is_entry({"exam_code":"OTHER","url":"https://www.cisco.com/"})
    parsed=scope._rows(pages())
    assert [r["weight"] for r in parsed] == [15,10,10,20,20,15,10]
    assert [len(r["objectives"]) for r in parsed] == [8,14,7,5,5,4,6]
    assert sum(r["weight"] for r in parsed) == 100

@pytest.mark.parametrize("field,value", [
    ("exam_code","350-101"),("vendor","wrong"),("official_code","350-102"),
    ("official_title",scope.TITLE.replace("1.0","2.0")),("url",scope.URL+"?x=1"),
    ("final_url","https://www.cisco.com/"),("sha256","0"*64),
    ("content_type","text/html"),
])
def test_wrong_entry(field,value):
    e=entry(); e[field]=value
    with pytest.raises(ValueError): scope.is_entry(e)

@pytest.mark.parametrize("mutation",["weight","title","missing","dup","wrong_id","offgrid","extra","missing_cont","reorder"])
def test_wrong_geometry(mutation):
    a,b=pages()
    if mutation=="weight": a[3][0]=(72,"10%")
    elif mutation=="title": a[0][0]=(72,scope.TITLE.replace("1.0","2.0")+" ("+scope.CODE+")")
    elif mutation=="missing": a.pop(4)
    elif mutation=="dup": a.insert(4,copy.deepcopy(a[4]))
    elif mutation=="wrong_id": a[4][0]=(108,"1.9")
    elif mutation=="offgrid": a[3][0]=(73,"15%")
    elif mutation=="extra": b.append([(72,"1%"),(108,"8.0"),(144,"Extra")])
    elif mutation=="missing_cont":
        for xs in (a,b):
            hit=next((i for i,r in enumerate(xs) if r==[(144,"continued text")]),None)
            if hit is not None:
                xs.pop(hit); break
    elif mutation=="reorder": a[4],a[5]=a[5],a[4]
    with pytest.raises(ValueError): scope._rows([a,b])

def test_wrong_hash():
    with pytest.raises(ValueError): scope.parse(b"%PDF-wrong")

def test_host_not_approved_globally():
    with pytest.raises(ValueError): content_pack.official(scope.URL, scope.VENDOR)
    assert not scope.content_source({"url":scope.URL+"?x=1"},scope.VENDOR,[scope.EXAM])

@pytest.mark.parametrize("field,value",[("id","other"),("sha256","0"*64),("content_type","text/html")])
def test_content_exact_source(field,value):
    s=dict(id=scope.SOURCE_ID,sha256=scope.SHA256,content_type=scope.MIME,url=scope.URL)
    assert scope.content_source(s,scope.VENDOR,[scope.EXAM])
    s[field]=value
    with pytest.raises(ValueError): scope.content_source(s,scope.VENDOR,[scope.EXAM])

def test_content_other_exam_rejected():
    s=dict(id=scope.SOURCE_ID,sha256=scope.SHA256,content_type=scope.MIME,url=scope.URL)
    for slug,exam in [(scope.VENDOR,["350-101"]),("other",[scope.EXAM]),(scope.VENDOR,[scope.EXAM,"other"])]:
        with pytest.raises(ValueError): scope.content_source(s,slug,exam)
