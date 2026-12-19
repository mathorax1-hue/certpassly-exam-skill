# Reusable tool hub: commands and evidence schemas

**Canonical repository:** https://github.com/mathorax1-hue/certpassly-exam-skill

This is the single catalog for new reusable CertPassly tools. Before writing any new tool, search [config/tool-registry.json](../config/tool-registry.json), relevant modules under src/certpassly/, scripts/, and the test suite. Avoid duplicate implementations. A command must have synthetic regression tests, documented dependencies, and a known failure mode.

## Private conversation master archiving

The reusable script scripts/append_conversation_history.py receives an existing private master and a provenance-marked event batch. Run a preview first, then --apply to atomically append to the SAME file. See docs/CONVERSATION-ARCHIVE-PROTOCOL.md for exact commands and post-commit/library verification. Do not add confidential master JSON to this public repo.

## Core commands

From the repository root, with Python 3.11+:

| Command | Use | Writes? |
|---|---|---|
| python -m certpassly.cli doctor --json | System tool/optional dependency inventory | No |
| python -m certpassly.cli run --plan config/pipeline.example.json | Run/resume trusted plan | Local ignored work and SQLite |
| python -m certpassly.cli status | Inspect checkpoint state | No |
| python -m certpassly.cli verify-evidence --input PRIVATE/dossier.json --strict | Structural bank and learner-media privacy audit | Optional private output |
| python scripts/audit_question_evidence.py PRIVATE/active-question-review-ledger.json | Preflight current private review ledger schema | No by default |
| python scripts/audit_option_evidence.py --input PRIVATE/option-dossier.json | Check every selected option and distractor for source fields and order | No by default |
| python scripts/verify_saved_receipts.py --private-dir PRIVATE/official-pages --allow-host learn.microsoft.com | Rehash saved pages and recheck receipt quotes without network | Read-only; optional private report |
| python scripts/reconcile_visual_roles.py --input PRIVATE/visual-roles.json | Separate active and superseded screenshots; catch role and learner-safety errors | No by default |
| python scripts/capture_official_source.py --help | Download and SHA-256-hash an allowlisted official page, verify proof quote | Private snapshots only |
| python scripts/unpack_artifact_tree.py PRIVATE/archive.zip PRIVATE/unpacked | Expand nested artifact ZIP into folders with a checksummed file manifest | Private directories only |
| python scripts/verify_tool_registry.py | Ensure tools, tests and policy entries exist | No |
| python scripts/check_public_safety.py | Scan tracked public file paths | No |
| bash scripts/bootstrap_upstream.sh | Fetch exact legacy runtime revision into ignored vendor/ | Network and ignored vendor/ |

If installed as a package, use certpassly rather than python -m certpassly.cli. See [dependencies](DEPENDENCIES.md) and [operator workflow](INTEGRATION-PLAYBOOK.md).

## Phase 1 private PDF evidence intake

Run `scripts/phase1_pdf_intake.py` for hash-pinned native text, image crops, offline OCR,
and optional source-bound review candidates. See [the operator guide](PHASE1-PDF-INTAKE.md).
Do not submit its review-only draft to the site importer.

## Phase 1 private practical task intake

Use the [practical builder checklist](PHASE1-PRACTICAL-TASKS.md) for the local written-review pilot.
This lane never invokes a shell from source content and never creates site-importable questions.

## Phase 4 private builder coordinator

Use the [Phase 4 API and test procedure](PHASE4-PRIVATE-WRITER.md) to plan a
whole admitted exam or an exact question selection and verify saved private
drafts. This module has no public CLI, network transport, or release mode.

## Official source capture (real output remains private)

    python scripts/capture_official_source.py \
      --url "https://learn.microsoft.com/en-us/example" \
      --allow-host learn.microsoft.com \
      --id q001-optionA-doc1 \
      --quote "Exact short passage copied from the downloaded page" \
      --private-output-dir /path/to/PRIVATE/raw-exam/exams/AB-900/evidence/official-pages/

The script requires the quote to actually occur in the downloaded visible text, then saves source bytes and a JSON receipt. The receipt includes final URL, SHA-256, content length, timestamp, quote and capture mode. It does not approve an answer. If downloaded pages are unavailable, --offline-file marks the origin as unverified rather than pretending a live fetch took place. No automated source claims should be made from offline mode alone. Redirects must remain inside the explicitly allowed domain set.

**Important:** Avoid running this on the public CI runner with real owner question evidence or saving snapshots in this public repository. Downloading source bytes establishes provenance of the bytes; it does not establish that the page makes a correct answer.

## Option-by-option dossier (JSON schema example; synthetic only)

    {
      "exam_code": "SYN-100",
      "official_hosts": ["learn.microsoft.com"],
      "questions": [{
        "id": "q001",
        "options": [
          {"id": "A", "text": "Synthetic option A"},
          {"id": "B", "text": "Synthetic option B"}
        ],
        "option_order": ["A", "B"],
        "selected_option_ids": ["A"],
        "option_reviews": [
          {"option_id": "A", "verdict": "supported", "rationale": "Why selected",
           "sources": [{"url": "https://learn.microsoft.com/example",
                        "sha256": "<64 lowercase hex characters>",
                        "quote": "Literal matching vendor excerpt",
                        "capture_mode": "downloaded"}]},
          {"option_id": "B", "verdict": "contradicted", "rationale": "Why not selected",
           "sources": [{"url": "https://learn.microsoft.com/example",
                        "sha256": "<64 lowercase hex characters>",
                        "quote": "Literal supporting vendor excerpt",
                        "capture_mode": "downloaded"}]}
        ]
      }]
    }

