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


AWS_SERVICE_REFERENCE_ROWS = [
    "Content Domain 1: Secure Architectures (30% of scored content)",
    "Content Domain 2: Resilient Architectures (26% of scored content)",
    "Content Domain 3: High-Performing Architectures (24% of scored content)",
    "Content Domain 4: Cost-Optimized Architectures (20% of scored content)",
]


def service_references_html(rows, extra="", marker=True):
    return qualified_html(rows, extra, marker).replace(
        b"<h2>Survey</h2>", b"<h2>Service References</h2>"
    )


def test_qualified_html_service_references_exact_boundary_ingestion_replay(tmp_path):
    blob = service_references_html(
        AWS_SERVICE_REFERENCE_ROWS,
        "<p>Services covered by the exam</p><h3>Compute</h3><p>Amazon EC2</p>",
    )
    manifest = snapshot(tmp_path, blob, vendor="aws")
    entry = ac.load(manifest)["snapshots"][0]
    _, _, domains = osnap.validate_entry(entry, manifest.parent)
    assert domains == vs.snapshot_domains(blob, "text/html", "aws")
    assert [d["weight"] for d in domains] == [30, 26, 24, 20]
    assert [d["quote"] for d in domains] == AWS_SERVICE_REFERENCE_ROWS
    assert all(not d["objectives"] for d in domains)


@pytest.mark.parametrize("rows,extra,marker,boundary", [
    (AWS_SERVICE_REFERENCE_ROWS, "<p>Content Domain 1: Duplicate (100% of scored content)</p>", True, "Service References"),
    (AWS_SERVICE_REFERENCE_ROWS[:-1], "", True, "Service References"),
    (AWS_SERVICE_REFERENCE_ROWS[:-1] + ["Content Domain 4: Cost-Optimized Architectures (19% of scored content)"], "", True, "Service References"),
    (AWS_SERVICE_REFERENCE_ROWS[:-1] + ["Content Domain 4: Cost-Optimized Architectures"], "", True, "Service References"),
    (AWS_SERVICE_REFERENCE_ROWS + ["Unrecognized outline row"], "", True, "Service References"),
    (AWS_SERVICE_REFERENCE_ROWS, "<p>The exam has the following content domains and weightings:</p>", True, "Service References"),
    (AWS_SERVICE_REFERENCE_ROWS, "", False, "Service References"),
    (AWS_SERVICE_REFERENCE_ROWS, "", True, "Service References and Notes"),
])
def test_qualified_html_service_references_boundary_fails_closed(tmp_path, rows, extra, marker, boundary):
    blob = service_references_html(rows, extra, marker).replace(
        b"<h2>Service References</h2>", ("<h2>"+boundary+"</h2>").encode()
    )
    manifest = snapshot(tmp_path, blob, vendor="aws")
    entry = ac.load(manifest)["snapshots"][0]
    with pytest.raises(ValueError):
        osnap.validate_entry(entry, manifest.parent)
    with pytest.raises(ValueError):
        vs.snapshot_domains(blob, "text/html", "aws")
