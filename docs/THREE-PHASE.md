# Three-phase exam workflow

This is the permanent path from an owner PDF to a CertPassly site v2 draft. Scripts run first. AI is a later, bounded hook.

## Repository roles

1. Public `mathorax1-hue/certpassly-exam-skill` holds shared scripts, tests and rules only. No owner PDFs, keys, OCR text or run outputs.
2. Public `mathorax1-hue/exam` is the working Actions repo. The heavy job runs there so minutes bill to the public repository. It checks out private raw-exam with a PAT secret stored in exam, this skill, and the pinned upstream pipeline. Public logs print only counts and pass/fail. A leak-check step scans the captured run log and the published job log for question text, PDF media names, and secret prefixes, and fails the run if a match is found. It never prints the matching text. Start a run from private raw-exam (default) or by owner dispatch on exam. There is no pull_request trigger.
3. Private `mathorax1-hue/raw-exam` stores the owner PDF (Git LFS), rights statement, extract, fidelity reports, research notes and drafts.
4. Private `mathorax1-hue/ready-exams` receives only drafts that passed every gate, each with a provenance note naming the raw-exam commit. Auto promotion is off.

## Upstream pin

The technical runner is the public upstream `msaqlainhaneef1/certpassly-exam-pipeline` at reviewed commit `c8d4400598c225c6a32f029f28ca24429649edd6` (tag v1.3.1). Do not vendor that source. Use `scripts/bootstrap_upstream.sh` or `certpassly upstream-run`.

## Phase 1: technical, no AI, no web

```
python scripts/prepare_exam_workspace.py --raw-dir /path/raw-exam/exams/CODE --workspace /path/work --exam CODE
certpassly-pipeline --exam CODE --root /path/work --offline
```

Stages: intake, extract (local Tesseract OCR), export (site v2 plus the fidelity gate), validate_site, package. A question is exported only when word coverage is complete, two OCR passes agree, exactly one type rule matches, and the key comes from the PDF. Held items stay in `export/cannot-convert.json` and `export/fidelity.json`.

