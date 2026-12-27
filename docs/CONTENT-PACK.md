# Draft Content Pack v1

Use a private existing directory outside the public checkout. Run from the builder root with the existing Python 3.11+ environment. The local tests used jsonschema 4.26.0 and pytest 9.2.0. Use the same pinned PyMuPDF environment for PDF extraction on capture review and validation. No installation or AI service is needed in the supplied environment.

## Phase 1

```sh
python scripts/content_pack.py fetch PRIVATE_BUNDLE microsoft source1 https://learn.microsoft.com/en-us/
```

The vendor argument is a slug from config/official_vendor_hosts.json. The command prints a source object containing id, final URL, sha256, captured_at and content_type. Use that identical object in facts.json and on each citing page. Capture does not edit JSON files. Keep source bytes and receipts private.

Only HTTPS on port 443 is supported. Every hop must use an exact configured host for this vendor. The client rejects nonpublic DNS answers, connects to the checked address and verifies TLS against the host. It makes at most five requests with a 30-second CLI deadline, 10-second socket timeout and 8 MiB body limit. HTML, plain text and PDF are supported. An exclusive read-only file named snapshots/<sha256>.bin is created. Existing files are never overwritten. Reuse verified existing bytes and their original source record on a repeat capture. Filesystem owners still need protected storage and backups.

## Phase 4

```sh
python scripts/content_pack.py validate PRIVATE_BUNDLE
```

Provide vendor.json as one object and certifications.json, exam-pages.json and study-guides.json as arrays. Each entry follows its corresponding schema in schemas/content-pack. The vendor slug selects the official host list. Use a null logo local_path until an admin uploads a local PNG or SVG. Keep fallback text available.

facts.json contains exactly two arrays named facts and sources. Their rows are the canonical union of page records keyed by id. Every page must include the facts it references and their sources. Use null for unknown exam details. Numeric domain weights must total 100 within 0.01. Ranges require all weights null and a feasible total.

Validation runs offline. It rehashes each binary and extracts text again using capture_official_source. Quotes must occur with matching case after whitespace normalization. Optional text sidecars are ignored. A hash and matching quote cannot establish source authenticity or whether the quote supports the fact. Retain provenance and review those separately. Optional questions and media stay outside this validator.

All pages are drafts. The validator checks relationships, locale SEO uniqueness, disclaimers, claims, held CKA content and JSON-LD restrictions. Product offers receive shape checks only. The site must independently verify visible pricing and apply PublicStructuredDataPolicy. No import, signing, rights attestation, promotion or publication occurs.

A successful validation prints a JSON object with status valid_draft and counts for pages, facts and sources. Both commands exit 0 on success, 1 on a held input or capture error and 2 on CLI argument errors. Diagnostics omit private content.

## Local builder regression harness

```sh
python scripts/builder_parity.py > PRIVATE_RESULTS.jsonl
python -m pytest -q tests/test_content_pack.py tests/test_builder_parity.py
```

The harness uses the invoking interpreter, pytest, OpenSSL and PHP. It runs the synthetic admission, verifier, writer and site gate suites even if an earlier suite fails. Each stdout line records suite, command and exact exit_code. Pytest output goes to stderr. Exit 0 means all subprocesses returned 0, otherwise 1. Inspect skips separately. It never invokes a live site importer. Use a fresh private results path.
