# Claims (P22, P23, P26)

This file is the single source of truth for how a worker claims a task.
scripts/queue_watch.py and the claim tests follow this file.

## Claims file

- Path: exams/<code>/review/claims.json
- Schema:
  {"exam_code": "ACM-100", "claims": [{"task_id": "ACM-100-task-001", "claimed_by": "musi", "claimed_at": "2026-12-06T12:00:00Z"}]}
- claimed_by is the worker name. claimed_at is UTC in ISO 8601 form.

## How to claim a task

1. Read exams/<code>/NEXT.json and find a task with status not_started
   or failed, with owner false.
2. Read exams/<code>/review/claims.json. If the task id is already
   claimed by another worker and the claim has not expired, do not
   claim it. Pick another task.
3. Write your claim into claims.json with your worker name and the
   current UTC time.
4. Set the task status to claimed in NEXT.json.
5. Do the task by following its brief file
   exams/<code>/next/<task-id>.md.
6. Run the task self-check. Only a passed self-check marks the task
   done. A failed self-check returns the task to the queue with its
   reason recorded, and releases the claim.

## No double-claim

- A task that is already claimed by another worker cannot be claimed
  again until it is released or done. A second claim on the same task
  is rejected as a conflict.
- A worker never claims a task that Musi has already claimed, and
  never claims a task that another named worker has claimed.

## Expiry and heartbeat

- A claim expires after 2 hours without a heartbeat. A claim whose
  claimed_at is more than 2 hours old is treated as unclaimed, and
  another worker may claim the task.
- A worker that is still working on a task refreshes claimed_at at
  least once an hour. The refresh only updates claimed_at; it does
  not change the task or the claim owner.
- An expired claim is removed when a new claim is written. The old
  worker must not keep working on the task after its claim expired.

## Owner tasks

- A task with owner true is never claimed by a worker. It stays in
  the owner queue until the owner decides.
- The scheduled queue watch skips owner-marked tasks.
