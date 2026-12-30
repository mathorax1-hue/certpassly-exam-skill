"""Microsoft Learn semantic outline regression; synthetic content only."""
from datetime import date, datetime, timezone
import json
import re
from pathlib import Path
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import automation_common as ac
import content_pack
import generate_content_pack
import microsoft_study_guide as ms
import official_snapshots as osnap
import vendor_syllabus as vs

TITLE = "Synthetic Signals"
CODE = "SYN-100"
CURRENT = date(2026, 12, 29)


def guide(count=41, date_text="July 20, 2020", lang="en-us",
          summary=None, detail=None, h1=None, boundary="Study resources",
          extra="", second_scope="", group=True):
    summary = summary if summary is not None else ["Signal colors (50–60%)", "Signal timing (40–50%)"]
    detail = detail if detail is not None else ["Signal colors (50–60%)", "Signal timing (40–50%)"]
    h1 = h1 if h1 is not None else f"Study guide for Exam {CODE}: {TITLE}"
    bullets = "".join(f"<li><p>Explain synthetic color {i} across\nphysical wrapping.</p></li>"
                      for i in range(1, count + 1))
    group_heading = "<h4>Color concepts</h4>" if group else ""
    return (f'<html lang="{lang}"><body><main><h1>{h1}</h1>'
            f'<h2>Skills measured as of {date_text}</h2>'
            '<h3>Audience profile</h3><p>Training audience.</p>'
            '<h3>Skills at a glance</h3><ul>'
            + "".join(f"<li>{x}</li>" for x in summary) + '</ul>'
            f'<h3>{detail[0]}</h3>{group_heading}<ul>{bullets}</ul>{extra}'
            f'<h3>{detail[1]}</h3><h4>Timing concepts</h4><ul><li>Measure timing.</li></ul>'
            f'<h2>{boundary}</h2>{second_scope}</main></body></html>').encode()


def manifest(tmp, blob, **changes):
    tmp.mkdir()
    source = tmp / "guide.html"
    source.write_bytes(blob)
    url = "https://learn.microsoft.com/en-us/credentials/certifications/resources/study-guides/syn-100"
    doc = {"exam_code": CODE, "vendor": "microsoft", "official_title": TITLE,
           "official_code": CODE, "url": url, "final_url": url,
           "path": source.name, "sha256": ac.sha(blob), "content_type": "text/html",
           "captured_at": ac.now(), "collector": "synthetic offline fixture"}
    doc.update(changes)
    path = tmp / "manifest.json"
    path.write_text(json.dumps({"schema": "official-snapshots-v1", "snapshots": [doc]}))
    return path


def test_match_summary_detail_and_preserve_all_41_bullets_through_store_pack(tmp_path):
    blob = guide()
    rows = ms.parse(blob, "microsoft", TITLE, CODE, CURRENT)
    expected = ["Color concepts"] + [
        f"Explain synthetic color {i} across physical wrapping." for i in range(1, 42)]
    assert len(rows) == 2 and rows[0]["objectives"] == expected
    assert [(d["weight"], d["weight_min"], d["weight_max"]) for d in rows] == [
        (None, 50, 60), (None, 40, 50)]
    store = tmp_path / "store"
    osnap.ingest(manifest(tmp_path / "source", blob), store)
    assert osnap.verify_store(store, CODE)["domains"] == rows
    extracted = vs.from_store(store, CODE, CURRENT)
    assert extracted["domains"] == rows
    pack = tmp_path / "pack"
    assert generate_content_pack.generate(store, CODE, pack)["status"] == "valid_draft"
    assert content_pack.validate(pack)["status"] == "valid_draft"
    page = json.loads((pack / "exam-pages.json").read_text())[0]
    assert [x["text"] for x in page["domains"][0]["objectives"]] == expected
    # Verification must reject a clipped persisted objective list.
    evidence = store / "evidence.json"
    data = json.loads(evidence.read_text())
    data["exams"][CODE]["domains"][0]["objectives"].pop()
    evidence.chmod(0o600)
    evidence.write_text(json.dumps(data))
    with pytest.raises(ValueError, match="stored syllabus differs"):
        osnap.verify_store(store, CODE)


