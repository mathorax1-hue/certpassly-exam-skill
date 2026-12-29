"""Offline synthetic fixtures for vendor syllabus parsing and official-source security."""
from datetime import date
import json
from pathlib import Path
import socket
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import test_automated_builder as fx
import automation_common as ac
import content_pack
import generate_content_pack
import official_snapshots as osnap
import vendor_syllabus as vs

VENDORS = [
    ("salesforce", "Exam outline", "Time limit", "Number of questions"),
    ("microsoft", "Skills measured", "Exam duration", "Number of questions"),
    ("aws", "Content outline", "Exam duration", "Number of questions"),
    ("cisco", "Exam topics", "Exam duration", "Number of questions"),
    ("comptia", "Exam objectives", "Maximum time to complete the exam", "Maximum number of questions"),
    ("google-cloud", "Exam guide", "Exam length", "Number of questions"),
    ("vmware", "Exam blueprint", "Exam duration", "Number of questions"),
    ("broadcom", "Exam blueprint", "Exam duration", "Number of questions"),
    ("servicenow", "Exam blueprint", "Exam duration", "Number of questions"),
    ("fortinet", "Exam topics", "Time allowed", "Number of questions"),
    ("isaca", "Job practice areas", "Length of exam", "Number of questions"),
    ("isc2", "Exam weights", "Length of exam", "Number of questions"),
    ("generic", "Syllabus", "Duration", "Question count"),
]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("network access is forbidden")
    monkeypatch.setattr(socket.socket, "connect", blocked)


def html(section="Exam outline", duration="Duration", count="Number of questions",
         status="<p>Status: Active</p>", passing="<p>Passing score: 700</p>"):
    return (f"<html><body><main><h1>Synthetic Signals</h1>"
            f"<p>Exam code: SYN-100</p><p>{duration}: 90 minutes</p><p>{count}: 60</p>"
            f"{passing}{status}<h2>{section}</h2>"
            "<table><tr><td>Signal colors</td><td>60%</td></tr></table>"
            "<ul><li>Identify signal colors.</li></ul>"
            "<h3>Signal timing: 40%</h3><ul><li>Measure signal duration.</li></ul>"
            "<h2>Recommended training</h2></main></body></html>").encode()


def snapshot(tmp, blob, vendor="microsoft"):
    manifest = fx.snapshots(tmp)
    data = ac.load(manifest)
    e = data["snapshots"][0]
    host = content_pack.HOSTS[vendor][0]
    url = f"https://{host}/synthetic-signals"
    (manifest.parent / "page.html").write_bytes(blob)
    e.update(vendor=vendor, path="page.html", sha256=ac.sha(blob), content_type="text/html",
             url=url, final_url=url)
    fx.save(manifest, data)
    return manifest


@pytest.mark.parametrize("vendor,section,duration,count", VENDORS)
def test_vendor_parser_and_deterministic_content_pack(tmp_path, vendor, section, duration, count):
    blob = html(section, duration, count)
    parsed = vs.extract(blob, "text/html", vendor, "Synthetic Signals", "SYN-100",
                        current=date(2026, 12, 28))
    assert parsed["parser"] == vendor
    assert parsed["title"] == "Synthetic Signals"
    assert parsed["code"] == "SYN-100"
    assert parsed["duration_minutes"] == 90
    assert parsed["question_count"] == 60
    assert parsed["passing_score"] == "700"
    assert parsed["status"] == "active"
    assert [d["name"] for d in parsed["domains"]] == ["Signal colors", "Signal timing"]
    assert "Identify signal colors." in parsed["domains"][0]["objectives"]

    ingestion_vendor = "microsoft" if vendor == "generic" else vendor
    manifest = snapshot(tmp_path, blob, ingestion_vendor)
    store = tmp_path / "store"
    osnap.ingest(manifest, store)
    generate_content_pack.generate(store, "SYN-100", tmp_path / "pack1")
    generate_content_pack.generate(store, "SYN-100", tmp_path / "pack2")
    assert content_pack.validate(tmp_path / "pack1")["status"] == "valid_draft"
    for name in ("vendor", "certifications", "exam-pages", "study-guides", "facts"):
        assert (tmp_path / "pack1" / f"{name}.json").read_bytes() == (
            tmp_path / "pack2" / f"{name}.json").read_bytes()
    facts = json.loads((tmp_path / "pack1/facts.json").read_text())
    assert "fact-exam-duration" in json.dumps(facts)


