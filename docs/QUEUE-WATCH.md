# Queue Watch (P23)

Musi's scheduled queue watch. It runs in muse.ai every 10 minutes,
and it works the P22 queue without commands from Exam.

## Schedule setup

- Where: muse.ai, a scheduled task owned by Musi.
- Interval: every 10 minutes.
- Starts: once P22 queue files exist for at least one exam. Until
  then, Musi keeps working from ORDERS.
- The schedule itself is not a git file. It lives in muse.ai only.
  This doc records the setup so any worker can check it.

## What each scheduled run does

Each run, in order:

1. Fetches raw-exam fresh, using the GitHub API or a light fetch,
   never a full clone.
2. Reads the combined queue and each exam's NEXT.json.
3. Skips owner-marked tasks. The owner sees only owner-marked items.
4. Claims the highest-priority open tasks in the claims file
   (exams/<CODE>/review/claims.json), at most 3 per run. A task that
   is already claimed by another worker, or whose claim has not
   expired, is never claimed again. Claims expire after 2 hours
   without a heartbeat. See config/worker_rules/claims.md.
5. Does each claimed task by its brief file
   (exams/<CODE>/next/<task-id>.md). The brief is self-contained and
   carries the full rules inline.
6. Runs the self-checks. Only a passed self-check marks a task done.
   A failed self-check returns the task to the queue with its reason.
7. Pushes under the normal push rules: skill first with CI,
   raw-exam batches of at most 15 files, REPORTS append-only, no
   .github, no deletions.
8. Appends a short REPORTS entry stating what was claimed, what was
   done, and what is still open.

The helper script is scripts/queue_watch.py. It reads the queues,
claims the tasks, prints the briefs to follow, and appends a short
report. Run it like this:

  python3 scripts/queue_watch.py --exams-dir exams/ --worker musi [--dry-run] [--report <file>]

## Stop rules

- Empty queue: when the queue is empty, the run does nothing and
  writes nothing. No claim, no push, no REPORTS append.
- Owner-only queue: when the queue holds only owner items, the run
  does nothing and writes nothing. Owner items stay in the owner
  queue until the owner decides.
- Never dispatch a run: a scheduled run never starts a new GitHub
  Actions run on its own. Exam dispatches runs.
- Never open issues: there are no GitHub issues for this queue. The
  queue files are the single source, to avoid noise and any .github
  change. Musi never opens issues and never edits .github for P23.
- Run in progress: when a run is already in progress, the watch only
  reads the queue cheaply. It does not start work that would clash
  with the run.
- Same failure twice: when the same fix, run, or step fails twice
  for the same cause, stop retrying it. Hold that item with its
  reason in REPORTS, move on to the next items, and fix all holds
  together later in one push.

## Backup

Exam's 5-minute watch stays as the backup. If Musi's schedule misses
a finished run for more than 20 minutes, Exam relays the generated
brief word for word.

## Reporting the setup

Musi must report in REPORTS that her schedule is set up, with its
interval (10 minutes). The setup entry names the interval, the helper
script, and the stop rules above.
