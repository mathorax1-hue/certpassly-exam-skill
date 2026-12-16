"""Exercise the private return loop end to end without any real data in CI."""
from concurrent.futures import ThreadPoolExecutor
from copy import deepcopy
import sqlite3

import pytest

from test_phase3_verifier import sandbox, signed, verdict
from test_phase2_translate_saved import files
from phase2_admit import Blocked, admit, decode, sha
from phase2_translate_saved import canonical, translate
from phase2_worker import claim_job, review, submit
from phase3_return import link_repaired_handoff, return_question
from phase3_verifier import prepare_review, prepare_writer_handoff, record_verdict


def signed_hold(args, keys, private, outcome="needs_evidence"):
    task = prepare_review(*args)
    d = verdict(task, outcome=outcome, selected=())
    record_verdict(*args, keys, d, signed(private, d))
    pin = dict(expected_task_sha256=d["task_sha256"], expected_decision_sha256=sha(canonical(d)))
    return d, pin


def new_proposal(assignment, rid="source", passage=None):
    work = assignment["task"]
    given = {k: work[k] for k in (
        "job_id", "vendor", "exam", "version", "run_id", "kind", "item", "revision",
        "handoff_sha256", "saved_receipt_sha256", "binding_sha256")}
    ref = dict(receipt_id=rid, passage=passage or "Official synthetic context and a fixture rule for Alpha and Beta.",
               locator="Paragraph 1", relation="context")
    evidence = {"references": [ref], "gaps": []}
    return dict(**given, status="proposed", question_evidence=evidence,
                option_evidence=[dict(option_id=c["option_id"], option_sha256=c["option_sha256"], **evidence)
                                 for c in work["choices"]])


def save(args, assignment, proposal):
    queue, scope, _, _, receipts, root, hosts = args
    return submit(queue, scope, "worker-2", assignment["assignment_token"], proposal, receipts, root, hosts)


def approve(args, proposal_receipt):
    return review(*args[:2], "scope-reviewer", "verified_scope", "Correct synthetic scope.",
                  proposal_sha256=proposal_receipt["proposal_sha256"])


def test_research_return_history_new_evidence_stale_signature_and_writer(tmp_path):
    args, keys, private = sandbox(tmp_path / "job", gap=True)
    d, pin = signed_hold(args, keys, private)
    with pytest.raises(Blocked, match="phase4_requires_verified_phase3"):
        prepare_writer_handoff(*args, keys)
    with ThreadPoolExecutor(max_workers=2) as pool:
        one, two = pool.map(lambda _: return_question(*args, keys, **pin), range(2))
    assert one == two and one["status"] == "research_requeued" and len(one["option_findings"]) == 2
    with pytest.raises(Blocked, match="evidence_not_independently_reviewed"):
        prepare_review(*args)
    queue, scope, question, media, receipts, root, _ = args
    assignment = claim_job(queue, scope, "worker-2", question, media)
    assert assignment["return_ticket"] == one and assignment["task"]["revision"] == one["identity"]["revision"]
    bare = new_proposal(assignment)
    with pytest.raises(Blocked, match="research_return_no_new_source_evidence"):
        save(args, assignment, bare)
    receipts["alias"] = dict(receipts["source"])
    with pytest.raises(Blocked, match="research_return_no_new_source_evidence"):
        save(args, assignment, new_proposal(assignment, "alias"))
    extra = b"A different official fixture supports the exact scenario."
    (root / "extra.txt").write_bytes(extra)
    receipts["extra"] = receipts["source"] | dict(private_path="extra.txt", sha256=sha(extra), size=len(extra))
    proposed = save(args, assignment, new_proposal(assignment, "extra", extra.decode()))
    approve(args, proposed)
    new_task = prepare_review(*args)
    assert new_task["task_sha256"] != pin["expected_task_sha256"]
    with pytest.raises(Blocked, match="phase3_decision_scope"):
        record_verdict(*args, keys, d, signed(private, d))
    updated = verdict(new_task)
    assert record_verdict(*args, keys, updated, signed(private, updated))["status"] == "verified"
    writer = prepare_writer_handoff(*args, keys)
    assert writer["return_ticket_sha256"] == one["ticket_sha256"]
    assert writer["promotion"] is writer["publish"] is False
    assert b'"answer_key"' not in canonical(writer)
    assert question["answer"]["answer_key"] == [0]
    assert return_question(*args, keys, **pin) == one
    with sqlite3.connect(queue) as db:
        assert db.execute("SELECT COUNT(*) FROM phase3_decisions").fetchone() == (2,)
        assert db.execute("SELECT COUNT(*) FROM question_research_assignments").fetchone() == (2,)
        assert db.execute("SELECT state FROM research_jobs WHERE kind='domain_mapping'").fetchone() == ("pending",)