Items held only for OCR quality get one automatic retry: the cropped image is enhanced at about 3x (or a PDF page is rasterised at 350 dpi when there is no image), then both OCR passes run again. The item is exported only if the same strict fidelity gate passes. Each attempt is logged in `export/ocr-retry.json`. If that enhance retry still holds the item, a second scripted pass crops the question region from a 400 dpi PDF page render and reruns the same gate. If both scripted passes still hold the item, the AI vision hook may transcribe the held images. The hook stays off by default (`provider` none). The private raw-exam caller can enable provider groq. Groq uses model `qwen/qwen3.8-27b` at temperature 0, a strict transcription prompt, a timeout, retries, and a per-run call cap (default 50). On HTTP 429 it reads Retry-After or x-ratelimit-reset-tokens, or parses a "try again in Xs" message, waits that long (capped at 65 seconds, at most two waits per item), and retries. Calls are paced to a 6000 input-tokens-per-minute budget (of Groq's 7000 ITPM). Wait counts are stored in `export/ai-vision.json`. The API key is read only from `GROQ_API_KEY` and is never logged. Committed `exams/CODE/review/ai-reads.json` files are used unless the run sets `use_committed_ai_reads=false` (or `CERTPASSLY_USE_COMMITTED_AI_READS=false`). AI text is accepted only when every OCR word at confidence 90 or above from both passes appears in the AI text in order, the PDF text-layer words are covered, and type and key rules pass. Accepted items export with `reviewer_needed` true. The provenance note is stored in `export/ai-vision.json`, not in site-file fields the schema forbids. Otherwise the item stays on the review sheet with the AI text as a suggestion only. Every item that is still held is written to `export/review-sheet.json`, `.md` and `.html`, with the image path, OCR text, PDF text, hold reason, and empty `owner_text` / `owner_decision` fields. Those fields are never auto-filled.

Owner corrections are committed at `exams/CODE/review/owner-corrections.json` in raw-exam and are copied into the workspace `review/` folder. A row is applied only when `owner_decision` and a structured stem are both filled. Corrected items are exported as `owner_checked` and must still pass schema and type rules.

## Phase 2: research worklist (AI is a hook)

```
python scripts/build_research_worklist.py --exam CODE --export-dir /path/work/out/CODE/export --output /path/work/out/CODE/phase-reports/research-worklist.json
```

This lists held items, `answer_not_found` questions, and exam facts that still lack a saved official URL, sha256 and verbatim quote. It does not call a paid model. If an official URL is already known, `scripts/capture_official_source.py` may download that allowlisted page into private storage. Drive and social links are not official sources.

## Phase 3: content gate, site import gate, promotion

```
python scripts/check_content_gate.py --site-file /path/work/out/CODE/CODE.site-format.v2.json --output /path/work/out/CODE/phase-reports/content-gate.json
python scripts/map_exam_domains.py --questions /path/work/out/CODE/CODE.site-format.v2.json --domains /path/work/domains.json --mapping /path/work/review/domain-mapping.json --out /path/work/out/CODE/phase-reports/domain-mapping.json --out-questions /path/work/out/CODE/CODE.site-format.v2.json
python scripts/run_site_import_gate.py --sandbox /path/import-sandbox --site-file /path/work/out/CODE/CODE.site-format.v2.json --output /path/work/out/CODE/phase-reports/import-gate.json
python scripts/promote_ready_exam.py --exam CODE --site-file /path/work/out/CODE/CODE.site-format.v2.json --ready-root /path/ready-exams --raw-commit RAW_SHA --worklist ... --content-gate ... --domain-gate ... --import-gate ... --output ... --promote
```

Content writing is a documented hook. The gate checks authored explanations and page prose only, for typographic dashes, emoji, seller or competitor names, and review markup. Missing authored content blocks promotion. A fact used in authored text must have a complete receipt: official URL, sha256, date in Asia/Karachi, and verbatim quote. A fact without a receipt fails the content gate.

Domain mapping uses only two inputs: the official domain-name list `docs/musi/domains/<exam>.json`, which `prepare_exam_workspace.py` copies into the workspace as `domains.json`, and a reviewed mapping file (`review/domain-mapping.json`) that names one question at a time. A question gets a domain only when a reviewed row names that question and one official domain. No keyword matching, no token overlap, no guessing. If no reviewed row names a question, it stays `domain_unmapped` and promotion is blocked. The word `Unassigned` is never written. `scripts/check_domain_map.py` checks the map the same way without assigning anything.

The site import gate is a required local pre-promotion step. It is not run in GitHub Actions, because the website code must not be stored in the user's GitHub repositories. Run it on a throwaway copy of site commit `a3009daa5758a4401ceadd9cf765d8a36bff22bc`. That sandbox uses sqlite only, with `SITE_FORMAT_EXAM_V2=true` in its own `.env`. It must never use port 3306, the 8330 audit, production, or the original worktree. The importer command is `site-format:import` / `SiteFormatImporter`. Every exported question must be saved as a draft. A few questions are graded per type with `SiteFormatGrader`. The import-gate report must include the sha256 of the exact site v2 file being promoted. `promote_ready_exam.py` refuses promotion if the report is missing, is not `passed`, or the sha256 does not match that file.

Promotion still requires `--promote` after every gate passes, including zero held items, official exam facts, a passing local import-gate report with a matching sha256, and no `domain_unmapped` questions. Destination files include `provenance.json` and `PROVENANCE.md` with the raw-exam commit. `published` and `ready_for_publication` stay false.

## One-shot private runner

```
python scripts/run_three_phase.py --exam CODE --workspace /path/work --upstream vendor/certpassly-exam-pipeline --raw-dir /path/raw-exam/exams/CODE --sandbox /path/import-sandbox
```

Stdout is a counts summary only.


## Inbox, source versions, and question updates

Owner PDFs are dropped in private raw-exam at `inbox/<EXAM-CODE>/`. `scripts/inbox_ingest.py` hashes each file and records it in `exams/<CODE>/sources.json`. A duplicate sha256 is skipped. A new code creates `exams/<CODE>/`. An existing code with a new file becomes a new version. Every version is kept under `source-versions/vN/` and is never deleted. Inbox files are moved to `inbox/<CODE>/ingested/` after they are processed. The script prints counts only.

On each technical run, `scripts/question_fingerprint.py` builds a stable sha256 from the PDF-derived extracted item: normalized stem, choices, and answer. Type, held or exported status, and AI-read or type-builder wording in the site file are not part of the identity. Letter answers (A/B/C/D) and numeric `answer_key` values are canonicalized to the same form. Incoming extracted file IDs are kept when they are free, so a held item is not shifted to the end of the index. Held items are stored in the index with `export_status` held or exported; a held-to-exported move with the same PDF content is `same`, not `changed`. It classifies each item as same (keep the old ID and prior review), changed (keep the ID, mark changed, and regate), new (allocate a new ID that never reuses a retired key), or retired (old items that are missing; never deleted without owner approval). In-batch or cross-PDF duplicate fingerprints are kept once. A leak-safe change report (JSON and Markdown, IDs and hashes only) is written next to the public summary. Counts for same, changed, new, retired, and duplicate are included in `public-summary.json`.

`scripts/seed_exam_index.py` can register existing `source/` PDFs and build a hash-only `questions-index.json` from the latest run so a later unchanged rebuild reports `same`.

## Bulk builder

One owner-triggered action starts from private raw-exam and runs in public `mathorax1-hue/exam` so minutes bill to the public repository. `scripts/list_bulk_exams.py` selects inbox-new or source-changed exams by default (`new`). The owner may pass a comma-separated list, or `all` (every exam that already has a source PDF; do not use `all` by accident). The public workflow runs the technical phase in a matrix with `fail-fast: false` and a capped `max-parallel` (default 2). One failing exam never stops the others. `scripts/write_bulk_summary.py` writes `reports/bulk/<run-id>/summary.json` and `summary.md` with exported, held, failed, same, changed, new, and retired counts per exam. AI vision stays off by default (`provider` none). Public logs stay counts-only and the leak check stays on. Exams whose code starts with `TEST-` are never promoted.

## Upstream patches in Actions

The public three-phase workflow (and the disabled-by-default private fallback) checks out pinned upstream `v1.3.1` (`c8d4400598c225c6a32f029f28ca24429649edd6`). The earlier v1.3.0 skill patches (ligature repair, OCR retry, page-region and Groq vision, 429 pacing, question-type builders, and staging type builders) plus the generic choose-N `answer_count_mismatch` hold are in that tag. There are 67 patch files in `patches/upstream/` on top of v1.3.1 (fidelity fid-1 to fid-9, dedupe stage, type fixes, question-type sync, owner-confirm p040 to p044, env-var fix p045, researched letter keys p046). If a later fix is needed before the next upstream tag, add it as `patches/upstream/v1.3.1-*.patch`; the workflow applies those files in name order.

The fidelity coverage gate stays strict, except for the fid-7 waiver: when the key is certain from agreeing pixel methods and the question text (stem and choices) was built, the page-level OCR and coverage holds are waived, because a screenshot page scores its OCR and coverage over UI chrome that is not part of the question. The waiver is recorded in the fidelity report as `ocr_hold_waived`.

## ORDER-014 Phase 0 wiring (0.2.59)

- G1. `run_three_phase.py` resolves the owner-corrections file from the raw dir in both shapes. When `--raw-dir` already is the exam folder it reads `<raw-dir>/review/owner-corrections.json`. Otherwise it keeps the old `<raw-dir>/exams/<CODE>/review/owner-corrections.json` form. The explicit `--corrections` flag always wins.
- G2. `prepare_exam_workspace.py` also copies `review/<run>/answers.json` plus `review/<run>/items/*.json`, preserving the run subdir, so a committed owner answer reaches the next build. `run_three_phase.py` falls back to the workspace review dir when `--review-dir` is not given.
- G3. `run_three_phase.py` defaults to `exams/<CODE>/review/receipts/` and the host list in `exams/<CODE>/research/official-hosts.json` when the flags are absent and the files exist. When the files are absent, behavior is exactly as before.
- G4. `scripts/build_template_v1.py` builds the Template v1 (Lane A) JSON for single_choice, multiple_select and true_false from the v2 site file, authored explanations and receipts. A question with any required field missing is left out with its reason, never filled by guessing.

## ORDER-022 Template v1 site importer shape (0.2.69)

- The builder output is exactly the shape the site importer reads (`exam:template validate` rules, copied in Python in `tests/test_template_v1_site_shape.py`). Header values are objects, not strings: vendor is `{slug, name}` with the slug from the catalog vendor_slug and the name from the config map `config/vendor_display_names.json`; certification is `{name, code}` from the official facts, using the exam code as the code when the official certification has no code; exam is `{code, name, slug}` with the official exam name; version is `{version_code, effective_date}` from the official guide date. Questions are a top-level flat list, not nested inside sections. Each question carries a topic key defined in sections, a type of single_choice, multiple_select or true_false, a difficulty, a prompt, options with letter and is_correct taken from the v2 site file answer_key, an explanation of 50 or more characters, and at least one reference with title, https url and date-only verified_at (the title comes from the saved receipt HTML). A section is `{number, name, weight_percentage, topics}` and its name equals the v2 domain name character for character; a question topic is its mapped domain. If the official guide gives no domain weight, the builder writes no file that looks valid: the left-out report carries status blocked with reason `missing_official_domain_weights`, and the run holds the step instead of inventing a weight or writing 0. A slug with no map entry holds with reason `vendor_display_name_missing`. The runner stores the left-out report in the run folder either way.
- G5. Vendor links go to `<CODE>.references.sidecar.json` next to the site file, not into `answer.references`. `verify_site_schemas.py` checks link domains (only certpassly.com by default) and fails a v2 file carrying a vendor link. Schema check: `python scripts/verify_site_schemas.py --site-file <file> --schema docs/musi/site-types/04ff67b84/question.schema.json --types-dir vendor/certpassly-exam-pipeline/reference/site-format/v2/types`. Do not pass `docs/musi/site-types/04ff67b84` as `--types-dir`: it holds only the main schema, no per-type files, so every question fails with `type_schema_missing`. Omitting `--types-dir` uses the vendor reference dir by default.
- G6. An owner answer applied to an item the text gate then holds is listed in the run report `owner_confirmations` under `held_by_gate`, with its count, question keys only.

## ORDER-014B Phase 1 (0.2.60)

- Env vars: `CERTPASSLY_SKILL_ROOT` is the upstream checkout (it holds `reference/site-format`). `run_three_phase.py` points it at `--upstream`. The receipt gate readers use their own variable, `CERTPASSLY_RECEIPT_SKILL_ROOT`, which points at the skill folder. Never point `CERTPASSLY_SKILL_ROOT` at the skill folder: run_pipeline.py preflight then fails with "site-format v1 not found" (Run A 47458279926).
- Researched keys load for yes_no_matrix (yes/no values), single_choice, true_false and image_based_choice (one option letter), and multiple_select (at least two option letters). A letter key travels through `answer_raw` to the export, stays marked "researched, not owner-confirmed", and never overrides a fidelity hold. Every other type is skipped.
