"""Synthetic regression fixtures only; no actual owner alias is activated."""
import copy
from datetime import datetime, timezone, timedelta
import json

import pytest
import test_automated_builder as fx
import automation_common as ac
import official_snapshots as osnap
import source_issuer_identity as si
import signed_exam_package as sp

CODE = "SYN-RENAME-100"
OLD = "Synthetic Old Accredited Professional"
NEW = "Synthetic New Accredited Professional"
OFFICIAL = "AP-999"
SOURCE = "SYN-OLD-ID"
GUIDE = "https://help.salesforce.com/s/articleView?id=005298804&language=en_US&type=1"
FAQ = "https://help.salesforce.com/s/articleView?id=005298915&language=en_US&type=1"
LINK = "https://trailheadacademy.salesforce.com/certificate/exam-synthetic---AP-999"
RELEASE = "Version: Exam questions align to the Summer '24 release"
STATEMENT = ("The name change does not affect the underlying exam content or the annual "
             "maintenance requirements for these certifications. Only the name of the certification "
             "is being updated.")


@pytest.fixture
def ctx(tmp_path, monkeypatch):
    source = b"synthetic PDF hash fixture only"
    manifest = {"exam_code": CODE, "vendor_slug": "salesforce", "owner_rights_statement": "fixture",
                "pdf_files": [{"name": "fixture.pdf", "sha256": ac.sha(source)}]}
    manifest_sha = ac.objhash(manifest)
    receipt = {"exam_code": CODE, "manifest_sha256": manifest_sha,
               "phases": {"phase1": {"status": "pass"}},
               "sources": [{"sha256": ac.sha(source), "headers": {
                   "exam name": [OLD], "exam code": [SOURCE]}}]}
    capture = ac.now()
    text = NEW + "\n" + RELEASE + "\nStatus: Active\nExam outline\nDiscovery: 100%\nIdentify requirements.\nRecommended training\n"
    text_file = tmp_path / "guide.txt"
    text_file.write_text(text)
    entry = {"exam_code": CODE, "vendor": "salesforce", "official_title": NEW,
             "official_code": OFFICIAL, "url": GUIDE, "final_url": GUIDE, "path": "guide.txt",
             "sha256": ac.sha(text.encode()), "content_type": "text/plain",
             "captured_at": capture, "collector": "synthetic fixture"}
    sf = fx.save(tmp_path / "snapshots.json", {"schema": "official-snapshots-v1", "snapshots": [entry]})
    store = tmp_path / "store"
    osnap.ingest(sf, store)
    evidence = osnap.verify_store(store, CODE)
    faq = {"title": "Salesforce Certification Name Changes FAQ", "heading": "Name Changes as of July 24, 2026",
           "rows": [{"number": "1", "old": OLD, "new": NEW, "link": LINK}],
           "unchanged_statement": STATEMENT}
    raw = json.dumps(faq).encode()
    (store / "issuer-renames").mkdir()
    (store / "issuer-renames" / (ac.sha(raw) + ".bin")).write_bytes(raw)
    a = {"decision_id": "SYNTHETIC-TEST-NEVER-APPROVED", "approved_by": "owner",
         "approval_scope": "private-review-only", "vendor": "salesforce", "exam_code": CODE,
         "old_title": OLD, "new_title": NEW, "source_code": SOURCE, "official_code": OFFICIAL,
         "manifest_sha256": manifest_sha, "pdf_sha256": [ac.sha(source)], "guide_url": GUIDE,
         "guide_sha256": entry["sha256"], "guide_captured_at": capture, "release_line": RELEASE,
         "lifecycle_status": "active", "availability_line": "Status: Active",
         "guide_article_id": "005298804", "faq_url": FAQ, "faq_sha256": ac.sha(raw),
         "faq_captured_at": capture, "faq_content_type": "application/json",
         "faq_collector": "synthetic browser capture", "faq_link": LINK, "effective_date": "2026-07-24"}
    registry = tmp_path / "approvals.json"
    monkeypatch.setattr(si, "REGISTRY", registry)
    fx.save(registry, {"schema": si.SCHEMA, "approvals": {CODE: a}})
    return dict(receipt=receipt, manifest=manifest, manifest_sha=manifest_sha,
                evidence=evidence, store=store, faq=faq, approval=a, registry=registry)


