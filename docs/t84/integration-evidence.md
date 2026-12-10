# Integration evidence for musi/t84-main-integration

- Who: Musi, MUSI-MAIN
- Order: t84u, task MM-04
- Date and time: 10 December 2026, 12:32 PKT (UTC+05:00)
- Base: integration HEAD 87290ffb0de7f77c32e650524a027f697641792c
- Verifier carry-in commit: b35e32c30c64c567f5f1e997cdb60e503d0d7e58
- Evidence commit: added after this file (see the branch log)
- Branch: certpassly-exam-skill, musi/t84-main-integration (new, no merge)
- Upstream pin: c8d4400598c225c6a32f029f28ca24429649edd6
- Candidate branch: musi/0.2.81-candidate at fa9a9b7228815444c24ac225e0683064e37e8dbf
- Local inputs: 70b697a, 61c6119, 7547239, 894a464 on branch musi/builder-fixes above remote head 5ff2ae9d

## What this branch is

The exact integration at 87290ff plus the package verifier commits
7547239 and 894a464. The integration already carries the equivalents
of 70b697a and 61c6119 (as ecc2b8a and 87290ff), so those were not
duplicated. The tree comparison proved it before anything was applied:

- 9 files from 70b697a and 61c6119 were compared between the branch
  tree at 61c6119 and the integration tree at 87290ff.
- 8 files are byte-identical: scripts/write_ready_flags.py (B02),
  tests/test_public_summary_shipped_flags.py (B05),
  tests/test_ship_flagged_emission_coordinator.py (B02/B06),
  patches/upstream/v1.3.1-p081-conflicting-key-holds-both.patch (B03),
  tests/golden_replay_outputs/aigp.json and slack.json (B04/B03),
  tests/test_golden_replay_set.py,
  tests/test_upstream_p081_conflicting_key_holds_both.py.
- scripts/run_three_phase.py differs only by the 0.2.81 candidate
  changes and the step-6 carve-out (p078 out-of-scope carve-out,
  p079 zero-question mapper handling). The B05 and B06 fixes are
  present in the integration copy: shipped_bare occurs 0 times,
  _preserve_no_report_holds occurs 4 times, and the B06 failure
  reason "revalidation produced no validate-site.json" is present.
- Only the verifier files were missing and were applied on top:
  scripts/check_package_integrity.py and
  tests/test_check_package_integrity.py (the 32-test CLI version from
  7547239; the integration tree held the older 16-test version with
  no CLI), plus the HISTORY entry from 7547239 as corrected by
  894a464.

## Commands used, with exit codes

All commands ran in the integration clone
~/workspace/projects/certpassly/step6-integration on local branch
musi/t84-main-integration, unless noted otherwise. Every command
exited 0 unless stated.

- git log --oneline -8 (integration clone): HEAD 87290ff. Exit 0.
- git log --oneline musi/builder-fixes -8 (branch clone): local
  commits 70b697a, 61c6119, 7547239, 894a464 above 5ff2ae9d. Exit 0.
- git ls-remote origin refs/heads/musi/0.2.81-candidate:
  fa9a9b7228815444c24ac225e0683064e37e8dbf. Exit 0.
- git rev-parse HEAD (upstream checkout): c8d44005. Exit 0.
- git archive 61c6119 (branch clone) and git archive 87290ff
  (integration clone) for the 9 files, then diff -r: exit 1,
  differences only in scripts/run_three_phase.py as described
  above; the other 8 files identical. Exit 1 is the expected
  diff result, not a failure.
- git checkout -b musi/t84-main-integration 87290ff. Exit 0.
- cp the 7547239 versions of scripts/check_package_integrity.py
  and tests/test_check_package_integrity.py into the tree, and
  merged docs/ENGINEERING-HISTORY.md by inserting the verifier
  entry at the top. Exit 0.
- git commit (verifier carry-in, b35e32c). Exit 0.
- Full suite (see below). Exit 0.
- git diff --name-only f425b02263f24ca9ca81702cbec9de2916b3f066 HEAD:
  38 files. Exit 0.
- git diff --name-status f425b02263f24ca9ca81702cbec9de2916b3f066 HEAD:
  27 added, 11 modified, 0 deleted, 0 renamed, no .github path.
  Exit 0.

## Full suite result

Command:

    PATH=/tmp/ci-like/bin:$PATH PYTHONPATH=src ~/workspace/projects/certpassly/certpassly-exam-skill/.venv/bin/python -m pytest tests -q

Exit code: 0. Run 10 December 2026 from the built tree at b35e32c.
Environment: /tmp/ci-like/bin present (1388 symlinks, no poppler),
php 8.3.6, tesseract 5.3.4.