@pytest.mark.parametrize("vendor,section,duration,count", VENDORS)
def test_every_vendor_detects_retirement(vendor, section, duration, count):
    blob = html(section, duration, count, status="<p>Retirement date: January 2, 2026</p>")
    parsed = vs.extract(blob, "text/html", vendor, current=date(2026, 12, 28))
    assert parsed["status"] == "retired"
    assert parsed["retirement_date"] == "2026-01-02"


def test_unpublished_and_conflicting_metadata_are_not_invented():
    parsed = vs.extract(html(passing=""), "text/html", "generic")
    assert parsed["passing_score"] is None
    minimal = vs.extract(b"<html><h1>Synthetic Signals</h1></html>", "text/html")
    assert minimal["status"] == "unknown"
    for field in ("code", "duration_minutes", "question_count", "passing_score"):
        assert minimal[field] is None
    conflict = vs.extract(html(passing="<p>Passing score: 700</p><p>Passing score: 800</p>"), "text/html")
    assert conflict["passing_score"] is None
    assert any(c["field"] == "passing_score" for c in conflict["conflicts"])


@pytest.mark.parametrize("status,expected", [
    ("<p>This exam will retire on January 1, 2027.</p>", "scheduled_retirement"),
    ("<p>This exam is not retired.</p>", "unknown"),
    ("<p>Status: Deprecated</p>", "retired"),
    ("<p>The previous training course was retired in 2020.</p>", "unknown"),
    ("<p>Last day to take the exam: 2026-12-28</p>", "scheduled_retirement"),
    ("<p>Last day to take the exam: 2026-12-27</p>", "retired"),
])
def test_retirement_dates_and_nonretirement_statements(status, expected):
    parsed = vs.extract(html(status=status), "text/html", current=date(2026, 12, 28))
    assert parsed["status"] == expected


def test_jsonld_fallback(tmp_path):
    node = {"@context": "https://schema.org", "@type": "Course", "name": "Synthetic Signals",
            "courseCode": "SYN-100", "timeRequired": "PT1H30M",
            "domains": [{"name": "Signal colors", "weight": 60, "objectives": ["Identify colors"]},
                        {"name": "Signal timing", "weight": 40, "objectives": ["Measure timing"]}],
            "additionalProperty": [{"name": "Number of questions", "value": 60}]}
    blob = ('<html><script type="application/ld+json">' + json.dumps({"@graph": [node]}) +
            "</script></html>").encode()
    parsed = vs.extract(blob, "text/html", "unknown-vendor")
    assert parsed["parser"] == "generic"
    assert parsed["duration_minutes"] == 90
    assert parsed["question_count"] == 60
    assert parsed["passing_score"] is None
    assert [d["name"] for d in parsed["domains"]] == ["Signal colors", "Signal timing"]
    store = tmp_path / "store"
    osnap.ingest(snapshot(tmp_path, blob), store)
    generate_content_pack.generate(store, "SYN-100", tmp_path / "pack")
    assert content_pack.validate(tmp_path / "pack")["status"] == "valid_draft"


def test_retired_snapshot_is_filtered(tmp_path):
    manifest = snapshot(tmp_path, html(status="<p>Status: Retired</p>"))
    with pytest.raises(ValueError, match="retired"):
        osnap.ingest(manifest, tmp_path / "strict")
    bundle = osnap.ingest(manifest, tmp_path / "filtered", skip_retired=True)
    assert bundle["exams"] == {}
    assert [e["exam_code"] for e in bundle["filtered_retired"]] == ["SYN-100"]