@pytest.mark.parametrize("blob,reason", [
    (guide(summary=["Signal colors (50–60%)", "Signal colors (50–60%)"]),
     "duplicate summary"),
    (guide(detail=["Signal colors (50–60%)", "Signal colors (50–60%)"]),
     "duplicate detailed"),
    (guide(summary=["Signal colors (55–60%)", "Signal timing (40–50%)"]),
     "summary/detail.*differ"),
    (guide(summary=["Signal timing (40–50%)", "Signal colors (50–60%)"]),
     "summary/detail.*differ"),
    (guide(summary=["Signal colors (50–60%)"]), "summary/detail.*differ"),
    (guide(date_text="January 26, 2999"), "future-effective"),
    (guide(date_text="not published"), "effective date unreadable"),
    (guide(lang="fr-fr"), "English language"),
    (guide(h1="Study guide for Exam SYN-999: Synthetic Signals"), "code mismatch"),
    (guide(h1="Study guide for Exam SYN-100: Other Synthetic Signals"), "title mismatch"),
    (guide(boundary="Unrelated section"), "boundary missing"),
    (guide(extra="<p>Unexpected prose.</p>"), "unrecognized detailed"),
    (guide(extra="<div>Unexpected bare prose.</div>"), "unrecognized detailed"),
    (guide(extra="<h4>Empty group</h4>"), "incomplete"),
    (guide(second_scope="<h2>Skills measured as of July 21, 2020</h2>"), "scope missing or ambiguous"),
    (guide(count=128), "objective limit exceeded"),
])
def test_fail_closed_no_generic_fallback(tmp_path, blob, reason):
    with pytest.raises(ValueError, match=reason):
        ms.parse(blob, "microsoft", TITLE, CODE, CURRENT)
    parsed = vs.extract(blob, "text/html", "microsoft", TITLE, CODE, CURRENT)
    assert parsed["domains"] == [] and re.search(reason, parsed["domain_error"])
    with pytest.raises(ValueError):
        osnap.ingest(manifest(tmp_path / "source", blob), tmp_path / "store")
    assert not (tmp_path / "store").exists()


def test_future_at_capture_cannot_become_effective_on_replay():
    blob = guide(date_text="January 26, 2027")
    with pytest.raises(ValueError, match="future-effective"):
        ms.parse(blob, "microsoft", TITLE, CODE, date(2027, 1, 27),
                 datetime(2026, 12, 29, tzinfo=timezone.utc))


def test_undated_scope_and_missing_summary_fail_explicitly():
    undated = guide().replace(b"Skills measured as of July 20, 2020", b"Skills measured")
    with pytest.raises(ValueError, match="effective date missing"):
        ms.parse(undated, "microsoft", TITLE, CODE, CURRENT)
    absent = guide().replace(b"<h3>Skills at a glance</h3>", b"<h3>Unlabelled summary</h3>")
    with pytest.raises(ValueError, match="summary missing"):
        ms.parse(absent, "microsoft", TITLE, CODE, CURRENT)


def test_hidden_content_not_part_of_objectives():
    blob = guide(count=2, extra="<div hidden><p>Hidden note</p><li>Hidden item</li></div>")
    rows = ms.parse(blob, "microsoft", TITLE, CODE, CURRENT)
    assert len(rows[0]["objectives"]) == 3
    assert not any("Hidden" in x for d in rows for x in d["objectives"])


def test_bounds_allow_exact_limit_and_no_silent_old_generic_clipping():
    rows = ms.parse(guide(count=128, group=False), "microsoft", TITLE, CODE, CURRENT)
    assert len(rows[0]["objectives"]) == 128
    with pytest.raises(vs.ObjectiveLimitError, match="objective limit"):
        vs.make_domain(1, "Signal colors", 100, 100, False, "Signal colors: 100%",
                       [str(i) for i in range(41)])
    text = "Exam outline\nSignal colors: 100%\n" + "\n".join(
        f"Explain synthetic topic {i}" for i in range(41)) + "\nStudy resources"
    with pytest.raises(vs.ObjectiveLimitError, match="objective limit"):
        osnap.parse_domains(text)
    with pytest.raises(vs.ObjectiveLimitError, match="objective limit"):
        vs.extract_domains(vs.document(text.encode(), "text/plain"))


def test_same_source_security_gate_still_checks_allowlist_and_retirement(tmp_path):
    blob = guide()
    path = manifest(tmp_path / "source", blob, final_url="https://example.com/guide")
    with pytest.raises(ValueError, match="unapproved official URL"):
        osnap.ingest(path, tmp_path / "store")
    retired = blob.replace(b"<h3>Audience profile</h3>",
                           b"<h3>Audience profile</h3><p>This exam is retired.</p>")
    path = manifest(tmp_path / "retired", retired)
    with pytest.raises(ValueError, match="retired"):
        osnap.ingest(path, tmp_path / "retired-store")


