"""Private, draft-only Phase 4. Trusted controller API, not a CLI or publisher."""
import re
import sqlite3
import subprocess
from datetime import datetime, timezone
from pathlib import Path
from tempfile import TemporaryDirectory

from check_explanation_style import (
    BANNED, MAX_AVERAGE_WORDS, MAX_SENTENCE_WORDS, MAX_WRITER_WORDS,
    TEMPLATE_PHRASES, _sentences, _words,
)
from phase2_admit import (Blocked, SHA64, TOKEN, decode, fields, matches, read_under,
                         require, sha, validate)
from phase2_translate_saved import canonical
from phase2_worker import transaction
from phase3_verifier import check_audit, check_recorded_at, independent_passes, ED25519_DER, _writer_handoff_snapshot

DRAFT_DOMAIN = b"certpassly-phase4-draft-v1\0"
REVIEW_DOMAIN = b"certpassly-phase4-editorial-review-v1\0"
LIMIT = 64 * 1024
RULES_FILE = Path(__file__).resolve().parents[1] / "config/worker_rules/writing-rules.md"
MAX_CLAIMS = 12
BAD_MARKUP = re.compile(r"[<>]|https?://|www\.|javascript:|data:|!\[|\]\(|`", re.I)
REVIEW_CHECKS = frozenset({"claim_support", "option_coverage", "style_originality",
                           "draft_rights_scope", "private_output"})
RETURN_REASONS = frozenset({"editorial_rewrite", "missing_evidence", "disputed_verdict",
                            "source_defect", "rights_not_cleared"})
ROUTES = dict(editorial_rewrite="phase4", missing_evidence="phase2",
              disputed_verdict="phase3", source_defect="phase1", rights_not_cleared="rights_review")


def _message(domain, value):
    body = canonical(value)
    require(0 < len(body) <= LIMIT, "phase4_envelope_size")
    return domain + body


def draft_message(draft):
    return _message(DRAFT_DOMAIN, draft)


def review_message(verdict):
    return _message(REVIEW_DOMAIN, verdict)


def _registries(phase3_keys, authors, editors):
    participants = {}
    keys = set()
    for name, registry in (("phase3", phase3_keys), ("author", authors), ("editor", editors)):
        require(type(registry) is dict and bool(registry), "phase4_bad_registry")
        for principal, key in registry.items():
            require(matches(TOKEN, principal) and principal not in participants
                    and type(key) is bytes and len(key) == 44 and key.startswith(ED25519_DER)
                    and key not in keys, "phase4_distinct_principal_or_key_required")
            participants[principal] = name
            keys.add(key)
    return participants


def _authenticate(key, message, signature):
    require(type(signature) is bytes and len(signature) == 64, "phase4_signature_shape")
    try:
        with TemporaryDirectory(prefix="certpassly-phase4-") as tmp:
            root = Path(tmp)
            for name, data in (("key.der", key), ("body.bin", message), ("signature", signature)):
                (root / name).write_bytes(data)
            out = subprocess.run(
                ["/usr/bin/openssl", "pkeyutl", "-verify", "-pubin", "-keyform", "DER",
                 "-inkey", str(root / "key.der"), "-rawin", "-in", str(root / "body.bin"),
                 "-sigfile", str(root / "signature")],
                stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                env={"PATH": "/usr/bin:/bin", "LANG": "C"}, timeout=8, check=False)
    except (OSError, subprocess.SubprocessError):
        raise Blocked("phase4_signature_check_unavailable") from None
    require(out.returncode == 0, "phase4_bad_signature")


def _tables(db):
    db.execute("""CREATE TABLE IF NOT EXISTS phase4_drafts (
      id TEXT PRIMARY KEY, binding TEXT NOT NULL, parent TEXT,
      author TEXT NOT NULL, body BLOB NOT NULL, signature BLOB NOT NULL,
      recorded_at TEXT NOT NULL, UNIQUE(binding,parent))""")
    db.execute("""CREATE UNIQUE INDEX IF NOT EXISTS phase4_one_initial_draft
      ON phase4_drafts(binding) WHERE parent IS NULL""")
    db.execute("""CREATE TABLE IF NOT EXISTS phase4_passes (
      draft TEXT NOT NULL, reviewer TEXT NOT NULL, body BLOB NOT NULL,
      signature BLOB NOT NULL, recorded_at TEXT NOT NULL, PRIMARY KEY(draft, reviewer))""")
    db.execute("""CREATE TABLE IF NOT EXISTS phase4_reviews (
      draft TEXT PRIMARY KEY, reviewer TEXT NOT NULL, body BLOB NOT NULL,
      signature BLOB NOT NULL, recorded_at TEXT NOT NULL)""")


