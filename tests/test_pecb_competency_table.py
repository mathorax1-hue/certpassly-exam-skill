"""Synthetic PECB layout/security regression, never real source snapshots."""
import io
import json
import socket
import sys
from datetime import datetime, timezone
from pathlib import Path
from decimal import Decimal

import pytest
from reportlab.pdfgen.canvas import Canvas

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import content_pack
import official_snapshots as osnap
import vendor_syllabus as vs
from automation_common import sha


SCOPES = vs.PROFILES["pecb"]["snapshot_scope"]
CODES = list(SCOPES)
COUNTS = [8, 16, 8, 12, 12, 12, 12]
WEIGHTS = ["10", "20", "10", "15", "15", "15", "15"]
NAMES = [f"Synthetic competency {i}" for i in range(1, 8)]


@pytest.fixture(autouse=True)
def no_network(monkeypatch):
    def blocked(*args, **kwargs):
        raise AssertionError("network access forbidden")
    monkeypatch.setattr(socket.socket, "connect", blocked)


def synthetic_pdf(code=CODES[0], *, rows=None, chapters=None, title=None,
                  issuer="PECB Group Pte. Ltd., \u00a92026", version=None,
                  header=True, total=True, misalign=None, count_shift=None, name_shift=None,
                  duplicate_table=False, taxonomy_only=False, incorrect_total=False):
    scope = SCOPES[code]
    title = title if title is not None else scope["title"]
    version = version if version is not None else scope["handbook_version"]
    rows = rows if rows is not None else list(zip(NAMES, COUNTS, WEIGHTS))
    chapters = chapters if chapters is not None else list(enumerate(NAMES, 1))
    pages = len(chapters) + (2 if duplicate_table else 1)
    b = io.BytesIO()
    c = Canvas(b, pagesize=(595, 842))

    def page_head(n):
        c.setFont("Helvetica", 10)
        c.drawString(50, 811, title + " " + issuer)
        c.drawString(50, 21, f"Candidate Handbook Version {version} Page {n} of {pages}")

    for i, (number, name) in enumerate(chapters, 1):
        page_head(i)
        c.drawString(72, 748, f"Domain {number}: {name}")
        c.drawString(72, 704, "Main objective: Demonstrate a synthetic competence.")
        c.showPage()

    def table(n):
        page_head(n)
        t = c.beginText(72, 757)
        t.setFont("Helvetica", 10)
        t.setLeading(12)
        t.textLine("Based on the above-mentioned domains and their relevance, the exam contains 80 multiple-choice")
        t.textLine("questions, as summarized in the table below:")
        c.drawText(t)
        c.setFont("Helvetica", 9)
        c.drawString(200, 706, "Level of understanding (Cognitive/Taxonomy) required")
        for i, label in enumerate(["Number of", "questions/points per", "competency domain"]):
            c.drawCentredString(246, 670 - i * 12, label)
        pct_label = "% of the exam" if header else "Passing score"
        for i, label in enumerate([pct_label, "devoted/points", "to/for each", "competency domain"]):
            c.drawCentredString(339, 676 - i * 12, label)
        for i, label in enumerate(["Questions that", "measure comprehension,", "application, and", "analysis"]):
            c.drawCentredString(431, 678 - i * 12, label)
        for i, label in enumerate(["Questions that", "measure evaluation"]):
            c.drawCentredString(523, 665 - i * 12, label)
        c.saveState()
        c.translate(79, 430)
        c.rotate(90)
        c.drawString(0, 0, "Competency domains")
        c.restoreState()
        if not taxonomy_only:
            for i, (name, count, weight) in enumerate(rows):
                y = 600 - i * 44
                c.drawCentredString(145, y + (30 if name_shift == i else 0), name)
                c.drawCentredString(246 + (20 if count_shift == i else 0), y, str(count))
                c.drawCentredString(339, y + (8 if misalign == i else 0), weight)
                c.drawCentredString(431, y, "X")
        if total:
            c.drawString(172, 290, "Total")
            c.drawCentredString(246, 290, "79" if incorrect_total else "80")
            c.drawCentredString(339, 290, "100%")
        c.drawString(72, 267, "Number of questions per level of understanding")
        c.drawCentredString(431, 267, "40")
        c.drawCentredString(523, 267, "40")
        c.drawString(72, 240, "% of the exam devoted to each level of understanding (cognitive/taxonomy)")
        c.drawCentredString(431, 225, "50%")
        c.drawCentredString(523, 225, "50%")
        c.drawString(72, 203, "The passing score of the exam is 70%.")
        c.showPage()

    table(len(chapters) + 1)
    if duplicate_table:
        table(len(chapters) + 2)
    c.save()
    return b.getvalue()


