"""Synthetic tests for deterministic Phase 1 hygiene and secret scanning."""
import io
from pathlib import Path
import shutil
import subprocess
import sys

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import test_automated_builder as fx
import automation_common as ac
import builder_telemetry as bt
import preflight_hygiene as ph


def png():
    from PIL import Image
    out = io.BytesIO()
    Image.new("RGB", (20, 20), (20, 120, 40)).save(out, format="PNG")
    return out.getvalue()


@pytest.mark.skipif(not all(shutil.which(t) for t in ("pdftotext", "pdfimages", "pdftoppm")),
                    reason="poppler is required")
def test_poppler_extracts_text_images_and_vector_diagrams(tmp_path):
    doc = fx.pymupdf.open()
    page = doc.new_page()
    page.insert_text((40, 40), "Synthetic diagram question")
    page.insert_image(fx.pymupdf.Rect(40, 60, 100, 120), stream=png())
    page.draw_line((40, 160), (160, 160))
    page.draw_line((160, 160), (160, 220))
    page.draw_line((160, 220), (40, 220))
    pdf = tmp_path / "source.pdf"
    doc.save(pdf)
    doc.close()
    before = pdf.read_bytes()
    result = ph.extract_pdf(pdf, tmp_path / "extracted", ac.sha(before))
    assert result["pages"] == 1
    assert "Synthetic diagram question" in (tmp_path / "extracted/text.txt").read_text()
    assert len(result["images"]) == 1
    assert len(result["diagrams"]) == 1
    for item in result["images"] + result["diagrams"]:
        data = (tmp_path / "extracted" / item["file"]).read_bytes()
        assert ph.image_ok(data) and ac.sha(data) == item["sha256"]
    assert pdf.read_bytes() == before
    with pytest.raises(ValueError, match="hash mismatch"):
        ph.extract_pdf(pdf, tmp_path / "bad", "0" * 64)


@pytest.mark.parametrize("question,error", [
    (fx.q(), None),
    (fx.q(stem=""), "empty_stem"),
    (fx.q(choices=("Blue",), answer=(0,)), "invalid_option_count"),
    (fx.q(choices=("Blue", "Blue"), answer=(0,)), "duplicate_options"),
    (fx.q(choices=("Blue", ""), answer=(0,)), "empty_option"),
    (fx.q(answer=(7,)), "invalid_answer_key"),
    (fx.q(answer=(0, 1)), "single_answer_count_mismatch"),
])
def test_structural_checks(question, error):
    errors = ph.structural_errors(question)
    if error is None:
        assert errors == []
    else:
        assert error in errors


def test_broken_images_are_rejected():
    assert ph.image_ok(png())
    assert not ph.image_ok(b"not an image")
    assert not ph.image_ok(png()[:20])


def test_swapped_pdfs_are_detected_without_changing_sources(tmp_path):
    specs = []
    for code, header in (("SYN-100", "SYN-200"), ("SYN-200", "SYN-100"), ("SYN-300", "SYN-300")):
        mp, src = fx.source(tmp_path, code, code, header=header)
        specs.append({"exam_code": code, "manifest": str(mp), "source_dir": str(src)})
    before = {p: p.read_bytes() for p in tmp_path.rglob("*.pdf")}
    result = ph.detect_swaps({"exams": specs})
    rows = {r["exam_code"]: r for r in result["exams"]}
    assert rows["SYN-300"]["status"] == "pass"
    for code in ("SYN-100", "SYN-200"):
        assert rows[code]["status"] == "held"
        assert "swapped_pdf" in {f["kind"] for f in rows[code]["findings"]}
    assert all(p.read_bytes() == data for p, data in before.items())


def test_duplicate_stems_are_recorded_in_phase1(tmp_path, monkeypatch):
    import copy
    job = ac.load(fx.job(tmp_path, *fx.source(tmp_path)))
    store = tmp_path / "store"
    fx.osnap.ingest(fx.snapshots(tmp_path), store)
    p = fx.ab.Pipeline(job, tmp_path / "phase", tmp_path / "cache.sqlite", None,
                       ab_audit(tmp_path), store)
    p.phase1_only = True
    p.hygiene = True
    state = p.run_exam(job["exams"][0])
    assert state["status"] == "phase1_ready", state
    directory = tmp_path / "phase/SYN-100"
    assert ac.load(directory / "preflight-hygiene.json")["duplicates"] == []

    draft_path = directory / "phase1/private-draft.site-format.v2.json"
    draft = copy.deepcopy(ac.load(draft_path))
    first = draft["questions"][0]
    exact = copy.deepcopy(first)
    exact["question_key"] = "SYN-100-q002"
    other = copy.deepcopy(first)
    other["question_key"] = "SYN-100-q003"
    other["learner"]["stem"] = fx.fr.rich("Which color represents another signal?")
    conflict = copy.deepcopy(other)
    conflict["question_key"] = "SYN-100-q004"
    conflict["answer"]["answer_key"] = [0]
    draft["questions"] = [first, exact, other, conflict]
    original_load = ph.load
    monkeypatch.setattr(ph, "load", lambda p: copy.deepcopy(draft) if Path(p) == draft_path
                        else original_load(p))
    monkeypatch.setattr(ph, "extract_pdf", lambda *args, **kwargs: {"pages": 1})
    report = ph.check_exam("SYN-100", directory)
    assert {d["kind"] for d in report["duplicates"]} == {
        "exact_duplicate", "duplicate_stem_different_content"}
    assert set(report["quarantine"]) == {"SYN-100-q003", "SYN-100-q004"}
    with pytest.raises(ValueError, match="cka_excluded"):
        ph.check_exam("CKA", directory)


def ab_audit(tmp):
    return fx.ab.Audit(tmp / "audit.jsonl")


def test_secret_scanner_reads_staged_content_without_disclosing_secret(tmp_path):
    subprocess.run(["git", "init", "-q", str(tmp_path)], check=True)
    secret = "gh" + "p_" + "A" * 36
    path = tmp_path / "file.txt"
    path.write_text(secret)
    subprocess.run(["git", "-C", str(tmp_path), "add", "file.txt"], check=True)
    path.write_text("clean working copy")
    staged = bt.scan_staged(tmp_path)
    assert staged["status"] == "fail"
    assert staged["findings"] == [{"path": "file.txt", "kind": "github_token"}]
    assert secret not in str(staged)
    tree = tmp_path / "tree"
    tree.mkdir()
    (tree / "clean.txt").write_text("clean")
    assert bt.require_clean(tree)["status"] == "pass"
    (tree / "link").symlink_to(path)
    with pytest.raises(ValueError, match="symlink"):
        bt.scan_tree(tree)