def _snapshot(db, ctx):
    queue, scope, question, media, receipts, root, hosts, p3, authors, editors, rules = ctx
    require(matches(SHA64, rules) and sha(RULES_FILE.read_bytes()) == rules,
            "phase4_unpinned_writing_rules")
    _registries(p3, authors, editors)
    upstream, endorsed, excluded = _writer_handoff_snapshot(
        db, scope, question, media, receipts, root, hosts, p3)
    require(not (set(authors) | set(editors)) & excluded, "phase4_upstream_role_overlap")
    require(bool(endorsed["question"]) and all(endorsed["options"].values()),
            "phase4_no_jointly_verified_citation")
    digest = sha(canonical(dict(namespace="certpassly-phase4-scope-v1", handoff=upstream,
                                endorsed=endorsed, writing_rules_sha256=rules)))
    return dict(binding_sha256=digest, writing_rules_sha256=rules,
                handoff=upstream, endorsed_references=endorsed)


def prepare_draft(queue, scope, question, media, receipts, root, hosts,
                  phase3_keys, author_keys, editor_keys, rules_sha256):
    """Return the private, authenticated evidence packet for one question."""
    ctx = (queue, scope, question, media, receipts, root, hosts,
           phase3_keys, author_keys, editor_keys, rules_sha256)
    with transaction(queue) as db:
        packet = _snapshot(db, ctx)
        brief = RULES_FILE.read_bytes()
        require(sha(brief) == rules_sha256, "phase4_writing_rules_changed")
        return packet | {"writing_rules": brief.decode("utf-8")}


