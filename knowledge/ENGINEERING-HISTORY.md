# CertPassly engineering history: failures, fixes, passes and open gaps

This is a **sanitized historical lessons ledger** for future AI sessions. No owner questions, answer options, exam screenshots, private source text, credentials, human identities or unverified answer corrections belong here. Consult private raw-exam handover and live workflow evidence for exact current status.

## 2026-11-11: stage progress mistaken for answer truth

**Observed:** The AB-900 pipeline processed 89 source slots, passed 15 of 15 technical stages, 64 formal validation checks and 4,135 bank checks. Independent release still blocked 89 unverified accuracy statuses and 55 human-review flags. The owner material includes visual item types requiring separate review.

**Root cause:** Structural correctness and generated content conformance do not establish factual correctness. An owner-highlighted key is a claim, not an independent reference.

**Permanent rule:** Track at least five distinct states: extracted, AI source-supported, all choices crosschecked, independent review approved, ready-exams release accepted. Never merge counts. Source URLs, quote and raw-byte SHA-256 are provenance fields; independent subject review remains separate.

**Prevention:** Central skill evidence and option auditors; independent protected release verifier. **Open:** current answer verification, reviewer sign-off and final gates.

Reference: https://github.com/mathorax1-hue/raw-exam/actions/runs/43071568426 (private, authorized access required).

## 2026-11-12: screenshots were double-counted across bank revisions

**Observed:** Active packaged media comprised 89 pixel-verified original screenshot references, previously grouped as 47 question and 42 answer references. Another 20 original image refs belonged to superseded owner items. Initial counts incorrectly mixed active and superseded items. Pixel matching alone did not establish what selected answers meant.

**Root cause:** Role reconciliation was not scoped to the active question ID set.

**Permanent rule:** Each screenshot needs immutable asset identity, owner question ID, role, active/superseded state, hash, learner visibility and image-answer review status. Report superseded count separately and block any reviewer-only leak. Preserve original matrix/dropdown row and option order.

**Fix staged and tested:** scripts/reconcile_visual_roles.py with tests/test_reconcile_visual_roles.py; image role metadata only, **not** a pixel or semantic accuracy engine.

**Open:** check full original PDF image/answer contents in the private repo; no AI review impersonation.

## 2026-11-12: source checks lacked complete archived proof

**Observed:** Private ledger once recorded 47 AI-supported crosschecks out of 89 but 0 independent release approvals. A subsequent private preflight reported 34 URL-bearing records without a saved source-hash field, outstanding source-key disputes, incomplete original PDF reinspection and missing human review.

**Root cause:** A link or an AI justification is not itself a downloadable, hash-verified source snapshot, a complete option-by-option rationale or an accountable approval.

**Prevention tools:** scripts/capture_official_source.py (HTTPS allowlist, max-size, SHA-256, exact quote-in-visible-page check, distinguishing downloaded vs offline origin); scripts/verify_saved_receipts.py (offline rehash and quote check from saved bytes, no fabricated origin); scripts/audit_option_evidence.py (all original options, rationale, source fields, rows); scripts/audit_question_evidence.py (private ledger preflight). All operate fail-closed and **do not** approve an answer.

**Open:** download real official pages privately, check every option, original images, conflicts and evidence; re-run independent release only after full eligible batch.

Private proof: https://github.com/mathorax1-hue/raw-exam/actions/runs/43184329405

## 2026-11-12: historical artifacts were hard to inspect when only zipped

**Observed:** A previous Actions result was available as nested artifact archives, difficult to browse and verify in GitHub.