Every option requires its own documented rationale and vendor source fields. A selected option must have a supported verdict; a nonselected option must have a contradicted verdict. Ambiguous or undocumented choices remain blocked. **The tool checks structure, not whether a quote is genuine or a rationale is scientifically correct.** Official source receipts and explicit reviewer checks provide the next layers of verification.

For screenshot-based questions, add the optional "visual" object in the same question:

    "visual": {
      "question_prompt_sha256": "<64 lowercase hex>",
      "answer_reference_sha256": "<64 lowercase hex>",
      "original_row_order": ["r1", "r2"],
      "reviewed_row_order": ["r1", "r2"],
      "obscured_answer": false,
      "image_meaning_reviewed": true
    }

These are assertions to audit against private image evidence. The script does not inspect image pixels or establish who reviewed them. Never infer obscured dropdown or matrix selections.

## Active versus superseded image reconciliation

    {
      "exam_code": "SYN-100",
      "active_questions": [{"id": "q001", "expected_roles": ["question_prompt", "answer_reference"]}],
      "images": [
        {"id": "active-question", "owner_question": "q001", "role": "question_prompt",
         "sha256": "<64 lowercase hex>", "owner_state": "active", "learner_visible": true},
        {"id": "active-answer", "owner_question": "q001", "role": "answer_reference",
         "sha256": "<64 lowercase hex>", "owner_state": "active", "learner_visible": false,
         "reviewer_only": true, "visual_answer_verified": true},
        {"id": "old-answer", "owner_question": "q999", "role": "answer_reference",
         "sha256": "<64 lowercase hex>", "owner_state": "superseded", "learner_visible": false}
      ]
    }

Superseded images are inventoried separately, never counted as active. Any active owner mismatch, absent expected role, answer-reference learner leak, or unreviewed answer meaning blocks. Image metadata consistency is not image authenticity, content accuracy, reviewer approval, or permission to publish.

## What counts as verification?

A green unit test proves only code behavior on synthetic fixtures. A source hash proves the saved bytes were hashed, not that a fact is correct. Matching owner screenshots proves image integrity, not answer truth. An AI-supported choice check is not independent human review. A private ready-exams draft requires all original technical gates, source and option evidence, visual checks, an independent verifier and the required real reviewer approvals. The live website is a separate process.

## Build once, reuse everywhere

For each new tool:

1. Search the tool registry and existing modules for equivalent behavior.
2. Write a short failure case using synthetic inputs first; do not publish private fixtures.
3. Implement the smallest generic adapter or module, with no implicit release authority.
4. Add tests in tests/test_<tool>.py and tool-registry entry with dependency info.
5. Run PYTHONPATH=src python -m unittest discover -s tests -v, python scripts/verify_tool_registry.py, and python scripts/check_public_safety.py.
6. Commit the source, regression test and corrected guide; confirm green CI at the exact commit.
7. Update knowledge/ with real failure, root cause, proof and follow-up; update private handover only with confidential evidence pointers.
8. Review and explicitly approve new dependency versions and any private workflow pin changes; never silently replace protected release gates.

No special cloud service, background monitor, live importer or hidden GitHub permission is provided by installing these tools.

## Three-phase technical tools

See [THREE-PHASE.md](THREE-PHASE.md) for the full path. New shared commands:

- `python scripts/prepare_exam_workspace.py --raw-dir PRIVATE/exams/CODE --workspace PRIVATE/work --exam CODE`
- `python scripts/build_research_worklist.py --exam CODE --export-dir PRIVATE/export --output PRIVATE/research-worklist.json`
- `python scripts/check_content_gate.py --site-file PRIVATE/CODE.site-format.v2.json --output PRIVATE/content-gate.json`
- `python scripts/map_exam_domains.py --questions PRIVATE/exam.site-format.v2.json --domains PRIVATE/domains.json [--mapping PRIVATE/review/domain-mapping.json] --out PRIVATE/domain-mapping.json --out-questions PRIVATE/exam.site-format.v2.json`
- `python scripts/check_domain_map.py --questions PRIVATE/exam.site-format.v2.json --mapping PRIVATE/review/domain-mapping.json --domains PRIVATE/domains.json --output PRIVATE/domain-map-check.json`
- `python scripts/check_writing_rules.py --input PRIVATE/page.json [--output PRIVATE/writing-rules.json]`
- `python scripts/build_catalog_workbook.py --receipts PRIVATE/receipts.json --output-dir PRIVATE/workbook`
- `python scripts/verify_site_schemas.py --site-file PRIVATE/exam.site-format.v2.json [--output PRIVATE/site-schema-check.json]`
- `python scripts/run_site_import_gate.py --sandbox PRIVATE/import-sandbox --site-file PRIVATE/CODE.site-format.v2.json --output PRIVATE/import-gate.json`
- `python scripts/promote_ready_exam.py --exam CODE --site-file PRIVATE/CODE.site-format.v2.json --ready-root PRIVATE/ready-exams --raw-commit SHA --output PRIVATE/promotion.json`
- `python scripts/run_three_phase.py --exam CODE --workspace PRIVATE/work --upstream vendor/certpassly-exam-pipeline`

The site import gate runs only against a throwaway sqlite sandbox of website commit a3009daa5. It never uses port 3306, the 8330 audit, or production. Promotion stays a separate, explicit step.
