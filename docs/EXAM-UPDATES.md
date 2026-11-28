# Exam updates (FULL-PLAN section 18)

The pipeline knows what changed between two builds of the same exam,
keeps retired items held and private, links a new exam version or code
to the old one, and flags vendor page changes. Scripts only. No paid AI.
No site code.

## Version diff (18.1)

`scripts/question_fingerprint.py` compares a new run against the last
build manifest and writes `phase-reports/change-report.json` with counts
and id lists for same, changed, new, retired and duplicate. Prior ids
are kept for same and changed. A retired id is never reused.

- Fingerprint: normalised stem, option set, key (same features as the
  Phase 0 dedupe), plus an image fingerprint when both sides carry one.
  The step 6 baseline has no image fingerprints, so a missing value
  never turns a same question into a change. When both sides carry an
  image hash and they differ, the question is changed.
- Baseline input: `--baseline-dir <raw-exam>/exams/<exam>/runs/<last_run>/`
  reads `questions-index.json` from that run folder. Without it the
  previous index comes from the exam folder, as before.
- `run_three_phase.py --baseline-dir <dir>` passes the baseline through
  and writes `phase-reports/import-scope.json` listing only the new and
  changed keys. Unchanged questions keep their ids and verified data;
  only new and changed go to review and import.
- Change report ids are exam-scoped (SAA-C03-q001). The report holds
  ids, hashes and counts only, never question text.

## Retirement (18.4)

Retired items are held, never deleted, marked retired, admin only,
never public in any way. Owner rule.

- `phase-reports/retired.json` (private, raw-exam only) holds id, exam,
  reason, retired_at and last_run. No stems, no question text. A
  question removed in a new PDF gets reason `removed_in_update`.
- Hard check: `scripts/check_no_retired.py --exam <code> --site-file
  <site file> --retired-file <retired.json> --change-report
  <change-report.json>` exits 1 when any retired key is in the site
  file. `run_three_phase.py` runs it after the diff; a retired key in
  the export fails the run.
- `public-summary.json` carries only the retired count, never ids or
  text. `scripts/check_public_safety.py` fails when a file named
  `retired.json` is tracked in this public repo.
- Restore: `python scripts/question_fingerprint.py --exam <code>
  --run-dir <run> --restore <id> [<id> ...]` or `--restore-file
  <file>` (one id per line, `#` comments allowed) moves ids from
  retired back to active in the index. The next diff classifies them
  from the new PDF. A restore never deletes anything.

## New exam version or code (18.3)

`config/exam-lineage.json` maps a code to `{supersedes,
superseded_by, retire_on}`. Empty today; Exam adds entries when a
vendor announces a new version or code.

- `scripts/exam_lineage.py --check --exams-dir <raw-exam>/exams`
  validates the file and checks every lineage code exists as a folder
  under raw-exam exams/. Exits 1 listing missing codes.
- `scripts/exam_lineage.py --reuse-report --old-index <index>
  --new-index <index> --output <report>` lists the old questions whose
  fingerprint still matches a question in the new exam. Those are
  reuse candidates for review, never auto-imported. The report holds
  ids and fingerprints only.

## Vendor watch (18.2)

`scripts/vendor_watch.py` reads `config/vendor-watch.json`, a list of
`{exam, url, objectives_url}`. It fetches each official page, stores
sha256 plus date in the state file, and appends a report entry only
when a sha256 changed. A flag opens a report entry for Exam. The
script never changes the site or the bank.

Weekly workflow command (written by Exam, not in this repo):

```
python scripts/vendor_watch.py \
  --config config/vendor-watch.json \
  --state <raw-exam>/docs/watch/vendor-watch-state.json \
  --report <raw-exam>/docs/watch/vendor-watch-report.md
```

Inputs: the config file and the two output paths. Secrets needed: none.
Official sources only, stdlib only, no paid API. A fetch failure is
recorded as an error, not a change, and the run continues.

Offline test mode (for tests, no network):

```
python scripts/vendor_watch.py --config config/vendor-watch.json \
  --state <tmp>/state.json --report <tmp>/report.md \
  --offline --fixture-file <tmp>/fixtures.json
```

The fixture file maps URL to content; the script hashes it the same
way as a fetched page.

## Tests (18.6)

All five section 18.6 tests, on synthetic fixtures:

1. Diff classes: `tests/test_exam_updates.py` DiffClassesTests
   (baseline-dir diff, id lists, image change, baseline against
   itself is all same).
2. Zero retired in any public export: `tests/test_exam_updates.py`
   RetiredExportTests (check_no_retired pass and fail).
3. Vendor watch flags a changed sha256:
   `tests/test_vendor_watch.py`.
4. A retired exam yields zero public items:
   `tests/test_exam_updates.py` RetiredExportTests
   (test_retired_exam_yields_zero_public_items).
5. Restore returns the previous status:
   `tests/test_exam_updates.py` RestoreTests.

The import-scope wiring is covered by
`tests/test_exam_updates.py` ImportScopeTests, which runs
`run_three_phase.py` end to end on a fake upstream with a baseline.
