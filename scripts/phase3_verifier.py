"""Private Phase 3 coordinator for text-choice questions; no dispatch or promotion."""
from datetime import datetime, timezone
from pathlib import Path
import subprocess
from tempfile import TemporaryDirectory

from phase2_admit import SHA64, TOKEN, fields, matches, require, sha, decode
from phase2_check_proposal import check_proposal
from phase2_translate_saved import canonical
from phase2_worker import (
    _private_answer_field, _reviewed_evidence_snapshot, _return_context, transaction,
)

DOMAIN = b"certpassly-phase3-verdict-v1\0"
ED25519_DER = bytes.fromhex("302a300506032b6570032100")
OUTCOMES = frozenset({"verified", "needs_evidence", "ambiguous_or_conflicting", "blocked_input"})
RESULTS = frozenset({"supported", "ruled_out", "uncertain"})


def verification_message(decision):
    body = canonical(decision)
    require(len(body) <= 256 * 1024, "phase3_decision_too_large")
    return DOMAIN + body


def _authenticated(reviewer, decision, signature, reviewer_keys):
    """Configured registry maps canonical independent principals to pinned public keys."""
    require(matches(TOKEN, reviewer) and type(signature) is bytes and len(signature) == 64
            and isinstance(reviewer_keys, dict) and reviewer in reviewer_keys,
            "phase3_unauthenticated_reviewer")
    key = reviewer_keys[reviewer]
    require(type(key) is bytes and len(key) == 44 and key.startswith(ED25519_DER)
            and sum(v == key for v in reviewer_keys.values()) == 1,
            "phase3_invalid_reviewer_key")
    try:
        with TemporaryDirectory(prefix="certpassly-verify-") as tmp:
            root = Path(tmp)
            for name, data in (("key.der", key), ("verdict.bin", verification_message(decision)),
                               ("signature", signature)):
                (root / name).write_bytes(data)
            result = subprocess.run(
                ["/usr/bin/openssl", "pkeyutl", "-verify", "-pubin", "-keyform", "DER",
                 "-inkey", str(root / "key.der"), "-rawin", "-in", str(root / "verdict.bin"),
                 "-sigfile", str(root / "signature")],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                env={"PATH": "/usr/bin:/bin", "LANG": "C"}, timeout=8, check=False,
            )
    except (OSError, subprocess.SubprocessError):
        require(False, "phase3_signature_check_unavailable")
    require(result.returncode == 0, "phase3_bad_signature")


def _table(db):
    db.execute("""CREATE TABLE IF NOT EXISTS phase3_decisions (
      task TEXT NOT NULL, reviewer TEXT NOT NULL, body BLOB NOT NULL,
      signature BLOB NOT NULL, recorded_at TEXT NOT NULL,
      PRIMARY KEY(task,reviewer))""")


def _has_media(value):
    if isinstance(value, dict):
        media_kinds = ("image", "audio", "video", "media", "svg", "figure", "diagram")
        return (value.get("type") in media_kinds or value.get("kind") in media_kinds
                or bool(value.get("media"))
                or any(key in value for key in ("src", "media_id", "image_url", "media_key"))
                or any(_has_media(v) for v in value.values()))
    return isinstance(value, list) and any(_has_media(v) for v in value)


