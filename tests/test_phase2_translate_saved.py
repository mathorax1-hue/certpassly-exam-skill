from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from phase2_admit import Blocked, admit, sha  # noqa: E402
from phase2_translate_saved import canonical, translate  # noqa: E402


def files(site_id="Q1", package="pass", ledger=None):
    expected = dict(vendor="test", exam="DEMO-X", version="v1", run_id="1",
                    builder_sha="a"*40, runner_sha="b"*40, source_sha256="c"*64)
    recon = dict(exam_code="DEMO-X", status="pass", failures=[], incoming=["Q1", "Q2", "Q3"],
                 exported=["Q1"], site_question_ids=["Q1"], held=["Q2"],
                 held_reasons={"Q2": {"reason": "diagram_unreadable", "stage": "ocr"}},
                 duplicates=[{"removed_id": "Q3", "kept_id": "Q1"}])
    recon.update(ledger or {})
    captured = {"phase-reports/reconciliation.json": canonical(recon),
                "DEMO-X.site-format.v2.json": canonical({"exam": dict(vendor="test", name="Demo", certification="Demo Cert", exam_code="DEMO-X"), "questions": [{"question_key": site_id, "version": 1, "domain": "Basics",
                                                                        "learner": "synthetic"}]})}
    receipt = {**expected, "exam_code": expected["exam"], "promote": False, "technical_pass": True,
               "native_package_safety": {"status": package, "runner_sha": expected["runner_sha"]}, "exact_handoff_safety": {"status": "pass"},
               "incoming": ["Q1", "Q2", "Q3"], "files": {k: sha(v) for k, v in captured.items()}}
    captured["receipt.json"] = canonical(receipt)
    return captured, expected, sha(captured["receipt.json"])


def test_saved_readback_can_feed_admission_without_writing_question_content(tmp_path):
    blobs, digest = translate(*files())
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    for name, data in blobs.items():
        assert b'"learner"' not in data
        (private / name).write_bytes(data)
    assert admit(private, digest, private / "jobs.sqlite", ["Q1"])["created"] == 4


@pytest.mark.parametrize(("options", "reason"), [
    ({"site_id": "wrong"}, "saved_site_ids_not_exact"),
    ({"package": "failed"}, "saved_package_not_verified"),
    ({"ledger": {"incoming": ["Q1", "Q2", "Q4"]}}, "saved_occurrence_proof_mismatch"),
    ({"ledger": {"held_reasons": {}}}, "missing_saved_hold_reason"),
])
def test_inconsistent_saved_inputs_prevent_admission(options, reason):
    with pytest.raises(Blocked, match=reason):
        translate(*files(**options))


def test_untrusted_receipt_digest_prevents_admission():
    captured, expected, _ = files()
    with pytest.raises(Blocked, match="saved_receipt_hash_mismatch"):
        translate(captured, expected, "0"*64)

@pytest.mark.parametrize("top,nested,passes", [
    (None, "b"*40, True), ("b"*40, "b"*40, True),
    ("b"*40, None, False), ("0"*40, "b"*40, False),
    (None, "0"*40, False),
])
def test_native_runner_pin_matches_production_receipt_shape(top, nested, passes):
    import json
    captured, expected, _ = files()
    receipt = json.loads(captured["receipt.json"])
    receipt.pop("runner_sha")
    if top is not None:
        receipt["runner_sha"] = top
    receipt["native_package_safety"].pop("runner_sha")
    if nested is not None:
        receipt["native_package_safety"]["runner_sha"] = nested
    captured["receipt.json"] = canonical(receipt)
    digest = sha(captured["receipt.json"])
    if passes:
        assert translate(captured, expected, digest)[1]
    else:
        with pytest.raises(Blocked, match="saved_runner_scope_mismatch"):
            translate(captured, expected, digest)