def test_non_hold_and_wrong_pins_do_not_enqueue(tmp_path):
    args, keys, private = sandbox(tmp_path / "job")
    task = prepare_review(*args)
    v = verdict(task)
    record_verdict(*args, keys, v, signed(private, v))
    with pytest.raises(Blocked, match="not_a_unanimous_hold"):
        return_question(*args, keys, expected_task_sha256=task["task_sha256"],
                        expected_decision_sha256=sha(canonical(v)))
    with pytest.raises(Blocked, match="stale_task"):
        return_question(*args, keys, expected_task_sha256="0"*64,
                        expected_decision_sha256=sha(canonical(v)))


def repaired_fixture(args, question, *, run_id="2"):
    queue, scope, _, _, _, root, _ = args
    capture, expected, _ = files()
    expected["run_id"] = run_id
    site = "DEMO-X.site-format.v2.json"
    capture[site] = canonical({"questions": [question]})
    receipt = decode(capture["receipt.json"])
    receipt["run_id"] = run_id
    receipt["files"][site] = sha(capture[site])
    capture["receipt.json"] = canonical(receipt)
    bundle, digest = translate(capture, expected, sha(capture["receipt.json"]))
    directory = root / ("revision-" + run_id)
    directory.mkdir()
    for path, data in bundle.items():
        (directory / path).write_bytes(data)
    admit(directory, digest, queue, question_ids=["Q1"])
    return (queue, (*scope[:3], run_id, *scope[4:]), question, *args[3:]), directory


def test_input_repair_links_separately_admitted_revision_requires_two_reviews(tmp_path):
    args, keys, private = sandbox(tmp_path / "job", multiple=True, owner=(0, 1))
    _, pin = signed_hold(args, keys, private)
    ticket = return_question(*args, keys, **pin)
    assert ticket["status"] == "awaiting_builder_repair"
    with pytest.raises(Blocked, match="job_not_pending"):
        claim_job(*args[:2], "worker-2", *args[2:4])
    replacement = deepcopy(args[2])
    replacement["learner"]["interaction"] = {"choose_n": 2}
    new_args, new_bundle = repaired_fixture(args, replacement)
    old_bundle = args[5]
    proof = dict(source_sha256=decode((old_bundle / "handoff.json").read_bytes())["source_sha256"],
                 evidence_sha256=sha(b"Manual review fixture source page"),
                 page=3, reviewer="technical-scope", reason="Confirmed explicit count on synthetic page.")
    params = (*args[:4], old_bundle, *new_args[1:4], new_bundle)
    with pytest.raises(Blocked, match="repair_source_binding_mismatch"):
        link_repaired_handoff(*params, ticket_sha256=ticket["ticket_sha256"],
                             reviewed_source=proof | {"source_sha256": "9"*64},
                             source_evidence=b"Manual review fixture source page")
    with pytest.raises(Blocked, match="repair_source_proof_bytes"):
        link_repaired_handoff(*params, ticket_sha256=ticket["ticket_sha256"],
                             reviewed_source=proof, source_evidence=b"changed page fixture")
    linked = link_repaired_handoff(*params, ticket_sha256=ticket["ticket_sha256"], reviewed_source=proof,
                                  source_evidence=b"Manual review fixture source page")
    assert link_repaired_handoff(*params, ticket_sha256=ticket["ticket_sha256"], reviewed_source=proof,
                                source_evidence=b"Manual review fixture source page") == linked
    assert linked["prior_ticket_sha256"] == ticket["ticket_sha256"]
    another = claim_job(*new_args[:2], "worker-2", *new_args[2:4])
    assert another["return_ticket"] == linked
    approve(new_args, save(new_args, another, new_proposal(another)))
    task = prepare_review(*new_args)
    assert task["repaired_revision"] and task["choose_n"] == 2
    for actor, status in (("reviewer-a", "awaiting_second_review"), ("reviewer-b", "verified")):
        d = verdict(task, actor, selected=(0, 1))
        assert record_verdict(*new_args, keys, d, signed(private, d))["status"] == status
    assert prepare_writer_handoff(*new_args, keys)["return_ticket_sha256"] == linked["ticket_sha256"]
    with pytest.raises(Blocked, match="phase4_requires_verified_phase3"):
        prepare_writer_handoff(*args, keys)


@pytest.mark.parametrize("mutation,error", [
    ("key", "repair_would_change_original_answer_or_flags"),
    ("swap", "repair_would_change_choice_positions"),
])
def test_repair_rejects_silent_key_changes_and_choice_swaps(tmp_path, mutation, error):
    args, keys, private = sandbox(tmp_path / "job")
    _, pin = signed_hold(args, keys, private, "blocked_input")
    ticket = return_question(*args, keys, **pin)
    replacement = deepcopy(args[2])
    replacement["learner"]["stem"] = "New synthetic wording"
    if mutation == "key":
        replacement["answer"]["answer_key"] = [1]
    else:
        replacement["learner"]["choices"].reverse()
    new_args, new_bundle = repaired_fixture(args, replacement)
    proof = dict(source_sha256=decode((args[5] / "handoff.json").read_bytes())["source_sha256"],
                 evidence_sha256=sha(b"page fixture"), page=1, reviewer="technical-reviewer", reason="Synthetic page")
    with pytest.raises(Blocked, match=error):
        link_repaired_handoff(*args[:4], args[5], *new_args[1:4], new_bundle,
                             ticket_sha256=ticket["ticket_sha256"], reviewed_source=proof,
                             source_evidence=b"page fixture")