@pytest.mark.parametrize("code", CODES)
def test_pecb_exact_geometry_and_text(code):
    blob = synthetic_pdf(code)
    title = SCOPES[code]["title"]
    rows = vs.snapshot_domains(blob, "application/pdf", "pecb", title)
    assert [(r["name"], Decimal(str(r["weight"]))) for r in rows] == [
        (n, Decimal(w)) for n, w in zip(NAMES, WEIGHTS)]
    assert all(r["weight"] == r["weight_min"] == r["weight_max"] for r in rows)
    assert all(r["quote"] in osnap.normalized_text(blob, "application/pdf") for r in rows)
    assert all(r["objectives"] == ["Main objective: Demonstrate a synthetic competence."] for r in rows)
    assert sum(Decimal(str(r["weight"])) for r in rows) == 100
    assert len(rows) == 7
    assert all(r["weight"] not in (50, 70) for r in rows)


def changed_row(i, **kw):
    keys = ("name", "count", "weight")
    rows = list(zip(NAMES, COUNTS, WEIGHTS))
    rows[i] = tuple(kw.get(k, rows[i][j]) for j, k in enumerate(keys))
    return rows


@pytest.mark.parametrize("kwargs,error", [
    ({"rows": list(reversed(list(zip(NAMES, COUNTS, WEIGHTS))))}, "row does not match chapter order"),
    ({"rows": changed_row(1, name=NAMES[0])}, "row does not match chapter order"),
    ({"rows": changed_row(2, count=9)}, "count and percentage mismatch"),
    ({"rows": changed_row(3, weight="15.01")}, "count and percentage mismatch"),
    ({"rows": changed_row(3, weight="15.000000000000000000000000001")}, "row does not match chapter order"),
    ({"rows": changed_row(6, count=8, weight="10")}, "inconsistent competency totals"),
    ({"rows": changed_row(2, weight="12.5")}, "count and percentage mismatch"),
    ({"chapters": [(1, NAMES[0]), (1, NAMES[1]), *list(enumerate(NAMES[2:], 3))]},
     "inconsistent competency chapter heading"),
    ({"chapters": list(enumerate(NAMES[:-1], 1))}, "incomplete competency chapters"),
    ({"title": "Other Credential"}, "issuer handbook title or version mismatch"),
    ({"issuer": "Different Issuer Ltd., \u00a92026"}, "issuer handbook title or version mismatch"),
    ({"issuer": "PECB Group Pte. Ltd., \u00a92025"}, "issuer handbook title or version mismatch"),
    ({"version": "1.0"}, "issuer handbook title or version mismatch"),
    ({"header": False}, "missing competency count and percentage column headers"),
    ({"total": False}, "missing competency total or taxonomy boundary"),
    ({"incorrect_total": True}, "missing competency total or taxonomy boundary"),
    ({"misalign": 1}, "misaligned competency table rows"),
    ({"count_shift": 3}, "cells differ from published columns"),
    ({"name_shift": 3}, "name does not align with numeric row"),
    ({"duplicate_table": True}, "expected exactly one competency percentage table"),
    ({"taxonomy_only": True}, "row does not match chapter order"),
])
def test_pecb_rejects_ambiguous_or_tampered_tables(kwargs, error):
    code = CODES[0]
    with pytest.raises(ValueError, match=error):
        vs.snapshot_domains(synthetic_pdf(code, **kwargs), "application/pdf", "pecb", SCOPES[code]["title"])


