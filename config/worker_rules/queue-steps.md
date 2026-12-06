# Queue steps (P22)

This file is the single source of truth for the pipeline steps, their
order, their dependencies, and their statuses. scripts/write_next_queue.py
reads this file to build exams/<code>/NEXT.json, NEXT.md, and the per-task
briefs. Change the steps here and the briefs regenerate on the next run.
Do not copy the steps into another file.

## Steps in order

| # | Step id | Step name | Depends on |
|---|---------|-----------|------------|
| 1 | research | Research | (none) |
| 2 | domain_research | Domain research | research |
| 3 | key_verification | Key verification | research |
| 4 | domain_mapping | Domain mapping | domain_research |
| 5 | explanation_writing | Explanation writing | key_verification, domain_mapping |
| 6 | review_suggestions | Review suggestions | explanation_writing |
| 7 | spot_checks | Spot-checks | explanation_writing |
| 8 | page_prose | Page prose | domain_mapping, explanation_writing |
| 9 | packaging | Packaging | page_prose, spot_checks |
| 10 | final_checks | Final checks | packaging |

## Statuses

- not_started: the step has open work and no worker has claimed it.
- blocked: an earlier step it depends on is not done yet. A later step
  stays blocked until its earlier dependencies are done, or until the
  blocking item is marked owner.
- claimed: a worker has claimed the step's open task in
  exams/<code>/review/claims.json and is working on it now.
- done: every task of the step passed its self-check.
- failed: a task of the step failed its self-check and went back to the
  queue with its reason recorded.

## Rules

- A step is done only when every task of that step passed its self-check.
- A step with no open tasks is done. A clean exam lists every step as
  done and lists no open tasks.
- A task that depends on a step that is not done is blocked, even if the
  task itself has no worker yet.
- Owner-marked items never block a worker step. They stay in the owner
  queue until the owner decides.
- A failed task keeps its step open. The failure reason is recorded on
  the task, and the task goes back to not_started after the worker
  records the fix, or stays failed until a worker claims it again.
