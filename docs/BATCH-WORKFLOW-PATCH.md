# Batch workflow patch draft (P9, ORDER-026)

Status: DRAFT. Not applied. Musi never edits `.github`. Exam reviews
this draft and, if approved, applies it. Do not apply this file by
hand without Exam approval.

## What this patch does

It adds one concurrency group to the per-exam build workflow so two
batch runs can never overlap. The group is named after the workflow
and the exam code, so two runs for the same exam wait for each
other, while runs for different exams still run side by side.

```yaml
# In the per-exam build workflow, at the top level, next to `on:`.
concurrency:
  group: batch-${{ github.workflow }}-${{ inputs.exam_code }}
  cancel-in-progress: false
```

## Why it is needed

P6 dispatches one workflow run per exam, up to 20 in flight at once
in a batch. Without a concurrency group, nothing stops two batches
from running at the same time:

- Two batches for the same exam would both write to the same exam
  folder in raw-exam (`exams/<code>/runs/` and the review files).
  The second run could read a half-written first run, and the batch
  summary (P7) could mix numbers from two runs of one exam.
- Two batches would also double the runner load the max in-flight
  number is meant to cap. The P6 cap of 5, then 10, then 20 only
  limits one batch; a second batch started by hand would break it.
- A rerun of a failed exam while its first run is still going would
  produce two run ids for one exam, and the batch status file (P6)
  could not say which one is the real result.

`cancel-in-progress: false` is deliberate: a queued run waits
instead of cancelling the running one. Cancelling a run halfway
would leave a half-written run folder, and a half-written run is
worse than a slow one, because the summary reader cannot tell a
cancelled run from a failed one.

## What it does not do

- It does not change any dispatch input. P6 already uses the
  existing per-exam dispatch inputs, so no workflow change is
  needed to start batching. This patch is a safety guard, not a
  requirement for the first 5-exam test batch.
- It does not group different exams together. A batch of 5 exams
  still runs 5 workflows at once; only two runs for the same exam
  are kept apart.
- It does not retry anything. A rebase retry with jitter was
  considered and left out: a failed run is held with its reason
  and fixed in one push (owner rule t428u), not retried by the
  workflow.

## How Exam applies it

1. Add the `concurrency` block above to the per-exam build
   workflow in the repo that owns it (raw-exam, not this skill
   repo: this repo holds no dispatch workflow).
2. Run one small batch (2 exams) and check the Actions page shows
   the second run for the same exam waiting, not running.
3. Record the applied workflow file and sha in REPORTS.

## Rollback

Remove the `concurrency` block. Nothing else depends on it.
