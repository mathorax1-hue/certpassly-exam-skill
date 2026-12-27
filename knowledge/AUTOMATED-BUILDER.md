# Automated private exam preparation

All outputs containing exam questions must stay outside this public repository.
These tools create private drafts. They do not sign, promote or publish exams.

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
