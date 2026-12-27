# Private simulator research admission

This additive review candidate has no fetch, AI, grading, publication, or network capability. It does not alter the technical CLI, validators, workflows or packages. It queues work only after reading an independently trusted accepted-save digest. Do not compute that digest from an untrusted bundle just to get it accepted.

## Private integration contract

The technical save owner must verify original hashes, exact exam version, source occurrence IDs, draft revisions, actual validation results and native packaging if required. In a restricted worker area, the trusted save owner stores a read-only bundle and then atomically writes an event to the trusted spool. Do not let an uploader, AI worker or public runner write to that spool. Owner-only Unix permissions are necessary but do not isolate processes using the same user account; use a separate trusted identity or service boundary if those actors share a host. A verified signature or authenticated private transport is required if the trust boundary crosses machines. There is no production publisher or producer wiring in this candidate.

A bundle has `handoff.json` with these exact fields: `schema` (1), `namespace` (private), `vendor`, `exam`, `exam_metadata`, `version`, `source_sha256`, `builder_sha`, `runner_sha`, `run_id`, `technical_status` (verified), `package_status` (verified or not_required from trusted policy), `promote` (false), and `artifacts` with inventory and dispositions records (`path`, `sha256`). Inventory is a JSON list of occurrence IDs. Dispositions are exact objects: draft (`id,state,revision,domain,version`), hold (`id,state,reason`), duplicate (`id,state,retained_id`). Revision is the trusted writer's SHA-256 binding to the exact normalized question, options and related media references. This tool checks its shape and the disposition artifact, not the original question bytes, the semantics of answer evidence, or contents of a native package. Those remain the trusted verifier's job.

The event's exact fields are `schema` (1), `accepted` (true), `bundle` (single directory name), `handoff_sha256` (hash from the trusted writer), and `question_ids` (null for all eligible drafts or a list of unique exact draft occurrence IDs). Match the entire technical ledger first, even when selecting one question. Keep each run's namespace and SHA separate. The queue contains only opaque IDs, scopes and digests, not answer keys or content. Private dirs should use mode 0700.

```sh
python scripts/phase2_admit_saved.py --trusted-events PRIVATE_EVENTS \
  --private-bundles PRIVATE_BUNDLES --private-queue PRIVATE_QUEUE/phase2.sqlite
```

The one-shot consumer is for invocation by the approved private post-save integration, not a public CI workflow and not a background loop. Keep events immutable. Jobs use uniqueness constraints; reprocessing without an input change is idempotent. Skip unresolved events while other events are checked; produce aggregate reason codes without paths or payloads. A changed digest for an admitted run is rejected, not updated in place. Each valid selected draft gets mapping and answer/explanation jobs; exam facts and objectives are shared. Website research is excluded here. Exit 0 means admission/replay succeeded; exit 2 means at least one input is blocked. Neither exit means research was done or that an answer is verified.

```sh
python -m pytest tests/test_phase2_admit.py -q
```

The synthetic full-exam fixture reconciles four occurrences: two drafts, one hold, one linked duplicate. Full admission enqueues six jobs (four question jobs and two shared). A one-question slice enqueues four. Later expansion enqueues only the remaining two. Wrong digests, repeated or substituted occurrence IDs, held IDs, dangling duplicates, all-held runs, conflicting run identity and nonprivate queue storage are rejected.

Remaining integration: bind the writer's normalized question/media artifacts and proof to this contract, connect the accepted-save event at the private boundary, connect paced evidence capture with owner-only resume, implement scoped AI proposal and independent reviewer entry points, verify a permitted real simulator canary. Until then no production simulator research or promotion is implied.

## Worker and evidence preflight

The private coordinator can call `phase2_fetch_pause.fetch_once` with a vetted transport for one source/credential scope. No transport ships in this tool. A 429 durably pauses that scope, preserves the existing cache, and blocks a later call before any network request. Only the authenticated owner control path should call `owner_resume` with the exact pause ID. Authorization is not implemented by a pause ID alone. A crash or unexpected failure remains blocked for an operator to inspect; unrelated sources can proceed. Use separate Linux mode-0700 scope directories and opaque keys rather than URLs or private material.

