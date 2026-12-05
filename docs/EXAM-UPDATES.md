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
- Held items are never counted as same, changed or new (ORDER-022 Z4).
  An incoming item whose current export status is "held" gets status
  "held" in every branch, with its hold reason carried from
  `export/cannot-convert.json`. It still claims its previous match, so
  the previous twin never retires. Duplicates stay in the duplicates
  list and are counted in held as well, so held is held rows plus
  duplicates. `incoming` is same plus changed plus new plus held, so
  every incoming item counts once. The change report lists the held
  items separately with their reasons, and carries `baseline` and
  `first_import` fields.
- First import (ORDER-022 Z4): with no `--baseline-dir` and no prior
  import record (an earlier run folder holding
  `phase-reports/import-gate.json` with `created_count` above 0),
  the run is a first import. `question_fingerprint.py --first-import`
  diffs against an empty previous list, so every exported item reads
  "new" and every held one reads "held". The seed index in the exam
  folder is built from the same run, so it must not act as a silent
  baseline. The seed index is still used for id allocation and retired
  detection. The import scope then lists every exported key, with
  `first_import: true` and the note "First import: no baseline exists,
  so nothing is unchanged. All N exported keys go to review and
  import." A hand import through the site leaves no import-gate
  record, so the next run still reads as a first import until Exam
  passes `--baseline-dir` for the imported run.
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
`{exam, url, objectives_url, selector_hint}`. It fetches each official
page, extracts the main content text only, and hashes that normalized
text. A page is flagged only when its real content changes. Raw HTML
is never hashed: scripts, tokens, timestamps and ads change on every
fetch and are noise (a noise check on 2026-11-28 flagged all 3 pages
7 minutes apart with no real change).

How the text is extracted (stdlib `html.parser`, no new dependency):

- Drop `script`, `style`, `noscript`, `svg`, `template`, `iframe`,
  `nav`, `header`, `footer`, `aside`, `form` elements and HTML
  comments.
- If a `main` element (or `role="main"`, or `article`) exists, keep
  only its text. Otherwise keep the body text.
- An optional `selector_hint` per exam (a tag name or an id) wins
  over the main element when set. Leave it empty for the 3 current
  exams.
- Normalize: unescape entities, collapse all whitespace to single
  spaces, strip. Remove volatile tokens: ISO dates and times,
  "Last updated" style lines, long hex or base64 runs (24 or more
  characters), and query strings inside leftover URLs.
- Hash that normalized text. The state file stores
  `url_text_sha256` (and `objectives_url_text_sha256`) plus
  `url_text_len` and the normalized lines (for the diff summary).

Migration: a state file that holds only the old raw `url_sha256` is
re-baselined on the first run with the new code. The new hash is
written and no change is flagged; the report records one
"baseline reset" entry.

A flag opens a report entry for Exam. The entry adds a short diff
summary: words added and removed counts, plus the first 3 changed
lines (max 200 characters each). The script never changes the site
or the bank.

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
3. Vendor watch flags a changed normalized text hash:
   `tests/test_vendor_watch.py` (noise gives the same hash, a real
   text change flags with a diff summary, old state migration gives
   "baseline reset" and no flag, selector_hint wins over main).
4. A retired exam yields zero public items:
   `tests/test_exam_updates.py` RetiredExportTests
   (test_retired_exam_yields_zero_public_items).
5. Restore returns the previous status:
   `tests/test_exam_updates.py` RestoreTests.

The import-scope wiring is covered by
`tests/test_exam_updates.py` ImportScopeTests, which runs
`run_three_phase.py` end to end on a fake upstream with a baseline.