def plan_batch(queue, bundle, trusted_digest, questions, media, receipts, root, hosts,
               phase3_keys, author_keys, editor_keys, rules_sha256, *, question_ids=None):
    """Private coordinator inventory; neither signs nor saves drafts.

    The authenticated admission, exact source occurrences, and current verified
    Phase 3 state must agree. Results expose IDs and statuses, never prose or keys.
    """
    manifest, drafts = validate(bundle, trusted_digest)
    pin = manifest.get("saved_receipt_sha256")
    require(pin is not None, "phase4_signed_admission_required")
    identity = tuple(manifest[k] for k in ("vendor", "exam", "version", "run_id"))
    require(type(questions) is dict and questions.keys() <= drafts.keys(),
            "phase4_unknown_question_input")
    for item, question in questions.items():
        require(type(question) is dict and question.get("question_key") == item,
                "phase4_wrong_question_id")
    selected = question_ids
    if selected is not None:
        require(type(selected) in (list, tuple) and bool(selected)
                and all(matches(TOKEN, i) and i in drafts for i in selected)
                and len(set(selected)) == len(selected), "phase4_invalid_section")
        selected = set(selected)
    role = manifest["artifacts"]["dispositions"]
    data = read_under(bundle, role["path"])
    require(sha(data) == role["sha256"], "phase4_dispositions_changed")
    dispositions = decode(data)
    require(matches(SHA64, rules_sha256) and sha(RULES_FILE.read_bytes()) == rules_sha256,
            "phase4_unpinned_writing_rules")
    _registries(phase3_keys, author_keys, editor_keys)
    rows = []
    with transaction(queue) as db:
        required_tables = {"admissions", "admission_receipt_pins", "research_jobs"}
        present = {name for (name,) in db.execute(
            "SELECT name FROM sqlite_master WHERE type='table'")}
        require(required_tables <= present, "phase4_missing_admission")
        where = " WHERE vendor=? AND exam=? AND version=? AND run_id=?"
        require(db.execute("SELECT digest FROM admissions" + where, identity).fetchone()
                == (trusted_digest,), "phase4_admission_scope_mismatch")
        require(db.execute("SELECT receipt_sha256 FROM admission_receipt_pins" + where,
                           identity).fetchone() == (pin,), "phase4_receipt_pin_mismatch")
        research = dict((item, (revision, state)) for item, revision, state in
                        db.execute("SELECT item,revision,state FROM research_jobs" + where
                                   + " AND kind='answer_and_explanation'", identity))
        _tables(db)
        for disposition in dispositions:
            item, state = disposition["id"], disposition["state"]
            row = {"id": item}
            rows.append(row)
            if state != "draft":
                row.update(disposition)
            elif selected is not None and item not in selected:
                row["state"] = "not_requested"
            elif item not in research:
                row["state"] = "not_admitted"
            elif research[item][1] != "verified_scope":
                row["state"] = "research_pending_or_held"
            elif item not in questions:
                row["state"] = "missing_question_input"
            else:
                question = questions[item]
                if sha(canonical({"question": question, "media": media})) != research[item][0]:
                    row["state"] = "question_revision_mismatch"
                    continue
                scope = (*identity, "answer_and_explanation", item)
                ctx = (queue, scope, question, media, receipts, root, hosts,
                       phase3_keys, author_keys, editor_keys, rules_sha256)
                try:
                    packet = _snapshot(db, ctx)
                    binding = packet["binding_sha256"]
                    tip = _tip(db, binding)
                    if tip is not None:
                        saved = _draft_read(db, packet, tip, author_keys)
                        review = _review_read(db, packet, tip, editor_keys)
                        row.update(state=_report(packet, tip, saved, review)["status"],
                                   draft_sha256=tip,
                                   return_to=ROUTES.get(review["reason"]) if review else None)
                    else:
                        row.update(state="ready_for_private_draft", binding_sha256=binding)
                except Blocked as exc:
                    row.update(state="verification_or_draft_blocked", reason=str(exc))
    counts = {}
    for row in rows:
        state = row["state"]
        counts[state] = counts.get(state, 0) + 1
    return dict(identity=dict(zip(("vendor", "exam", "version", "run_id"), identity)),
                counts=counts, input_count=len(rows), items=rows,
                publish=False, promotion=False)


def _safe_prose(value):
    require(type(value) is str and 0 < len(value) <= 1200 and value == value.strip()
            and all(32 <= ord(c) <= 126 for c in value)
            and '"' not in value and not BAD_MARKUP.search(value), "phase4_plain_ascii_prose")
    lowered = " ".join(value.lower().split())
    require(not any(p.lower() in lowered for p in (*TEMPLATE_PHRASES, *BANNED)),
            "phase4_template_language")
    supported = [_words(s) for s in _sentences(value)]
    require(bool(supported) and all(0 < len(w) <= MAX_SENTENCE_WORDS for w in supported),
            "phase4_sentence_style")
    return lowered, [len(w) for w in supported]


def _draft(snapshot, draft, authors):
    fields(draft, "schema binding_sha256 author previous_draft_sha256 rationale options", "phase4_draft_shape")
    require(type(draft["schema"]) is int and draft["schema"] == 1
            and draft["binding_sha256"] == snapshot["binding_sha256"]
            and matches(TOKEN, draft["author"]) and draft["author"] in authors
            and (draft["previous_draft_sha256"] is None or matches(SHA64, draft["previous_draft_sha256"])),
            "phase4_draft_scope")
    h = snapshot["handoff"]
    refs = snapshot["endorsed_references"]
    choices = {x["option_id"]: x["option_sha256"] for x in h["choices"]}
    options = draft["options"]
    require(type(options) is list and len(options) == len(choices), "phase4_option_set")
    used, sentences = set(), []

    def claims(rows, eligible):
        require(type(rows) is list and 0 < len(rows) <= MAX_CLAIMS, "phase4_claim_set")
        for row in rows:
            fields(row, "text reference_sha256", "phase4_claim_shape")
            k, lengths = _safe_prose(row["text"])
            require(k not in used, "phase4_repeated_rationale")
            used.add(k)
            sentences.extend(lengths)
            # A single claim carries exactly one subject-bound verified passage.
            require(matches(SHA64, row["reference_sha256"]) and row["reference_sha256"] in eligible,
                    "phase4_unverified_or_cross_option_reference")

    claims(draft["rationale"], refs["question"])
    for i, row in enumerate(options):
        fields(row, "option_id option_sha256 claims", "phase4_option_shape")
        oid = row["option_id"]
        require(type(oid) is str and oid == h["choices"][i]["option_id"]
                and row["option_sha256"] == choices[oid], "phase4_option_binding")
        claims(row["claims"], refs["options"][oid])
    total = sum(sentences)
    require(total <= MAX_WRITER_WORDS and total / len(sentences) <= MAX_AVERAGE_WORDS,
            "phase4_p18_length")


