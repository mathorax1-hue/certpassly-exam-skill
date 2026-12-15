"""Private coordinator APIs: assignment, checked proposal, and independent decision."""
from contextlib import contextmanager
import hmac
import secrets

from phase2_admit import TOKEN, matches, queue_open, require, sha
from phase2_check_proposal import check_proposal
from phase2_translate_saved import canonical


@contextmanager
def transaction(queue):
    db = queue_open(queue)
    try:
        db.execute("BEGIN IMMEDIATE")
        db.execute("""CREATE TABLE IF NOT EXISTS question_research_assignments
          (id TEXT PRIMARY KEY, worker TEXT NOT NULL, token_sha TEXT NOT NULL,
           proposal BLOB, reviewer TEXT, decision TEXT, rationale TEXT)""")
        yield db
        db.commit()
    finally:
        db.close()


def _identity(scope):
    require(isinstance(scope, tuple) and len(scope) == 6
            and all(matches(TOKEN, item) for item in scope), "invalid_worker_scope")
    require(scope[4] in ("domain_mapping", "answer_and_explanation"), "not_a_simulator_question_job")
    return sha(canonical(scope))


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


def claim_job(queue, scope, worker, trusted_question, trusted_media):
    """Authenticated worker identity and source objects are controller supplied.

    Does not include the stored answer, owner key or explanation in the AI packet.
    Controller must first allow the media/content for the configured private model.
    No lease expiry or automatic worker replacement; ambiguous work stays allocated.
    """
    require(matches(TOKEN, worker), "invalid_worker_identity")
    ident = _identity(scope)
    with transaction(queue) as db:
        revision, state = _job(db, scope)
        require(state == "pending", "job_not_pending")
        require(isinstance(trusted_question, dict) and trusted_question.get("question_key") == scope[5]
                and sha(canonical({"question": trusted_question, "media": trusted_media})) == revision,
                "question_revision_mismatch")
        require("learner" in trusted_question and isinstance(trusted_question.get("type"), str),
                "question_payload_missing")
        require(not _private_answer_field(trusted_question["learner"]), "answer_field_inside_learner")
        token = secrets.token_hex(32)
        db.execute("INSERT INTO question_research_assignments(id,worker,token_sha) VALUES (?,?,?)",
                   (ident, worker, sha(token.encode("ascii"))))
        _set(db, scope, "in_progress")
        return {"task": {"job_id": ident, "exam": scope[1], "version": scope[2], "item": scope[5],
                         "revision": revision, "kind": scope[4], "type": trusted_question["type"],
                         "learner": trusted_question["learner"]},
                "assignment_token": token}


def submit(queue, scope, worker, token, proposal, trusted_receipts, private_root, exact_hosts):
    """Store a structurally checked candidate privately without applying it to an answer."""
    ident = _identity(scope)
    with transaction(queue) as db:
        revision, state = _job(db, scope)
        assigned = db.execute("SELECT worker,token_sha FROM question_research_assignments WHERE id=?",
                              (ident,)).fetchone()
        require(state == "in_progress" and assigned and matches(TOKEN, token)
                and assigned[0] == worker and hmac.compare_digest(assigned[1], sha(token.encode("ascii"))),
                "not_current_worker")
        job = dict(job_id=ident, exam=scope[1], version=scope[2], item=scope[5], revision=revision)
        result = check_proposal(proposal, job, trusted_receipts, private_root, exact_hosts)
        db.execute("UPDATE question_research_assignments SET proposal=? WHERE id=?",
                   (canonical(proposal), ident))
        _set(db, scope, "awaiting_independent_review")
        return result


def review(queue, scope, reviewer, decision, rationale):
    """Controller supplies authenticated reviewer principal; no release authority here."""
    require(matches(TOKEN, reviewer) and decision in ("verified_scope", "rejected", "blocked")
            and isinstance(rationale, str) and 0 < len(rationale.strip()) <= 4000,
            "invalid_reviewer_decision")
    ident = _identity(scope)
    with transaction(queue) as db:
        _, state = _job(db, scope)
        assigned = db.execute("SELECT worker,proposal FROM question_research_assignments WHERE id=?",
                              (ident,)).fetchone()
        require(state == "awaiting_independent_review" and assigned and assigned[1]
                and reviewer != assigned[0], "independent_review_required")
        db.execute("""UPDATE question_research_assignments
                    SET reviewer=?,decision=?,rationale=? WHERE id=?""",
                   (reviewer, decision, rationale, ident))
        _set(db, scope, decision)
        return {"status": decision, "publication": False}