The coordinator can call `phase2_check_proposal.check_proposal` with an authenticated admitted job, scoped current receipts, an exact official host list, and the worker's proposal. References must match actual saved HTML/plain-text bytes and a passage in that snapshot. It rejects stale or wrong-edition receipts, mismatched question revisions, nonhex hashes, unstored bytes, disallowed destinations and fabricated passages. The collector must supply trustworthy scope, origin, rights and freshness. PDFs, images and complex interactions still need their own authorized extraction and human evidence path. A successful check returns only `awaiting_independent_review`, even for a well-formed proposal with an irrelevant or misinterpreted passage. No writer handoff or key change is authorized.

## Verified save-readback translator

The trusted readback caller can use `phase2_translate_saved.translate` after a private save is confirmed. It checks the externally pinned receipt and every captured member's hash, scope, private/non-promotion state, native and final gate outcomes, reconciliation, exact occurrence IDs, hold reasons and retained duplicate IDs. It returns only the sanitized private handoff bytes and digest. The question revision is a canonical hash over the full exact question record and all recorded media hashes; a media change conservatively invalidates those revisions. The upstream accepted receipt does not imply the operator proved the correct vendor/version, so those are supplied separately by trusted provisioning. Do not fall back to a public log, a green badge or an unsigned receipt. This adapter does not call the private writer or change the existing workflow by itself. The separately authorized writer/readback controller must persist the returned files then emit the trusted event, and the AI worker must be installed privately.

## Private worker interface

The trusted coordinator can call `phase2_worker.claim_job` with an exact admitted simulator scope, authenticated worker principal and pinned question/media object. It atomically assigns one worker, verifies the revision, and returns a task separately from a control token. Do not send the token to a model. The task projection excludes the original key and answer fields, and rejects known nested answer markers; that guard is not a substitute for a per-type allowlist and private model authorization. `submit` verifies the current assignment and the scoped saved evidence; `review` requires a different authenticated principal and records an immutable verdict for that job. There is no automatic reassignment, real model, authentication UI, answer apply, writing clearance or publication. Private orchestration must enforce separate identities, prompt and media access, and appropriate per-type validation before use with real exams.

### Private post-save event emitter

After authenticated private persistence and exact readback, the trusted controller
can invoke `phase2_emit_saved.emit_saved(captured, expected, accepted_receipt_sha,
bundles, events, question_ids)`. Provision separate owner-only bundle and event
directories on a local Linux filesystem that supports hard links and directory
fsync. This is a Python API, not a public CLI or a credential source. Pass only
the externally pinned digest and exact authorized scope returned by the existing
private writer/controller. An explicitly selected question must be a draft in the
saved disposition set; pass None only for a whole-saved-exam request.

The emitter writes digest-named metadata bundles, checks their readback, then
publishes a complete event with an atomic no-overwrite link. Replays verify saved
bytes and can finish an interrupted operation; conflicting bytes fail closed.
The consumer can process events independently. No answer or question contents,
network access, verdict changes, or release writes occur here. This API does
not install authentication, execute the writer, or authorize a real run.

Synthetic proof: `python -m pytest tests/test_phase2_emit_saved.py -q`.

The pinned private writer places the runner SHA in the verified
`native_package_safety.runner_sha` record. The adapter requires that field to
match trusted provisioning. A legacy top-level runner SHA, if present, must
agree; it does not substitute for the attested value.

## H5B-021

Regenerate old handoffs from trusted saved bytes. The pinned exam_metadata object contains vendor, certification, exam_code and name. The exam code must match the handoff exam. Each draft carries its original question key as id, positive integer version and domain. Reserved placeholders, diagnostic pdf-review- keys and repeated keys block admission and export. Unknown or held diagnostics remain private. Never generate replacements from row positions.