def _draft_read(db, snapshot, draft_sha, authors):
    row = db.execute("SELECT binding,parent,author,body,signature FROM phase4_drafts WHERE id=?",
                     (draft_sha,)).fetchone()
    require(row is not None and row[0] == snapshot["binding_sha256"], "phase4_stale_or_missing_draft")
    binding, parent, author, body, signature = row
    d = decode(body)
    require(canonical(d) == body and sha(body) == draft_sha and d.get("author") == author
            and d.get("previous_draft_sha256") == parent, "phase4_draft_readback")
    _draft(snapshot, d, authors)
    _authenticate(authors[author], draft_message(d), signature)
    return d


def _review(snapshot, draft_sha, verdict, editors):
    fields(verdict, "schema binding_sha256 draft_sha256 reviewer outcome checks reason audit", "phase4_review_shape")
    require(type(verdict["schema"]) is int and verdict["schema"] == 1
            and verdict["binding_sha256"] == snapshot["binding_sha256"]
            and verdict["draft_sha256"] == draft_sha
            and matches(TOKEN, verdict["reviewer"]) and verdict["reviewer"] in editors,
            "phase4_review_scope")
    checks = verdict["checks"]
    require(type(checks) is dict and set(checks) == REVIEW_CHECKS
            and all(type(v) is bool for v in checks.values()), "phase4_review_checks")
    if verdict["outcome"] == "accepted_private":
        require(all(checks.values()) and verdict["reason"] is None, "phase4_review_cannot_clear_failed_checks")
    else:
        require(verdict["outcome"] == "returned" and type(verdict["reason"]) is str
                and verdict["reason"] in RETURN_REASONS and not all(checks.values()), "phase4_return_reason")


def _review_read(db, snapshot, draft_sha, editors):
    require(not db.execute("SELECT 1 FROM phase4_reviews WHERE draft=?", (draft_sha,)).fetchone(),
            "phase4_legacy_review_requires_reverification")
    passes = []
    for principal, body, signature, recorded in db.execute(
            "SELECT reviewer,body,signature,recorded_at FROM phase4_passes WHERE draft=? ORDER BY reviewer",
            (draft_sha,)):
        verdict = decode(body)
        require(verdict.get("reviewer") == principal and canonical(verdict) == body, "phase4_review_readback")
        _review(snapshot, draft_sha, verdict, editors)
        _authenticate(editors[principal], review_message(verdict), signature)
        check_audit(verdict)
        check_recorded_at(verdict, recorded)
        passes.append(verdict)
    if not passes:
        return None
    first = passes[0]
    if len({(v["outcome"], v["reason"]) for v in passes}) != 1 or not independent_passes(passes):
        return first | {"outcome": "needs_adjudication", "reason": None}
    if first["outcome"] == "accepted_private" and (len(passes) < 2 or len(passes) != len(editors)):
        return first | {"outcome": "awaiting_independent_ai_pass"}
    return first


def _tip(db, binding):
    rows = db.execute("""SELECT d.id FROM phase4_drafts d WHERE d.binding=?
      AND NOT EXISTS (SELECT 1 FROM phase4_drafts n WHERE n.binding=d.binding AND n.parent=d.id)""",
                      (binding,)).fetchall()
    require(len(rows) <= 1, "phase4_conflicting_draft_history")
    return rows[0][0] if rows else None


