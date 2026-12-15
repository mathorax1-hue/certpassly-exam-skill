# Phase 2 evidence-only handoff

Phase 1 technical extraction preserves the source key but does not verify it.
The existing authenticated private writer admission remains required. The
worker packet pins the vendor, exam, version, run, question identity, revision,
handoff digest and signed save receipt digest. Original keys and answer objects
are omitted from worker packets. Rich source options have separate immutable
IDs and hashes, including same-text options at different positions.

## Evidence contract

The coordinator supplies the trusted source receipts and allowed official
hosts, never the worker. In addition to the exact job identity, a submission
contains `status: proposed`, one `question_evidence` record, and exactly one
`option_evidence` record per bound option (including its exact
`option_id` and `option_sha256`). Each record contains `references`
and `gaps`, at least one of which is nonempty. Each reference gives a trusted
`receipt_id`, a short exact `passage`, a `locator`, and a passage relation
`supports`, `contradicts`, or `context`. A relation labels one reference;
it is not a verdict about an option. Allowed gap codes are
`no_official_source`, `version_unclear`, `conflicting_sources`,
`scope_unclear`, `media_requires_review`, and `source_unavailable`.
If no trustworthy evidence exists, report gaps rather than guess.

The legacy queue names `answer_and_explanation` and `domain_mapping` are
routing identifiers only; both use the same evidence-only packet. Selected
answers, prose findings, explanations, and correctness fields are rejected.
Checks verify receipt bytes and exact quote presence in the saved snapshot.
A locator is a reader aid such as a section heading or paragraph identifier.
It is not independently resolved by this text checker and must not carry a
claim or answer. An independent reviewer checks its location and meaning.
Source interpretation and content correctness are not technical checks.
Query strings are disallowed except the three literal public selectors on
`https://help.salesforce.com/s/articleView`: a nine-digit `id`,
`language=en_US`, and `type=1`, once each and with no fragment. This version binds single-choice and multiple-select
items; other interaction types are blocked rather than guessed. Media or PDF
evidence needs its independently reviewed extraction pathway; it cannot pass
the text snapshot check.

An independent evidence-scope check pins the exact submitted digest. Phase 3
can read the resulting packet with `read_reviewed_evidence` after identity,
source revision, evidence schema, and exact digest rechecks. This check is
not an answer decision. Phase 3 alone decides correctness; Phase 4 writes
from that decision. The old Phase 2 answer readback fails closed. No research
endpoint writes a scoring key, publishes, or promotes.

Regression: `python -m pytest -q tests/test_phase2*.py`. Tests use synthetic
public fixtures only. Private exams, evidence snapshots, and keys stay private.
