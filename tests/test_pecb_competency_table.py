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
                  duplicate_table=False, taxonomy_only=False, incorrect_total=False, choice_marker=None, header_mode=None):
    scope = SCOPES[code]
    title = title if title is not None else scope["title"]
    version = version if version is not None else scope["handbook_version"]
    choice_marker = choice_marker if choice_marker is not None else scope.get("table_anchor_multiple_choice", "multiple-choice")
    header_mode = header_mode or ("split" if scope.get("issuer_header_layout") == "exact_split_first_two" else "merged")
    chapter_names = list(NAMES)
    table_names = list(NAMES)
    for index, pair in scope.get("table_row_label_bindings", {}).items():
        chapter_names[int(index)-1] = pair["chapter"]
        table_names[int(index)-1] = pair["table"]
    rows = rows if rows is not None else list(zip(table_names, COUNTS, WEIGHTS))
    chapters = chapters if chapters is not None else list(enumerate(chapter_names, 1))
    pages = len(chapters) + (2 if duplicate_table else 1)
    b = io.BytesIO()
    c = Canvas(b, pagesize=(595, 842))

    def page_head(n):
        c.setFont("Helvetica", 10)
        if header_mode == "merged":
            c.drawString(50, 811, title + " " + issuer)
        else:
            labels = {
                "split": [title, issuer],
                "split_duplicate_title": [title, issuer, title],
                "split_duplicate_issuer": [title, issuer, issuer],
                "split_missing_title": [issuer],
                "split_missing_issuer": [title],
                "split_reordered": [issuer, title],
                "split_nonadjacent": [title, "Unrelated header", issuer],
            }[header_mode]
            for i, label in enumerate(labels):
                c.drawString(50, 811 - i*21, label)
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
        t.textLine("Based on the above-mentioned domains and their relevance, the exam contains 80 " + choice_marker)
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
                name_y = y + (30 if name_shift == i else 0)
                if name == "Preparation for an ISMS certification audit":
                    c.drawCentredString(145, name_y+5, "Preparation for an ISMS")
                    c.drawCentredString(145, name_y-5, "certification audit")
                else:
                    c.drawCentredString(145, name_y, name)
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
    expected_names = list(NAMES)
    for index, pair in SCOPES[code].get("table_row_label_bindings", {}).items():
        expected_names[int(index)-1] = pair["chapter"]
    assert [(r["name"], Decimal(str(r["weight"]))) for r in rows] == [
        (n, Decimal(w)) for n, w in zip(expected_names, WEIGHTS)]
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
IMPLEMENTER = "ISO-IEC-27001-LEAD-IMPLEMENTER"
IMPLEMENTER_ORIGINAL_ALIAS = IMPLEMENTER + "-ORIGINAL-20261230"
ISO9001_CANONICAL = "ISO-9001-LEAD-AUDITOR"
ISO9001_V10_ALIAS = "ISO-9001-LEAD-AUDITOR-EN-INSTRUCTOR-LED-V10-ORIGINAL-20261230"
ISO9001_V10_SHA = "e5681f1e14e9bea8011269afa68411c61a42b9bf9f3bb6e3f3abc844d5457e12"


def test_only_exact_original_alias_and_canonical_profiles():
    profile = vs.PROFILES["pecb"]
    assert profile["snapshot_scope_aliases"] == {ORIGINAL_ALIAS: CANONICAL_27001,
        IMPLEMENTER_ORIGINAL_ALIAS: IMPLEMENTER,
        ISO9001_V10_ALIAS: ISO9001_CANONICAL}
    assert ORIGINAL_ALIAS not in profile["snapshot_scope"]
    assert IMPLEMENTER_ORIGINAL_ALIAS not in profile["snapshot_scope"]
    assert set(profile["snapshot_scope"]) == {CANONICAL_27001, "ISO-9001-LEAD-AUDITOR", IMPLEMENTER}
    assert profile["snapshot_scope"][CANONICAL_27001] == {
        "title": "ISO/IEC 27001 Lead Auditor",
        "url": "https://pecb.com/pdf/candidate-handbooks/pecb-candidate-handbook-iso-27001-lead-auditor-mc.pdf",
        "handbook_version": "1.5", "domain_count": 7, "handbook_year": 2026}
    assert profile["snapshot_scope"]["ISO-9001-LEAD-AUDITOR"] == {
        "title": "ISO 9001 Lead Auditor",
        "url": "https://pecb.com/pdf/candidate-handbooks/pecb-candidate-handbook-iso-9001-lead-auditor-mc.pdf",
        "handbook_version": "1.6", "domain_count": 7, "handbook_year": 2026}