@pytest.mark.parametrize("url", [
    "http://learn.microsoft.com/exam",
    "https://127.0.0.1/exam",
    "https://[::1]/exam",
    "https://localhost/exam",
    "https://169.254.169.254/latest/meta-data",
    "https://learn.microsoft.com.evil.example/exam",
    "https://user@learn.microsoft.com/exam",
    "https://learn.microsoft.com:8443/exam",
    "file:///etc/passwd",
    "https://www.cisco.com/exam",
])
def test_ssrf_rejects_unapproved_urls(url):
    with pytest.raises(ValueError):
        content_pack.download(url, "microsoft")


@pytest.mark.parametrize("address", ["127.0.0.1", "10.0.0.1", "169.254.169.254",
                                     "192.168.1.1", "::1", "::ffff:127.0.0.1", "224.0.0.1"])
def test_ssrf_rejects_nonpublic_dns(monkeypatch, address):
    family = socket.AF_INET6 if ":" in address else socket.AF_INET
    monkeypatch.setattr(socket, "getaddrinfo",
                        lambda *a, **k: [(family, socket.SOCK_STREAM, 6, "", (address, 443))])
    with pytest.raises(ValueError, match="non-public"):
        content_pack.download("https://www.cisco.com/exam", "cisco")


def test_ssrf_rejects_redirect_to_private_host(monkeypatch):
    calls = []

    class Response:
        status = 302
        def getheader(self, name):
            return "https://127.0.0.1/private" if name == "Location" else None
        def __enter__(self):
            return self
        def __exit__(self, *args):
            return False

    class Connection:
        def request(self, *args, **kwargs):
            pass
        def getresponse(self):
            return Response()
        def close(self):
            pass

    def connect(host):
        calls.append(host)
        return Connection()

    monkeypatch.setattr(content_pack, "connect", connect)
    with pytest.raises(ValueError):
        content_pack.download("https://cloud.google.com/exam", "google-cloud")
    assert calls == ["cloud.google.com"]

from test_signed_exam_package import keys


def test_retired_exam_is_filtered_before_ai(tmp_path, keys):
    import test_exam_builder_v2 as pipeline
    job, _ = pipeline.setup(tmp_path, n=1)
    manifest = snapshot(tmp_path, html(status="<p>Status: Retired</p>"))
    store = tmp_path / "retired-store"
    osnap.ingest(manifest, store, skip_retired=True)
    model = pipeline.Model()
    result = pipeline.run(tmp_path, keys, (job, store), "retired-run", model)
    assert all(r["status"] in ("retired", "held") for r in result), result
    assert result[0]["status"] == "retired", result
    assert model.calls == []


def qualified_html(rows, extra="", marker=True, end=True):
    intro = "<p>The exam has the following content domains and weightings:</p>" if marker else ""
    return ("<html><body><h1>Synthetic Signals</h1><p>Exam code: SYN-100</p>"
            "<h2>Content outline</h2>" + intro +
            "".join("<p>"+row+"</p>" for row in rows) +
            ("<h2>Survey</h2>" if end else "")+extra+"</body></html>").encode()


def test_qualified_html_ingestion_matches_replay(tmp_path):
    rows = ["Content Domain 1: Signals (60% of scored content)",
            "Content Domain 2: Timing (40% of scored content)"]
    blob = qualified_html(rows)
    manifest = snapshot(tmp_path, blob, vendor="aws")
    entry = ac.load(manifest)["snapshots"][0]
    _, _, domains = osnap.validate_entry(entry, manifest.parent)
    assert domains == vs.snapshot_domains(blob, "text/html", "aws")
    assert [d["weight"] for d in domains] == [60, 40]
    assert [d["quote"] for d in domains] == rows
    assert all(not d["objectives"] for d in domains)