Result: 2608 passed, 1 skipped, 192 subtests passed in 120.94s.

The plan expected 2592 passed, 1 skipped, 192 subtests from 87290ff
alone. The built tree has 16 more passing tests because the verifier
test file grew from 16 tests to 32 tests in 7547239 (2592 + 16 =
2608). No test was skipped that passed before, and no test failed.

Full suite log:

```
................................................................. [  2%]
........................................................................ [  5%]
........................................................................ [  8%]
............................................................... [ 10%]
........................................................................ [ 13%]
........................................................................ [ 15%]
...................................................................................................................................... [ 21%]
.................................................................... [ 23%]
........................................................................ [ 26%]
........................................................................ [ 29%]
........................................................................ [ 31%]
........................................................................ [ 34%]
........................................................................ [ 37%]
........................................................................ [ 40%]
........................................................................ [ 43%]
........................................................................ [ 45%]
....s.............................................. [ 47%]
........................................................................ [ 50%]
.............................................................................. [ 53%]
.................................................................... [ 56%]
........................................................................ [ 58%]
........................................................................ [ 61%]
........................................................................ [ 64%]
........................................................................ [ 67%]
........................................................................ [ 69%]
........................................................................ [ 72%]
........................................................................ [ 75%]
...................... [ 76%]
................................................................ [ 78%]
........................................................................ [ 81%]
........................................................................ [ 84%]
........................................................................ [ 86%]
........................................................................ [ 89%]
........................................................................ [ 92%]
........................................................................ [ 95%]
..................................................................... [ 97%]
.......................................................        [100%]
2608 passed, 1 skipped, 192 subtests passed in 120.94s (0:02:00)
```

## Ordered patch list

99 files under patches/upstream/ in name order. README.md is
documentation, not a patch. The other 98 are the integration patch
set, applied in name order to the pristine upstream pin c8d44005
with 0 failures when the integration was built.