@pytest.mark.parametrize("canonical,alias", [(CANONICAL_27001, ORIGINAL_ALIAS),
    (IMPLEMENTER, IMPLEMENTER_ORIGINAL_ALIAS)])
def test_original_alias_native_ingest_verify_preserves_local_identity(tmp_path, canonical, alias):
    entry = snapshot_entry(tmp_path, canonical, exam_code=alias)
    manifest = tmp_path / "original-variant.json"
    manifest.write_text(json.dumps({"schema": "official-snapshots-v1", "snapshots": [entry]}))
    store = tmp_path / "store"
    osnap.ingest(manifest, store, expected_manifest_sha256=sha(manifest.read_bytes()))
    result = osnap.verify_store(store)
    assert set(result["exams"]) == {alias}
    evidence = result["exams"][alias]
    assert evidence["exam_code"] == alias
    assert evidence["official_code"] == evidence["official_title"] == SCOPES[canonical]["title"]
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


def test_implementer_exact_named_profile():
    assert SCOPES[IMPLEMENTER] == {
        "title": "ISO/IEC 27001 Lead Implementer",
        "url": "https://pecb.com/pdf/candidate-handbooks/pecb-candidate-handbook-iso-27001-lead-implementer-mc.pdf",
        "handbook_version": "1.5", "domain_count": 7, "handbook_year": 2026,
        "table_anchor_multiple_choice": "multiple- choice",
        "issuer_header_layout": "exact_split_first_two",
        "table_row_label_bindings": {"7": {"chapter": "Preparing for an ISMS certification audit",
                                            "table": "Preparation for an ISMS certification audit"}}}


@pytest.mark.parametrize("bad", [
    {"exam_code": "ISO-IEC-27001-LEAD-IMPLEMENTER-ORIGINAL-20261231"},
    {"exam_code": "ISO-IEC-27001-LEAD-IMPLEMENTER-ORIGINAL"},
    {"exam_code": "iso-iec-27001-lead-implementer-original-20261230"},
    {"exam_code": ORIGINAL_ALIAS},
    {"exam_code": "ISO-9001-LEAD-AUDITOR-ORIGINAL-20261230"},
    {"official_title": SCOPES[CANONICAL_27001]["title"]},
    {"official_code": IMPLEMENTER},
    {"official_code": IMPLEMENTER_ORIGINAL_ALIAS},
    {"url": SCOPES[CANONICAL_27001]["url"]},
    {"final_url": SCOPES[CANONICAL_27001]["url"]},
    {"url": SCOPES[IMPLEMENTER]["url"]+"?variant=original"},
    {"final_url": SCOPES[IMPLEMENTER]["url"]+"#page=1"},
    {"content_type": "text/html"},
])
def test_implementer_original_alias_rejects_identity_and_url_drift(tmp_path, bad):
    entry=snapshot_entry(tmp_path, IMPLEMENTER, **({"exam_code":IMPLEMENTER_ORIGINAL_ALIAS}|bad))
    error = "unsafe URL" if "#" in bad.get("final_url", "") else "unsupported issuer handbook identity or URL"
    with pytest.raises(ValueError, match=error):
        osnap.validate_entry(entry, tmp_path)