def _task(db, scope, question, media, receipts, root, hosts):
    require(isinstance(scope, tuple) and len(scope) == 6
            and scope[4] == "answer_and_explanation", "phase3_wrong_job_kind")
    packet, contract, researcher, scope_review = _reviewed_evidence_snapshot(
        db, scope, question, media)
    learner = question["learner"]
    require(not _has_media(learner) and not _has_media(question.get("media"))
            and not _private_answer_field(learner),
            "phase3_visual_or_private_learner_unsupported")
    proposal = packet["evidence"]
    check_proposal(proposal, dict(job_id=proposal["job_id"], **contract["identity"],
                                  binding_sha256=contract["binding_sha256"]),
                   receipts, root, hosts, contract=contract)
    groups = [proposal["question_evidence"], *proposal["option_evidence"]]
    ids = {ref["receipt_id"] for group in groups for ref in group["references"]}
    # Include approved scope, source identity and bytes in the signed task.
    sources = {rid: {k: receipts[rid][k] for k in (
        "source_url", "sha256", "size", "content_type", "exam", "version", "evidence_state")}
        for rid in sorted(ids)}
    key = sha(canonical(dict(namespace="certpassly-phase3-task-v1", identity=packet["identity"],
                           binding_sha256=packet["binding_sha256"],
                           proposal_sha256=packet["proposal_sha256"],
                           source_pins=sources, researcher=researcher, scope_review=scope_review)))
    _, parent, _ = _return_context(db, scope)
    task = dict(task_sha256=key, identity=packet["identity"], question_type=contract["type"],
                learner=learner, choices=contract["choices"], choose_n=contract["choose_n"],
                repaired_revision=bool(parent and parent["route"] == "repaired_revision"),
                sources=sources, question_evidence=proposal["question_evidence"],
                option_evidence=proposal["option_evidence"], promotion=False)
    return task, {researcher, scope_review}


def prepare_review(queue, scope, question, media, receipts, root, hosts):
    """Trusted private controller: return a blind packet, never the original key."""
    with transaction(queue) as db:
        task, _ = _task(db, scope, question, media, receipts, root, hosts)
        return task


def _reason(value):
    return type(value) is str and 0 < len(value.strip()) <= 2000


def _reference_hashes(group):
    return {sha(canonical(ref)) for ref in group["references"]}


def check_audit(record):
    """The audit is part of the signed body, never an unsigned pass flag."""
    audit = record.get("audit")
    fields(audit, "run_id model_version policy_version evidence_sha256 evidence_log executed_at", "missing_ai_audit")
    require(matches(TOKEN, audit["run_id"]) and matches(TOKEN, audit["model_version"])
            and audit["policy_version"] == "decision30-2026-12-25"
            and _reason(audit["evidence_log"])
            and audit["evidence_sha256"] == sha(audit["evidence_log"].encode("utf-8"))
            and type(audit["executed_at"]) is int
            and 0 < audit["executed_at"] <= datetime.now(timezone.utc).timestamp(), "invalid_ai_audit")


def check_recorded_at(record, timestamp):
    try:
        when = datetime.fromisoformat(timestamp)
        require(when.tzinfo is not None and record["audit"]["executed_at"] <= when.timestamp()
                <= datetime.now(timezone.utc).timestamp(), "invalid_audit_timestamp")
    except (ValueError, TypeError, OverflowError):
        require(False, "invalid_audit_timestamp")


def independent_passes(records):
    return all(len({r["audit"][k] for r in records}) == len(records)
               for k in ("run_id", "evidence_sha256"))


def _check_decision(task, decision):
    check_audit(decision)
    fields(decision, "task_sha256 reviewer outcome selected_options rationale question_references assessments audit",
           "phase3_decision_shape")
    require(decision["task_sha256"] == task["task_sha256"]
            and type(decision["outcome"]) is str and decision["outcome"] in OUTCOMES
            and _reason(decision["rationale"]), "phase3_decision_scope")
    choices = {x["option_id"]: x["option_sha256"] for x in task["choices"]}
    evidence = {x["option_id"]: x for x in task["option_evidence"]}
    selected = decision["selected_options"]
    require(type(selected) is list and all(type(x) is str and x in choices for x in selected)
            and selected == sorted(set(selected)), "phase3_selected_options")
    verified = decision["outcome"] == "verified"
    require((not verified and not selected) or (verified and task["choose_n"] is not None
            and len(selected) == task["choose_n"]
            and (task["question_type"] != "multiple_select"
                 or (len(choices) >= 3 and len(selected) >= 2))), "phase3_selection_count")
    groups = [task["question_evidence"], *task["option_evidence"]]
    require(not verified or not any(g["gaps"] for g in groups), "phase3_unresolved_research_gap")

    def check_refs(refs, group, required):
        require(type(refs) is list and all(matches(SHA64, x) for x in refs)
                and refs == sorted(set(refs)) and set(refs) <= _reference_hashes(group)
                and (not required or bool(refs)), "phase3_reference_not_bound")

    check_refs(decision["question_references"], task["question_evidence"], verified)
    rows = decision["assessments"]
    require(type(rows) is list and len(rows) == len(choices), "phase3_incomplete_option_review")
    seen = set()
    for row in rows:
        fields(row, "option_id option_sha256 assessment rationale references", "phase3_assessment_shape")
        oid = row["option_id"]
        require(type(oid) is str and oid in choices and oid not in seen
                and row["option_sha256"] == choices[oid]
                and type(row["assessment"]) is str and row["assessment"] in RESULTS
                and _reason(row["rationale"]), "phase3_option_binding")
        seen.add(oid)
        check_refs(row["references"], evidence[oid], verified or row["assessment"] != "uncertain")
        if verified:
            require(row["assessment"] == ("supported" if oid in selected else "ruled_out"),
                    "phase3_assessment_disagrees_with_selection")


