"""Private coordinator APIs: assignment, checked evidence, and independent scope review."""
from contextlib import contextmanager
import hmac
import secrets

from phase2_admit import SHA64, TOKEN, decode, matches, queue_open, require, sha
from phase2_answer_binding import bind_question
from phase2_check_proposal import check_evidence_packet, check_proposal
from phase2_translate_saved import canonical


@contextmanager
def transaction(queue):
    db = queue_open(queue)
    try:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS question_research_assignments
          (id TEXT PRIMARY KEY, worker TEXT NOT NULL, token_sha TEXT NOT NULL,
           proposal BLOB, reviewer TEXT, decision TEXT, rationale TEXT)""")
        db.execute("""CREATE TABLE IF NOT EXISTS question_research_bindings
          (id TEXT PRIMARY KEY, contract BLOB NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS question_research_decision_pins
          (id TEXT PRIMARY KEY, proposal_sha256 TEXT NOT NULL)""")
        db.execute("""CREATE TABLE IF NOT EXISTS question_research_returns
          (ticket TEXT PRIMARY KEY, origin TEXT NOT NULL, previous_job TEXT NOT NULL UNIQUE,
           next_job TEXT NOT NULL UNIQUE, task TEXT NOT NULL, body BLOB NOT NULL, baseline BLOB NOT NULL,
           UNIQUE(origin, task))""")
        db.execute("""CREATE TABLE IF NOT EXISTS question_research_active
          (origin TEXT PRIMARY KEY, ticket TEXT NOT NULL UNIQUE)""")
        yield db
        db.commit()
    finally:
        db.close()


def _identity(scope):
    require(isinstance(scope, tuple) and len(scope) == 6
            and all(matches(TOKEN, item) for item in scope), "invalid_worker_scope")
    require(scope[4] in ("domain_mapping", "answer_and_explanation"), "not_a_simulator_question_job")
    return sha(canonical(scope))


def _return_context(db, scope):
    origin = _identity(scope)
    row = db.execute("""SELECT active.ticket, r.next_job, r.body, r.baseline
        FROM question_research_active AS active
        LEFT JOIN question_research_returns AS r ON r.ticket=active.ticket AND r.origin=active.origin
        WHERE active.origin=?""", (origin,)).fetchone()
    if row is None:
        return origin, None, None
    ticket, job_id, body, baseline = row
    require(body and baseline and sha(body) == ticket
            and sha(canonical(["phase2-return-job-v1", origin, ticket])) == job_id,
            "research_return_readback_mismatch")
    report = decode(body)
    require(report.get("baseline_sha256") == sha(baseline), "research_return_readback_mismatch")
    return job_id, dict(ticket_sha256=ticket, **report), decode(baseline)


def _source_fingerprints(proposal, receipts):
    # Ignore worker-chosen receipt aliases, relation labels, and cosmetic locators.
    groups = [("question", proposal["question_evidence"])]
    groups.extend((row["option_id"], row) for row in proposal["option_evidence"])
    return {
        sha(canonical([subject, receipts[ref["receipt_id"]]["sha256"],
                       " ".join(ref["passage"].casefold().split())]))
        for subject, group in groups for ref in group["references"]
    }


def _job(db, scope):
    row = db.execute("""SELECT revision,state FROM research_jobs WHERE
        vendor=? AND exam=? AND version=? AND run_id=? AND kind=? AND item=?""", scope).fetchone()
    require(row, "job_not_admitted")
    return row


def _set(db, scope, state):
    db.execute("""UPDATE research_jobs SET state=? WHERE
        vendor=? AND exam=? AND version=? AND run_id=? AND kind=? AND item=?""", (state, *scope))


def _private_answer_field(node):
    if isinstance(node, dict):
        forbidden = {"answer", "answers", "ownerkey", "answerkey", "correctanswer",
                     "correctanswers", "iscorrect", "correct", "correctoptions", "explanation"}
        return any("".join(c for c in key.lower() if c.isalnum()) in forbidden
                   or _private_answer_field(value) for key, value in node.items())
    return isinstance(node, list) and any(_private_answer_field(item) for item in node)


def _package_pins(db, scope):
    table = db.execute("SELECT 1 FROM sqlite_master WHERE type='table' AND name='admission_receipt_pins'").fetchone()
    require(table, "signed_admission_missing")
    found = db.execute("""SELECT admissions.digest, receipt_sha256 FROM admissions
        JOIN admission_receipt_pins USING (vendor, exam, version, run_id) WHERE
        vendor=? AND exam=? AND version=? AND run_id=?""", scope[:4]).fetchone()
    require(found is not None, "signed_admission_missing")
    return found


def _check_current_binding(db, scope, revision, contract):
    handoff, receipt = _package_pins(db, scope)
    identity = contract["identity"]
    require((identity["revision"], identity["handoff_sha256"], identity["saved_receipt_sha256"])
            == (revision, handoff, receipt), "assignment_binding_stale")


def _read_binding(db, ident):
    found = db.execute("SELECT contract FROM question_research_bindings WHERE id=?",
                       (ident,)).fetchone()
    require(found is not None, "legacy_assignment_unbound")
    return decode(found[0])


def _check_question(scope, revision, trusted_question, trusted_media):
    require(isinstance(trusted_question, dict) and trusted_question.get("question_key") == scope[5]
            and sha(canonical({"question": trusted_question, "media": trusted_media})) == revision,
            "question_revision_mismatch")


def claim_job(queue, scope, worker, trusted_question, trusted_media):
    """Authenticated worker identity and source objects are controller supplied.

    Does not include the stored answer, owner key or explanation in the AI packet.
    Controller must first allow the media/content for the configured private model.
    No lease expiry or automatic worker replacement; ambiguous work stays allocated.
    """
    require(matches(TOKEN, worker), "invalid_worker_identity")
    with transaction(queue) as db:
        ident, return_ticket, _ = _return_context(db, scope)
        revision, state = _job(db, scope)
        require(state == "pending", "job_not_pending")
        pins = _package_pins(db, scope)
        _check_question(scope, revision, trusted_question, trusted_media)
        require("learner" in trusted_question and isinstance(trusted_question.get("type"), str),
                "question_payload_missing")
        require(not _private_answer_field(trusted_question["learner"]), "answer_field_inside_learner")
        contract = bind_question(scope, revision, *pins, trusted_question)
        token = secrets.token_hex(32)
        db.execute("INSERT INTO question_research_bindings(id,contract) VALUES (?,?)",
                   (ident, canonical(contract)))
        db.execute("INSERT INTO question_research_assignments(id,worker,token_sha) VALUES (?,?,?)",
                   (ident, worker, sha(token.encode("ascii"))))
        _set(db, scope, "in_progress")
        result = {"task": {"job_id": ident, **contract["identity"],
                         "output_contract": "evidence_only_v1",
                         "binding_sha256": contract["binding_sha256"],
                         "choices": contract["choices"], "choose_n": contract.get("choose_n"),
                         "type": trusted_question["type"], "learner": trusted_question["learner"]},
                "assignment_token": token}
        if return_ticket:
            result["return_ticket"] = return_ticket
        return result


def submit(queue, scope, worker, token, proposal, trusted_receipts, private_root, exact_hosts):
    """Store structurally checked sources and gaps; no Phase 2 answer decision."""
    with transaction(queue) as db:
        ident, return_ticket, baseline = _return_context(db, scope)
        revision, state = _job(db, scope)
        assigned = db.execute("SELECT worker,token_sha FROM question_research_assignments WHERE id=?",
                              (ident,)).fetchone()
        require(state == "in_progress" and assigned and matches(TOKEN, token)
                and assigned[0] == worker and hmac.compare_digest(assigned[1], sha(token.encode("ascii"))),
                "not_current_worker")
        contract = _read_binding(db, ident)
        _check_current_binding(db, scope, revision, contract)
        job = dict(job_id=ident, **contract["identity"],
                   binding_sha256=contract["binding_sha256"])
        result = check_proposal(proposal, job, trusted_receipts, private_root, exact_hosts,
                                contract=contract)
        groups = [proposal["question_evidence"], *proposal["option_evidence"]]
        no_new = "no_new_official_evidence"
        evidence_retry = bool(return_ticket and return_ticket["route"] == "phase2_research")
        if any(no_new in group["gaps"] for group in groups):
            # An honest unsuccessful search still needs independent scope review
            # and signed Phase 3 adjudication. It can never verify an answer.
            require(evidence_retry and all(not group["references"] and no_new in group["gaps"]
                                           for group in groups),
                    "research_return_invalid_no_new_evidence")
        elif evidence_retry:
            require(_source_fingerprints(proposal, trusted_receipts) - set(baseline),
                    "research_return_no_new_source_evidence")
        encoded = canonical(proposal)
        db.execute("UPDATE question_research_assignments SET proposal=? WHERE id=?", (encoded, ident))
        _set(db, scope, "awaiting_independent_review")
        return {**result, "proposal_sha256": sha(encoded)}


def review(queue, scope, reviewer, decision, rationale, *, proposal_sha256):
    """Independent evidence-scope review, not a Phase 3 correctness decision."""
    require(matches(TOKEN, reviewer) and decision in ("verified_scope", "rejected", "blocked")
            and isinstance(rationale, str) and 0 < len(rationale.strip()) <= 4000,
            "invalid_reviewer_decision")
    with transaction(queue) as db:
        ident, _, _ = _return_context(db, scope)
        revision, state = _job(db, scope)
        assigned = db.execute("SELECT worker,proposal FROM question_research_assignments WHERE id=?",
                              (ident,)).fetchone()
        require(state == "awaiting_independent_review" and assigned and assigned[1]
                and reviewer != assigned[0], "independent_review_required")
        contract = _read_binding(db, ident)
        _check_current_binding(db, scope, revision, contract)
        require(matches(SHA64, proposal_sha256) and
                hmac.compare_digest(proposal_sha256, sha(assigned[1])), "reviewed_proposal_changed")
        check_evidence_packet(decode(assigned[1]), dict(job_id=ident, **contract["identity"],
                              binding_sha256=contract["binding_sha256"]), contract)
        db.execute("INSERT INTO question_research_decision_pins(id,proposal_sha256) VALUES (?,?)",
                   (ident, proposal_sha256))
        db.execute("""UPDATE question_research_assignments
                    SET reviewer=?,decision=?,rationale=? WHERE id=?""",
                   (reviewer, decision, rationale, ident))
        _set(db, scope, decision)
        return {"status": decision, "publication": False}



def read_reviewed_evidence(queue, scope, trusted_question, trusted_media):
    """Return the pinned private evidence packet for Phase 3, not an answer."""
    with transaction(queue) as db:
        packet, *_ = _reviewed_evidence_snapshot(db, scope, trusted_question, trusted_media)
        return packet


def _reviewed_evidence_snapshot(db, scope, trusted_question, trusted_media):
    """Trusted coordinator only; expose provenance atomically, not to the worker."""
    ident, _, _ = _return_context(db, scope)
    revision, state = _job(db, scope)
    assigned = db.execute("""SELECT worker,proposal,reviewer,decision
                              FROM question_research_assignments WHERE id=?""",
                          (ident,)).fetchone()
    require(state == "verified_scope" and assigned and assigned[1]
            and assigned[2] and assigned[2] != assigned[0] and assigned[3] == "verified_scope",
            "evidence_not_independently_reviewed")
    _check_question(scope, revision, trusted_question, trusted_media)
    contract = bind_question(scope, revision, *_package_pins(db, scope), trusted_question)
    require(contract == _read_binding(db, ident), "assignment_binding_stale")
    reviewed = db.execute("SELECT proposal_sha256 FROM question_research_decision_pins WHERE id=?",
                          (ident,)).fetchone()
    require(reviewed is not None and sha(assigned[1]) == reviewed[0], "reviewed_proposal_changed")
    proposal = decode(assigned[1])
    check_evidence_packet(proposal, dict(job_id=ident, **contract["identity"],
                          binding_sha256=contract["binding_sha256"]), contract)
    result = {"identity": contract["identity"], "binding_sha256": contract["binding_sha256"],
            "proposal_sha256": reviewed[0], "evidence": proposal, "publication": False}
    return result, contract, assigned[0], assigned[2]


def read_reviewed_answer(*args, **kwargs):
    """Fail closed for legacy callers; Phase 2 can only return evidence."""
    require(False, "phase2_answer_readback_disabled")
