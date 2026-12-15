from pathlib import Path
import sys
import sqlite3
from copy import deepcopy

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from phase2_admit import Blocked, admit, sha  # noqa: E402
from phase2_translate_saved import canonical, translate  # noqa: E402
from phase2_worker import claim_job, read_reviewed_answer, review, submit  # noqa: E402
from test_phase2_translate_saved import files  # noqa: E402


def test_worker_packet_pending_and_independent_reviewer(tmp_path):
    capture, expected, _ = files()
    question = {"question_key": "Q1", "learner": {"choices": [
                    [{"type": "text", "content": "Same fixture text"}],
                    [{"type": "text", "content": "Same fixture text"}]]}, "type": "single_choice",
                "answer": {"answer_key":[1]}, "owner_key": "fixture key"}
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
    task = packet["task"]
    proposal = {k: task[k] for k in ("job_id", "exam", "version", "item", "revision",
                                     "vendor", "run_id", "kind", "handoff_sha256", "saved_receipt_sha256", "binding_sha256")}
    def answer_for(position):
        return {"choices": [{k: v for k,v in task["choices"][position].items() if k != "position"}]}
    proposal["answer"] = answer_for(0)
    assert task["choices"][0]["option_sha256"] != task["choices"][1]["option_sha256"]
    proposal.update(finding="Fixture finding.", status="proposed", evidence=[
        {"receipt_id": "example", "passage": text.decode(), "locator": "First paragraph"}])
    with pytest.raises(Blocked, match="not_current_worker"):
        submit(q, scope, "worker2", packet["assignment_token"], proposal, r, private, ["vendor.example"])
    for field, value, error in [
        ("run_id", "other", "proposal_binding_mismatch"),
        ("handoff_sha256", "a" * 64, "proposal_binding_mismatch"),
        ("saved_receipt_sha256", "a" * 64, "proposal_binding_mismatch"),
        ("answer", {"choices": [{"option_id": task["choices"][0]["option_id"],
                                 "option_sha256": task["choices"][1]["option_sha256"]}]},
         "answer_choice_binding_mismatch"),
        ("answer", {"choices":[]}, "invalid_answer_selection_count"),
    ]:
        with pytest.raises(Blocked, match=error):
            submit(q, scope, "worker", packet["assignment_token"], proposal | {field: value},
                   r, private, ["vendor.example"])
    submitted = submit(q, scope, "worker", packet["assignment_token"], proposal, r, private,
                       ["vendor.example"])
    assert submitted["status"] == "awaiting_independent_review"
    proposal_sha = submitted["proposal_sha256"]
    with pytest.raises(Blocked, match="answer_not_independently_reviewed"):
        read_reviewed_answer(q, scope, question, {})
    with pytest.raises(Blocked, match="independent_review_required"):
        review(q, scope, "worker", "verified_scope", "Fixture.", proposal_sha256=proposal_sha)
    with pytest.raises(Blocked, match="reviewed_proposal_changed"):
        review(q, scope, "reviewer", "verified_scope", "Fixture.", proposal_sha256="0" * 64)
    assert review(q, scope, "reviewer", "verified_scope", "Fixture.", proposal_sha256=proposal_sha) == {
        "status": "verified_scope", "publication": False}
    restored = read_reviewed_answer(q, scope, question, {})
    assert restored["answer_positions"] == [0]
    assert restored["proposal_sha256"] == sha(canonical(proposal))
    assert question["answer"]["answer_key"] == [1]
    with pytest.raises(Blocked, match="question_revision_mismatch"):
        read_reviewed_answer(q, scope, deepcopy(question) | {"answer": {"answer_key": [0]}}, {})
    with sqlite3.connect(q) as db:
        db.execute("UPDATE question_research_assignments SET proposal=?",
                   (canonical(proposal | {"answer": answer_for(1)}),))
    with pytest.raises(Blocked, match="reviewed_proposal_changed"):
        read_reviewed_answer(q, scope, question, {})


def test_nested_answer_markers_are_detected():
    from phase2_worker import _private_answer_field
    assert _private_answer_field({"parts": [{"correct_answer": "private"}]})
    assert not _private_answer_field({"parts": [{"label": "display"}]})



def test_choice_identity_is_exact_across_exams_runs_revisions_and_positions():
    from phase2_answer_binding import bind_question, check_answer
    scope = ("test", "DEMO", "v1", "1", "answer_and_explanation", "Q1")
    question = {"type": "multiple_select", "learner": {"interaction":{"choose_n": 2},
                 "choices": [[{"text":"a"}], [{"text":"a"}], [{"text":"b"}]]}}
    base = bind_question(scope, "b"*64, "c"*64, "f"*64, question)
    as_answers = lambda choices: {"choices":[{k:v for k,v in q.items() if k!="position"}
                                              for q in choices]}
    answer = as_answers([base["choices"][2], base["choices"][0]])
    assert check_answer(answer, base) == (0,2)
    for other in [
        bind_question(("test","OTHER",*scope[2:]), "b"*64, "c"*64, "f"*64, question),
        bind_question((*scope[:3],"2",*scope[4:]), "b"*64, "c"*64, "f"*64, question),
        bind_question(scope, "d"*64, "c"*64, "f"*64, question),
        bind_question(scope, "b"*64, "e"*64, "f"*64, question),
        bind_question(scope, "b"*64, "c"*64, "f"*64, {**question, "learner":{
            **question["learner"], "choices": list(reversed(question["learner"]["choices"]))}}),
    ]:
        assert other["binding_sha256"] != base["binding_sha256"]
        with pytest.raises(Blocked, match="answer_choice_binding_mismatch"):
            check_answer(answer, other)
    with pytest.raises(Blocked, match="answer_choice_binding_mismatch"):
        check_answer(as_answers([base["choices"][0],base["choices"][0]]), base)
    with pytest.raises(Blocked, match="invalid_answer_selection_count"):
        check_answer(as_answers([base["choices"][0]]), base)
    with pytest.raises(Blocked, match="unsupported_answer_binding_type"):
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
