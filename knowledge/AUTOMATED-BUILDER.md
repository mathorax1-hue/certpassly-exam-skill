# Automated private exam preparation

All outputs containing exam questions must stay outside this public repository.
The draft builder produces unsigned drafts. The separate completion command can sign private review packages. Neither command promotes or publishes exams.

## Intake

\`scripts/smart_intake.py check\` compares PDF headers with the declared exam.
\`scripts/smart_intake.py prepare\` creates a separate intake workspace from a
hash-bound mapping. Supported mappings are swaps, version reconciliation and
identity aliases. Original manifests and PDFs remain unchanged.

\`scripts/fleet_recovery.py\` uses the FMVA parser for FMVA sources and accepts
\`--identity-alias\` and \`--visual-reviews\`. \`scripts/visual_review.py\` renders
diagram and table pages at high resolution and creates OpenCV crops and OCR.
OCR alone never clears a visual hold. A transcription must identify the source
hash and page. Partial transcriptions remain held.

## Deduplication

\`scripts/question_reuse.py report --fleet PRIVATE_RUN --output PRIVATE_REPORT.json\`
reports unique questions, duplicate catalog entries, retired entries and overlap
between different certifications. The SQLite cache stores only independently
verified domains and explanations. Reuse requires the same vendor and official
domain set, and the orchestrator also requires the same official snapshot.

## Official snapshots

\`scripts/official_snapshots.py ingest --snapshot-manifest MANIFEST --output PRIVATE_DIR\`
validates externally collected official pages. Each manifest entry records the
exam, vendor, official title and code, HTTPS URL, final URL, relative file path,
SHA-256, content type, ISO-8601 capture time and collector. The ingestor checks
the vendor allowlist, integrity, freshness, identity and syllabus. A hash proves
file integrity; the collector remains responsible for provenance. Live HTTP
capture continues to use the unchanged public-IP and TLS checks in
\`scripts/content_pack.py\`.

## Orchestration

\`\`\`bash
python scripts/automated_builder.py --job /private/job.json \
  --snapshot-manifest /private/official/manifest.json \
  --cache /private/reuse.sqlite --output /private/run-1 \
  --author codex --batch-size 40 --workers 4
\`\`\`

The job has this structure:

\`\`\`json
{
  "schema": "automated-builder-job-v1",
  "question_schema": "/private/question.schema.json",
  "ocr": true,
  "exams": [
    {
      "exam_code": "SYN-100",
      "manifest": "/private/SYN-100/manifest.json",
      "source_dir": "/private/SYN-100/source"
    }
  ]
}
\`\`\`

Optional exam fields are \`existing\`, \`previous_recovery\`, \`identity_alias\`,
\`visual_reviews\`, \`domain_mapping\`, \`holds\` and \`protected_keys\`.
Use \`--evidence-store\` instead of \`--snapshot-manifest\` to reuse an existing
evidence store. Use \`--author cache-only\` to make no model calls.
Add \`--site-artisan\` and \`--site-root\` for an optional site dry run.

The pipeline runs Phase 1, checks official evidence, looks up cached questions,
authors missing content with low reasoning, and runs a separate verification
prompt. Flagged questions receive at most one high-reasoning pass. A model or
usage failure stops further model calls. Verified questions remain cached for
later runs. \`audit.jsonl\` is a hash-chained audit log.

When every question passes, the pipeline generates and validates the five
Content Pack files. Formal Phase 2-4 status remains held until the existing
trusted controllers record authenticated handoffs and independent signed
approvals (HARD-SIGNING-075 and HARD-SIGNING-076). Content-check results are
reported separately and do not replace those signatures.

## Private completion and verification

Use `python scripts/complete_exam_builder.py --help` for the job, evidence store,
cache, prior audits, restricted key directory, trust registry and isolated site
arguments. Use a fresh private output directory. Completion can invoke Codex,
update the cache, sign private packages and stage against a disposable SQLite
copy. It requires the builder environment, Pillow, PHP with sodium and SQLite,
and OpenSSL 3. Keep the two distinct signing keys in a mode 0700 directory
with mode 0600 files. Supply public trust independently of the package.

Run `python scripts/signed_exam_package.py PACKAGE --trust TRUST` for offline
verification. Exit 0 reports private technical success. A held package returns
2. An isolated canary provides no human review, release or live import approval.

### Regression record

- Reordered choices shared a canonical cache hash but had different answer
  indexes. Triage now groups by choice order too. Later cache hits retain the
  prior triage audit so verification can trace both model runs.
- Attaching an extracted diagram changed the learner hash after verification.
  Validation now reproduces the answered source hash and checks the attached
  image separately against source extraction, the question audit and both runs.
- The unsigned status summary could contradict the signed result. Verification
  now compares it to the derived status. Missing correction quotes and unresolved
  initial holds block signing. The canary checks live table counts during staging
  and detects dry-run writes.
- Inline first headings and numbered sections could drop syllabus weights.
  Parsing now recognizes these forms inside the outline and retains source quotes.

Reproduce locally with `python -m pytest -q tests/test_signed_exam_package.py tests/test_automated_builder.py tests/test_tool_registry.py`.
These fixes have synthetic coverage. Live integration and release review remain separate.

### Isolated question import and duplicate triage

An empty SQLite clone rejected the question dry run because content-pack staging creates no live exam. Resolved locally by seeding inactive draft prerequisites from the pack after the other checks, only on the clone. Every input revision must return would_save and the database digest must remain unchanged.

Duplicate catalog entries previously repeated model work because only accepted answers were cached. The optional --prior-triage DIRECTORY STORE AUDIT input reads private saved decisions and a verified audit chain. Both passes skip matching high-effort quarantines only across distinct exams with identical snapshot, domain scope, ordered content, answer and extracted images. Provenance stays in private triage and audit output. This grants no release authority and adds no dependency.

Reproduce with python -m pytest -q tests/test_signed_exam_package.py tests/test_automated_builder.py. Local regression coverage includes inactive domain binding and a duplicate run with unusable model objects.
