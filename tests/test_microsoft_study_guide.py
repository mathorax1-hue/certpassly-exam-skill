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

# Publisher domain labels/weights only; no issuer example or exam question
# content. Synthetic objectives exercise the observed mixed heading grammar.
PL300_TITLE = "Microsoft Power BI Data Analyst"
PL300_CODE = "PL-300"
PL300_LABELS = (
    "Prepare the data (25–30%)",
    "Model the data (25–30%)",
    "Visualize and analyze the data (25–30%)",
    "Manage and secure Power BI (15–20%)",
)
PL300_URL = "https://learn.microsoft.com/en-us/credentials/certifications/resources/study-guides/pl-300"


def mixed_pl300():
    detail_tags = ("h3", "h4", "h3", "h3")
    leaf_groups = ((5, 6, 6), (5, 5, 6), (10, 10, 10), (7, 8))
    detail = []
    expected = []
    for i, (label, tag, groups) in enumerate(zip(PL300_LABELS, detail_tags, leaf_groups), 1):
        detail.append(f"<{tag}>{label}</{tag}>")
        objectives = []
        for j, count in enumerate(groups, 1):
            subgroup = f"Synthetic subgroup {i}.{j}"
            detail.append(f"<h4>{subgroup}</h4><ul>")
            objectives.append(subgroup)
            for k in range(1, count + 1):
                bullet = f"Synthetic objective {i}.{j}.{k}"
                detail.append(f"<li><p>{bullet}</p></li>")
                objectives.append(bullet)
            detail.append("</ul>")
        expected.append(objectives)
    blob = (
        '<html lang="en-us"><body><main>'
        f'<h1>Study guide for Exam {PL300_CODE}: {PL300_TITLE}</h1>'
        '<h2>Skills measured as of April 20, 2026</h2>'
        '<h3>Audience profile</h3><p>Synthetic audience.</p>'
        '<h3>Skills at a glance</h3><ul>'
        + ''.join(f'<li>{label}</li>' for label in PL300_LABELS)
        + '</ul>' + ''.join(detail)
        + '<h2>Study resources</h2></main></body></html>'
    ).encode()
    return blob, expected


def pl300_manifest(tmp, blob, **changes):
    args = dict(exam_code=PL300_CODE, official_code=PL300_CODE,
                official_title=PL300_TITLE, url=PL300_URL, final_url=PL300_URL)
    args.update(changes)
    return manifest(tmp, blob, **args)


def test_pl300_mixed_heading_exact_profile_preserves_objectives_in_native_store(tmp_path):
    blob, expected = mixed_pl300()
    rows = ms.parse(blob, "microsoft", PL300_TITLE, PL300_CODE, CURRENT)
    assert [r["name"] for r in rows] == [label.rsplit(" (", 1)[0] for label in PL300_LABELS]
    assert [(r["weight_min"], r["weight_max"]) for r in rows] == [
        (25, 30), (25, 30), (25, 30), (15, 20)]
    assert [r["objectives"] for r in rows] == expected
    assert [len(r["objectives"]) for r in rows] == [20, 19, 33, 17]
    store = tmp_path / "store"
    osnap.ingest(pl300_manifest(tmp_path / "source", blob), store)
    assert osnap.verify_store(store, PL300_CODE)["domains"] == rows
    assert vs.from_store(store, PL300_CODE, CURRENT)["domains"] == rows
    pack = tmp_path / "pack"
    assert generate_content_pack.generate(store, PL300_CODE, pack)["status"] == "valid_draft"
    assert content_pack.validate(pack)["status"] == "valid_draft"
    page = json.loads((pack / "exam-pages.json").read_text())[0]
    assert [[x["text"] for x in r["objectives"]] for r in page["domains"]] == expected


