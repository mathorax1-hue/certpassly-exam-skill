"""t183 builder strict gate tests. Synthetic fixtures only."""
import argparse
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import dedupe
import promote_ready_exam as promoter
import run_three_phase as r3p
from check_package_integrity import check_package

EXAM = "TEST-T183"


def _good():
    index = {"exported": {"Q-q001", "Q-q002"}, "held": {"Q-q003"},
             "incoming": 3}
    site = ["Q-q001", "Q-q002"]
    manifest = {"held_items": ["Q-q003"], "pending_items": [],
                "pending_reasons": {}}
    explanations = {"Q-q001", "Q-q002"}
    flags = {"Q-q001": [{"name": "domain_unmapped", "class": "shipped",
                         "disposition": "shipped"}]}
    receipts = {"manifest_count": 1, "manifest_files": ["r1.json"],
                "actual_files": ["r1.json"]}
    return index, site, manifest, explanations, flags, receipts


def test_strict_good_package_passes():
    index, site, manifest, expl, flags, receipts = _good()
    assert check_package(index, site, manifest, expl, flags,
                         receipts=receipts, strict=True) == []


def test_strict_missing_flags_receipts_inventory_fail_not_skip():
    index, site, manifest, expl, flags, receipts = _good()
    f = check_package(index, site, manifest, expl, None,
                      receipts=receipts, strict=True)
    assert any("flags" in x and "strict" in x for x in f)
    f = check_package(index, site, manifest, expl, flags,
                      receipts=None, strict=True)
    assert any("receipts" in x and "strict" in x for x in f)
    f = check_package(index, site, manifest, None, flags,
                      receipts=receipts, strict=True)
    assert any("explanation" in x and "strict" in x for x in f)


def test_strict_empty_package_and_zero_inventory_fail():
    index = {"exported": set(), "held": {"Q-q003"}, "incoming": 1}
    manifest = {"held_items": ["Q-q003"], "pending_items": [],
                "pending_reasons": {}}
    f = check_package(index, [], manifest, set(), {},
                      receipts={"manifest_count": 1,
                                "manifest_files": ["r1.json"],
                                "actual_files": ["r1.json"]},
                      strict=True)
    assert any("empty" in x for x in f)
    index, site, manifest, expl, flags, _ = _good()
    manifest["receipt_policy"] = {"allow_zero_inventory": True}
    zero = {"manifest_count": 0, "manifest_files": [], "actual_files": []}
    f = check_package(index, site, manifest, expl, flags,
                      receipts=zero, strict=True)
    assert any("zero" in x for x in f)
    # Positive control: non-strict allow-zero still passes.
    assert check_package(index, site, manifest, expl, flags,
                         receipts=zero) == []


def test_typed_duplicate_conflicting_targets_fail():
    index, site, manifest, expl, _, receipts = _good()
    flags = {"Q-q076": [
        {"name": "duplicate_of_q001", "class": "hold_evidence",
         "reason": "duplicate_of"},
        {"name": "duplicate_of_q002", "class": "hold_evidence",
         "reason": "duplicate_of"}]}
    manifest["held_items"] = ["Q-q003", "Q-q076"]
    f = check_package(index, site, manifest, expl, flags,
                      receipts=receipts, strict=True)
    assert any("conflicting" in x and "Q-q076" in x for x in f)


def test_typed_duplicate_multi_member_same_target_passes():
    index, site, manifest, expl, _, receipts = _good()
    flags = {qid: [{"name": "duplicate_of_q001",
                    "class": "hold_evidence", "reason": "duplicate_of"}]
             for qid in ("Q-q076", "Q-q077")}
    manifest["held_items"] = ["Q-q003", "Q-q076", "Q-q077"]
    assert check_package(index, site, manifest, expl, flags,
                         receipts=receipts, strict=True) == []


def _q(key, stem, options, answer, images=None):
    return dedupe.normalize_question({
        "question_key": key, "stem": stem, "options": options,
        "answer_raw": answer, "question_images": images or []})