def run(c, **kwargs):
    return si.binding(CODE, c["receipt"], c["manifest"], c["evidence"], c["store"],
                      c["manifest_sha"], **kwargs)


def save_approval(c):
    fx.save(c["registry"], {"schema": si.SCHEMA, "approvals": {CODE: c["approval"]}})


def replace_faq(c):
    raw = json.dumps(c["faq"]).encode()
    c["approval"]["faq_sha256"] = ac.sha(raw)
    (c["store"] / "issuer-renames" / (ac.sha(raw) + ".bin")).write_bytes(raw)
    save_approval(c)


def test_exact_source_bound_rename_and_final_identity(ctx):
    assert run(ctx) == ac.objhash(ctx["approval"])
    draft = {"exam": {"exam_code": CODE, "vendor": "Salesforce", "name": OLD}}
    assert sp.identity_check(CODE, ctx["receipt"], ctx["manifest"], draft, ctx["evidence"],
                             ctx["store"], ctx["manifest_sha"]) == ac.objhash(ctx["approval"])


@pytest.mark.parametrize("field,value", [
    ("old_title", "Wrong earlier title"), ("new_title", "Wrong current title"),
    ("source_code", "WRONG-CODE"), ("official_code", "WRONG-CODE"),
    ("exam_code", "WRONG-RECORD"), ("manifest_sha256", "0" * 64),
    ("pdf_sha256", ["0" * 64]), ("guide_sha256", "0" * 64),
    ("guide_url", "https://evil.example/s/articleView?id=005298804&type=1"),
    ("faq_url", "https://evil.example/s/articleView?id=005298915&type=1"),
    ("faq_url", "https://help.salesforce.com/s/articleView?id=005298914&type=1"),
    ("faq_link", "https://trailheadacademy.salesforce.com/certificate/wrong---AP-998"),
    ("effective_date", "2026-07-25"), ("release_line", "Version: Other release"),
    ("lifecycle_status", "retired"), ("availability_line", "Delivery options: not verified"),
    ("approved_by", "operator"), ("approval_scope", "public"),
    ("guide_captured_at", "2026-01-01T00:00:00Z"),
    ("faq_captured_at", "2026-01-01T00:00:00Z"),
])
def test_wrong_approval_denied(ctx, field, value):
    ctx["approval"][field] = value
    save_approval(ctx)
    with pytest.raises(ValueError):
        run(ctx)


@pytest.mark.parametrize("field,wrong", [
    ("exam name", ["Partial " + OLD]), ("exam name", [OLD, OLD]),
    ("exam code", ["wrong old source code"]), ("exam code", [SOURCE, SOURCE])
])
def test_exact_source_headers_required(ctx, field, wrong):
    ctx["receipt"]["sources"][0]["headers"][field] = wrong
    with pytest.raises(ValueError, match="source header"):
        run(ctx)


def test_absent_owner_approval_and_no_proof(ctx):
    fx.save(ctx["registry"], {"schema": si.SCHEMA, "approvals": {}})
    with pytest.raises(ValueError, match="no owner-reviewed"):
        run(ctx)
    save_approval(ctx)
    file = si.proof_file(ctx["store"], ctx["approval"]["faq_sha256"])
    file.unlink()
    with pytest.raises(ValueError, match="missing issuer rename proof"):
        run(ctx)


