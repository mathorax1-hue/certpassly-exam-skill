"""Real Phase 2 admission path + disposable signed Phase 3 decisions."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
from pathlib import Path
import sqlite3
import subprocess
import sys
from tempfile import TemporaryDirectory

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from phase2_admit import Blocked, admit, decode, sha  # noqa: E402
from phase2_translate_saved import canonical, translate  # noqa: E402
from phase2_worker import claim_job, review, submit  # noqa: E402
from phase3_verifier import (prepare_review, read_research_requests, read_verdict,
                             record_verdict, verification_message)  # noqa: E402
from test_phase2_translate_saved import files  # noqa: E402


def openssl(*arguments):
    return subprocess.check_output(["/usr/bin/openssl", *map(str, arguments)],
                                   stderr=subprocess.DEVNULL, timeout=10)


def sandbox(tmp, *, owner=(0,), gap=False, kind="answer_and_explanation",
            research_review=True, signed_pin=True, multiple=False, choose_n=None, visual=False, mixed_media=False, answer_fields=None):
    tmp.mkdir(mode=0o700)
    capture, expected, _ = files()
    question = {
        "question_key": "Q1", "version": 1, "domain": "Basics",
        "learner": {"choices": [[{"type": "text", "content": x}] for x in (("Alpha", "Beta", "Gamma") if multiple else ("Alpha", "Beta"))]},
        "type": "multiple_select" if multiple else "single_choice",
        "answer": {"answer_key": list(owner), "status": "owner_key", **(answer_fields or {})},
    }
    if visual:
        question["learner"]["media"] = [{"url": "https://vendor.example/synthetic.png",
                                           "alt": "Example figure", "kind": "image"}]
    if choose_n is not None:
        question["learner"]["interaction"] = {"choose_n": choose_n}
    site = "DEMO-X.site-format.v2.json"
    capture[site] = canonical({"exam": dict(vendor="test", name="Demo", certification="Demo Cert", exam_code="DEMO-X"), "questions": [question]})
    receipt = decode(capture["receipt.json"])
    receipt["files"][site] = sha(capture[site])
    capture["receipt.json"] = canonical(receipt)
    handoff, digest = translate(capture, expected, sha(capture["receipt.json"]))
    media = {}
    if mixed_media:
        name = "media/src/synthetic-other-question.png"
        data = b"Synthetic attachment for another item, never exposed."
        capture[name] = data
        receipt["files"][name] = sha(data)
        capture["receipt.json"] = canonical(receipt)
        handoff, digest = translate(capture, expected, sha(capture["receipt.json"]))
        media[name] = sha(data)
    if not signed_pin:
        manifest = decode(handoff["handoff.json"])
        del manifest["saved_receipt_sha256"]
        handoff["handoff.json"] = canonical(manifest)
        digest = sha(handoff["handoff.json"])
    for name, data in handoff.items():
        (tmp / name).write_bytes(data)
    queue = tmp / "queue.sqlite"
    admit(tmp, digest, queue)
    scope = ("test", "DEMO-X", "v1", "1", kind, "Q1")
    msg = b"Official synthetic context and a fixture rule for Alpha and Beta."
    (tmp / "receipt.txt").write_bytes(msg)
    receipts = {"source": dict(exam="DEMO-X", version="v1", evidence_state="current_verified",
                              source_url="https://vendor.example/reference", content_type="text/plain",
                              size=len(msg), sha256=sha(msg), private_path="receipt.txt")}
    kwargs = (queue, scope, question, media, receipts, tmp, ["vendor.example"])
    registry, private = {}, {}
    for principal in ("reviewer-a", "reviewer-b", "researcher", "scope-reviewer"):
        p = tmp / (principal + ".key")
        openssl("genpkey", "-algorithm", "Ed25519", "-out", p)
        registry[principal] = openssl("pkey", "-in", p, "-pubout", "-outform", "DER")
        private[principal] = p
    if not signed_pin:
        return kwargs, registry, private
    assigned = claim_job(queue, scope, "researcher", question, media)
    task = assigned["task"]
    proposal = {k: task[k] for k in ("job_id", "vendor", "exam", "version", "run_id", "kind",
                 "item", "revision", "handoff_sha256", "saved_receipt_sha256", "binding_sha256")}
    ref = dict(receipt_id="source", passage=msg.decode(), locator="First paragraph", relation="context")
    proposal.update(status="proposed", question_evidence={"references": [ref], "gaps": []},
                    option_evidence=[{
                        "option_id": row["option_id"], "option_sha256": row["option_sha256"],
                        "references": [ref], "gaps": ["version_unclear"] if gap else [],
                    } for row in task["choices"]])
    answer = submit(queue, scope, "researcher", assigned["assignment_token"], proposal,
                    receipts, tmp, ["vendor.example"])
    if research_review:
        review(queue, scope, "scope-reviewer", "verified_scope", "Synthetic preflight",
               proposal_sha256=answer["proposal_sha256"])
    return kwargs, registry, private


def audit(actor, subject):
    run = sha((actor + subject).encode())
    log = f"Synthetic independent assessment by {actor} for {subject}"
    return dict(run_id=run, model_version="synthetic-v1", policy_version="decision30-2026-12-25",
                evidence_log=log, evidence_sha256=sha(log.encode()), executed_at=1700000000)


def verdict(task, reviewer="reviewer-a", selected=(0,), outcome="verified"):
    ids = sorted(task["choices"][i]["option_id"] for i in selected)
    ref = lambda x: sorted(sha(canonical(y)) for y in x["references"])
    return dict(task_sha256=task["task_sha256"], reviewer=reviewer, outcome=outcome,
                audit=audit(reviewer, task["task_sha256"]),
                selected_options=ids, rationale="Private, synthetic review rationale.",
                question_references=ref(task["question_evidence"]), assessments=[
        dict(option_id=x["option_id"], option_sha256=x["option_sha256"],
             assessment=("supported" if x["option_id"] in ids else "ruled_out")
             if outcome == "verified" else "uncertain", rationale="Synthetic option rationale.",
             references=ref(next(i for i in task["option_evidence"]
                                 if i["option_id"] == x["option_id"]))) for x in task["choices"]])


def signed(private, d, signer=None):
    with TemporaryDirectory() as tmp:
        doc = Path(tmp) / "document"
        doc.write_bytes(verification_message(d))
        return openssl("pkeyutl", "-sign", "-rawin", "-inkey", private[signer or d["reviewer"]],
                       "-in", doc)


def test_blind_readback_idempotence_and_immutable_source(tmp_path):
    args, keys, private = sandbox(tmp_path / "job")
    task = prepare_review(*args)
    assert b'"answer_key"' not in canonical(task)
    assert read_verdict(*args, keys)["status"] == "pending"
    d = verdict(task)
    sig = signed(private, d)
    with ThreadPoolExecutor(max_workers=2) as pool:
        out = list(pool.map(lambda _: record_verdict(*args, keys, d, sig), range(2)))
    assert out[0] == out[1] == read_verdict(*args, keys)
    assert out[0]["status"] == "awaiting_independent_ai_pass"
    second = verdict(task, "reviewer-b")
    out[0] = record_verdict(*args, keys, second, signed(private, second))
    assert out[0]["status"] == "verified"
    assert out[0]["key_comparison"] == "matches_saved_key"
    assert out[0]["promotion"] is False and args[2]["answer"]["answer_key"] == [0]
    assert out[0]["decision_sha256"] == [sha(canonical(d)), sha(canonical(second))]
    edited = d | {"rationale": "A later incompatible rewrite."}
    with pytest.raises(Blocked, match="phase3_existing_verdict_conflict"):
        record_verdict(*args, keys, edited, signed(private, edited))


@pytest.mark.parametrize("owner,expected", [((0,), "differs_from_saved_key"), ((), "saved_key_unavailable")])
def test_correction_or_missing_key_requires_two_independent_signatures(tmp_path, owner, expected):
    args, keys, private = sandbox(tmp_path / "job", owner=owner)
    task = prepare_review(*args)
    for principal, status in [("reviewer-a", "awaiting_independent_ai_pass"), ("reviewer-b", "verified")]:
        d = verdict(task, principal, selected=(1,))
        out = record_verdict(*args, keys, d, signed(private, d))
        assert out["status"] == status
        if status != "verified":
            assert out["verified_option_ids"] == [] and out["key_comparison"] == "not_run"
    assert out["key_comparison"] == expected and len(out["decision_sha256"]) == 2
    assert args[2]["answer"]["answer_key"] == list(owner)


def test_disagreement_and_evidence_gap_are_never_passes(tmp_path):
    args, keys, private = sandbox(tmp_path / "strong")
    task = prepare_review(*args)
    for principal, selection in [("reviewer-a", (1,)), ("reviewer-b", (0,))]:
        d = verdict(task, principal, selected=selection)
        out = record_verdict(*args, keys, d, signed(private, d))
    assert out["status"] == "needs_adjudication" and out["verified_option_ids"] == []
    args, keys, private = sandbox(tmp_path / "weak", gap=True)
    task = prepare_review(*args)
    d = verdict(task)
    with pytest.raises(Blocked, match="phase3_unresolved_research_gap"):
        record_verdict(*args, keys, d, signed(private, d))
    d = verdict(task, outcome="needs_evidence", selected=())
    result = record_verdict(*args, keys, d, signed(private, d))
    assert result["status"] == "needs_evidence"
    request = read_research_requests(*args, keys)
    assert request["identity"]["item"] == "Q1" and request["promotion"] is False
    assert request["requests"][0]["decision_sha256"] == result["decision_sha256"][0]
    assert len(request["requests"][0]["options"]) == 2
    with sqlite3.connect(args[0]) as db:
        assert db.execute("SELECT state FROM research_jobs WHERE item='Q1' AND "
                          "kind='answer_and_explanation'").fetchone() == ("verified_scope",)


def test_exact_option_and_reference_checks(tmp_path):
    args, keys, private = sandbox(tmp_path / "job")
    second, _, _ = sandbox(tmp_path / "other", owner=(1,))
    task = prepare_review(*args)
    other = prepare_review(*second)
    d = verdict(task)
    cases = [
        (d | {"task_sha256": other["task_sha256"]}, "phase3_decision_scope"),
        (d | {"selected_options": [other["choices"][0]["option_id"]]}, "phase3_selected_options"),
        (d | {"selected_options": []}, "phase3_selection_count"),
        (d | {"question_references": ["0"*64]}, "phase3_reference_not_bound"),
        (d | {"assessments": d["assessments"][:1]}, "phase3_incomplete_option_review"),
        (d | {"assessments": [d["assessments"][0] | {"option_sha256": "0"*64},
                             d["assessments"][1]]}, "phase3_option_binding"),
    ]
    for broken, reason in cases:
        with pytest.raises(Blocked, match=reason):
            record_verdict(*args, keys, broken, signed(private, broken))
    assert read_verdict(*args, keys)["status"] == "pending"


def test_wrong_actor_forgery_and_duplicate_key_alias_block(tmp_path):
    args, keys, private = sandbox(tmp_path / "job")
    task = prepare_review(*args)
    for name in ("researcher", "scope-reviewer"):
        d = verdict(task, name)
        with pytest.raises(Blocked, match="phase3_independence_required"):
            record_verdict(*args, keys, d, signed(private, d))
    d = verdict(task)
    with pytest.raises(Blocked, match="phase3_bad_signature"):
        record_verdict(*args, keys, d, signed(private, d, "reviewer-b"))
    with pytest.raises(Blocked, match="phase3_invalid_reviewer_key"):
        record_verdict(*args, keys | {"alias": keys["reviewer-a"]}, d, signed(private, d))


def test_recheck_source_bytes_revision_and_signature_on_readback(tmp_path):
    args, keys, private = sandbox(tmp_path / "job")
    task = prepare_review(*args)
    d = verdict(task)
    other = verdict(task, "reviewer-b", selected=tuple(args[2]["answer"]["answer_key"]))
    record_verdict(*args, keys, other, signed(private, other))
    assert record_verdict(*args, keys, d, signed(private, d))["status"] == "verified"
    changed = deepcopy(args[2])
    changed["learner"]["choices"].reverse()
    with pytest.raises(Blocked, match="question_revision_mismatch"):
        read_verdict(*args[:2], changed, *args[3:], keys)
    p = args[5] / "receipt.txt"
    original = p.read_bytes()
    p.write_bytes(b"Drift")
    with pytest.raises(Blocked, match="receipt_bytes_mismatch"):
        read_verdict(*args, keys)
    p.write_bytes(original)
    with sqlite3.connect(args[0]) as db:
        db.execute("UPDATE phase3_decisions SET signature=?", (bytes(64),))
    with pytest.raises(Blocked, match="phase3_bad_signature"):
        read_verdict(*args, keys)


@pytest.mark.parametrize("overrides,reason", [
    ({"research_review": False}, "evidence_not_independently_reviewed"),
    ({"kind": "domain_mapping"}, "phase3_wrong_job_kind"),
    ({"signed_pin": False}, "evidence_not_independently_reviewed"),
    ({"visual": True}, "phase3_visual_or_private_learner_unsupported"),
])
def test_noneligible_inputs_never_prepare_review(tmp_path, overrides, reason):
    args, _, _ = sandbox(tmp_path / "job", **overrides)
    with pytest.raises(Blocked, match=reason):
        prepare_review(*args)


def test_unknown_multiple_select_count_blocks_verified_status(tmp_path):
    args, keys, private = sandbox(tmp_path / "job", multiple=True)
    task = prepare_review(*args)
    d = verdict(task, selected=(0,))
    assert task["choose_n"] is None
    with pytest.raises(Blocked, match="phase3_selection_count"):
        record_verdict(*args, keys, d, signed(private, d))


def test_changed_trusted_receipt_reopens_only_the_bound_task(tmp_path):
    args, keys, private = sandbox(tmp_path / "job")
    task = prepare_review(*args)
    d = verdict(task)
    result = record_verdict(*args, keys, d, signed(private, d))
    assert result["status"] == "awaiting_independent_ai_pass"
    other = verdict(task, "reviewer-b")
    assert record_verdict(*args, keys, other, signed(private, other))["status"] == "verified"
    path = args[5] / "receipt.txt"
    newer = path.read_bytes() + b" Additional official context."
    path.write_bytes(newer)
    args[4]["source"].update(size=len(newer), sha256=sha(newer))
    current = read_verdict(*args, keys)
    assert current["status"] == "pending" and current["task_sha256"] != task["task_sha256"]
    with sqlite3.connect(args[0]) as db:
        assert db.execute("SELECT COUNT(*) FROM phase3_decisions").fetchone() == (2,)
    with pytest.raises(Blocked, match="phase3_decision_scope"):
        record_verdict(*args, keys, d, signed(private, d))


def test_unrelated_exam_media_does_not_block_text_question(tmp_path):
    args, _, _ = sandbox(tmp_path / "mixed", mixed_media=True)
    assert args[3] and "synthetic-other-question.png" not in str(prepare_review(*args))


@pytest.mark.parametrize("answer_fields", [
    {"status": "researched_official"}, {"status": None},
    {"reviewer_needed": True}, {"scoring_excluded": True},
])
def test_nonowner_or_flagged_key_never_gets_single_review_shortcut(tmp_path, answer_fields):
    args, keys, private = sandbox(tmp_path / "candidate", answer_fields=answer_fields)
    task = prepare_review(*args)
    d = verdict(task)
    result = record_verdict(*args, keys, d, signed(private, d))
    assert result["status"] == "awaiting_independent_ai_pass"
    assert result["verified_option_ids"] == []


def test_verified_multiple_select_requires_two_choices_and_exact_positions(tmp_path):
    args, keys, private = sandbox(tmp_path / "two", multiple=True, choose_n=2, owner=(0, 2))
    task = prepare_review(*args)
    d = verdict(task, selected=(0, 2))
    other = verdict(task, "reviewer-b", selected=tuple(args[2]["answer"]["answer_key"]))
    record_verdict(*args, keys, other, signed(private, other))
    assert record_verdict(*args, keys, d, signed(private, d))["status"] == "verified"
    args, keys, private = sandbox(tmp_path / "one", multiple=True, choose_n=1)
    task = prepare_review(*args)
    d = verdict(task, selected=(0,))
    with pytest.raises(Blocked, match="phase3_selection_count"):
        record_verdict(*args, keys, d, signed(private, d))


def test_missing_and_reused_audit_cannot_verify(tmp_path):
    args, keys, private = sandbox(tmp_path / "job")
    task = prepare_review(*args)
    first = verdict(task)
    second = verdict(task, "reviewer-b")
    del second["audit"]
    with pytest.raises(Blocked, match="missing_ai_audit"):
        record_verdict(*args, keys, second, signed(private, second))
    record_verdict(*args, keys, first, signed(private, first))
    second["audit"] = first["audit"]
    assert record_verdict(*args, keys, second, signed(private, second))["status"] == "awaiting_independent_ai_pass"
