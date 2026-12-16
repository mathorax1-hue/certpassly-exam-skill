"""Private, bounded Phase 3 -> builder / Phase 2 return controller.

Call only from an authenticated private coordinator. No network, signing, score
change, source modification or promotion. A return is not a verdict.
"""
from phase2_admit import SHA64, TOKEN, decode, fields, matches, require, sha, validate
from phase2_translate_saved import canonical
from phase2_worker import (
    _check_question, _identity, _job, _package_pins, _return_context, _set,
    _source_fingerprints, transaction,
)
from phase3_verifier import _result, _reviewed_decisions, _table, _task


def _evidence_confidence(task, records):
    """Describe signed corroboration, never estimate answer correctness."""
    assessments = {}
    for decision, _, _ in records:
        for row in decision["assessments"]:
            assessments.setdefault(row["option_id"], []).append(row)
    covered = sum(
        len(rows) == len(records) and
        all(row["assessment"] != "uncertain" and row["references"] for row in rows) and
        len({row["assessment"] for row in rows}) == 1
        for rows in assessments.values()
    )
    return dict(level="partial" if covered else "low",
                basis="agreement_on_cited_option_assessments_not_answer_correctness",
                corroborated_options=covered, total_options=len(task["choices"]))


def return_question(queue, scope, question, media, receipts, root, hosts, reviewer_keys,
                    *, expected_task_sha256, expected_decision_sha256):
    """Pin the exact current signed hold, route it, and atomically requeue evidence gaps.

    One automatic evidence retry is allowed per unchanged revision. Another
    unanimous evidence hold archives a private draft without requeueing.
    Input repairs are recorded for the builder only. A corrected question must
    enter under a fresh, trusted saved handoff and keep its stable source ID.
    """
    require(matches(SHA64, expected_task_sha256) and matches(SHA64, expected_decision_sha256),
            "research_return_invalid_pins")
    with transaction(queue) as db:
        origin = _identity(scope)
        old = db.execute("""SELECT body,ticket,baseline FROM question_research_returns
            WHERE origin=? AND task=?""",
                         (origin, expected_task_sha256)).fetchone()
        if old:
            body, ticket, baseline = old
            require(sha(body) == ticket, "research_return_readback_mismatch")
            prior = decode(body)
            require(prior["baseline_sha256"] == sha(baseline),
                    "research_return_readback_mismatch")
            _check_question(scope, prior["identity"]["revision"], question, media)
            require(expected_decision_sha256 == prior["decision_sha256"],
                    "research_return_stale_decision")
            return dict(ticket_sha256=ticket, **prior)
        task, excluded = _task(db, scope, question, media, receipts, root, hosts)
        require(task["task_sha256"] == expected_task_sha256, "research_return_stale_task")
        _table(db)
        records = _reviewed_decisions(db, task, excluded, reviewer_keys)
        result = _result(task, question, records)
        require(result["status"] in ("needs_evidence", "blocked_input", "ambiguous_or_conflicting"),
                "research_return_not_a_unanimous_hold")
        record = next((d for d, digest, _ in records if digest == expected_decision_sha256), None)
        require(record is not None, "research_return_stale_decision")
        previous, parent, seen = _return_context(db, scope)
        baseline = canonical(sorted(set(seen or ()) | _source_fingerprints({
            "question_evidence": task["question_evidence"], "option_evidence": task["option_evidence"],
        }, receipts)))
        repair = result["status"] == "blocked_input" or task["choose_n"] is None
        exhausted = not repair and parent and parent["route"] == "phase2_research"
        if repair:
            route, status = "builder_repair", "awaiting_builder_repair"
            next_check = ("Verify source page and exact PDF hash; preserve source and key; admit a "
                          "separately saved and verified revision.")
        elif exhausted:
            route, status = "private_confidence_review", "private_unverified_draft"
            next_check = ("No automatic retry. Review the recorded evidence and gaps before a "
                          "separately authorized, verified revision or review.")
        else:
            route, status = "phase2_research", "research_requeued"
            next_check = "Collect additional official evidence for this revision and obtain fresh scope review."
        ticket = {
            "schema": 1, "identity": task["identity"], "task_sha256": expected_task_sha256,
            "decision_sha256": expected_decision_sha256,
            "decision_proof": result["reviews"], "route": route,
            "prior_ticket_sha256": parent["ticket_sha256"] if parent else None,
            "reasons": [d["rationale"] for d, _, _ in records],
            "options": sorted({row["option_id"] for d, _, _ in records for row in d["assessments"]
                               if row["assessment"] == "uncertain"}),
            "option_findings": [
                dict(option_id=row["option_id"], option_sha256=row["option_sha256"],
                     reason=row["rationale"], reference_sha256=row["references"])
                for d, _, _ in records for row in d["assessments"] if row["assessment"] == "uncertain"
            ],
            "source_pins": task["sources"], "baseline_sha256": sha(baseline),
            "status": status, "next_check": next_check,
            "promotion": False,
        }
        if exhausted:
            ticket.update(
                research_retries_used=1, confidence=_evidence_confidence(task, records),
                verification_status=result["status"], answer_verified=False,
                private_only=True, scoring_excluded=True, writer_eligible=False, publish=False,
                research_gaps=dict(question=task["question_evidence"]["gaps"],
                                   options=[dict(option_id=o["option_id"], gaps=o["gaps"])
                                            for o in task["option_evidence"] if o["gaps"]]),
            )
        body = canonical(ticket)
        digest = sha(body)
        next_job = sha(canonical(["phase2-return-job-v1", origin, digest]))
        db.execute("INSERT INTO question_research_returns VALUES (?,?,?,?,?,?,?)",
                   (digest, origin, previous, next_job, expected_task_sha256, body, baseline))
        if route == "phase2_research":
            db.execute("""INSERT INTO question_research_active VALUES (?,?)
                          ON CONFLICT(origin) DO UPDATE SET ticket=excluded.ticket""", (origin, digest))
            _set(db, scope, "pending")
        return dict(ticket_sha256=digest, **ticket)


