from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from phase2_admit import Blocked, admit, sha  # noqa: E402
from phase2_translate_saved import canonical, translate  # noqa: E402
from phase2_worker import claim_job, review, submit  # noqa: E402
from test_phase2_translate_saved import files  # noqa: E402


def test_worker_packet_pending_and_independent_reviewer(tmp_path):
    capture, expected, _ = files()
    question = {"question_key": "Q1", "learner": "synthetic", "type": "single_select",
                "answer": "fixture answer", "owner_key": "fixture key"}
    from phase2_admit import decode
    site_name = "DEMO-X.site-format.v2.json"
    capture[site_name] = canonical({"questions": [question]})
    receipt = decode(capture["receipt.json"])
    receipt["files"][site_name] = sha(capture[site_name])
    capture["receipt.json"] = canonical(receipt)
    handoff, digest = translate(capture, expected, sha(capture["receipt.json"]))
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    for name, data in handoff.items():
        (private / name).write_bytes(data)
    q = private / "jobs.sqlite"
    admit(private, digest, q)
    scope = ("test", "DEMO-X", "v1", "1", "answer_and_explanation", "Q1")
    packet = claim_job(q, scope, "worker", question, {})
    assert not {"answer", "owner_key", "assignment_token"} & packet["task"].keys()
    with pytest.raises(Blocked, match="job_not_pending"):
        claim_job(q, scope, "worker2", question, {})
    text = b"Synthetic fixture reference."
    (private / "receipt.txt").write_bytes(text)
    r = {"example": {"exam": "DEMO-X", "version": "v1", "evidence_state": "current_verified",
                     "source_url":"https://vendor.example/fixture", "content_type": "text/plain",
                     "size":len(text), "sha256":sha(text), "private_path":"receipt.txt"}}
    proposal = {k: packet["task"][k] for k in ("job_id", "exam", "version", "item", "revision")}
    proposal.update(finding="Fixture finding.", status="proposed", evidence=[
        {"receipt_id": "example", "passage": text.decode(), "locator": "First paragraph"}])
    with pytest.raises(Blocked, match="not_current_worker"):
        submit(q, scope, "worker2", packet["assignment_token"], proposal, r, private, ["vendor.example"])
    assert submit(q, scope, "worker", packet["assignment_token"], proposal, r, private,
                  ["vendor.example"])["status"] == "awaiting_independent_review"
    with pytest.raises(Blocked, match="independent_review_required"):
        review(q, scope, "worker", "verified_scope", "Fixture.")
    assert review(q, scope, "reviewer", "verified_scope", "Fixture.") == {
        "status": "verified_scope", "publication": False}


def test_nested_answer_markers_are_detected():
    from phase2_worker import _private_answer_field
    assert _private_answer_field({"parts": [{"correct_answer": "private"}]})
    assert not _private_answer_field({"parts": [{"label": "display"}]})