def _reviewed_decisions(db, task, excluded, reviewer_keys):
    rows = db.execute(
        "SELECT reviewer,body,signature,recorded_at FROM phase3_decisions WHERE task=? ORDER BY reviewer",
        (task["task_sha256"],)).fetchall()
    decisions = []
    for principal, body, signature, timestamp in rows:
        decision = decode(body)
        require(decision.get("reviewer") == principal and principal not in excluded
                and canonical(decision) == body, "phase3_decision_readback")
        _check_decision(task, decision)
        _authenticated(principal, decision, signature, reviewer_keys)
        check_recorded_at(decision, timestamp)
        decisions.append((decision, sha(body), timestamp))
    return decisions


def _result(task, question, records):
    result = dict(task_sha256=task["task_sha256"], status="pending", promotion=False,
                  decision_sha256=[], reviews=[], verified_option_ids=[], key_comparison="not_run")
    if not records:
        return result
    result["decision_sha256"] = [digest for _, digest, _ in records]
    result["reviews"] = [
        dict(reviewer=d["reviewer"], decision_sha256=digest, recorded_at=when, outcome=d["outcome"])
        for d, digest, when in records
    ]
    decisions = [d for d, _, _ in records]
    verified = [d for d in decisions if d["outcome"] == "verified"]
    if not verified:
        outcomes = {d["outcome"] for d in decisions}
        result["status"] = outcomes.pop() if len(outcomes) == 1 else "needs_adjudication"
        return result
    if len(verified) != len(decisions) or len({tuple(d["selected_options"]) for d in verified}) != 1:
        return result | {"status": "needs_adjudication"}
    selected = verified[0]["selected_options"]
    answer = question.get("answer")
    original = answer.get("answer_key") if type(answer) is dict else None
    if (type(answer) is dict and answer.get("status") == "owner_key"
            and answer.get("reviewer_needed", False) is False
            and answer.get("scoring_excluded", False) is False
            and type(original) is list and 0 < len(original) == task["choose_n"]
            and all(type(x) is int and 0 <= x < len(task["choices"]) for x in original)
            and len(set(original)) == len(original)):
        saved_ids = sorted(task["choices"][x]["option_id"] for x in original)
        comparison = "matches_saved_key" if saved_ids == selected else "differs_from_saved_key"
    else:
        comparison = "saved_key_unavailable"
    if len(verified) < 2 or not independent_passes(verified):
        return result | {"status": "awaiting_independent_ai_pass"}
    return result | {"status": "verified", "verified_option_ids": selected,
                     "key_comparison": comparison}