def test_shared_image_distinct_questions_not_deduped():
    h = "a" * 64
    qs = [_q("q001", "A company migrates workloads to a cloud region now.",
             ["One", "Two"], "A", [{"sha256": h}]),
          _q("q002", "An administrator configures storage tiers on hosts.",
             ["Three", "Four"], "B", [{"sha256": h}])]
    assert dedupe.pass_0a(qs) == []


def test_shared_image_same_question_still_deduped():
    h = "a" * 64
    stem = "A company migrates workloads to a cloud region now."
    qs = [_q("q001", stem, ["One", "Two"], "A", [{"sha256": h}]),
          _q("q002", stem, ["One", "Two"], "A", [{"sha256": h}])]
    pairs = dedupe.pass_0a(qs)
    assert len(pairs) == 1


def test_missing_first_pass_holds_fail_closed(tmp_path):
    (tmp_path / "validate-site.json").write_text(json.dumps(
        {"pass": True, "held": [{"id": "Q-q009", "reason": "new"}]}))
    r3p._merge_earlier_validate_holds(tmp_path, None, None)
    report = json.loads((tmp_path / "validate-site.json").read_text())
    assert report["pass"] is False
    assert [e["id"] for e in report["held"]] == ["Q-q009"]
    assert (tmp_path / "validate-site-revalidation-failure.json").is_file()


def test_first_pass_holds_preserved_positive(tmp_path):
    (tmp_path / "validate-site.json").write_text(json.dumps(
        {"pass": True, "held": [{"id": "Q-q009", "reason": "new"}]}))
    saved = [{"id": "Q-q001", "reason": "first"}]
    merged = r3p._merge_earlier_validate_holds(tmp_path, saved, saved)
    assert [e["id"] for e in merged] == ["Q-q001", "Q-q009"]


def _build(root, with_inputs):
    ws = Path(root)
    run_dir = ws / "out" / EXAM
    reports = run_dir / "phase-reports"
    (run_dir / "extracted").mkdir(parents=True)
    (run_dir / "export").mkdir(parents=True)
    reports.mkdir(parents=True)
    q = lambda n: "%s-q%03d" % (EXAM, n)
    (run_dir / (EXAM + ".site-format.v2.json")).write_text(json.dumps({
        "exam": {"exam_code": EXAM, "question_count": 2, "vendor": "Fixture", "certification": "Demo", "name": "Demo"},
        "questions": [
            {"question_key": q(1),
             "version": 1, "domain": "Basics", "answer": {"explanation": "Synthetic."}},
            {"question_key": q(2),
             "version": 1, "domain": "Basics", "answer": {"explanation": "Synthetic."}}]}))
    (run_dir / "questions-index.json").write_text(json.dumps({"questions": [
        {"question_id": q(1), "export_status": "exported"},
        {"question_id": q(2), "export_status": "exported"},
        {"question_id": q(3), "export_status": "held"}]}))
    (reports / "dedupe-report.json").write_text(json.dumps({
        "counts": {"questions_in": 4}, "duplicates": [
            {"held": q(4), "kept": q(1), "kind": "exact_text"}],
        "kept_keys": [q(1), q(2), q(3)], "held_keys": [q(4)]}))
    (run_dir / "extracted" / "dedupe-held.json").write_text(json.dumps(
        {"held": [{"question_key": q(4), "duplicate_of": q(1)}]}))
    (run_dir / "questions.json").write_text(json.dumps({
        "questions": [{"question_key": q(1)}, {"question_key": q(2)}],
        "cannot_convert": [{"question_key": q(3)}, {"question_key": q(4)}],
        "counts": {"total": 4}}))
    (run_dir / "export" / "cannot-convert.json").write_text(json.dumps([
        {"question_key": q(3), "reason": "ocr_low"},
        {"question_key": q(4), "reason": "duplicate_of " + q(1)}]))
    if with_inputs:
        # Genuine run sources only. The finalizer writer
        # derives package-integrity-inputs.json from them; no
        # test hand-writes that file.
        review_dir = run_dir / "review"
        review_dir.mkdir(parents=True, exist_ok=True)
        (review_dir / ("ready-flags-%s.json" % EXAM)).write_text(
            json.dumps({
                "rule": "t436u", "exam": EXAM,
                "items": [{"question_key": q(1),
                           "flags": ["domain_unmapped"]}],
                "facts": []}))
        (reports / "receipt-verification.json").write_text(
            json.dumps({
                "status": "stored_source_integrity_consistent"
                          "_pending_semantic_review",
                "receipt_count": 1,
                "entries": [{"receipt": "r1.source.json",
                             "sha256": "a" * 64}],
                "errors": [], "error_count": 0}))
    return ws, reports


