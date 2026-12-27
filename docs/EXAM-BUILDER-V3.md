# Exam Builder v3

Exam Builder v3 reduces AI review work before bundles are exported. It keeps the
existing v2 source, signing, forbidden-content, and isolated site import gates.
All configuration and output containing exam data must remain outside this public repository.

## Commands

    python scripts/exam_builder_v3.py plan --config PRIVATE.json --dry-run
    python scripts/exam_builder_v3.py plan --config PRIVATE.json --output NEW_PRIVATE_DIR
    python scripts/exam_builder_v3.py pass2 --config PRIVATE.json --bundle BUNDLE.json --pass1 PASS1.json --output PRIVATE_PASS2.json
    python scripts/exam_builder_v3.py ingest --config PRIVATE.json --validate-only
    python scripts/exam_builder_v3.py ingest --config PRIVATE.json BUNDLE_ID --stage-delivery
    python scripts/exam_builder_v3.py scorecard --config PRIVATE.json --output NEW_PRIVATE_DIR

The same CLI is available as python scripts/complete_exam_builder.py v3.
Exit code 0 means success. Exit code 2 means a validation failure or a held exam.

## Private configuration

The configuration uses schema exam-builder-v3-config-v1.

- catalog: canonical alias catalog. If omitted, the catalog is resolved from fleet.
- fleet: directory containing one recovery directory per exam.
- preflights: optional mapping from exam code to a prepared recovery directory or its parent.
- cache: existing verified reuse cache.
- evidence_stores: official evidence stores, in priority order.
- jobs: existing automated-builder job files.
- delivered_roots or delivered_packages: previously delivered signed packages.
- skipped and held: mappings from exam code to a recorded reason.
- historical_bundles and historical_responses: optional previous bundles for retrospective measurement.
- expected_catalog_size: optional scorecard count assertion.
- ingestion: repository, bundle directory, input and output directories under reviews/,
  delivery root, private state directory, local signing keys, trust registry, isolated site settings,
  and optional prior audits and packages.

Planning writes private bindings.json beside the exported bundles directory.
Ingestion reads that file automatically. Legacy v2 bundles need an
ingestion.bindings entry with preflight, evidence_store, and job.

## Behavior

1. Phase 1.5 checks source occurrences, forbidden content, and question structure.
   Any unresolved source occurrence holds the entire exam, as it does during signing.
2. Global normalized deduplication routes each unique question to AI once.
   Normalized fingerprints are routing links only. Original wording and exact hashes remain unchanged.
3. Pass 1 returns an exact official domain identifier and name pair.
   Pass 2 omits questions already quarantined after Pass 1.
   Every admitted question still requires independent two-pass verification.
4. Ingestion accepts committed v2 and v3 responses, applies the explanation linter before signing,
   builds aliases, verifies four signatures and twelve isolated site checks, and merges verified cache records.
5. Delivery is staged in the local review-inbox working tree. The CLI does not commit or push.

Linked duplicates are admitted only when existing exact cache or signed alias transfer rules allow it.
A normalized-only duplicate across different official evidence remains quarantined rather than
receiving a new, unsupported verification record. It is not sent to AI again.

Bundles are exported only for exams with verified official evidence and an automation job.
Other exams remain in the plan and scorecard with the missing requirement recorded.

## Dependencies and tests

Python 3.11+, jsonschema, and the existing Exam Builder v2 dependencies.
Run python -m pytest tests/test_exam_builder_v3.py.
