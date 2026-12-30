"""Synthetic exact original-variant source binding tests; no private questions or keys."""
import hashlib
import json
from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import bundle_ingest_v3 as ingest
import content_pack


def test_exact_original_binding_rejects_tampering(tmp_path, monkeypatch):
    code = "FIXTURE-ORIGINAL-20261230"
    name = "fixture.pdf"
    pdf = tmp_path / name
    pdf.write_bytes(b"synthetic source")
    h = lambda x: hashlib.sha256(x).hexdigest()
    manifest = tmp_path / "manifest.json"
    manifest.write_text(json.dumps({"exam_code": code, "pdf_files": [{
        "name": name, "sha256": h(pdf.read_bytes()), "bytes": pdf.stat().st_size
    }]}))
    monkeypatch.setitem(content_pack.EXACT_SYLLABUS_PRIVATE_VARIANTS, code, {
        "canonical_exam": "FIXTURE", "vendor": "fixture",
        "source_manifest_sha256": h(manifest.read_bytes()), "source_pdf_name": name,
        "source_pdf_sha256": h(pdf.read_bytes()), "source_pdf_bytes": pdf.stat().st_size,
        "draft_sha256": "1"*64, "source_verification_sha256": "2"*64, "question_count": 1
    })
    job = {"exams": [{"exam_code": code, "manifest": str(manifest), "source_dir": str(tmp_path)}]}
    draft = {"questions": [{"question_key": code + "-q001"}]}
    result = {"phase1_draft_sha256": "1"*64, "source_verification_sha256": "2"*64}
    ingest.verify_exact_private_variant_source(code, job, draft, result)
    with pytest.raises(ValueError, match="recovery hash"):
        ingest.verify_exact_private_variant_source(code, job, draft, {**result, "phase1_draft_sha256": "0"*64})
    with pytest.raises(ValueError, match="stable ID"):
        ingest.verify_exact_private_variant_source(code, job, {"questions": [{"question_key": "other-q001"}]}, result)
    with pytest.raises(ValueError, match="job identity"):
        ingest.verify_exact_private_variant_source(code, {"exams": []}, draft, result)
    pdf.write_bytes(b"tampered")
    with pytest.raises(ValueError, match="source hash"):
        ingest.verify_exact_private_variant_source(code, job, draft, result)
    manifest.write_text("{}")
    with pytest.raises(ValueError, match="manifest hash"):
        ingest.verify_exact_private_variant_source(code, job, draft, result)


def test_only_literal_pmp_variant_is_bound():
    bindings = content_pack.EXACT_SYLLABUS_PRIVATE_VARIANTS
    assert bindings["PMP-2026-ORIGINAL-20261230"]["canonical_exam"] == "PMP-2026"
    assert "PMP-2026-ORIGINAL-20261231" not in bindings
    assert "PMI-RMP-ORIGINAL-20261230" not in bindings

