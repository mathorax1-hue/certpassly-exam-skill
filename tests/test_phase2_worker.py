from pathlib import Path
import sys
import sqlite3
from copy import deepcopy

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from phase2_admit import Blocked, admit, sha  # noqa: E402
from phase2_translate_saved import canonical, translate  # noqa: E402
from phase2_worker import claim_job, read_reviewed_answer, read_reviewed_evidence, review, submit  # noqa: E402
from test_phase2_translate_saved import files  # noqa: E402


@pytest.mark.parametrize("kind", ["answer_and_explanation", "domain_mapping"])
def test_worker_packet_pending_and_independent_reviewer(tmp_path, kind):
    capture, expected, _ = files()
    question = {"question_key": "Q1", "version": 1, "domain": "Basics", "learner": {"choices": [
                    [{"type": "text", "content": "Same fixture text"}],
                    [{"type": "text", "content": "Same fixture text"}]]}, "type": "single_choice",
                "answer": {"answer_key":[1]}, "owner_key": "fixture key"}
    from phase2_admit import decode
    site_name = "DEMO-X.site-format.v2.json"
    capture[site_name] = canonical({"exam": dict(vendor="test", name="Demo", certification="Demo Cert", exam_code="DEMO-X"), "questions": [question]})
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
    scope = ("test", "DEMO-X", "v1", "1", kind, "Q1")
    packet = claim_job(q, scope, "worker", question, {})
    assert not {"answer", "owner_key", "assignment_token"} & packet["task"].keys()
    with pytest.raises(Blocked, match="job_not_pending"):
        claim_job(q, scope, "worker2", question, {})
    text = b"Synthetic fixture reference."
    (private / "receipt.txt").write_bytes(text)
    r = {"example": {"exam": "DEMO-X", "version": "v1", "evidence_state": "current_verified",
                     "source_url":"https://vendor.example/fixture", "content_type": "text/plain",
                     "size":len(text), "sha256":sha(text), "private_path":"receipt.txt"}}
    task = packet["task"]
    proposal = {k: task[k] for k in ("job_id", "exam", "version", "item", "revision",
                                     "vendor", "run_id", "kind", "handoff_sha256", "saved_receipt_sha256", "binding_sha256")}
    option_ids = [{k: v for k, v in row.items() if k != "position"} for row in task["choices"]]
    assert task["output_contract"] == "evidence_only_v1"
    assert option_ids[0] != option_ids[1]  # Same-text choices remain distinct.
    ref = {"receipt_id": "example", "passage": text.decode(), "locator": "First paragraph",
           "relation": "context"}
    proposal.update(status="proposed", question_evidence={"references": [ref], "gaps": []},
                    option_evidence=[
                        {**option_ids[0], "references": [ref | {"relation": "supports"}], "gaps": []},
                        {**option_ids[1], "references": [], "gaps": ["version_unclear"]},
                    ])
    with pytest.raises(Blocked, match="not_current_worker"):
        submit(q, scope, "worker2", packet["assignment_token"], proposal, r, private, ["vendor.example"])
    for field, value, error in [
        ("run_id", "other", "proposal_binding_mismatch"),
        ("handoff_sha256", "a" * 64, "proposal_binding_mismatch"),
        ("saved_receipt_sha256", "a" * 64, "proposal_binding_mismatch"),
        ("answer", {"choices": [option_ids[0]]}, "invalid_evidence_packet_fields"),
        ("finding", "Option one is correct", "invalid_evidence_packet_fields"),
        ("option_evidence", [proposal["option_evidence"][0]], "incomplete_option_evidence"),
        ("option_evidence", [proposal["option_evidence"][0]] * 2, "evidence_option_binding_mismatch"),
        ("option_evidence", [proposal["option_evidence"][0], proposal["option_evidence"][1] |
                             {"option_sha256": option_ids[0]["option_sha256"]}],
         "evidence_option_binding_mismatch"),
        ("question_evidence", {"references": [], "gaps": []}, "missing_subject_evidence"),
        ("question_evidence", {"references": [], "gaps": ["correct"]}, "invalid_evidence_gap"),
        ("question_evidence", {"references": [ref | {"relation": "correct"}], "gaps": []},
         "invalid_evidence_relation"),
        ("question_evidence", {"references": [ref | {"passage": "Invented"}], "gaps": []},
         "passage_not_in_snapshot"),
        ("question_evidence", {"references": [ref], "gaps": [], "correct": True},
         "invalid_evidence_record_fields"),
    ]:
        with pytest.raises(Blocked, match=error):
            submit(q, scope, "worker", packet["assignment_token"], proposal | {field: value},
                   r, private, ["vendor.example"])
    submitted = submit(q, scope, "worker", packet["assignment_token"], proposal, r, private,
                       ["vendor.example"])
    assert submitted["status"] == "awaiting_independent_review"
    assert submitted["evidence_references"] == 2
    proposal_sha = submitted["proposal_sha256"]
    with pytest.raises(Blocked, match="evidence_not_independently_reviewed"):
        read_reviewed_evidence(q, scope, question, {})
    with pytest.raises(Blocked, match="independent_review_required"):
        review(q, scope, "worker", "verified_scope", "Fixture.", proposal_sha256=proposal_sha)
    with pytest.raises(Blocked, match="reviewed_proposal_changed"):
        review(q, scope, "reviewer", "verified_scope", "Fixture.", proposal_sha256="0" * 64)
    # Even an exact hash cannot give pre-upgrade answer-shaped rows a scope approval.
    with sqlite3.connect(q) as db:
        legacy = canonical(proposal | {"answer": {"choices": [option_ids[0]]}})
        db.execute("UPDATE question_research_assignments SET proposal=?", (legacy,))
    with pytest.raises(Blocked, match="invalid_evidence_packet_fields"):
        review(q, scope, "reviewer", "verified_scope", "Fixture.", proposal_sha256=sha(legacy))
    with sqlite3.connect(q) as db:
        db.execute("UPDATE question_research_assignments SET proposal=?", (canonical(proposal),))
    assert review(q, scope, "reviewer", "verified_scope", "Fixture.", proposal_sha256=proposal_sha) == {
        "status": "verified_scope", "publication": False}
    with pytest.raises(Blocked, match="phase2_answer_readback_disabled"):
        read_reviewed_answer(q, scope, question, {})
    restored = read_reviewed_evidence(q, scope, question, {})
    assert restored["evidence"] == proposal
    assert "answer_positions" not in restored
    assert restored["proposal_sha256"] == sha(canonical(proposal))
    assert question["answer"]["answer_key"] == [1]
    with pytest.raises(Blocked, match="question_revision_mismatch"):
        read_reviewed_evidence(q, scope, deepcopy(question) | {"answer": {"answer_key": [0]}}, {})
    with sqlite3.connect(q) as db:
        db.execute("UPDATE question_research_assignments SET proposal=?",
                   (canonical(proposal | {"answer": {"choices": [option_ids[1]]}}),))
    with pytest.raises(Blocked, match="reviewed_proposal_changed"):
        read_reviewed_evidence(q, scope, question, {})


