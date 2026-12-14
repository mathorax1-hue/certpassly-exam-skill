# t183 Builder candidate packet

One pinned candidate on `musi/t128-integration`. Parent candidate
`6f439a94cf3e48b820e5392fb1ccb7cf6c0ac3d2`, itself on integrated head
`35640fad2b79a0b8d8ae6b78a406917389ec0167`. The exact new head is
named in the completion report
`reviews/2026-12-11/t152/builder-t183-complete.md` on raw-exam
review-inbox; a branch name is never the pin.

## What is in

- t114 MM fixes, exact ID join, bare ID fail closed, p076 to p085
  patch stack, prepare_vendor_tree, regenerate_manifests, lab
  emission, typed duplicate_of evidence, t134 intake gate, reporting,
  honest status, failure diagnostics.
- Strict package integrity in the finalizer after reconciliation and
  before any promoter call; direct promoter refuses without passing
  integrity bound to the site hash; empty package and zero inventory
  fail; first-pass holds preserved.
- Reusable helpers with synthetic tests: `scripts/paced_fetcher.py`
  (batched pauses, checkpoint resume, simulated 429 hard stop, cache
  tamper, call budget), `scripts/writer_lease.py` (one writer lease,
  stale lease, idempotent reducer digest), `scripts/package_staging.py`
  (deterministic staging inventory, pin verify, tamper verify,
  ready-exams and secret name refusal). Registry entries in
  `config/tool-registry.json`.
- `docs/CI-RUNNER-SAFEGUARDS-PROPOSAL.md`: text proposal only, no
  `.github` change.

## Left out, with reason

- p077 one-entry multiple_select waiver: OD-12 standing hold.
- Duplicate builder p078 copy: candidate copy kept.
- Bare ID fallback: conflicts with fail-closed resolution.
- Merge, release, hosted CI, runner change, dispatch, rerun,
  publish, promotion: separate named owner decisions, none taken.

## Proof gates

- Patch stack: `prepare_vendor_tree.py` from vendor pin
  `c8d4400598c225c6a32f029f28ca24429649edd6`, 102 patches in name
  order, 0 failures, loader importable.
- Full offline suite and targeted strict negatives: exact counts in
  the completion report. Prior local passes are not hosted CI;
  hosted CI remains 0 of 0 until OD-01 is approved for one exact SHA.
- Independent checker: Codex verifies exact bytes and control
  results. Builder does not sign its own candidate.