@pytest.mark.parametrize("bad", [
    {"version": "1.6"},
    {"issuer": "PECB Group Pte. Ltd., \u00a92025"},
    {"title": "ISO/IEC 27001 Lead Auditor"},
    {"rows": changed_row(1, weight="19")},
])
def test_implementer_alias_preserves_issuer_version_and_weight_gate(tmp_path,bad):
    entry=snapshot_entry(tmp_path, IMPLEMENTER, exam_code=IMPLEMENTER_ORIGINAL_ALIAS)
    blob=synthetic_pdf(IMPLEMENTER, **bad)
    (tmp_path/"source.pdf").write_bytes(blob)
    entry["sha256"]=sha(blob)
    with pytest.raises(ValueError):
        osnap.validate_entry(entry,tmp_path)

@pytest.mark.parametrize("code,marker", [
    (IMPLEMENTER, "multiple-choice"),
    (IMPLEMENTER, "multiple -choice"),
    (IMPLEMENTER, "multiple choice"),
    (CANONICAL_27001, "multiple- choice"),
    ("ISO-9001-LEAD-AUDITOR", "multiple- choice"),
])
def test_profile_bound_choice_marker_rejects_other_layouts(code, marker):
    with pytest.raises(ValueError, match="expected exactly one competency percentage table"):
        vs.snapshot_domains(synthetic_pdf(code, choice_marker=marker), "application/pdf",
                            "pecb", SCOPES[code]["title"])


@pytest.mark.parametrize("bad", [
    {"count_shift": 3},
    {"misalign": 1},
    {"name_shift": 3},
    {"rows": changed_row(2, count=9)},
    {"incorrect_total": True},
    {"title": "Unknown Implementer"},
    {"issuer": "Different Issuer Ltd., \u00a92026"},
])
def test_implementer_marker_does_not_relax_geometry_totals_or_issuer(bad):
    with pytest.raises(ValueError):
        vs.snapshot_domains(synthetic_pdf(IMPLEMENTER, **bad), "application/pdf",
                            "pecb", SCOPES[IMPLEMENTER]["title"])

@pytest.mark.parametrize("mode", [
    "merged", "split_duplicate_title", "split_duplicate_issuer",
    "split_missing_title", "split_missing_issuer", "split_reordered", "split_nonadjacent"
])
def test_implementer_exact_split_header_rejects_drift(mode):
    with pytest.raises(ValueError, match="issuer handbook title or version mismatch"):
        vs.snapshot_domains(synthetic_pdf(IMPLEMENTER, header_mode=mode),
                            "application/pdf", "pecb", SCOPES[IMPLEMENTER]["title"])


@pytest.mark.parametrize("code", [CANONICAL_27001, "ISO-9001-LEAD-AUDITOR"])
def test_existing_auditor_profiles_still_require_merged_header(code):
    with pytest.raises(ValueError, match="issuer handbook title or version mismatch"):
        vs.snapshot_domains(synthetic_pdf(code, header_mode="split"),
                            "application/pdf", "pecb", SCOPES[code]["title"])

def implementer_bound_rows():
    names=list(NAMES)
    names[6]="Preparation for an ISMS certification audit"
    return list(zip(names, COUNTS, WEIGHTS))


def implementer_bound_chapters():
    names=list(NAMES)
    names[6]="Preparing for an ISMS certification audit"
    return list(enumerate(names,1))


def test_implementer_exact_seventh_row_label_pair_keeps_literal_quote():
    rows=vs.snapshot_domains(synthetic_pdf(IMPLEMENTER), "application/pdf", "pecb",
                             SCOPES[IMPLEMENTER]["title"])
    assert rows[-1]["name"]=="Preparing for an ISMS certification audit"
    assert rows[-1]["quote"]=="Preparation for an ISMS certification audit 12 15"


@pytest.mark.parametrize("mode", ["wrong_table", "wrong_chapter", "wrong_ordinal",
                                  "wrong_count", "wrong_weight", "wrong_geometry"])