def record_verdict(queue, scope, question, media, receipts, root, hosts,
                   reviewer_keys, decision, signature):
    """Commit an authenticated independent decision, then return verified readback."""
    require(type(decision) is dict, "phase3_decision_shape")
    with transaction(queue) as db:
        task, excluded = _task(db, scope, question, media, receipts, root, hosts)
        _check_decision(task, decision)
        reviewer = decision["reviewer"]
        require(matches(TOKEN, reviewer) and reviewer not in excluded, "phase3_independence_required")
        _authenticated(reviewer, decision, signature, reviewer_keys)
        _table(db)
        body = canonical(decision)
        old = db.execute("SELECT body,signature FROM phase3_decisions WHERE task=? AND reviewer=?",
                         (task["task_sha256"], reviewer)).fetchone()
        if old:
            require(old == (body, signature), "phase3_existing_verdict_conflict")
        else:
            db.execute("INSERT INTO phase3_decisions VALUES (?,?,?,?,?)",
                       (task["task_sha256"], reviewer, body, signature,
                        datetime.now(timezone.utc).isoformat(timespec="seconds")))
    return read_verdict(queue, scope, question, media, receipts, root, hosts, reviewer_keys)


def read_verdict(queue, scope, question, media, receipts, root, hosts, reviewer_keys):
    """Revalidate current inputs, signatures and receipts before returning a verdict."""
    with transaction(queue) as db:
        task, excluded = _task(db, scope, question, media, receipts, root, hosts)
        _table(db)
        return _result(task, question, _reviewed_decisions(db, task, excluded, reviewer_keys))


def read_research_requests(queue, scope, question, media, receipts, root, hosts, reviewer_keys):
    """Read signed unresolved requests for this exact item without changing Phase 2."""
    with transaction(queue) as db:
        task, excluded = _task(db, scope, question, media, receipts, root, hosts)
        _table(db)
        records = _reviewed_decisions(db, task, excluded, reviewer_keys)
    result = _result(task, question, records)
    requests = [
        {"decision_sha256": digest, "outcome": d["outcome"], "reason": d["rationale"],
         "options": [{"option_id": row["option_id"], "option_sha256": row["option_sha256"],
                      "reason": row["rationale"]} for row in d["assessments"]
                     if row["assessment"] == "uncertain"]}
        for d, digest, _ in records
        if d["outcome"] in ("needs_evidence", "ambiguous_or_conflicting", "blocked_input")
    ]
    return dict(identity=task["identity"], task_sha256=task["task_sha256"],
                status=result["status"], requests=requests, promotion=False)


def _writer_handoff_snapshot(db, scope, question, media, receipts, root, hosts, reviewer_keys):
    """Trusted coordinator only. Caller already owns the same queue transaction."""
    task, excluded = _task(db, scope, question, media, receipts, root, hosts)
    _table(db)
    records = _reviewed_decisions(db, task, excluded, reviewer_keys)
    result = _result(task, question, records)
    require(result["status"] == "verified", "phase4_requires_verified_phase3")
    _, parent, _ = _return_context(db, scope)
    payload = dict(schema=1, status="ready_for_writing_review", identity=task["identity"],
                   task_sha256=task["task_sha256"], decision_sha256=result["decision_sha256"],
                   return_ticket_sha256=parent["ticket_sha256"] if parent else None,
                   approved_option_ids=result["verified_option_ids"], learner=task["learner"],
                   choices=task["choices"], sources=task["sources"],
                   question_evidence=task["question_evidence"], option_evidence=task["option_evidence"],
                   promotion=False, publish=False)
    # Carry only references actually endorsed for that subject by each signed decision.
    # If reviewers agree on the key but not on any citation, writing must pause.
    q = set.intersection(*(set(d["question_references"]) for d, _, _ in records))
    options = {row["option_id"]: set(row["references"]) for row in records[0][0]["assessments"]}
    for d, _, _ in records[1:]:
        for row in d["assessments"]:
            options[row["option_id"]].intersection_update(row["references"])
    endorsed = dict(question=sorted(q), options={oid: sorted(refs) for oid, refs in options.items()})
    return payload, endorsed, excluded | {d["reviewer"] for d, _, _ in records}


def prepare_writer_handoff(queue, scope, question, media, receipts, root, hosts, reviewer_keys):
    """Keep the existing readback contract; Phase 4 uses the same-transaction helper."""
    with transaction(queue) as db:
        payload, _, _ = _writer_handoff_snapshot(
            db, scope, question, media, receipts, root, hosts, reviewer_keys)
        return payload