def test_direct_study_guide_url_never_accepts_summary_stripped_derivative(tmp_path):
    source = b"<html lang='en-us'><h1>Synthetic Signals</h1><h2>Exam outline</h2><h3>Signal colors: 100%</h3><ul><li>Identify colors.</li></ul></html>"
    with pytest.raises(ValueError, match="study guide title"):
        osnap.ingest(manifest(tmp_path / "html", source), tmp_path / "html-store")
    assert not (tmp_path / "html-store").exists()
    plain = b"Synthetic Signals\nExam outline\nSignal colors: 100%\nIdentify colors."
    with pytest.raises(ValueError, match="requires complete HTML"):
        osnap.ingest(manifest(tmp_path / "plain", plain, content_type="text/plain"),
                     tmp_path / "plain-store")
    assert not (tmp_path / "plain-store").exists()

@pytest.mark.parametrize("heading,name,lo,hi,ranged", [
    ("Synthetic availability (HA/DR) environment (20–25%)",
     "Synthetic availability (HA/DR) environment", 20, 25, True),
    ("Synthetic availability (HA) (DR) (45%)",
     "Synthetic availability (HA) (DR)", 45, 45, False),
    ("Synthetic timing (PT) ( 40 to 50% )",
     "Synthetic timing (PT)", 40, 50, True),
])
def test_bounded_parenthetical_names_and_final_weight(heading, name, lo, hi, ranged):
    assert ms._weighted_heading(heading) == (name, lo, hi, ranged)


@pytest.mark.parametrize("heading", [
    "Synthetic (HA (DR)) environment (50–60%)",
    "Synthetic (HA/DR environment (50–60%)",
    "Synthetic HA/DR) environment (50–60%)",
    "Synthetic () environment (50–60%)",
    "Synthetic ( ) environment (50–60%)",
    "Synthetic (" + ("A" * 41) + ") environment (50–60%)",
    "Synthetic (20%) environment (50–60%)",
    "Synthetic 20% environment (50–60%)",
    "Synthetic (20％) environment (50–60%)",
    "Synthetic (20٪) environment (50–60%)",
    "Synthetic (HA/DR) environment (50–60%) extra",
    "Synthetic (HA/DR) environment (50–60)",
    "Synthetic (HA/DR) environment (50–60%) (40%)",
])
def test_ambiguous_or_malformed_name_parentheticals_fail_store_ingest(tmp_path, heading):
    blob = guide(summary=[heading, "Signal timing (40–50%)"],
                 detail=[heading, "Signal timing (40–50%)"])
    assert ms._weighted_heading(heading) is None
    with pytest.raises(ValueError, match="unweighted summary"):
        ms.parse(blob, "microsoft", TITLE, CODE, CURRENT)
    with pytest.raises(ValueError):
        osnap.ingest(manifest(tmp_path / "source", blob), tmp_path / "store")
    assert not (tmp_path / "store").exists()


def test_parenthetical_name_preserves_summary_detail_match_and_native_replay(tmp_path):
    good = "Synthetic availability (HA/DR) environment (50–60%)"
    other = "Signal timing (40–50%)"
    blob = guide(summary=[good, other], detail=[good, other])
    rows = ms.parse(blob, "microsoft", TITLE, CODE, CURRENT)
    assert rows[0]["name"] == "Synthetic availability (HA/DR) environment"
    assert len(rows[0]["objectives"]) == 42
    store = tmp_path / "store"
    osnap.ingest(manifest(tmp_path / "source", blob), store)
    assert osnap.verify_store(store, CODE)["domains"] == rows
    assert vs.from_store(store, CODE, CURRENT)["domains"] == rows
    for changed in ("Synthetic availability (HA) environment (50–60%)",
                    "Synthetic availability (HA/DR) environment (51–60%)"):
        mismatched = guide(summary=[good, other], detail=[changed, other])
        with pytest.raises(ValueError, match="summary/detail.*differ"):
            ms.parse(mismatched, "microsoft", TITLE, CODE, CURRENT)
    malformed = guide(summary=[good, other],
                      detail=["Synthetic availability (HA/DR) (50%) (50–60%)", other])
    with pytest.raises(ValueError, match="unweighted detailed domain"):
        ms.parse(malformed, "microsoft", TITLE, CODE, CURRENT)