@pytest.mark.parametrize("rows,extra,marker,end", [
    (["Content Domain 1: Signals (60% of scored content)", "Content Domain 3: Timing (40% of scored content)"],"",True,True),
    (["Content Domain 1: Signals (60% of scored content)", "Content Domain 2: Timing (39% of scored content)"],"",True,True),
    (["Content Domain 1: Signals (60% of scored content)", "Content Domain 2: Timing (40%)"],"",True,True),
    (["Content Domain 1: Signals (100% of scored content)"],"<p>Content Domain 1: Other (100% of scored content)</p>",True,True),
    (["Content Domain 1: Signals (100% of scored content)"],"",False,True),
    (["Content Domain 1: Signals (100% of scored content)"],"",True,False),
    (["Content Domain 1: Signals (100% of scored content)"],"<p>The exam has the following content domains and weightings:</p>",True,True),
])
def test_qualified_html_fails_closed(tmp_path, rows, extra, marker, end):
    blob = qualified_html(rows,extra,marker,end)
    manifest = snapshot(tmp_path,blob,vendor="aws")
    entry = ac.load(manifest)["snapshots"][0]
    with pytest.raises(ValueError):
        osnap.validate_entry(entry, manifest.parent)
    with pytest.raises(ValueError):
        vs.snapshot_domains(blob,"text/html","aws")

# Alternative issuer layout retains the same row grammar and exact totals.
# The synthetic domain rows intentionally differ from the live syllabus.
def alternate_qualified_html(rows=None, *, h1=None, start=None, tail=None, extra=""):
    profile = vs.PROFILES["aws"]["qualified_html"]
    layout = profile["alternate_layout"]
    if rows is None:
        rows = ["Content Domain 1: Synthetic Signals (60% of scored content)",
                "Content Domain 2: Synthetic Timing (40% of scored content)"]
    if h1 is None:
        h1 = layout["h1"]
    if start is None:
        start = layout["start_context"]
    if tail is None:
        tail = [layout["end"], *layout["end_context"]]
    return ("<html><body><h1>" + h1 + "</h1>"
            + "".join("<p>" + line + "</p>" for line in
                      [*start, profile["start"], *rows, *tail])
            + extra + "</body></html>").encode()


def alternate_manifest(tmp_path, blob, **overrides):
    profile = vs.PROFILES["aws"]["qualified_html"]["alternate_layout"]
    manifest = snapshot(tmp_path, blob, vendor="aws")
    doc = ac.load(manifest)
    entry = doc["snapshots"][0]
    entry.update(official_title=profile["title"], official_code=profile["code"])
    entry.update(overrides)
    fx.save(manifest, doc)
    return manifest, entry


def test_alternate_qualified_layout_native_ingest_reverify_and_legacy_unchanged(tmp_path):
    blob = alternate_qualified_html()
    # The current issuer TOC repeats only the heading strings, not the
    # complete adjacent context. A genuine TOC cannot terminate the list.
    blob = blob.replace(b"<body>", b"<body><nav><p>Content Outline</p><p>AWS Services for the Exam</p></nav>", 1)
    manifest, entry = alternate_manifest(tmp_path, blob)
    _, _, rows = osnap.validate_entry(entry, manifest.parent)
    assert rows == vs.snapshot_domains(blob, "text/html", "aws",
                                       entry["official_title"], code=entry["official_code"])
    assert [x["weight"] for x in rows] == [60, 40]
    assert [x["name"] for x in rows] == ["Synthetic Signals", "Synthetic Timing"]
    assert all(not x["objectives"] for x in rows)
    store = tmp_path / "store"
    osnap.ingest(manifest, store)
    assert osnap.verify_store(store)["exams"][entry["exam_code"]]["domains"] == rows
    extracted = vs.extract(blob, "text/html", "aws", entry["official_title"], entry["official_code"])
    assert extracted["domains"] == rows
    assert extracted["domain_error"] is None
    legacy = qualified_html(["Content Domain 1: Legacy (100% of scored content)"])
    assert [x["name"] for x in vs.snapshot_domains(legacy, "text/html", "aws")] == ["Legacy"]


