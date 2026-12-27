# Phase 4: private explanation drafts

Phase 1 preserves the supplied question and key. Phase 2 collects evidence.
Phase 3 determines the supported answer without modifying the original. Phase 4
writes a private explanation referencing the jointly endorsed evidence. It
does not approve release, modify scoring, or export to the website.

## Trusted builder entry points

Use `scripts/phase4_writer.py` inside the private controller's trust boundary.
This is a Python API, not a public CLI or automatic prose generator. Callers must
supply only the signed and verified private admission, original exact questions,
trusted receipt files and host allowlist, and configured public key registries.
The registries must come from the operator, never the draft submitter. Signing
credentials remain separately controlled. Distinct keys and identities are
necessary but do not prove independent human review or grant content rights.

1. Call `plan_batch(queue, bundle, trusted_digest, questions, media, receipts,
   root, hosts, phase3_keys, author_keys, editor_keys, rules_sha256)`. The private
   handoff manifest must agree with the matching queue admission and receipt pin.
   The planner accounts for every original occurrence. For a section, give
   `question_ids` as an exact list of retained question IDs. Unselected items,
   original holds and duplicate links remain visible and cannot enter writing.
   The question mapping contains current verified private records only.
2. For each ready row, call `prepare_draft` with its exact private scope and
   trusted inputs. Read the returned byte-pinned writing brief. Draft an original
   explanation and a distinct rationale for every correct and incorrect option,
   in the original choice order. Cite only jointly endorsed evidence for the
   specific question or option. Recheck source scope and what the citation
   actually establishes. Do not guess when a source is missing. Keep public
   marketing and SEO separate.
3. Sign the draft using `draft_message` and use `submit_draft`. The coordinator
   checks exact option IDs and digests, scope, evidence, the pinned brief, style,
   role separation, and signed saved bytes. `read_draft` verifies current saved
   bytes; rerun `plan_batch` to resume instead of generating new copies.
4. Each independently authorized AI editor checks factual support, all choices, original
   writing and rights scope in private. Use `review_message` and `record_review`
   for each signed pass with the [Decision 30 audit](PHASE3-INDEPENDENT-VERIFICATION.md#decision-30-signed-audit-format).
   Private acceptance requires all configured editor keys and at least two independent
   approvals for the same bound draft. A single approval stays held. Conflicting
   outcomes need adjudication. Legacy single reviews require re-verification.
   A return can route to Phase 1 (source), Phase 2 (evidence),
   Phase 3 (verdict), Phase 4 (prose), or rights review. Only an explicit
   editorial rewrite permits a new draft under the same handoff. Old bytes remain.

Missing evidence, missing receipts, unresolved verdicts, and tampered draft
bytes cannot advance. Only the current text single-choice and supported
choose-N multiple-select verifier lanes are available. This code checks source
binding and signatures; it cannot establish factual meaning, rights, or human
independence. Every output remains private and unpromoted.

## Synthetic verification

From the Skill root with Python 3.11+ and Ed25519-capable `/usr/bin/openssl`:

```sh
python -m unittest discover -s tests -p test_phase4_writer.py -v
python -m unittest discover -s tests -p test_tool_registry.py -v
python scripts/verify_tool_registry.py
```

The same-exam fixture passes two eligible questions (one corrected choose-two)
through reviewed evidence, signed verification, private drafting and readback.
The hold and linked duplicate never enter writing. Negative tests cover exact
scope, wrong pins, missing evidence, invalid signatures and changed saved bytes.
No real exam content, external service, or credentials are used.