@pytest.mark.parametrize("mutation,reason", [
    (lambda b: b.replace(b"April 20, 2026", b"April 21, 2026"), "mixed heading profile mismatch"),
    (lambda b: b.replace(b"April 20, 2026", b"January 26, 2999"), "future-effective"),
    (lambda b: b.replace(b"Skills measured as of April 20, 2026", b"Skills measured"), "effective date missing"),
    (lambda b: b.replace(b"<li><p>Synthetic objective 1.1.1</p></li>", b"", 1), "objective coverage or order mismatch"),
    (lambda b: b.replace(b"<li><p>Synthetic objective 2.1.1</p></li>",
                         b"<li><p>Additional synthetic leaf</p></li><li><p>Synthetic objective 2.1.1</p></li>", 1), "objective coverage or order mismatch"),
    (lambda b: b.replace(b"<h4>Synthetic subgroup 2.1</h4>", b"", 1), "objective group missing"),
    (lambda b: b.replace(b"<h4>Synthetic subgroup 2.2</h4>", b"<h4>Empty subgroup</h4><h4>Synthetic subgroup 2.2</h4>", 1), "empty objective group"),
    (lambda b: b.replace(b"<li>Model the data (25\xe2\x80\x9330%)</li>",
                         b"<li>Model the data (20\xe2\x80\x9330%)</li>", 1), "mixed heading profile mismatch"),
    (lambda b: b.replace(b"<li>Model the data (25\xe2\x80\x9330%)</li>",
                         b"<li>Other data (25\xe2\x80\x9330%)</li>", 1), "mixed heading profile mismatch"),
    (lambda b: b.replace(b"<h4>Model the data (25\xe2\x80\x9330%)</h4>",
                         b"<h4>Model the data (25\xe2\x80\x9330%)</h4><h4>Other domain (25\xe2\x80\x9330%)</h4>", 1), "incomplete"),
    (lambda b: b.replace(b"<h3>Visualize and analyze the data (25\xe2\x80\x9330%)</h3>",
                         b"<h4>Visualize and analyze the data (25\xe2\x80\x9330%)</h4>", 1), "objective coverage or order mismatch"),
    (lambda b: b.replace(b"<h4>Model the data (25\xe2\x80\x9330%)</h4>",
                         b"<h4>Model the data (20\xe2\x80\x9330%)</h4>", 1), "summary/detail.*differ"),
    (lambda b: b.replace(b"<h4>Model the data (25\xe2\x80\x9330%)</h4>",
                         b"<h4 hidden>Model the data (25\xe2\x80\x9330%)</h4>", 1), "summary/detail.*differ"),
    (lambda b: b.replace(b"<h2>Study resources</h2>", b"<h2>Unrelated boundary</h2>", 1), "boundary missing"),
    (lambda b: b.replace(b'<html lang="en-us">', b'<html lang="fr-fr">', 1), "English language"),
])
def test_pl300_mixed_heading_rejects_adversarial_scope(tmp_path, mutation, reason):
    blob, _ = mixed_pl300()
    mutant = mutation(blob)
    assert mutant != blob
    with pytest.raises(ValueError, match=reason):
        ms.parse(mutant, "microsoft", PL300_TITLE, PL300_CODE, CURRENT)
    with pytest.raises(ValueError):
        osnap.ingest(pl300_manifest(tmp_path / "source", mutant), tmp_path / "store")
    assert not (tmp_path / "store").exists()


@pytest.mark.parametrize("code,title", [
    ("SYN-109", PL300_TITLE),
    (PL300_CODE, "Synthetic Substitute"),
])
def test_pl300_mixed_heading_not_enabled_for_other_identity(code, title):
    blob, _ = mixed_pl300()
    mutant = blob.replace(
        f"Study guide for Exam {PL300_CODE}: {PL300_TITLE}".encode(),
        f"Study guide for Exam {code}: {title}".encode())
    with pytest.raises(ValueError, match="empty objective group"):
        ms.parse(mutant, "microsoft", title, code, CURRENT)
