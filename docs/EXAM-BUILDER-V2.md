# Exam Builder v2: deterministic Phase 1–4 pipeline

The v2 command creates private review packages. It does not promote, publish,
or import into a live site. Keep all jobs, caches, snapshots, keys and outputs
outside this public repository.

## Commands

Resolve the catalog before building:

```bash
python scripts/complete_exam_builder.py aliases --fleet PRIVATE_FLEET \
  --cache PRIVATE/reuse.sqlite --output PRIVATE/aliases.json
```

Run all four phases:

```bash
python scripts/complete_exam_builder.py v2 --job PRIVATE/job.json \
  --evidence-store PRIVATE/official-evidence --cache PRIVATE/reuse.sqlite \
  --output PRIVATE/run-1 --keys PRIVATE/keys --trust PRIVATE/trust.json \
  --batch-size 20 --token-budget 24000 \
  --media-backup-root PRIVATE/media-backups \
  --site-root SITE --site-artisan-template PRIVATE/artisan.php \
  --site-template-root PRIVATE/site-template --site-template-db PRIVATE/site.sqlite
```

Use `--snapshot-manifest PRIVATE/snapshots.json` instead of
`--evidence-store` to ingest official snapshots, skipping retired exams.
`--offline` forbids model calls. `--prior-package PRIVATE/package` reuses
decisions from a verified signed package. `--select EXAM` limits the job.
After a rate or usage limit, the command stops without retrying. Resume into a
new output directory with the same job and `--resume PRIVATE/run-1`.

Other commands:

```bash
python scripts/vendor_syllabus.py --store PRIVATE/official-evidence --exam SYN-100 \
  --output PRIVATE/syllabus.json --content-pack PRIVATE/content-pack
python scripts/preflight_hygiene.py extract --pdf PRIVATE/input.pdf --output PRIVATE/extracted
python scripts/preflight_hygiene.py check-job --job PRIVATE/job.json --output PRIVATE/intake.json
python scripts/builder_telemetry.py scan . --staged
python scripts/builder_telemetry.py report --audit PRIVATE/run-1/audit.jsonl --output PRIVATE/telemetry.json
```

Exit code 0 means success. Exit code 2 means an exam was held, paused, or a
check failed. Excluded and retired exams are recorded and skipped.

## Pipeline

1. Resolve canonical exams and aliases. Exclude CKA, 300-740, 312-50V13, CEH,
   CY0-001 and their aliases. Filter retired exams and hold swapped PDFs.
2. Phase 1 extracts PDF text, images and vector diagrams with poppler, restores
   hash-bound media, and checks structure, images and duplicate stems.
3. Phase 2 and Phase 3 author and independently verify each uncached question
   once per canonical group. Prompts start with a fixed prefix for each role.
   Standard passes use low reasoning. Only flagged questions use high reasoning.
4. Phase 3 and Phase 4 generate the five-schema Content Pack, scan for secrets,
   sign with two Ed25519 keys, run isolated site importer checks and verify both
   signatures for every exam, including aliases.

The output contains `aliases.json`, `intake-check.json`, `checkpoint.json`,
`audit.jsonl`, `telemetry.json` and one signed package per completed exam.
Unpublished official metadata remains null.

## Dependencies and tests

Use the existing pinned builder environment. Python 3.11+, PyMuPDF, Pillow,
jsonschema, poppler-utils, PHP with sodium and SQLite, and OpenSSL 3 are required.
No additional service or account is required.

```bash
python -m pytest tests/test_exam_builder_v2.py tests/test_vendor_syllabus_v2.py \
  tests/test_preflight_hygiene_v2.py -q
```

A technical pass is a private review result. It is not independent human review,
release approval, or acceptance into the live site.
