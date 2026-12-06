# Start here

New here? Read this file first. It is the single entry point for
the whole CertPassly exam system. Read the docs in this order:
this file, then docs/ROLE-WORKER.md or docs/ROLE-SUPERVISOR.md
for your role, then docs/WORKER-PLAYBOOK.md, then
docs/SELF-SCHEDULE.md.

## What the system is

CertPassly turns official vendor exam material into validated
practice exams that a human reviews before anything is published.
A builder runs on a public runner, checks every question against
official sources, and holds anything it cannot verify. Nothing is
published, promoted, or marked human review complete by a tool.
A human promotes it. Held means held, never deleted, never public.

## The four repos and their roles

- certpassly-exam-skill (this repo, public): the shared skill.
  It holds the scripts, tests, config, and docs. It never holds
  real exam PDFs, real answer keys, secrets, or private run data.
- exam (public): the runner repo. It holds the Actions workflows
  that run the builder. Heavy Actions work runs here only.
- raw-exam (private): the working repo. It holds exam inputs,
  review files, research, corrections, orders, plans, reports,
  run results, and worker state. This is where the real work lives.
- ready-exams (private): the finished repo. Only approved finals
  go here, after a human promotion. Nothing else.

The site repo is read-only for this work. Never edit it. Never
push to it. Site bugs and staging layouts belong to the site team.

## The access needed

Name only the secret names here, never values. The access a worker
needs is:

- GITHUB_TOKEN: the GitHub token the runner and the connector use.
  Set it in the approved secure flow. Never paste its value into a
  file, a chat message, or a command line.
- A GitHub account with read access to the four repos above and
  write access only where the role allows it.

Check access with one command: python scripts/doctor_fresh_start.py
--check. It reports each secret name as present or missing. It
never prints a secret value.

## Setup steps

1. Clone the skill repo and read this file.
2. Run the doctor: python scripts/doctor_fresh_start.py --check.
   Fix every FAIL line before you go on.
3. Take the onboarding drill: python scripts/onboarding_drill.py
   --drill worker --out tasks.json, answer the tasks, then grade
   them with --answers. A supervisor takes the supervisor drill.
4. Pass the drill. Your certification is recorded in
   docs/certified-workers.json with the date and the rules version.
   You may claim real tasks only after you pass.
5. Read docs/SELF-SCHEDULE.md and set up your own schedule.
6. Read docs/WORKER-PLAYBOOK.md before you touch the queue.

## How to add a new vendor, certification, or exam

1. Put the official source PDFs in raw-exam under
   exams/<code>/inputs/, fetched from the official vendor pages
   only. Never put an exam PDF in a public link or in this repo.
2. Add the config map entries: the vendor in
   config/vendor_display_names.json and the exam in the exam map
   the builder reads. Use the vendor slug and the exam code exactly
   as the official vendor names them.
3. Add the official objectives and the official exam page URL in
   the research files under exams/<code>/research/.
4. Run the builder for that exam and check the counts against the
   stored files before you report them.

## How to dispatch a run

Musi never dispatches a run. The supervisor dispatches. The trigger
workflow lives in the raw-exam repo. Its inputs are:

- exam_code: the exam code, for example 2V0-21.23.
- promote: false. A run never promotes. Promotion is a separate
  human decision.
- skill_ref: the full 40-character sha of the skill version to run,
  confirmed against origin before dispatch.

Confirm the full sha against origin first. A short sha is not
enough. Never dispatch a run from a local tree that was not pushed.

## How to watch a run cheaply, read its results, and verify them

Watch cheaply: check the run status, then wait. Do not use an AI
to watch a run. When the run finishes, read its results in
exams/<code>/runs/<id>/ in raw-exam. Verify every count against
the stored files: reproduce the run from its stored files with the
real runner command and require 0 status differences before you
pass any count to the owner. A count that was not reproduced is
not reported.

## How to work the queue (P22) and set up a scheduled worker (P23)

The queue is the P22 work queue. Per-exam steps live in
exams/<code>/NEXT.json and NEXT.md, with briefs in
exams/<code>/next/<task-id>.md. The combined queue is in the batch
summary. Claims live in exams/<code>/review/claims.json. A task is
done only when its self-check passes. Owner-marked items stay in
the owner queue. Read docs/WORKER-PLAYBOOK.md for the full steps.

A scheduled worker wakes every 10 minutes, reads the queue, and
works the next claimed task. It never starts a GitHub Actions run.
It never uses GitHub issues. An empty or owner-only queue does
nothing and writes nothing. See docs/SELF-SCHEDULE.md.

## The parallel batch steps (P6, P7, P10)

1. A test batch of 5 exams first.
2. Then a batch of 10.
3. Then a batch of 20.
4. AZ-900 is last of all. It is screenshot-heavy and goes last.

The pilot 2V0-21.23 must be signed off first. No parallel batch is
dispatched until the supervisor accepts the pilot Phase 4 report
and the owner says yes to the pilot promotion.

P10 checks for duplicate questions across exams. It flags only. It
never deletes or auto-drops. The owner decides with pick-one cards.

## Release gates

Nothing is practice_ready or publish_ready while any of these are
open:

- EXAM-001 to EXAM-004: the site blockers recorded in the gates
  file (docs/plan/site-acceptance-gates.md in raw-exam).
- exam_v2 is off.
- The import gate has not run on a fresh lean copy.

Never use catalog:import-json. It creates published content. The
site never lets an import publish. Retired exams are still served
publicly, so retired and held items are never sent to the site.

## The owner review flow

1. The builder holds uncertain items with a reason.
2. The supervisor puts low-confidence items in the owner queue,
   lowest confidence first.
3. The owner reviews and answers. Only the owner answers for the
   owner. A tool never answers for the owner.
4. The owner approves a promotion. Only then does the supervisor
   dispatch a run with promote true.
5. Approved finals go to ready-exams.

## Recovery

- Restoring append-only files: fetch the latest file from main
  first, append only, never edit an older entry, and check the diff
  shows 0 deleted lines before you push. If an entry was lost,
  restore it at once with an append, never a rewrite.
- Rerunning failed exams only: rerun the failed exams, not the
  whole batch. Hold the failed item with its reason and move on.
  If the same fix, run, or step fails twice for the same cause,
  stop retrying it.

## Where every rule lives

- Machine-readable rules, the single source of truth:
  config/worker_rules/ and config/supervisor_rules/. The rule
  files are:
  - config/worker_rules/W-RES-01.md
  - config/worker_rules/W-HOLD-01.md
  - config/worker_rules/W-CLAIM-01.md
  - config/worker_rules/W-STYLE-01.md
  - config/worker_rules/training-drill.md
  - config/supervisor_rules/S-APPROVE-01.md
  - config/supervisor_rules/S-VERIFY-01.md
- Rule changes: docs/RULES-CHANGELOG.md.
- Who is certified: docs/certified-workers.json.
- The full plan: docs/plan/FULL-PLAN.md in raw-exam.
- Orders and reports: docs/musi/ORDERS.md and
  docs/musi/REPORTS.md in raw-exam.
- Role docs: docs/ROLE-SUPERVISOR.md and docs/ROLE-WORKER.md.
- Self-schedule: docs/SELF-SCHEDULE.md.
- Worker playbook: docs/WORKER-PLAYBOOK.md.