@pytest.mark.parametrize("mutator", [
    lambda b: b.replace(b"Content Outline", b"Not the outline", 1),
    lambda b: b.replace(b"This exam guide includes", b"Unrelated text. This exam guide includes", 1),
    lambda b: b.replace(b"Specialty (ANS-C01)", b"Specialty (ANS-C02)", 1),
    lambda b: b.replace(b"This exam guide includes", b"<p>Loose inserted text</p>This exam guide includes", 1),
    lambda b: b.replace(b"AWS Services for the Exam", b"AWS Services", 1),
    lambda b: b.replace(b"AWS Services for the Exam", b"Survey", 1),
    lambda b: b.replace(b"<p>AWS Services for the Exam</p>", b"<p>AWS Services for the Exam</p><p>AWS Services for the Exam</p>", 1),
    lambda b: b.replace(b"For detailed information", b"Different section. For detailed information", 1),
    lambda b: b.replace(b"<p>In-Scope AWS Services</p>", b"", 1),
    lambda b: b.replace(b"Content Domain 2:", b"Content Domain 3:", 1),
    lambda b: b.replace(b"Content Domain 2:", b"Content Domain 1:", 1),
    lambda b: b.replace(b"40% of scored content", b"39% of scored content", 1),
    lambda b: b.replace(b"40% of scored content", b"40%", 1),
    lambda b: b.replace(b"<p>Content Domain 2:", b"<p>Unexpected text</p><p>Content Domain 2:", 1),
    lambda b: b.replace(b"</body>", b"<p>Content Domain 3: Rogue (1% of scored content)</p></body>", 1),
    lambda b: b.replace(b"</body>", b"<p>The exam has the following content domains and weightings:</p></body>", 1),
    lambda b: b.replace(b"<p>Content Outline</p>", b"<p>Content Outline</p><p>Unrelated paragraph</p>", 1),
    lambda b: b.replace(b"<p>In-Scope AWS Services</p>", b"<p>Loose inserted text</p><p>In-Scope AWS Services</p>", 1),
    lambda b: b.replace(b"</body>", b[b.index(b"<p>AWS Services for the Exam</p>"):b.index(b"</body>")] + b"</body>", 1),
    lambda b: b.replace(b"</body>", b[b.index(b"<p>Content Outline</p>"):b.index(b"<p>Content Domain 1:")] + b"</body>", 1),
])
def test_alternate_qualified_layout_rejects_untrusted_boundaries_and_rows(tmp_path, mutator):
    blob = mutator(alternate_qualified_html())
    manifest, entry = alternate_manifest(tmp_path, blob)
    with pytest.raises(ValueError):
        osnap.validate_entry(entry, manifest.parent)
    with pytest.raises(ValueError):
        vs.snapshot_domains(blob, "text/html", "aws", entry["official_title"],
                            code=entry["official_code"])


@pytest.mark.parametrize("override", [
    {"official_code": "ANS-C02"},
    {"official_title": "AWS Certified Advanced Networking"},
    {"url": "https://example.invalid/not-an-issuer"},
    {"final_url": "https://example.invalid/not-an-issuer"},
    {"sha256": "0" * 64},
])
def test_alternate_qualified_layout_keeps_native_identity_hash_host_gates(tmp_path, override):
    manifest, entry = alternate_manifest(tmp_path, alternate_qualified_html(), **override)
    with pytest.raises(ValueError):
        osnap.validate_entry(entry, manifest.parent)


def test_alternate_qualified_layout_keeps_retirement_gate(tmp_path):
    blob = alternate_qualified_html(extra="<p>This exam is retired.</p>")
    manifest, entry = alternate_manifest(tmp_path, blob)
    with pytest.raises(ValueError, match="retired"):
        osnap.validate_entry(entry, manifest.parent)