def test_tampered_faq_guide_and_evidence(ctx):
    file = si.proof_file(ctx["store"], ctx["approval"]["faq_sha256"])
    raw = file.read_bytes()
    file.write_bytes(raw + b" ")
    with pytest.raises(ValueError, match="proof bytes changed"):
        run(ctx)
    file.write_bytes(raw)
    guide = ctx["store"] / "snapshots" / (ctx["approval"]["guide_sha256"] + ".bin")
    raw = guide.read_bytes()
    guide.write_bytes(raw + b" ")
    with pytest.raises(ValueError, match="snapshot hash mismatch"):
        run(ctx)
    guide.write_bytes(raw)
    ctx["evidence"]["official_title"] = "Other"
    with pytest.raises(ValueError, match="current credential"):
        run(ctx)


@pytest.mark.parametrize("mutation", ["wrong_row", "duplicate_link", "different_credential", "content_changed", "date_changed"])
def test_bad_issuer_faq_even_when_pinned(ctx, mutation):
    faq = ctx["faq"]
    if mutation == "wrong_row":
        faq["rows"][0]["old"] = "Other old title"
    elif mutation == "duplicate_link":
        faq["rows"].append({"number": "2", "old": "other", "new": "different", "link": LINK})
    elif mutation == "different_credential":
        link = LINK.replace("AP-999", "AP-998")
        ctx["approval"]["faq_link"] = link
        faq["rows"][0]["link"] = link
    elif mutation == "content_changed":
        faq["unchanged_statement"] = "The exam questions changed."
    elif mutation == "date_changed":
        faq["heading"] = "Name Changes as of July 25, 2026"
    replace_faq(ctx)
    with pytest.raises(ValueError):
        run(ctx)


def test_before_rename_and_retirement_denied(ctx, monkeypatch):
    with pytest.raises(ValueError, match="not effective"):
        run(ctx, current=datetime(2026, 7, 23, tzinfo=timezone.utc))
    # Simulate a fresh retirement-bearing source replacing the otherwise
    # pinned official snapshot. Neither stale approval nor same URL permits it.
    guide = ctx["store"] / "snapshots" / (ctx["approval"]["guide_sha256"] + ".bin")
    guide.write_bytes(guide.read_bytes() + b"\nRetirement date: July 24, 2026\n")
    with pytest.raises(ValueError, match="snapshot hash mismatch"):
        run(ctx)


def test_ordinary_legacy_paths_unchanged(ctx):
    # Existing exact code OR normalized title continue to admit unchanged
    # without requiring a rename registry/FAQ.
    ctx["registry"].unlink()
    ctx["receipt"]["sources"][0]["headers"]["exam code"] = [OFFICIAL]
    assert run(ctx) is None
    ctx["receipt"]["sources"][0]["headers"]["exam code"] = ["other"]
    ctx["receipt"]["sources"][0]["headers"]["exam name"] = [NEW.lower()]
    assert run(ctx) is None