def snapshot_entry(tmp_path, code=CODES[0], **overrides):
    scope = SCOPES[code]
    blob = synthetic_pdf(code)
    (tmp_path/"source.pdf").write_bytes(blob)
    entry = {"exam_code":code, "vendor":"pecb", "official_title":scope["title"],
             "official_code":scope["title"], "url":scope["url"], "final_url":scope["url"],
             "path":"source.pdf", "sha256":sha(blob), "content_type":"application/pdf",
             "captured_at":datetime.now(timezone.utc).isoformat(), "collector":"synthetic fixture"}
    entry.update(overrides)
    return entry


@pytest.mark.parametrize("overrides,error", [
    ({"url": "https://pecb.com/unrelated.pdf"}, "unsupported issuer handbook identity or URL"),
    ({"final_url": "https://pecb.com/unrelated.pdf"}, "unsupported issuer handbook identity or URL"),
    ({"url": SCOPES[CODES[1]]["url"]}, "unsupported issuer handbook identity or URL"),
    ({"url": SCOPES[CODES[0]]["url"]+"?r=1"}, "unsupported issuer handbook identity or URL"),
    ({"url": "https://pecb.com.evil.example/guide.pdf"}, "unapproved official URL"),
    ({"url": "http://pecb.com/guide.pdf"}, "unapproved official URL"),
    ({"url": "https://user@pecb.com/guide.pdf"}, "unapproved official URL"),
    ({"official_title": "Other credential"}, "unsupported issuer handbook identity or URL"),
    ({"official_code": CODES[0]}, "unsupported issuer handbook identity or URL"),
    ({"exam_code": "OTHER-EXAM"}, "unsupported issuer handbook identity or URL"),
    ({"content_type": "text/html"}, "unsupported issuer handbook identity or URL"),
    ({"vendor": "microsoft"}, "unapproved official URL"),
])
def test_pecb_snapshot_scope_is_exact(tmp_path, overrides, error):
    with pytest.raises(ValueError, match=error):
        osnap.validate_entry(snapshot_entry(tmp_path, **overrides), tmp_path)


@pytest.mark.parametrize("code", CODES)
def test_pecb_native_ingest_verify_and_tamper(tmp_path, code):
    entry = snapshot_entry(tmp_path, code)
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"schema":"official-snapshots-v1", "snapshots":[entry]}))
    store = tmp_path / "store"
    osnap.ingest(manifest, store, expected_manifest_sha256=sha(manifest.read_bytes()))
    result = osnap.verify_store(store)
    evidence = result["exams"][code]
    assert evidence["official_code"] == SCOPES[code]["title"]
    assert len(evidence["domains"]) == 7
    evidence["domains"][0]["weight"] += 1
    (store/"evidence.json").write_text(json.dumps(result))
    with pytest.raises(ValueError, match="stored syllabus differs from snapshot"):
        osnap.verify_store(store)

# A local original-packet catalog identity is distinct from the issuer title.
# This exact alias uses the existing canonical scope, not a suffix convention.
ORIGINAL_ALIAS = "ISO-IEC-27001-LEAD-AUDITOR-ORIGINAL-20261230"
CANONICAL_27001 = "ISO-IEC-27001-LEAD-AUDITOR"