- patches/upstream/README.md
- patches/upstream/v1.3.1-dedupe-stage.patch
- patches/upstream/v1.3.1-fid-1-fragments.patch
- patches/upstream/v1.3.1-fid-2-agreement.patch
- patches/upstream/v1.3.1-fid-3-labels.patch
- patches/upstream/v1.3.1-fid-4-coverage-words.patch
- patches/upstream/v1.3.1-fid-5-screenshot-source.patch
- patches/upstream/v1.3.1-fid-6-single-pass-source.patch
- patches/upstream/v1.3.1-fid-7-ocr-waiver.patch
- patches/upstream/v1.3.1-fid-8-waiver-interaction.patch
- patches/upstream/v1.3.1-fid-9-key-letter-guard.patch
- patches/upstream/v1.3.1-p001-hotspot-coords.patch
- patches/upstream/v1.3.1-p002-rect-count.patch
- patches/upstream/v1.3.1-p003-drag-drop.patch
- patches/upstream/v1.3.1-p004-handover-version.patch
- patches/upstream/v1.3.1-p005-preserve-builder-structure.patch
- patches/upstream/v1.3.1-p006-yesno-radio-o.patch
- patches/upstream/v1.3.1-p007-retry-no-degrade.patch
- patches/upstream/v1.3.1-p008-merged-token-coverage.patch
- patches/upstream/v1.3.1-p009-researched-keys-export.patch
- patches/upstream/v1.3.1-p010-researched-key-certainty.patch
- patches/upstream/v1.3.1-p011-dedupe-visual-rows.patch
- patches/upstream/v1.3.1-p012-inline-dropdown-cloze.patch
- patches/upstream/v1.3.1-p013-string-id-keys.patch
- patches/upstream/v1.3.1-p014-researched-status.patch
- patches/upstream/v1.3.1-p015-site-html-pattern.patch
- patches/upstream/v1.3.1-p016-domain-unmapped-hold.patch
- patches/upstream/v1.3.1-p017-type-shape-media-gate.patch
- patches/upstream/v1.3.1-p018-type-schemas-gate.patch
- patches/upstream/v1.3.1-p019-site-html-both-patterns.patch
- patches/upstream/v1.3.1-p020-exact-host-match.patch
- patches/upstream/v1.3.1-p021-retry-domain-hold.patch
- patches/upstream/v1.3.1-p022-validate-site-nonfatal.patch
- patches/upstream/v1.3.1-p023-drag-drop-choices.patch
- patches/upstream/v1.3.1-p024-phone-pattern-ip.patch
- patches/upstream/v1.3.1-p025-image-choice-excludes-blanks.patch
- patches/upstream/v1.3.1-p026-ligature-repair-guards.patch
- patches/upstream/v1.3.1-p027-branding-deny-whole-word.patch
- patches/upstream/v1.3.1-p028-scenario-child-type.patch
- patches/upstream/v1.3.1-p029-ai-acceptance-no-media-gate.patch
- patches/upstream/v1.3.1-p030-retry-no-empty-recovery.patch
- patches/upstream/v1.3.1-p031-ai-acceptance-domain-hold.patch
- patches/upstream/v1.3.1-p032-04ff-schema-gate.patch
- patches/upstream/v1.3.1-p033-receipt-gate-export.patch
- patches/upstream/v1.3.1-p034-receipt-gate-research.patch
- patches/upstream/v1.3.1-p035-drag-drop-string-slots.patch
- patches/upstream/v1.3.1-p036-no-interaction-prompt-template.patch
- patches/upstream/v1.3.1-p037-pdf-receipt-agreement.patch
- patches/upstream/v1.3.1-p038-pdf-pick-path.patch
- patches/upstream/v1.3.1-p039-receipt-quote-agreement.patch
- patches/upstream/v1.3.1-p040-owner-confirm-queue.patch
- patches/upstream/v1.3.1-p041-pdf-page-lines.patch
- patches/upstream/v1.3.1-p042-owner-confirm-013a.patch
- patches/upstream/v1.3.1-p043-vendor-links-sidecar.patch
- patches/upstream/v1.3.1-p044-owner-answer-held-by-gate.patch
- patches/upstream/v1.3.1-p045-receipt-skill-root.patch
- patches/upstream/v1.3.1-p046-researched-letter-keys.patch
- patches/upstream/v1.3.1-p047-reviewed-domains-export.patch
- patches/upstream/v1.3.1-p048-owner-correction-reviewer.patch
- patches/upstream/v1.3.1-p049-vmware-official-hosts.patch
- patches/upstream/v1.3.1-p050-jsonschema-required.patch
- patches/upstream/v1.3.1-p051-media-required-hold.patch
- patches/upstream/v1.3.1-p052-pymupdf-required.patch
- patches/upstream/v1.3.1-p054-media-url-form.patch
- patches/upstream/v1.3.1-p055-reviewed-read-alt.patch
- patches/upstream/v1.3.1-p056-media-url-schema.patch
- patches/upstream/v1.3.1-p057-source-material-holds.patch
- patches/upstream/v1.3.1-p058-held-out-of-scope.patch
- patches/upstream/v1.3.1-p059-pymupdf-render-fallback.patch
- patches/upstream/v1.3.1-p061-validator-non-exam-fails.patch
- patches/upstream/v1.3.1-p062-no-vendor-placeholder.patch
- patches/upstream/v1.3.1-p063-option-letter-labels.patch
- patches/upstream/v1.3.1-p064-generic-type-rules.patch
- patches/upstream/v1.3.1-p065-cka-answer-marker-fallback.patch
- patches/upstream/v1.3.1-p066-domain-unmapped-exports-flagged.patch
- patches/upstream/v1.3.1-p067-order029-group-a.patch
- patches/upstream/v1.3.1-p068-order029-group-c.patch
- patches/upstream/v1.3.1-p069-order029-item10.patch
- patches/upstream/v1.3.1-p070-order029-item11.patch
- patches/upstream/v1.3.1-p071-order029-item12.patch
- patches/upstream/v1.3.1-p073-order029-item14.patch
- patches/upstream/v1.3.1-p074-order029-item15.patch
- patches/upstream/v1.3.1-p075-order029-item9-vendor-hosts.patch
- patches/upstream/v1.3.1-p076-case-study-child-type.patch
- patches/upstream/v1.3.1-p077-validate-held-reason.patch
- patches/upstream/v1.3.1-p078-site-question-count.patch
- patches/upstream/v1.3.1-p079-reviewed-domains-mappings-field.patch
- patches/upstream/v1.3.1-p081-conflicting-key-holds-both.patch
- patches/upstream/v1.3.1-types-04ff67b84.patch
- patches/upstream/v1.3.1-types-count-32.patch
- patches/upstream/v1.3.1-types-reviewer-hold.patch
- patches/upstream/v1.3.1-types-schema.patch
- patches/upstream/v1.3.1-types-sync.patch
- patches/upstream/v1.3.1-u01-ligature-ordinal.patch
- patches/upstream/v1.3.1-u02-option-letters.patch
- patches/upstream/v1.3.1-u03-ligature-tokenize.patch
- patches/upstream/v1.3.1-u04-pale-green-marks.patch
- patches/upstream/v1.3.1-u05-noisy-veto.patch
- patches/upstream/v1.3.1-u06-red-highlight.patch