**Fix:** A generic safe ZIP-to-directory extractor with path checks, nested expansion, collision checks and per-file SHA-256 manifest. Private [run 43184063276](https://github.com/mathorax1-hue/raw-exam/actions/runs/43184063276) populated a browsable recovery archive of 278 source workflow files, including 89 images and 132 JSON files.

**Rule:** Archive generated private evidence in organized directories and checked manifests, not only opaque ZIPs. Keep source originals unchanged. A hash proves byte identity, not correctness or independent approval.

**Reuse:** scripts/unpack_artifact_tree.py and tests/test_unpack_artifact_tree.py. This tool is generic and does not contain private files.

## 2026-11-12: GitHub App workflow permission failure

**Observed:** Public skill bootstrap [run 43087739001](https://github.com/mathorax1-hue/certpassly-exam-skill/actions/runs/43087739001) passed 27 synthetic tests, but Git rejected updating a workflow file from a token without workflow-writing rights.

**Fix:** Separate author-controlled workflow-file changes from routine content changes. Keep read-only public CI and push ordinary source through properly authorized actions. [Run 43088200619](https://github.com/mathorax1-hue/certpassly-exam-skill/actions/runs/43088200619) subsequently passed.

**Rule:** A green test suite does not mean the repository push succeeded; verify commit SHA, remote branch head and CI conclusion. See knowledge/GITHUB-ACTIONS-LESSONS.md.

## 2026-11-11 to 2026-11-12: private Actions runtime costs

**Observed:** Automatic multi-exam processing could fan out across dozens of eligible owner sources, consuming private runner credits before evidence was reviewed. Other sources were blocked for missing official mapping or source research.

**Fix:** Manual target exam selection, default one exam per run, public synthetic QA, bounded private job timeouts and retention, and reuse of valid stage artifacts. No repeated expensive test runs just to change a partial AI review draft.

**Rule:** Never weaken a gate, run a large batch or fabricate missing vendor blueprint weights to reduce CI time. Prefer targeted tests and explicit blockers.

## 2026-11-12: original upstream lacked available write access

**Observed:** The existing external pipeline was checked out by Actions, but the connected account could not push to that other owner's repo. Cross-repository checkout is not edit permission.

**Resolution:** Use mathorax1-hue/certpassly-exam-skill as the canonical, writable shared knowledge and tooling home. The older pipeline remains a pinned external compatibility dependency for existing established stages, until a legally permitted and tested replacement exists. Its root did not show a LICENSE at the last review; avoid unpermitted vendoring.

**Proven passes:** New generic preflight/archive helpers were validated by public processor CI [43183489036](https://github.com/mathorax1-hue/exam/actions/runs/43183489036), then integrated into this central skill with its own synthetic CI. No real private release gates were relaxed.

## 2026-11-12: Library master update was not confirmed

**Observed:** A proposed in-place update to a conversation archive encountered an approval UI error (Not found / Please try later). Local preparation did not prove persistent Library overwrite.

**Rule:** Treat a draft file, prepared payload or rejected UI request as uncommitted. For durable handovers, keep sanitized general guidance in this public skill and private per-exam evidence, status and research links under the private raw-exam handover. Never claim a file or version was saved until reading it back successfully.

## 2026-11-12: public media privacy checks passed but were narrow

**Observed:** A candidate package had no reported reviewer-only answer references in the checked learner-facing schema paths. This did not constitute live site rendering/import acceptance or validate answer meaning.

**Rule:** Continue using reviewer-only/learner roles and explicit source references. Re-run the private proof checker for the release package and separate website import acceptance from build and bank checks.

## Sustainable incident-record format

Every future incident or test finding should record:

- Timestamp, operation, exam code if relevant (no private content in public).
- Exact commit SHA and workflow run link; whether observed or inferred.
- Expected versus actual results; privacy exposure and severity.
- Confirmed root cause; workaround versus permanent fix.
- New reusable script/test file and failure reproduction using synthetic data.
- Dependency changes and scope.
- Rerun CI conclusion with exact commit.
- What remains blocked and who has authority to approve.

**Source of truth:** This historical ledger is supplementary. The public scripts and private evidence always outrank any conversation summary.

## Existing learner images missing from private packages

The isolated import canary failed when an admitted source question retained a
storage URL but packaging copied only newly extracted triage images. Reproduce
with a source learner image and no triage attachment. The old package omitted
the referenced bytes. Locally resolved in signed_exam_package.prepare with an
optional media_backup mapping (root, exam_code, manifest_sha256, optional
source_code). Pin the inventory independently. An explicit source alias also
requires identical target asset bytes. The signed source/media-backup.json
and per-question bindings allow offline verification with the public trust
registry. Missing pins, mismatches and unsafe URLs fail closed. Packages
without original media need no backup. No dependency or network changes.
Run python -m pytest -q tests/test_signed_exam_package.py tests/test_automated_builder.py.


## PECB competency count / percentage table (2026-12-29, review-only)

**Observed:** Approved local builder bda8fa335fddba30b0460333cd3db398c5900ece
held the current PECB Lead Auditor handbook snapshots because the issuer host
was not registered; the unchanged generic parser separately failed domain-total
validation on the grouped PDF. The publisher table distinguishes question
counts and percentages from cognitive-taxonomy and passing-score figures.

**Candidate:** Restrict the new PECB syllabus profile to the two exact
publisher-linked handbook URLs, current version/year and published titles.
The internal catalog identifier stays distinct from the displayed issuer
title. Require ordered numbered chapters, exact bounded table text and
geometric row/column matching, positive integer counts, exact decimal
percentages, and consistent question/percentage totals. A malformed, renamed,
unrecognized, stale or ambiguous snapshot remains held; the generic profiles,
freshness, source hash, quote, and independent release checks are unchanged.
No new dependency (existing optional PyMuPDF). No real source snapshot or
question material belongs in the shared repository.

**Regression:** `python -m pytest -q tests/test_pecb_competency_table.py
tests/test_issuer_pdf_profiles.py tests/test_vendor_syllabus_v2.py` exercises
synthetic positive, reordered/misaligned row, wrong identity/URL, count and
decimal mismatch, missing total, taxonomy-only, old-version/year, and tampered
store cases. Actual issuer-byte checks are private. This is a local review
candidate only; no approved pin, public CI, package admission or promotion
is implied. Owner approval and independent review remain required.

## Exact FortiManager 7.6 issuer chapter (2026-12-30, review-only)

**Observed:** The existing approved general source verifier rejects the exact
training issuer URL; the previously reviewed Fortinet-bound profile accepts
the issuer host but holds the unregistered FortiManager identity. The official
page distinguishes the available 7.6 exam from the future 8.0 chapter and uses
five weight ranges, not five exact weights.

**Candidate:** Register only the exact current title, code, URL page, five-domain
count and one explicit original-variant alias in the existing bound profile.
Recognize NSE 6 chapter headings as chapter boundaries, not as independent
admission authority. Keep the existing issuer host separation, exact URL and
identity checks, range feasibility, chapter ordering, freshness, source-byte
verification, protected-output paths and independent review gates unchanged.
No normalized or guessed exact weights are introduced.

**Regression:** `python -m pytest -q tests/test_bound_issuer_html_scope.py
 tests/test_vendor_syllabus_v2.py tests/test_content_pack.py` exercises the
native canonical/original replays, future/reordered chapter isolation, wrong
identity and page, duplicate headings, unavailable status, incomplete domains
and infeasible weights. Local actual issuer checks yielded five exact ranges
and all ordered task rows; full source bytes and real receipts remain private.
Focused tests: 171 passed after the verified PHP path was restored. This is an
inactive local review candidate, not an approved pin, CI result or package pass.
