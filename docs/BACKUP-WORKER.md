# Backup worker (P27)

A second tool stands ready to take over when Musi stops, hits a limit,
or hands over. The second tool can be another AI or a person. It does
the same work the same way, so a handover does not lose progress.

## Certification

The backup worker passes the same P25 onboarding drill as any worker.
If it will supervise, it also passes the supervisor drill. The
supervisor drill must refuse a mock push with a .github file, a
deletion, and an overwritten REPORTS file.

The result is recorded in docs/certified-workers.json in the skill
repo, with the tool name, the date, and the rules version. A tool
that has not passed the drill for the current rules version is not
certified, and it does not take work.

A rule change bumps the rules version. After a bump, the backup
worker takes the delta drill (docs/RULES-CHANGELOG.md) before it
takes work again.

## Staying ready

The backup worker stays ready by reading, in this order:

1. The combined queue and the per-exam NEXT.json and NEXT.md files.
2. The state files in workers/<name>/STATE.json.
3. The rules in config/worker_rules/ and config/supervisor_rules/.
4. The handover note, when one exists.

It does not start work from memory. It starts from the queue, the
state files, and the rules as they stand now.

## Taking over

The backup worker can take over one task or the whole queue. It
takes over when Musi stops, when Musi hits a limit, or when Musi
hands over. It takes over only work that is not already claimed.
It never claims a task Musi already claimed.

The claim rules are:

- A task with no claim, or a claim that expired after 2 hours
  without a heartbeat, can be claimed.
- A task claimed by Musi, with a live heartbeat, cannot be
  claimed by anyone else. The claim attempt is refused.
- A claim names the worker and the time it was made. Claims live
  in exams/<code>/review/claims.json.
- A task is done only when its self-check passes. Taking over a
  task does not mark it done.

## Handover note

A handover note lets the backup worker resume a task in the middle.
It uses the P26 format. The note names the worker, the task, the
step reached, the last sha seen, the last run checked, the next
action, and the claims held. The state file it points to uses the
STATE.json format below.

STATE.json:

```json
{
  "worker": "musi",
  "current_task": "task-id or null",
  "step": "...",
  "last_sha_seen": "...",
  "last_run_checked": "...",
  "next_action": "...",
  "heartbeat_at": "2026-12-06T12:00:00Z",
  "claims": ["task-id"]
}
```

Handover note format:

```json
{
  "handover_from": "musi",
  "handover_to": "backup-worker-name",
  "task_id": "task-id",
  "exam_code": "ACM-100",
  "state_file": "workers/musi/STATE.json",
  "step_reached": "...",
  "last_sha_seen": "...",
  "last_run_checked": "...",
  "next_action": "...",
  "heartbeat_at": "2026-12-06T12:00:00Z",
  "claims_held": ["task-id"],
  "notes": "plain text notes for the next worker, no secrets"
}
```

To resume, the backup worker reads the state file named in the
note, checks that the task is not claimed by a live worker, claims
it under its own name, and continues at next_action. It does not
redo finished steps. It does not guess what the last worker did.
If the state file and the note disagree, it holds the task with
the reason handover_mismatch and moves on to the next task.

## What the backup worker never does

- It never claims a task Musi already claimed.
- It never deletes a held item or a retired item.
- It never guesses an answer, a type, or a missing word. It holds
  the item with a reason.
- It never promotes an exam, marks human review complete, or
  publishes.
- It never writes a secret value anywhere. Secret names only.
