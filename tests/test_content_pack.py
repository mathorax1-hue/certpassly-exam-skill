"""Synthetic local Content Pack tests. No HTTP requests."""
import hashlib
import json
from pathlib import Path
import sys
from email.message import Message

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import content_pack as cp

URL = "https://learn.microsoft.com/synthetic"
BLOB = b"<p>Duration is 80 minutes.</p><script>Hidden text</script>"
SHA = hashlib.sha256(BLOB).hexdigest()


@pytest.fixture
def pack(tmp_path):
    (tmp_path / "snapshots").mkdir()
    (tmp_path / "snapshots" / (SHA + ".bin")).write_bytes(BLOB)
    source = dict(id="src", url=URL, sha256=SHA, content_type="text/html", captured_at="2026-12-01T00:00:00Z")
    fact = dict(id="duration", source_id="src", source_url=URL, value=80, unit="minutes", quote="Duration is 80 minutes.")
    logo = dict(slot_id="symbol", admin_uploadable=True, local_path=None, surface="light",
                aspect_ratio="1:1", alt_text="Demo", fallback_text="D")

    def page(kind, intent, slug, **extra):
        return dict(schema_version="1.0", type=kind, id=slug, slug=slug, locale="en", status="draft",
                    name=slug, h1=slug, seo=dict(title=slug, meta_description="Synthetic",
                    primary_intent=intent, primary_keyword=slug, canonical_path="/" + slug, robots="index, follow"),
                    sources=[source], facts=[fact], unknown_facts=[], blocks=[dict(id="intro", heading="Time",
                    body="Duration", fact_ids=["duration"])], faqs=[], internal_links=[], structured_data=[],
                    authorship="Prepared from official vendor documentation and checked through multiple verification passes.",
                    disclaimer="CertPassly is independent and is not affiliated with or endorsed by these vendors; all trademarks belong to their owners.",
                    **extra)

    vendor = page("vendor", "directory", "microsoft", overview="Demo", official_links=[dict(label="Demo", url=URL)],
                  certification_ids=["cert"], policies=[], logo=logo)
    cert = page("certification", "career_path", "cert", vendor_id="microsoft", family=None, aliases=[],
                exam_ids=["exam"], prerequisites=[], career_roles=[], renewal=dict(text="Unknown", fact_ids=[]), logo=logo)
    exam = page("exam_page", "exam_overview", "exam", vendor_id="microsoft", certification_ids=["cert"],
                exam_code="DEMO", details=dict(duration="duration", question_count=None, passing_score=None,
                fee=None, languages=None, delivery=None), domains=[dict(id="one", title="Basics", weight_min=90,
                weight_max=100, weight=100, objectives=[dict(id="o", text="Practice")], fact_ids=["duration"])], logo=logo)
    guide = page("study_guide", "informational", "guide", vendor_id="microsoft", exam_id="exam", exam_code="DEMO",
                 domain_sections=[dict(domain_id="one", heading="Basics", body="Practice", fact_ids=["duration"])],
                 study_plan=[dict(step=1, heading="Basics", body="Practice", domain_ids=["one"])],
                 article=dict(headline="Demo", date_published=None, date_modified=None))
    for name, obj in zip((*cp.FILES, "facts"), (vendor, [cert], [exam], [guide], dict(facts=[fact], sources=[source]))):
        (tmp_path / (name + ".json")).write_text(json.dumps(obj))
    return tmp_path


def edit(root, name, mutate):
    path = root / (name + ".json")
    obj = json.loads(path.read_text())
    mutate(obj[0] if isinstance(obj, list) else obj)
    path.write_text(json.dumps(obj))


def test_valid_pack_and_ranges(pack):
    assert cp.validate(pack)["pages"] == 4
    edit(pack, "exam-pages", lambda x: x["domains"][0].update(weight=None))
    edit(pack, "study-guides", lambda x: x["structured_data"].append(
        {"@type": "Article", "author": {"@id": "/#organization"}, "publisher": {"@id": "/#organization"}}))
    assert cp.validate(pack)["status"] == "valid_draft"


@pytest.mark.parametrize("name,mutate", [
    ("vendor", lambda p: p.update(disclaimer="Independent")),
    ("vendor", lambda p: p.update(status="published")),
    ("vendor", lambda p: p["logo"].update(local_path="/storage/../a.png")),
    ("vendor", lambda p: p["logo"].update(local_path="https://example.com/a.png")),
    ("vendor", lambda p: p["facts"][0].update(value=True)),
    ("vendor", lambda p: p["sources"][0].update(captured_at="changed")),
    ("vendor", lambda p: p["blocks"][0].update(fact_ids=["absent"])),
    ("vendor", lambda p: p.update(certification_ids=[])),
    ("exam-pages", lambda p: p["details"].update(duration="absent")),
    ("exam-pages", lambda p: p["domains"][0].update(weight=95)),
    ("exam-pages", lambda p: p["domains"][0].update(weight=None, weight_max=99)),
    ("exam-pages", lambda p: p["domains"].append(dict(p["domains"][0], id="two", weight=None))),
    ("exam-pages", lambda p: p.update(certification_ids=[])),
    ("study-guides", lambda p: p["seo"].update(title="EXAM")),
    ("study-guides", lambda p: p["seo"].update(canonical_path="/cert")),
    ("study-guides", lambda p: p["seo"].update(primary_keyword="cert")),
    ("study-guides", lambda p: p.update(exam_code="UNKNOWN")),
    ("study-guides", lambda p: p["study_plan"][0].update(domain_ids=["absent"])),
    ("certifications", lambda p: p.update(vendor_id="other")),
    ("facts", lambda p: p["facts"].append(p["facts"][0])),
    ("facts", lambda p: p["facts"][0].update(source_url=URL + "/other")),
])
def test_reject(pack, name, mutate):
    edit(pack, name, mutate)
    with pytest.raises(ValueError):
        cp.validate(pack)


