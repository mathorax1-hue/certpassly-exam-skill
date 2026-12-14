# Reconciliation wiring design (t84u MM-08)

Who: musi-main (MUSI-MAIN). Order: t84u, item 5 remainder.
Date: 2026-12-10. Branch: skill branch musi/t84-main-fixes.
Base: skill branch musi/t84-main-integration at 29e368b2
(local 8144b3a, same tree), plus the B06 interruption fix.

The reconciliation helper (scripts/check_reconciliation.py) existed
but was only called from tests. This note records the design pass
the ledger report called for, then the wiring that follows it.

## What the wiring does

At the final artifact boundary in main(), after the public summary
is written and before the run exits, the coordinator calls
_reconcile_final_artifacts(). It gathers the final artifact sets
from the run directory, calls check_reconciliation(), and writes
phase-reports/reconciliation.json, the per-run evidence manifest
(the final disposition record). A reconciliation failure flips the
run to failed and rewrites the public summary with the failed
status, so the run never reports success with a failed
reconciliation. The manifest is written on every run that reaches
the final boundary, including runs that already failed (status
"skipped") and runs whose reconciliation passes (status "pass").

## Blocker 1: incoming_ids has no single coordinator-side source

Decision: build incoming_ids from the vendor technical bank
out/<exam>/questions.json, unioned with the dedupe report keys.

The bank is the only coordinator-side file that lists every
incoming record by ID. It is written by the export stage as
{"questions": [...], "cannot_convert": [...], "counts":
{"detected": n, "held": n, "total": len(split)}}. The incoming set
is the bank "questions" keys plus the bank "cannot_convert" keys.
The dedupe report (phase-reports/dedupe-report.json) carries
"kept_keys" and "held_keys" for the same split input, so those
keys are unioned in too: they cover the case where a dedupe-held
item is missing from the bank's cannot_convert list.

The index is NOT used for incoming. The index is a disposition
(exported or held), not a source; building incoming from it would
make the check circular, and a record lost before the index would
never be noticed.

Cross-checks, all failing loudly and naming the numbers:
- the union size must equal bank counts["total"];
- dedupe counts["questions_in"] must equal bank counts["total"].
A mismatch means a split record is missing from every source, or
two sources disagree about the input, and the run cannot be
verified.

If questions.json is missing, incoming comes from the dedupe keys
alone and the manifest notes the bank was absent. If both the bank
and the dedupe report are missing, the reconciliation fails loudly:
the run cannot be verified.

## Blocker 2: summary_held and summary_flagged are computed inside _write_public_summary

Decision: do NOT refactor the 500-line function. It already
returns the summary dict, which carries held_items and
flagged_items, so the caller gets the lists without any refactor.

The wiring runs AFTER the first summary write, using the returned
summary's held_items and flagged_items. On failure the wiring
rewrites the summary by loading public-summary.json, flipping
run_status to "failed", run_exit_code to 1 and run_failed_step to
"reconciliation (see reconciliation.json)", attaching the manifest,
and writing the file back. The rewrite happens before the process
exits, so no failed status escapes. The second write recomputes
nothing: the reconciliation only reads the report files, so a
recomputation would give the same held and flagged lists.

Two edges, both handled:
- The first write may have written the nothing-yet status file
  (out/<exam>/status.json). On the flip the rewrite deletes it,
  because a failed run has no nothing-yet status. A stale file
  would contradict the failed summary.