def _report(snapshot, draft_sha, draft, verdict):
    status = verdict["outcome"] if verdict else "draft_saved_private"
    return dict(status=status, identity=snapshot["handoff"]["identity"], draft_sha256=draft_sha,
                binding_sha256=snapshot["binding_sha256"], author=draft["author"],
                reviewer=verdict["reviewer"] if verdict else None,
                reason=verdict["reason"] if verdict else None,
                return_to=ROUTES.get(verdict["reason"]) if verdict else None,
                publish=False, promotion=False)


def submit_draft(queue, scope, question, media, receipts, root, hosts,
                 phase3_keys, author_keys, editor_keys, rules_sha256, draft, signature):
    ctx = (queue, scope, question, media, receipts, root, hosts,
           phase3_keys, author_keys, editor_keys, rules_sha256)
    with transaction(queue) as db:
        s = _snapshot(db, ctx)
        _draft(s, draft, author_keys)
        _authenticate(author_keys[draft["author"]], draft_message(draft), signature)
        b = canonical(draft)
        digest = sha(b)
        binding = s["binding_sha256"]
        parent = draft["previous_draft_sha256"]
        _tables(db)
        previous = db.execute("SELECT body,signature FROM phase4_drafts WHERE id=?", (digest,)).fetchone()
        if previous:
            require(previous == (b, signature), "phase4_conflicting_draft_replay")
        else:
            require(_tip(db, binding) == parent, "phase4_draft_parent_or_concurrency_conflict")
            if parent is not None:
                _draft_read(db, s, parent, author_keys)
                verdict = _review_read(db, s, parent, editor_keys)
                require(verdict is not None and verdict["outcome"] == "returned"
                        and verdict["reason"] == "editorial_rewrite", "phase4_revision_not_authorized")
            db.execute("INSERT INTO phase4_drafts VALUES (?,?,?,?,?,?,?)",
                       (digest, binding, parent, draft["author"], b, signature, _now()))
        return _report(s, digest, _draft_read(db, s, digest, author_keys),
                       _review_read(db, s, digest, editor_keys))


def _now():
    return datetime.now(timezone.utc).isoformat(timespec="seconds")


def record_review(queue, scope, question, media, receipts, root, hosts,
                  phase3_keys, author_keys, editor_keys, rules_sha256, draft_sha, verdict, signature):
    ctx = (queue, scope, question, media, receipts, root, hosts,
           phase3_keys, author_keys, editor_keys, rules_sha256)
    with transaction(queue) as db:
        s = _snapshot(db, ctx)
        _tables(db)
        require(matches(SHA64, draft_sha) and _tip(db, s["binding_sha256"]) == draft_sha,
                "phase4_review_requires_current_draft")
        d = _draft_read(db, s, draft_sha, author_keys)
        _review(s, draft_sha, verdict, editor_keys)
        _authenticate(editor_keys[verdict["reviewer"]], review_message(verdict), signature)
        body = canonical(verdict)
        old = db.execute("SELECT body,signature FROM phase4_passes WHERE draft=? AND reviewer=?",
                         (draft_sha, verdict["reviewer"])).fetchone()
        if old:
            require(old == (body, signature), "phase4_conflicting_review_replay")
        else:
            db.execute("INSERT INTO phase4_passes VALUES (?,?,?,?,?)",
                       (draft_sha, verdict["reviewer"], body, signature, _now()))
        return _report(s, draft_sha, d, _review_read(db, s, draft_sha, editor_keys))


def read_draft(queue, scope, question, media, receipts, root, hosts,
               phase3_keys, author_keys, editor_keys, rules_sha256, draft_sha):
    """Private, current, authenticated byte readback. Never a learner payload."""
    ctx = (queue, scope, question, media, receipts, root, hosts,
           phase3_keys, author_keys, editor_keys, rules_sha256)
    with transaction(queue) as db:
        s = _snapshot(db, ctx)
        _tables(db)
        require(matches(SHA64, draft_sha) and _tip(db, s["binding_sha256"]) == draft_sha,
                "phase4_stale_or_missing_draft")
        d = _draft_read(db, s, draft_sha, author_keys)
        return dict(_report(s, draft_sha, d, _review_read(db, s, draft_sha, editor_keys)),
                    draft=d, approved_option_ids=s["handoff"]["approved_option_ids"])