@pytest.mark.parametrize("claim", ["CKA", "Certified Kubernetes Administrator", "100% pass", "guaranteed success",
                                    "real exam dumps", "leaked exam questions", "officially endorsed by Demo"])
def test_claim(pack, claim):
    edit(pack, "vendor", lambda p: p.update(overview=claim))
    with pytest.raises(ValueError):
        cp.validate(pack)


@pytest.mark.parametrize("node", [{"@type": "Organization"}, {"@type": "Article"}, {"@type": "Product"},
                                  {"@type": "BreadcrumbList", "x": {"@type": "Person"}},
                                  {"@type": "BreadcrumbList", "review": "yes"}])
def test_jsonld(pack, node):
    edit(pack, "vendor", lambda p: p.update(structured_data=[node]))
    with pytest.raises(ValueError):
        cp.validate(pack)


def test_snapshot_cannot_be_replaced(pack):
    (pack / "snapshots" / (SHA + ".bin")).write_bytes(b"Duration is 80 minutes.")
    with pytest.raises(ValueError, match="hash"):
        cp.validate(pack)


def test_untrusted_sidecar(pack):
    (pack / "snapshots" / (SHA + ".txt")).write_text("Hidden text")
    for name in (*cp.FILES, "facts"):
        edit(pack, name, lambda p: p["facts"][0].update(quote="Hidden text"))
    with pytest.raises(ValueError, match="quote"):
        cp.validate(pack)


@pytest.mark.parametrize("url", ["http://learn.microsoft.com", "https://learn.microsoft.com.example.org",
                                 "https://user@learn.microsoft.com", "https://learn.microsoft.com:8000",
                                 "https://sub.learn.microsoft.com", "https://docs.aws.amazon.com"])
def test_non_official(url):
    with pytest.raises(ValueError):
        cp.official(url, "microsoft")


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.1", "169.254.169.254", "::1", "fd00::1", "224.0.0.1"])
def test_private(monkeypatch, address):
    monkeypatch.setattr(cp.socket, "getaddrinfo", lambda *a, **kw: [(0, 0, 0, "", (address, 443))])
    with pytest.raises(ValueError):
        cp.connect("learn.microsoft.com")


class Response:
    status = 200
    headers = Message()
    headers["Content-Type"] = "text/html"

    def getheader(self, *args):
        return self.headers.get(*args)

    def request(self, *args, **kw):
        pass

    def close(self):
        pass

    def getresponse(self):
        return self

    def __enter__(self):
        return self

    def __exit__(self, *args):
        pass

    def read(self, size):
        return BLOB[:size]


def test_capture(tmp_path, monkeypatch):
    response = Response()
    monkeypatch.setattr(cp, "connect", lambda host: response)
    assert cp.capture(tmp_path, "microsoft", URL, "src")["sha256"] == SHA
    with pytest.raises(FileExistsError):
        cp.capture(tmp_path, "microsoft", URL, "src")
    monkeypatch.setattr(cp, "LIMIT", 5)
    with pytest.raises(ValueError, match="size"):
        cp.download(URL, "microsoft")
    response.status = 302
    response.headers["Location"] = "https://127.0.0.1/"
    with pytest.raises(ValueError, match="official"):
        cp.download(URL, "microsoft")


def test_offer_noindex_and_nested_types(pack):
    node = {"@type": "Product", "offers": {"@type": "Offer", "price": "12.50",
            "priceCurrency": "USD", "url": "https://example.org/demo"}}
    edit(pack, "exam-pages", lambda p: p.update(structured_data=[node]))
    assert cp.validate(pack)["pages"] == 4
    edit(pack, "exam-pages", lambda p: p["seo"].update(robots="noindex, follow"))
    with pytest.raises(ValueError, match="noindex"):
        cp.validate(pack)


def test_no_duplicate_json_keys(pack):
    (pack / "facts.json").write_text('{"facts":[],"facts":[],"sources":[]}')
    with pytest.raises(ValueError, match="duplicate JSON"):
        cp.validate(pack)


def test_schema_syntax():
    for name in cp.FILES.values():
        schema = json.loads((cp.ROOT / "schemas/content-pack" / (name + ".schema.json")).read_text())
        cp.Draft202012Validator.check_schema(schema)
