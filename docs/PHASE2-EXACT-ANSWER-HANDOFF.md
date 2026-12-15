# Phase 2 exact question, option and answer handoff

Review candidate; only use from the private controller after the signed package
is saved and read back. Phase 2 queue admission retains the originating signed
receipt digest alongside the handoff manifest digest. Workers cannot assign a
legacy unbound row. Re-admit it through the trusted path; do not fill missing
pins from a worker or reuse an old assignment.

Each worker task carries vendor, exam, approved version, run, job kind, full
question ID, exact revision (including the original answer and media hashes),
handoff SHA-256, signed receipt SHA-256 and a binding digest. The original
answer and owner key are not sent. Each option has a deterministic scoped
identifier and a hash over its precise source position and rich payload.
Matching text, initials, display labels and shared suffixes are never joins.

For the single-choice and multiple-select pilot types, an answer proposal
contains that same task identity and `answer: {"choices": [
{"option_id": "...", "option_sha256": "..."}]}`, alongside the explanation and
trusted evidence references. The builder rejects foreign, stale, changed or
duplicate choices, and enforces any explicit selection count. Other answer
types need a format-specific binding before use. Domain tasks cannot carry an
answer object.

The independent reviewer must provide the exact proposal SHA-256 returned by
submission. After a verified decision `read_reviewed_answer` checks the
current private source question again and returns the selected zero-based
positions and proposal hash as a bound candidate. It does not set readiness,
edit the source answer, import, or publish. The evidence verifier and reviewer
remain responsible for the underlying correctness, not the hash.

Tests: `python -m pytest -q tests/test_phase2*.py` with the builder test
dependencies. Use public CI only with generated fixtures; real draft files,
answers, proofs and reviewer data stay private.
