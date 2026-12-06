# Lessons log (P43, FULL-PLAN 22.18)

Every failure or owner correction becomes a written rule in the
plan, so no worker repeats it. The rules live once in
config/worker_rules/ so briefs and the playbook pick them up.

## Process

1. After every failure, failed run, or owner correction, write a
   short rule file here with scripts/lessons_log.py. One record
   makes one file, named lessons-<slug>.md.
2. The rule states what went wrong and what to do instead, and it
   names the source order or run it came from.
3. Briefs (P22) and the worker playbook read every file in this
   directory, so a new rule reaches every worker without a second
   copy anywhere else. Never copy a rule into another file.
4. A second run of the same failure is caught by the rule: the
   worker checks this directory before repeating the step, and
   the rule file is rewritten in place, never duplicated.

## Rule file format

Every rule file must contain these fields, in this order:

- Title line: `# <id>: <title>` (for example `# LESSON-001: ...`).
- `Id:` the rule id, for example `LESSON-001`.
- `Source:` the order or run the failure or correction came from,
  for example `ORDER-026` or `Run N 47621981229`. This field is
  required: a rule with no named source is not accepted.
- `Date:` the date the rule was written (optional).
- `## Cause`: what went wrong, in plain words.
- `## New behavior`: what to do instead, in plain words.
- `## Rule`: the standing instruction, fixed text: do not repeat
  the cause above, follow the new behavior instead.

## Example

```
# LESSON-001: Stale REPORTS base erased entries

Id: LESSON-001
Source: ORDER-025, Run N 47621981229
Date: 2026-12-06

## Cause

A push was built from a REPORTS.md copy fetched minutes earlier,
so entries that landed in between were lost.

## New behavior

Fetch REPORTS.md fresh right before every push, append only, and
verify zero deleted lines before asking for approval.

## Rule

Do not repeat the cause above. Follow the new behavior instead.
Briefs and the worker playbook pick up this rule from
config/worker_rules/.
```

## Self-check

Report the rules added and their sources in REPORTS.