def _finish(ws, reports, calls):
    real = r3p.run_cmd

    def recording(cmd, cwd=None, allowed=(0,)):
        calls.append([str(c) for c in cmd])
        (reports / "promotion.json").write_text(json.dumps(
            {"status": "ready", "blockers": []}))
        return 0

    r3p.run_cmd = recording
    try:
        return r3p._finish_run(
            ws, EXAM, reports, {}, "ok", 0, "", None, None, None, None,
            [], [], None,
            [sys.executable, "promote_ready_exam.py", "--promote"],
            require_index=True)
    finally:
        r3p.run_cmd = real


def test_finalizer_invalid_package_zero_promoter_calls(tmp_path):
    ws, reports = _build(tmp_path, with_inputs=False)
    calls = []
    code = _finish(ws, reports, calls)
    assert code != 0
    assert calls == []
    assert not (reports / "promotion.json").is_file()


def test_finalizer_valid_package_reaches_promoter_once(tmp_path):
    ws, reports = _build(tmp_path, with_inputs=True)
    assert not (reports / "package-integrity-inputs.json").is_file()
    calls = []
    code = _finish(ws, reports, calls)
    assert code == 0
    assert len(calls) == 1
    assert "--package-integrity" in calls[0]
    inputs = json.loads(
        (reports / "package-integrity-inputs.json").read_text())
    q = lambda n: "%s-q%03d" % (EXAM, n)
    assert inputs["flags"] == {q(1): [{
        "name": "domain_unmapped", "class": "shipped",
        "disposition": "shipped"}]}
    assert inputs["receipts"]["manifest_files"] == ["r1.source.json"]
    assert inputs["receipts"]["receipt_sha256"] == {
        "r1.source.json": "a" * 64}
    assert inputs["explanation_ids"] == [q(1), q(2)]
    assert inputs["pending_items"] == []
    assert set(inputs["sources"]) == {
        "ready_flags_sha256", "receipt_verification_sha256",
        "site_sha256"}


def test_writer_pending_and_deterministic_output(tmp_path):
    ws, reports = _build(tmp_path, with_inputs=True)
    run_dir = ws / "out" / EXAM
    site_path = run_dir / (EXAM + ".site-format.v2.json")
    site_doc = json.loads(site_path.read_text())
    # q001 keeps its flag and loses its explanation: pending
    # writing with the flag reason. q002 stays explained.
    site_doc["questions"][0]["answer"] = {}
    site_path.write_text(json.dumps(site_doc))
    manifest = {
        "exported": ["%s-q001" % EXAM, "%s-q002" % EXAM],
        "held": ["%s-q003" % EXAM],
        "duplicates": [{"removed_id": "%s-q004" % EXAM,
                        "kept_id": "%s-q001" % EXAM,
                        "reason": "exact_text"}],
        "site_question_ids": ["%s-q001" % EXAM, "%s-q002" % EXAM],
    }
    failures, path = r3p._write_package_integrity_inputs(
        ws, EXAM, reports, manifest)
    assert failures == []
    first = path.read_bytes()
    failures, path = r3p._write_package_integrity_inputs(
        ws, EXAM, reports, manifest)
    assert failures == []
    assert path.read_bytes() == first
    inputs = json.loads(first)
    assert inputs["explanation_ids"] == ["%s-q002" % EXAM]
    assert inputs["pending_items"] == ["%s-q001" % EXAM]
    assert inputs["pending_reasons"] == {
        "%s-q001" % EXAM: "flagged: domain_unmapped"}