def route_signed_review(queue, scope, question, media, receipts, root, hosts, reviewer_keys):
    """Private controller entry point after a Phase 3 review; never approve or dispatch."""
    from phase3_verifier import read_verdict

    args = (queue, scope, question, media, receipts, root, hosts, reviewer_keys)
    state = read_verdict(*args)
    if state["status"] not in ("needs_evidence", "blocked_input", "ambiguous_or_conflicting"):
        return state
    return return_question(*args, expected_task_sha256=state["task_sha256"],
                           expected_decision_sha256=state["decision_sha256"][0])


def link_repaired_handoff(queue, old_scope, old_question, old_media, old_bundle,
                          new_scope, new_question, new_media, new_bundle, *,
                          ticket_sha256, reviewed_source, source_evidence):
    """Link a separately admitted correction to a blocked old revision before claiming.

    reviewed_source is supplied by the authenticated technical reviewer/controller,
    not a worker or PDF. It identifies the independently reviewed private page
    evidence artifact. This checks the binding, not the truth of the page reading.
    """
    fields(reviewed_source, "source_sha256 page evidence_sha256 reviewer reason",
           "repair_source_proof_shape")
    require(matches(SHA64, reviewed_source["source_sha256"])
            and matches(SHA64, reviewed_source["evidence_sha256"])
            and type(reviewed_source["page"]) is int and reviewed_source["page"] > 0
            and matches(TOKEN, reviewed_source["reviewer"])
            and isinstance(reviewed_source["reason"], str)
            and 0 < len(reviewed_source["reason"].strip()) <= 2000,
            "repair_source_proof_shape")
    require(type(source_evidence) is bytes and 0 < len(source_evidence) <= 16 * 1024 * 1024
            and sha(source_evidence) == reviewed_source["evidence_sha256"], "repair_source_proof_bytes")
    old_origin, new_origin = _identity(old_scope), _identity(new_scope)
    require(old_scope[:3] == new_scope[:3] and old_scope[4:] == new_scope[4:]
            and old_scope[3] != new_scope[3] and old_scope[4] == "answer_and_explanation",
            "repair_scope_mismatch")
    require(matches(SHA64, ticket_sha256), "repair_ticket_missing")
    with transaction(queue) as db:
        row = db.execute("SELECT body,baseline FROM question_research_returns WHERE ticket=? AND origin=?",
                         (ticket_sha256, old_origin)).fetchone()
        require(row and sha(row[0]) == ticket_sha256, "repair_ticket_missing")
        prior = decode(row[0])
        require(prior["route"] == "builder_repair" and prior["baseline_sha256"] == sha(row[1]),
                "repair_ticket_kind")
        old_job, old_state = _job(db, old_scope)
        new_job, new_state = _job(db, new_scope)
        require(old_state == "verified_scope" and old_job == prior["identity"]["revision"]
                and new_job != old_job, "repair_requires_new_revision")
        require(sha(canonical({"question": old_question.get("learner"), "media": old_media}))
                != sha(canonical({"question": new_question.get("learner"), "media": new_media})),
                "repair_requires_new_learner_input")
        for scope, question, media, revision, bundle in (
                (old_scope, old_question, old_media, old_job, old_bundle),
                (new_scope, new_question, new_media, new_job, new_bundle)):
            digest, receipt = _package_pins(db, scope)
            _check_question(scope, revision, question, media)
            manifest, drafts = validate(bundle, digest)
            require(tuple(manifest[k] for k in ("vendor", "exam", "version", "run_id")) == scope[:4]
                    and manifest["source_sha256"] == reviewed_source["source_sha256"]
                    and manifest.get("saved_receipt_sha256") == receipt
                    and drafts.get(scope[5]) == revision, "repair_source_binding_mismatch")
        require(all(old_question.get(k) == new_question.get(k)
                    for k in set(old_question) | set(new_question)
                    if k != "learner"),
                "repair_would_change_original_answer_or_flags")
        old_choices, new_choices = (q.get("learner", {}).get("choices")
                                    for q in (old_question, new_question))
        if type(old_choices) is list and type(new_choices) is list:
            require(len(old_choices) == len(new_choices), "repair_would_change_choice_positions")
            require(all(before == after or before not in new_choices
                        for before, after in zip(old_choices, new_choices)),
                    "repair_would_change_choice_positions")
        prior_link = db.execute("SELECT 1 FROM question_research_returns WHERE previous_job=?",
                                ("repair:" + ticket_sha256,)).fetchone()
        _, active, _ = _return_context(db, new_scope)
        body = canonical(dict(schema=1, route="repaired_revision", prior_ticket_sha256=ticket_sha256,
                              previous_identity=prior["identity"], revision=new_job,
                              reasons=prior["reasons"], prior_option_findings=prior["option_findings"],
                              source_proof=reviewed_source, status="repair_research_linked",
                              baseline_sha256=sha(row[1]), promotion=False))
        linked = sha(body)
        if active and active["ticket_sha256"] == linked:
            return active
        require(not prior_link and new_state == "pending" and active is None,
                "repair_replacement_already_linked_or_started")
        job_id = sha(canonical(["phase2-return-job-v1", new_origin, linked]))
        db.execute("INSERT INTO question_research_returns VALUES (?,?,?,?,?,?,?)",
                   (linked, new_origin, "repair:" + ticket_sha256, job_id, ticket_sha256, body, row[1]))
        db.execute("INSERT INTO question_research_active VALUES (?,?)", (new_origin, linked))
        return dict(ticket_sha256=linked, **decode(body))