def test_implementer_seventh_row_binding_rejects_drift(mode):
    rows=implementer_bound_rows()
    chapters=implementer_bound_chapters()
    kwargs={}
    if mode=="wrong_table":
        rows[6]=(chapters[6][1],COUNTS[6],WEIGHTS[6])
    elif mode=="wrong_chapter":
        chapters[6]=(7, rows[6][0])
    elif mode=="wrong_ordinal":
        rows[0],rows[6]=rows[6],rows[0]
        chapters[0],chapters[6]=(1,chapters[6][1]),(7,chapters[0][1])
    elif mode=="wrong_count":
        rows[6]=(rows[6][0],11,WEIGHTS[6])
    elif mode=="wrong_weight":
        rows[6]=(rows[6][0],COUNTS[6],"14")
    elif mode=="wrong_geometry":
        kwargs["name_shift"]=6
    with pytest.raises(ValueError):
        vs.snapshot_domains(synthetic_pdf(IMPLEMENTER,rows=rows,chapters=chapters, **kwargs),
                            "application/pdf","pecb",SCOPES[IMPLEMENTER]["title"])


def test_existing_auditor_rejects_implementer_seventh_row_name_pair():
    with pytest.raises(ValueError, match="competency table row does not match chapter order"):
        vs.snapshot_domains(synthetic_pdf(CANONICAL_27001, rows=implementer_bound_rows(),
                                          chapters=implementer_bound_chapters()),
                            "application/pdf","pecb",SCOPES[CANONICAL_27001]["title"])


def test_iso9001_v10_exact_profile_and_pin(tmp_path):
    profile = vs.PROFILES["pecb"]
    assert ISO9001_V10_ALIAS not in profile["snapshot_scope"]
    assert profile["snapshot_scope_alias_pins"] == {ISO9001_V10_ALIAS: {
        "sha256": ISO9001_V10_SHA,
        "edition_binding_receipt_sha256": "040692bda65eac135dbf959b9d4faafc581f1d5eb2513ce56a4e7fc2a2fe7e4c",
        "language": "English", "delivery": "instructor-led", "course_version": "10",
        "standard_version": "2026", "audit_guidance_version": "2026"}}
    entry = snapshot_entry(tmp_path, ISO9001_CANONICAL, exam_code=ISO9001_V10_ALIAS, sha256=ISO9001_V10_SHA)
    vs.validate_snapshot_scope(entry)
    # The metadata alone never authenticates substituted bytes.
    with pytest.raises(ValueError, match="snapshot hash mismatch"):
        osnap.validate_entry(entry,tmp_path)
    entry["sha256"] = sha((tmp_path/"source.pdf").read_bytes())
    with pytest.raises(ValueError, match="exact version-bound handbook snapshot"):
        osnap.validate_entry(entry,tmp_path)


@pytest.mark.parametrize("bad", [
    {"exam_code":"ISO-9001-LEAD-AUDITOR-ORIGINAL-20261230"},
    {"exam_code":"ISO-9001-LEAD-AUDITOR-EN-ELEARNING-V9-ORIGINAL-20261230"},
    {"exam_code":"ISO-9001-LEAD-AUDITOR-EN-INSTRUCTOR-LED-V9-ORIGINAL-20261230"},
    {"exam_code":ISO9001_V10_ALIAS.lower()},
    {"official_title":SCOPES[CANONICAL_27001]["title"]},
    {"official_code":ISO9001_V10_ALIAS},
    {"url":SCOPES[CANONICAL_27001]["url"]},
    {"final_url":SCOPES[ISO9001_CANONICAL]["url"]+"?version=10"},
    {"content_type":"text/html"},
])
def test_iso9001_v10_rejects_scope_drift(tmp_path,bad):
    entry=snapshot_entry(tmp_path, ISO9001_CANONICAL, **({"exam_code":ISO9001_V10_ALIAS,"sha256":ISO9001_V10_SHA}|bad))
    with pytest.raises(ValueError,match="unsupported issuer handbook identity or URL"):
        vs.validate_snapshot_scope(entry)