- The printed summary on stdout is the pre-reconciliation draft.
  The rewrite prints one short line ("reconciliation fail: n
  failure(s)") so the log shows the flip. The file on disk is the
  final, authoritative summary.

## Blocker 3: the removed-duplicate list needs mapping from the dedupe record shape

Decision: read phase-reports/dedupe-report.json "duplicates" and
map each pair to {"removed_id": held, "kept_id": kept, "reason":
"duplicate_of " + kept}.

The "duplicates" list is the only dedupe record with per-pair
kept and held IDs; the counts alone cannot name IDs. It holds
exact and near pairs only. Stem collisions are NOT held (both
questions reach the site file), so they stay out of the list.
The helper's duplicate checks then apply as written: the kept_id
must be an index row, the reason must be present, and a removed
ID must not also be an index row.

Cross-check: extracted/dedupe-held.json carries the same pairs
as {"held": [{"question_key", "duplicate_of"}]}. When it exists,
its pairs must match the dedupe report pairs exactly; a
disagreement fails naming the differing IDs.

## The header check (plan case b)

The site file's exam.question_count must equal the number of
site rows. A mismatch fails naming both numbers. This is the
350-101 case (header 94 versus 93 rows) and the AP-201 case
(header 71 versus 69 rows). The worklist exported count is
recorded in the manifest for visibility but is not failed on:
the site header is the authoritative header in the Track A
recounts.

## Flagged items that are not site questions

The summary's flagged_items include two classes that are not
site questions by design, and the helper's flagged-absent check
would fail them falsely:
- fact_receipt_unverified: facts, not questions (t377u);
- out_of_scope: verified questions that ship flagged, not in
  the site file (t436u).
A fact is not a question at all, so the wiring leaves it out of
the helper's summary_flagged input. An out-of-scope item is an
index-held row that _write_public_summary moves from the held
list to the flagged list, so the wiring joins its ID to the
helper's held set with its flag reason and stage, and the helper
then sees it as accounted for in the flagged list. Both classes
are recorded in the manifest under flagged_excluded with their
flag and reason, so the exclusion is visible, not silent.
Every other flagged ID must name a site question.

## When reconciliation runs

Only when the run otherwise succeeded (run_status "ok" or
"nothing exportable yet"). When the run already failed, the
manifest records status "skipped" with the reason, and the run
proceeds as before, so a real failure is not buried under new
noise. When the index is missing: if --raw-dir was given, the
index is required and its absence fails loudly; without
--raw-dir a run never has an index, so the manifest records
status "skipped" with the reason. The same skip applies when a
core input is absent or unusable: no dedupe report, or an index
that carries no disposition rows (a stub with no question_id
and export_status). Reconciliation cannot run without its
inputs, so the manifest records status "skipped" with the
reason instead of failing on empty sets. A successful real run
always has the dedupe report (the vendor pipeline writes it)
and a real index, so the gate still enforces there; the skip
only covers stub pipelines and broken runs. A missing site
file on an otherwise successful run still fails loudly.

A missing site file on an otherwise successful run fails loudly
(the export stage always writes one). A missing dedupe report
fails loudly (the pipeline always writes one on a run that
reaches the final boundary).

## The evidence manifest

phase-reports/reconciliation.json holds: status (pass, fail or
skipped), the failures (each naming the IDs or numbers), the
counts, every ID set (incoming, exported, held, duplicates,
site rows in file order, summary held, summary flagged, excluded
flagged), the held reasons, the header numbers, and the source
file for each set. It is the final disposition record for the
run: one file, every disposition, every source named.

## Fixture cases (tests/test_reconcile_final_artifacts.py)

Synthetic fixtures only, no real exam content. Exam TEST-REC,
10 incoming records: 7 exported, 2 held rows, 1 removed
duplicate.
- (a) A clean run passes: summary held and flagged match the
  index and the site file, the manifest says pass, the run
  status stays ok.
- (b) A summary that omits a held ID fails, naming the exact
  missing ID (TEST-REC-q009) with "summary omits held
  questions".
- (c) A summary that flags an exported question as held fails,
  naming the exact ID (TEST-REC-q001) with "summary holds
  questions that are not held".
- Header: a site header of 94 against 93 rows fails naming
  both numbers.
- q484 shape: a held ID that appears in flagged_items fails,
  naming the ID with "summary flags questions absent from the
  site file".
- A run that already failed is skipped, not re-failed.
- The flip: a failing reconciliation turns the run status to
  "failed" with exit 1 and the manifest attached to the summary.