def test_nested_answer_markers_are_detected():
    from phase2_worker import _private_answer_field
    assert _private_answer_field({"parts": [{"correct_answer": "private"}]})
    assert not _private_answer_field({"parts": [{"label": "display"}]})



def test_choice_identity_is_exact_across_exams_runs_revisions_and_positions():
    from phase2_answer_binding import bind_question
    scope = ("test", "DEMO", "v1", "1", "answer_and_explanation", "Q1")
    question = {"type": "multiple_select", "learner": {"interaction":{"choose_n": 2},
                 "choices": [[{"text":"a"}], [{"text":"a"}], [{"text":"b"}]]}}
    base = bind_question(scope, "b"*64, "c"*64, "f"*64, question)
    assert len({row["option_id"] for row in base["choices"]}) == 3
    assert len({row["option_sha256"] for row in base["choices"]}) == 3
    for other in [
        bind_question(("test","OTHER",*scope[2:]), "b"*64, "c"*64, "f"*64, question),
        bind_question((*scope[:3],"2",*scope[4:]), "b"*64, "c"*64, "f"*64, question),
        bind_question(scope, "d"*64, "c"*64, "f"*64, question),
        bind_question(scope, "b"*64, "e"*64, "f"*64, question),
        bind_question(scope, "b"*64, "c"*64, "f"*64, {**question, "learner":{
            **question["learner"], "choices": list(reversed(question["learner"]["choices"]))}}),
    ]:
        assert other["binding_sha256"] != base["binding_sha256"]
        assert [row["option_sha256"] for row in base["choices"]] != [
            row["option_sha256"] for row in other["choices"]]
    with pytest.raises(Blocked, match="unsupported_evidence_binding_type"):
        bind_question(scope, "b"*64, "c"*64, "f"*64, {**question, "type":"hotspot"})


def test_legacy_manifest_without_verified_receipt_cannot_start_ai(tmp_path):
    from phase2_admit import decode
    capture, expected, _ = files()
    handoff, _ = translate(capture, expected, sha(capture["receipt.json"]))
    manifest = decode(handoff["handoff.json"])
    manifest.pop("saved_receipt_sha256")
    handoff["handoff.json"] = canonical(manifest)
    private = tmp_path / "private"
    private.mkdir(mode=0o700)
    for name, data in handoff.items():
        (private / name).write_bytes(data)
    q = private / "jobs.sqlite"
    admit(private, sha(handoff["handoff.json"]), q)
    scope = ("test", "DEMO-X", "v1", "1", "answer_and_explanation", "Q1")
    trusted = decode(capture["DEMO-X.site-format.v2.json"])["questions"][0]
    # The assertion proves a missing pin blocks before any real AI assignment.
    with pytest.raises(Blocked, match="signed_admission_missing"):
        claim_job(q, scope, "worker", trusted, {})