def test_only_exact_original_alias_and_canonical_profiles():
    profile = vs.PROFILES["pecb"]
    assert profile["snapshot_scope_aliases"] == {ORIGINAL_ALIAS: CANONICAL_27001}
    assert ORIGINAL_ALIAS not in profile["snapshot_scope"]
    assert set(profile["snapshot_scope"]) == {CANONICAL_27001, "ISO-9001-LEAD-AUDITOR"}
    assert profile["snapshot_scope"][CANONICAL_27001] == {
        "title": "ISO/IEC 27001 Lead Auditor",
        "url": "https://pecb.com/pdf/candidate-handbooks/pecb-candidate-handbook-iso-27001-lead-auditor-mc.pdf",
        "handbook_version": "1.5", "domain_count": 7, "handbook_year": 2026}
    assert profile["snapshot_scope"]["ISO-9001-LEAD-AUDITOR"] == {
        "title": "ISO 9001 Lead Auditor",
        "url": "https://pecb.com/pdf/candidate-handbooks/pecb-candidate-handbook-iso-9001-lead-auditor-mc.pdf",
        "handbook_version": "1.6", "domain_count": 7, "handbook_year": 2026}


def test_original_alias_native_ingest_verify_preserves_local_identity(tmp_path):
    entry = snapshot_entry(tmp_path, CANONICAL_27001, exam_code=ORIGINAL_ALIAS)
    manifest = tmp_path / "original-variant.json"
    manifest.write_text(json.dumps({"schema": "official-snapshots-v1", "snapshots": [entry]}))
    store = tmp_path / "store"
    osnap.ingest(manifest, store, expected_manifest_sha256=sha(manifest.read_bytes()))
    result = osnap.verify_store(store)
    assert set(result["exams"]) == {ORIGINAL_ALIAS}
    evidence = result["exams"][ORIGINAL_ALIAS]
    assert evidence["exam_code"] == ORIGINAL_ALIAS
    assert evidence["official_code"] == evidence["official_title"] == SCOPES[CANONICAL_27001]["title"]
    expected = vs.snapshot_domains((tmp_path/"source.pdf").read_bytes(), "application/pdf",
                                   "pecb", evidence["official_title"])
    assert evidence["domains"] == expected
    assert sum(Decimal(str(d["weight"])) for d in evidence["domains"]) == 100


@pytest.mark.parametrize("bad", [
    {"exam_code":"ISO-IEC-27001-LEAD-AUDITOR-ORIGINAL-20261231"},
    {"exam_code":"ISO-IEC-27001-LEAD-AUDITOR-ORIGINAL"},
    {"exam_code":"ISO-9001-LEAD-AUDITOR-ORIGINAL-20261230"},
    {"exam_code":"iso-iec-27001-lead-auditor-original-20261230"},
    {"official_title":"ISO 9001 Lead Auditor"},
    {"official_code":ORIGINAL_ALIAS},
    {"official_code":CANONICAL_27001},
    {"url":SCOPES["ISO-9001-LEAD-AUDITOR"]["url"]},
    {"final_url":SCOPES["ISO-9001-LEAD-AUDITOR"]["url"]},
    {"url":SCOPES[CANONICAL_27001]["url"]+"?variant=original"},
    {"content_type":"text/html"},
])
def test_original_alias_rejects_any_identity_or_url_drift(tmp_path,bad):
    entry = snapshot_entry(tmp_path, CANONICAL_27001, **({"exam_code":ORIGINAL_ALIAS} | bad))
    with pytest.raises(ValueError,match="unsupported issuer handbook identity or URL"):
        osnap.validate_entry(entry,tmp_path)


@pytest.mark.parametrize("bad", [
    {"issuer":"PECB Group Pte. Ltd., \u00a92025"},
    {"version":"1.6"},
    {"title":"ISO 9001 Lead Auditor"},
    {"rows":changed_row(1,weight="19")},
])
def test_original_alias_retains_pdf_issuer_version_weight_gate(tmp_path,bad):
    entry=snapshot_entry(tmp_path,CANONICAL_27001,exam_code=ORIGINAL_ALIAS)
    blob=synthetic_pdf(CANONICAL_27001,**bad)
    (tmp_path/"source.pdf").write_bytes(blob)
    entry["sha256"]=sha(blob)
    with pytest.raises(ValueError):
        osnap.validate_entry(entry,tmp_path)