def test_missing_receipt_report_fails_closed_zero_promoter(tmp_path):
    ws, reports = _build(tmp_path, with_inputs=True)
    (reports / "receipt-verification.json").unlink()
    # A stale valid inputs file must not save the run: the
    # writer overwrites it with the failure record.
    (reports / "package-integrity-inputs.json").write_text(json.dumps({
        "flags": {}, "explanation_ids": [],
        "receipts": {"manifest_count": 1,
                     "manifest_files": ["r1.source.json"],
                     "actual_files": ["r1.source.json"]},
        "pending_items": [], "pending_reasons": {}}))
    calls = []
    code = _finish(ws, reports, calls)
    assert code != 0
    assert calls == []
    assert not (reports / "promotion.json").is_file()
    inputs = json.loads(
        (reports / "package-integrity-inputs.json").read_text())
    assert any("receipt" in x for x in inputs["writer_failures"])
    assert "flags" not in inputs


def test_unknown_sidecar_id_is_invalid_input(tmp_path):
    ws, reports = _build(tmp_path, with_inputs=True)
    sidecar = (ws / "out" / EXAM / "review"
               / ("ready-flags-%s.json" % EXAM))
    doc = json.loads(sidecar.read_text())
    doc["items"].append({"question_key": EXAM + "-q099",
                         "flags": ["domain_unmapped"]})
    sidecar.write_text(json.dumps(doc))
    calls = []
    code = _finish(ws, reports, calls)
    assert code != 0
    assert calls == []


def test_direct_promoter_without_integrity_creates_no_destination(tmp_path):
    site = tmp_path / "site.json"
    site.write_text(json.dumps({"questions": []}))
    args = argparse.Namespace(
        ready_root=tmp_path / "ready", exam="TEST-X", site_file=site,
        force=False, ready_flags=None, raw_commit="0" * 40)
    decision = {"status": "promoted", "blockers": []}
    out = promoter.promote(args, dict(decision))
    assert out["status"] == "not_promoted"
    assert not (tmp_path / "ready").exists()
    # Even a passing marker cannot authorize an empty site document.
    decision = dict(status="promoted", blockers=[], package_integrity_status="pass")
    args.promote = True
    assert promoter.promote(args, decision)["status"] == "not_promoted"
    assert not args.ready_root.exists()
    import hashlib
    site.write_text(json.dumps(dict(exam=dict(exam_code="TEST-X", vendor="Fixture", certification="Demo",
                                             name="Demo"), questions=[dict(question_key="q1", version=1, domain="Basics")])))
    decision = dict(status="promoted", blockers=[], evaluated_site_sha256=hashlib.sha256(site.read_bytes()).hexdigest())
    decision["package_integrity_status"] = "pass"
    out = promoter.promote(args, decision)
    assert out["status"] == "promoted"
    assert (tmp_path / "ready" / "exams" / "TEST-X" / "site.json").is_file()


def test_strict_package_rejects_explicit_duplicate_of_held_target():
    index, site, manifest, expl, flags, receipts = _good()
    manifest["held_items"].append("Q-q004")
    dupes = {"Q-q004": {"retained": "Q-q003", "reason": "duplicate_of"}}
    failures = check_package(index, site, manifest, expl, flags,
                             receipts=receipts, duplicates=dupes, strict=True)
    assert any("Q-q004" in f and "Q-q003" in f and "exported" in f
               for f in failures), failures
    dupes["Q-q004"]["retained"] = "Q-q002"
    assert check_package(index, site, manifest, expl, flags,
                         receipts=receipts, duplicates=dupes, strict=True) == []
