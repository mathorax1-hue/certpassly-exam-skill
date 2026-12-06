# Role: Worker

The worker role is docs/WORKER-PLAYBOOK.md. Read that file before
you touch the queue. It is the full playbook for a worker: the
per-exam steps, the queue, claims, self-checks, and the owner queue.

Short form:

1. Read docs/START-HERE.md first.
2. Run the doctor: python scripts/doctor_fresh_start.py --check.
3. Pass the onboarding drill: python scripts/onboarding_drill.py
   --drill worker. Your certification is recorded in
   docs/certified-workers.json. You may claim real tasks only after
   you pass.
4. Read docs/SELF-SCHEDULE.md and set up your schedule.
5. Read docs/WORKER-PLAYBOOK.md and work the queue.

The rules you work under live once in config/worker_rules/. The
rules changelog is docs/RULES-CHANGELOG.md. When the rules version
changes, read the changelog and pass the delta drill before you
claim a new task.
