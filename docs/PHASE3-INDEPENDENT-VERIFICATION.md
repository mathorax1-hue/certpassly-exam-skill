# Phase 3 independent answer verification

Review candidate for the four-stage pipeline. Phase 1 extracts and reconciles.
Phase 2 collects and scope-reviews official evidence. Phase 3 records an
independent semantic verdict before Phase 4 can consume approved facts. The
owner PDF key is immutable; a Phase 3 verdict is not publication permission.

## Private workflow

1. **Admit one exact question.** The trusted coordinator resolves the current
   signed Phase 1 handoff, full Phase 2 scope, reviewed proposal, original
   question and receipt catalog. Call `prepare_review` on the existing
   owner-only queue. The helper binds exam, version, run, question revision,
   options, reviewed evidence, provenance principals and the exact source
   snapshot pins into a task digest. Re-read the source bytes, validate the
   official host and require the cited passage in the saved snapshot. A plain
   URL, manual report, unsigned package or stale source cannot authorize this.
2. **Send a blind task privately.** The authenticated reviewer receives the
   learner question, exact option IDs and hashes, allowed official evidence
   and gaps; never the original key, any previous reviewer decision or source
   solution media. Reuse the controller's canonical person IDs across phases.
   Exclude both the researcher and the evidence scope reviewer. A registry
   administrator must verify AI worker identity, independence and subject scope
   outside the script and provision distinct Ed25519 public keys. Never put a
   private exam package, source receipt, private key or verdict in a public
   job or Git branch. Do not offer a CLI that lets an untrusted caller supply
   a queue, key registry or trusted receipt catalog as proof of authority.
3. **Require a reason and bound evidence for each option.** Reviewers check
   the scenario, version, qualifiers and exact number of selections. Each
   assessment is supported, ruled out or uncertain, with a rationale and
   reference digests drawn from that exact subject's Phase 2 evidence. Those
   digests are SHA-256 of the canonical reference object, not the URL alone.
   The reviewer signs `verification_message(decision)` and the private
   controller uses `record_verdict`. Non-verified verdicts select nothing.
   Unresolved research gaps cannot produce a verified verdict.
4. **Compare only after the independent submission.** The saved technical
   key is compared by bound zero-based positions only after authentication and
   persistence. Every verified result requires at least two agreeing independent AI
   signatures, including an exact saved-key match. Conflicting reviews block the item for adjudication, instead of
   choosing a majority or overwriting it. The comparison concerns the exact
   saved key; it does not certify what was on the original PDF.
5. **Read back before handing off.** `read_verdict` checks the current packet
   and sources, stored signatures and exact decisions again. Only status
   `verified` returns selected IDs. A changed version, order, question,
   evidence or source cannot inherit an earlier verdict. Exact replay is
   idempotent; altered same-reviewer submissions do not overwrite the first
   record. The verdict records reviewer, UTC timestamp and signed body hash.
6. **Keep an exceptions queue.** `read_research_requests` returns the exact
   item, affected option IDs and reasons for more evidence or source repair.
   This does not modify Phase 2. Send back only the affected item; an authorized
   update needs a newly provisioned reviewed Phase 2 task. The existing
   Phase 2 API does not reopen a reviewed task in place. In v1 adjudication is a
   separate controlled operation, not a forced pass. An exam-level summary
   must reconcile the original inputs, technical holds and removed duplicates.
   A completed question or selected pilot is not a passed exam.
7. **Keep release separate.** No scoring, key replacement, Phase 4 execution,
   final rights review, import, promotion or publication is performed by
   these functions. A real worker must present a verified Phase 3 decision
   for the current task to any later writer.

## Data contract and scope

`decision` has exactly: `task_sha256`, `reviewer`, `outcome`,
`selected_options`, `rationale`, `question_references` and `assessments`.
Each assessment has `option_id`, `option_sha256`, `assessment`, `rationale`
and `references`. Reference hashes and selected IDs are unique sorted lists;
an assessment is required for every option, including distractors.
Statuses distinguish pending, verified, awaiting_independent_ai_pass, needs
evidence, ambiguous or conflicting, blocked input and needs adjudication.

This v1 supports text-only single choice and multiple select. A verified
multiple-select item requires an explicit trusted count already supplied by
the binding. Visual and unsupported types need their own evidence and review
contracts. An unchanged source hash does not resolve an interpretation.
The script enforces scope and signoff; it does not judge meaning itself,
decide who is qualified, or silently fix source text. The roster, SQLite
queue, receipt catalog and authenticated signed-handoff upstream must remain
inside the single trusted controller boundary. Do not export its queue file
as a public artifact.

## Synthetic verification

Python 3.11+, SQLite and OpenSSL with Ed25519 at `/usr/bin/openssl`:

```sh
python -m pytest tests/test_phase2*.py tests/test_phase3_verifier.py -q
python scripts/verify_tool_registry.py
```

The regression fixture uses the live Phase 2 API with generated data, a private
temporary queue and disposable reviewer keys. Tests cover blind intake,
authenticated signoff, a second signature, disagreement, gaps, foreign
options and references, replay, tampering and reopened decisions. It proves
local behavior, not signing service deployment or a real verdict.

## Hosted boundary

Public review CI may run synthetic fixtures only. If orchestration later
runs through the `exam` Actions repository, use a metadata-only dispatch to
an authenticated private worker. Keep disjoint exams and item credentials
isolated. Do not enable that workflow until the private worker, independent
signing identities, exact source receipt checks and private result storage
are connected and reviewed. First real canary: one admitted text-choice
item and one explicit evidence gap, with promotion off and exact readback.

## Decision 30 signed audit format

For both verification and editorial passes, include an audit object in the signed body.
Its exact fields are run_id and model_version (nonempty builder tokens), policy_version
(`decision30-2026-12-25`), executed_at (positive Unix seconds), evidence_log
(a private nonblank evidence summary of at most 2,000 characters) and evidence_sha256
(lowercase SHA-256 of that exact UTF-8 summary). Use a fresh run ID and independent
evidence for each pass. Keep logs free of credentials and private reasoning.

The controller persists signed bodies, signatures and UTC receipt times in SQLite.
Readback verifies the signing principal, original subject binding, timestamp ordering,
log digest and distinct runs and evidence. Missing or invalid audit data blocks progress.
Existing unaudited rows require private re-verification. The controller must provision
independently operated blind AI workers and protect the database against deletion and
rollback. These builder records do not authorize a site action or assert human review.