def test_native_builder_gate_and_unsigned_package_contain_exact_proof(ctx, tmp_path):
    """Exercise actual intake, author/verify orchestration and package preparation.
    Synthetic original source alias is separate from the synthetic issuer approval.
    No real signing keys or private questions are accessed.
    """
    import automated_builder as ab
    import pre_ai_gatekeeper as gate
    import complete_exam_builder as cb
    src = tmp_path / "source"
    src.mkdir()
    pdf = fx.pymupdf.open()
    page = pdf.new_page()
    page.insert_text((40, 40), f"Exam Code: {SOURCE}\nExam Name: {OLD}\nVendor: Salesforce\n" + fx.QUESTION)
    blob = pdf.tobytes()
    pdf.close()
    (src / "input.pdf").write_bytes(blob)
    digest = ac.sha(blob)
    manifest = {"exam_code": CODE, "vendor_slug": "salesforce", "owner_rights_statement": "synthetic",
                "pdf_files": [{"name": "input.pdf", "bytes": len(blob), "sha256": digest}]}
    mp = fx.save(tmp_path / "source-manifest.json", manifest)
    alias = fx.save(tmp_path / "intake-alias.json", {"target_exam": CODE, "source_sha256": [digest],
                     "header_code": SOURCE, "header_name": OLD})
    job = fx.save(tmp_path / "job.json", {"schema": "automated-builder-job-v1",
                  "question_schema": str(fx.SCHEMA), "ocr": False, "exams": [
                      {"exam_code": CODE, "manifest": str(mp), "source_dir": str(src),
                       "identity_alias": str(alias)}]})
    ctx["approval"]["manifest_sha256"] = ac.sha(mp.read_bytes())
    ctx["approval"]["pdf_sha256"] = [digest]
    save_approval(ctx)
    runroot = tmp_path / "native"
    cache = tmp_path / "native-cache.sqlite"
    args = ab.parser().parse_args(["--job", str(job), "--evidence-store", str(ctx["store"]),
                                 "--cache", str(cache), "--output", str(runroot), "--author", "codex"])
    result = ab.run(args, model=fx.FakeModel())["exams"][0]
    assert "error" not in result, result
    binding = ac.objhash(ctx["approval"])
    assert result["steps"]["official_source"]["issuer_rename_binding"] == binding
    directory = runroot / CODE
    g = gate.check_directory(CODE, directory, evidence=ctx["evidence"], evidence_store=ctx["store"])
    assert g["issuer_rename_binding"] == binding
    triage = cb.qt.triage([(CODE, directory)], ctx["store"], cache, None, None,
                          tmp_path / "triage")[CODE]
    package = sp.prepare(CODE, directory, triage, ctx["store"], cache, fx.SCHEMA,
                         [runroot / "audit.jsonl"], tmp_path / "unsigned")
    assert sp.validate_content(package)["exam_code"] == CODE
    proof = si.proof_file(package / "official-evidence", ctx["approval"]["faq_sha256"])
    assert ac.sha(proof.read_bytes()) == ctx["approval"]["faq_sha256"]
    assert ac.load(package / "package.json")["issuer_rename_binding"] == binding
    assert not (package / "signatures.json").exists()
    proof.write_bytes(proof.read_bytes() + b" ")
    with pytest.raises(ValueError, match="proof bytes changed"):
        sp.validate_content(package)


def test_native_v2_store_copy_retains_only_approved_proof(ctx, tmp_path):
    import exam_builder_v2 as v2
    stray = ctx["store"] / "issuer-renames/stray.bin"
    stray.write_bytes(b"unapproved")
    dest = v2.copy_store(ctx["store"], tmp_path / "store-copy")
    assert not (dest / "issuer-renames/stray.bin").exists()
    proof = si.proof_file(dest, ctx["approval"]["faq_sha256"])
    assert ac.sha(proof.read_bytes()) == ctx["approval"]["faq_sha256"]
    old = ctx["store"]
    ctx["store"] = dest
    assert run(ctx) == ac.objhash(ctx["approval"])
    ctx["store"] = old
    si.proof_file(old, ctx["approval"]["faq_sha256"]).write_bytes(b"tamper")
    with pytest.raises(ValueError, match="proof bytes changed"):
        v2.copy_store(old, tmp_path / "tampered")


def test_retired_fresh_guide_rejected_by_native_store_ingest(ctx, tmp_path):
    # Even a freshly captured and correctly hashed retired issuer guide cannot
    # become verified evidence through the existing native ingestion gate.
    path = tmp_path / "retired.txt"
    path.write_text(NEW + "\n" + RELEASE + "\nRetirement date: July 24, 2026\nExam outline\nDiscovery: 100%\nIdentify requirements.\nRecommended training\n")
    meta = {"exam_code": CODE, "vendor": "salesforce", "official_title": NEW,
            "official_code": OFFICIAL, "url": GUIDE, "final_url": GUIDE, "path": path.name,
            "sha256": ac.sha(path.read_bytes()), "content_type": "text/plain",
            "captured_at": ac.now(), "collector": "synthetic fixture"}
    manifest = fx.save(tmp_path / "retired-manifest.json", {"schema": "official-snapshots-v1", "snapshots": [meta]})
    with pytest.raises(ValueError, match="retired"):
        osnap.ingest(manifest, tmp_path / "retired-store")