## File scope list

38 files changed against skill main f425b02263f24ca9ca81702cbec9de2916b3f066
(27 added, 11 modified, 0 deleted, 0 renamed, no .github path).
Total 1091859 bytes, plus this file (docs/t84/integration-evidence.md, 17135 bytes).

- docs/ENGINEERING-HISTORY.md (438778 bytes)
- patches/upstream/v1.3.1-p076-case-study-child-type.patch (1178 bytes)
- patches/upstream/v1.3.1-p077-validate-held-reason.patch (1965 bytes)
- patches/upstream/v1.3.1-p078-site-question-count.patch (1007 bytes)
- patches/upstream/v1.3.1-p079-reviewed-domains-mappings-field.patch (1267 bytes)
- patches/upstream/v1.3.1-p081-conflicting-key-holds-both.patch (5006 bytes)
- pyproject.toml (831 bytes)
- scripts/check_package_integrity.py (19500 bytes)
- scripts/check_reconciliation.py (7478 bytes)
- scripts/log_append.py (1136 bytes)
- scripts/map_exam_domains.py (33678 bytes)
- scripts/run_three_phase.py (183507 bytes)
- scripts/write_ready_flags.py (82513 bytes)
- tests/golden_replay_outputs/aigp.json (5755 bytes)
- tests/golden_replay_outputs/slack.json (2424 bytes)
- tests/golden_replay_set.py (10759 bytes)
- tests/test_check_package_integrity.py (18216 bytes)
- tests/test_check_reconciliation.py (9744 bytes)
- tests/test_golden_replay_set.py (8862 bytes)
- tests/test_log_append_staging.py (2031 bytes)
- tests/test_order029_item14_validate_site_holds.py (24305 bytes)
- tests/test_order029_p077_held_reason.py (7116 bytes)
- tests/test_order029_p078_flagged_matches_site.py (9108 bytes)
- tests/test_p079_mapper_bare_key.py (18122 bytes)
- tests/test_public_summary_domain_holds.py (4213 bytes)
- tests/test_public_summary_fidelity_flags.py (6721 bytes)
- tests/test_public_summary_held_items.py (7338 bytes)
- tests/test_public_summary_shipped_flags.py (26507 bytes)
- tests/test_public_summary_validate_site_held.py (5837 bytes)
- tests/test_ship_flagged_emission.py (9045 bytes)
- tests/test_ship_flagged_emission_coordinator.py (21308 bytes)
- tests/test_t436u_runner.py (45567 bytes)
- tests/test_t438u_hold_scope.py (27495 bytes)
- tests/test_upstream_p076_case_study_child_type.py (10474 bytes)
- tests/test_upstream_p077_answer_count_mismatch.py (10119 bytes)
- tests/test_upstream_p078_validate_site_count.py (5171 bytes)
- tests/test_upstream_p079_reviewed_domains_mappings.py (4001 bytes)
- tests/test_upstream_p081_conflicting_key_holds_both.py (13777 bytes)

## Replay labels (seven scenarios)

The six replay groups are seven scenarios when Slack original and
Slack ALT are counted separately. Labels:

1. Slack original: end to end validator replay. Run 47697620837.
   Stage label: validator PASS 177 (the validator stage).
2. Slack ALT: end to end validator replay. Run 47697665378.
   Stage label: validator PASS 177 (the validator stage).
3. AIGP: end to end export and validator replay. Run 47699433499.
4. CPQ: stored replay. Run 48307435693. q029 held, flagged 80.
5. AP-204: stored replay. Run 48280509511. q022 held, flagged 65.
6. CISSP: partial until MM-05 gives the full run. Run 47709058619.
   q904 held, q004 shipped flagged, flagged 1449 in the partial
   replay.
7. CISA: reconstructed. Run 48307616456. q1439 held, flagged 974.

Slack stage labels, stated plainly so the two stages are never
mixed: validator PASS 177 is the validator stage on the stored
site file (177 questions, holds q012 and q151). Expected final
175 is a later stage (the rerun projection: 175 site questions,
29 held, 0 flagged). A validator PASS does not mean the final
stage passed, and replay success does not clear separate Slack
editorial holds.

## CI

CI runs on the pushed SHA after the branch lands on GitHub. The
result is recorded in the review-inbox report
reviews/2026-12-10/musi-main-t84-integration.md, not here, because
this file is written before the push. If CI does not start on the
branch push, the report says so and asks the owner. Nothing is
dispatched by Musi. The merge question stays open until ChatGPT
CG-03 verifies this task.