def begin_evidence_retry(args, keys, private):
    from phase3_return import route_signed_review

    assert route_signed_review(*args, keys)["status"] == "pending"
    signed_hold(args, keys, private)
    first = route_signed_review(*args, keys)
    assert first["status"] == "research_requeued"
    queue, scope, question, media, *_ = args
    assignment = claim_job(queue, scope, "worker-2", question, media)
    return first, assignment


@pytest.mark.parametrize("found_new", [True, False])
def test_second_rejection_completes_private_draft_without_third_assignment(tmp_path, found_new):
    from phase3_return import route_signed_review
    from phase3_verifier import read_verdict

    args, keys, private = sandbox(tmp_path / "job", gap=True)
    first, assignment = begin_evidence_retry(args, keys, private)
    queue, scope, question, media, receipts, root, _ = args
    if found_new:
        extra = b"Official synthetic rule, new but incomplete."
        (root / "new.txt").write_bytes(extra)
        receipts["new"] = receipts["source"] | dict(private_path="new.txt", sha256=sha(extra), size=len(extra))
        proposal = new_proposal(assignment, "new", extra.decode())
    else:
        proposal = new_proposal(assignment)
        with pytest.raises(Blocked, match="research_return_no_new_source_evidence"):
            save(args, assignment, proposal)
        proposal["question_evidence"]["gaps"] = ["no_new_official_evidence"]
        with pytest.raises(Blocked, match="research_return_invalid_no_new_evidence"):
            save(args, assignment, proposal)
        for row in [proposal["question_evidence"], *proposal["option_evidence"]]:
            row.update(references=[], gaps=["no_new_official_evidence"])
    saved = save(args, assignment, proposal)
    with pytest.raises(Blocked, match="evidence_not_independently_reviewed"):
        route_signed_review(*args, keys)
    approve(args, saved)
    task = prepare_review(*args)
    assert task["task_sha256"] != first["task_sha256"]
    decision = verdict(task, outcome="needs_evidence", selected=())
    if found_new:
        decision["assessments"][0]["assessment"] = "ruled_out"
    record_verdict(*args, keys, decision, signed(private, decision))
    with ThreadPoolExecutor(max_workers=2) as pool:
        one, two = pool.map(lambda _: route_signed_review(*args, keys), range(2))
    assert one == two and one["status"] == "private_unverified_draft"
    assert one["prior_ticket_sha256"] == first["ticket_sha256"]
    assert one["research_retries_used"] == 1 and one["scoring_excluded"] and one["private_only"]
    assert one["writer_eligible"] is one["answer_verified"] is one["publish"] is one["promotion"] is False
    assert one["confidence"]["level"] == ("partial" if found_new else "low")
    assert one["confidence"]["corroborated_options"] == (1 if found_new else 0)
    assert not {"approved_option_ids", "answer_key", "selected_options"} & one.keys()
    assert read_verdict(*args, keys)["status"] == "needs_evidence"
    assert question["answer"]["answer_key"] == [0]
    with pytest.raises(Blocked, match="phase4_requires_verified_phase3"):
        prepare_writer_handoff(*args, keys)
    with pytest.raises(Blocked, match="job_not_pending"):
        claim_job(queue, scope, "worker-3", question, media)
    with sqlite3.connect(queue) as db:
        assert db.execute("SELECT COUNT(*) FROM question_research_assignments").fetchone() == (2,)
        assert db.execute("SELECT COUNT(*) FROM question_research_returns").fetchone() == (2,)
        assert db.execute("SELECT ticket FROM question_research_active").fetchone() == (first["ticket_sha256"],)


def test_second_rejection_source_defect_still_routes_to_builder(tmp_path):
    from phase3_return import route_signed_review

    args, keys, private = sandbox(tmp_path / "job", gap=True)
    _, assignment = begin_evidence_retry(args, keys, private)
    _, _, _, _, receipts, root, _ = args
    extra = b"New synthetic evidence, but the learner input is broken."
    (root / "fault.txt").write_bytes(extra)
    receipts["fault"] = receipts["source"] | dict(private_path="fault.txt", sha256=sha(extra), size=len(extra))
    approve(args, save(args, assignment, new_proposal(assignment, "fault", extra.decode())))
    signed_hold(args, keys, private, "blocked_input")
    out = route_signed_review(*args, keys)
    assert out["status"] == "awaiting_builder_repair" and "confidence" not in out
