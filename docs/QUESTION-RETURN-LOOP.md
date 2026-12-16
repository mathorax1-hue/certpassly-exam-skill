# Private question return loop

Use from a trusted private controller; no new service, cost, GitHub Action,
public job, or credentials. State and artifacts stay private. Python 3.11+,
SQLite, OpenSSL Ed25519 (same dependency as Phase 3). No direct network or
publish behavior. The operator invokes these APIs, not the research worker.

1. **Technical:** Admit only an authenticated saved handoff. A stable source
   question ID is scoped to vendor, exam and version. The run identifies an
   immutable revision pinned to its exact package/receipt and ordered choices.
2. **Research:** Claim just the eligible question, collect sources, and get a
   distinct scope review of the exact proposal SHA. Research submits evidence
   and gaps, not an answer decision.
3. **Verification and return:** After recording a Phase 3 decision, the trusted
   private controller calls `phase3_return.route_signed_review(..., reviewer_keys)`.
   This rereads signed Phase 3 decisions and either routes the exact current
   item or returns its unchanged Phase 3 state. Replay tools may call
   `return_question` with the exact task and decision hashes. Pending, approved,
   conflicting reviewer decisions and second-review cases do not auto-return.
   A unanimously unresolved evidence task becomes one new pending assignment,
   not another run for the whole exam. The private ticket records its reason,
   option hashes, source snapshots and previous decision/ticket. The old
   proposal, scope approval and signature remain in history. The worker gets
   the return ticket on claim, submits additional official evidence (same
   evidence or an alias alone is not enough), and obtains a fresh scope review.
   Existing receipt/official-host validation is not bypassed. Novelty is a
   structural check; a new excerpt is not automatically sufficient evidence.
   If the scoped retry finds no new official evidence, submit an explicit
   `no_new_official_evidence` gap on the question and every option, with no
   references. That packet still needs independent scope review and a new
   signed Phase 3 decision. It cannot verify an answer.

   If Phase 3 rejects that same revision again for unresolved evidence,
   it records `private_unverified_draft` once and does not enqueue a third
   assignment. The draft carries source pins, cited reasons, question and
   option gaps and its parent ticket. `confidence.level` is **low** if no
   option assessment is corroborated with citations across the signed
   reviews, otherwise **partial**. It measures evidence coverage, not answer
   probability. No option is selected, no key is changed, and the draft
   stays out of scoring, the verified writer queue, promotion and publishing.
   Actual disagreement between reviewers remains adjudication.
4. **Source defects:** A blocked input or missing selection count yields a
   `builder_repair` ticket without requeuing the broken question. The builder
   compares the pinned PDF page and creates a separate correction overlay only
   if the source supports it. Store both revisions and a private before/after
   source-page evidence artifact, with the reviewer's identity, reason, page
   and PDF hash. When the new verified saved handoff is admitted for this
   one question, call `link_repaired_handoff(..., ticket_sha256=...,
   reviewed_source=..., source_evidence=...)` before claiming. This verifies
   exact evidence bytes and old/new package pins, scope, revision, stable ID,
   unchanged answer and flags, type, and detectable choice reordering. It does
   not render the PDF or independently certify the human page judgment. A
   repaired revision needs two independent Phase 3 signatures even if its
   proposed selection matches the old key. Changes to source identity, type,
   ordering and answer keys are outside this control. If the PDF is incomplete,
   record the gap and keep the question on hold rather than infer the count.
5. **Writing:** `phase3_verifier.prepare_writer_handoff(...)` returns the
   current signed verified decision, exact option references and evidence
   snapshot for private draft writing. An unresolved return, stale verdict,
   unverified input, or missing signature cannot qualify. `publish=false`
   and `promotion=false` always. This is a read-only handoff, not an editorial
   worker, scoring change, release approval, or publish operation.

## Verification

Run `PYTHONPATH=src python -m pytest tests/test_phase3_return.py tests/test_phase3_verifier.py tests/test_phase2_worker.py -q`
from this commit. Synthetic runs exercise the actual internal APIs with isolated
SQLite and disposable fixture keys: translated saved artifact → admission →
Phase 2 → signed Phase 3 → one Phase 2 retry → signed Phase 3 readback. Both
new-evidence and explicit no-new-evidence retry paths are covered. Verify that retries are idempotent, the
old assignment stays in history, stale signatures/old source aliases fail,
repairs cannot reorder or replace the original key, and no held question
reaches writing. A real private deployment additionally requires the current
controller/receipt path, a trusted reviewer register and approved scope;
a local replay or a passed synthetic test is not that deployment. No public
fixtures include a real question or source PDF. Roll back the caller pin only
if no active returns exist; otherwise stop dispatch, retain the DB, and review
its open tickets. Older code must not claim assignments from a DB with active
returns.
