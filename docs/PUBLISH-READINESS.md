# Publish readiness check (build step 0b)

`scripts/check_publish_ready.py` says, per exam and per item, whether a
site v2 import file is truly publish ready on the site, not only accepted
by the importer. It is build step 0b (FULL-PLAN section 4) and the
simulator readiness check (section 10). The import gate alone does not
prove publish readiness: it only runs the v2 importer and checks the
item is saved as a draft. A draft import alone is never counted as proof.

## Input

- A site v2 import file (JSON, top level exam and questions).
- An exam facts file (JSON, workbook or Template v1 data). It carries
  the facts the v2 file does not: whether the exam exists with a current
  version, duration_minutes and its source (must be official),
  question_count_official, the exam domain names, a topic per question
  key, the reviewer, a rubric per reviewer graded type, the allowed
  reference domains, exam_v2 on or off, practice mode v2 on or off,
  passing_percent, and the site defects that are open (blocked_by_site).
- Optional `--registry` (question_types.json, default is the vendor copy
  in this repo) and optional `--db` (a throwaway sqlite sandbox from
  the import gate, read only).

The script runs locally only. Standard library only. No network. No
site code in the repo. No paid AI. It never edits an item.

## Per item status

- ready: a Lane A choice type (single_choice, multiple_select,
  true_false) with every check passed.
- draft: a publishable non-choice type (Lane B). There is no automated
  path for these, so an admin finishes them in the editors. The
  draft_needs list says what the admin must add (topic, explanation,
  references, reviewer).
- held: a problem that must be fixed. Reasons: unknown_type,
  long_answer_not_publishable, delivery_mode_held, answer_not_found,
  html_guard, no_option_rows, no_topic, no_explanation,
  short_explanation, no_references, ref_domain, no_reviewer, no_rubric.

The html_guard check holds the item and never edits the text. A
less-than sign followed by a letter, "!", "/" or "?" is the trigger
(EXAM-009). answer_not_found items are never published (EXAM-006).
References must be https and on an allowed domain, else held with
reason ref_domain (EXAM-008). Reviewer graded types need a rubric.

## Per exam checks

The 10 simulator readiness checks (FULL-PLAN section 10): exam_exists,
duration_minutes, question_count, domains_match, topics,
passing_percent, exam_v2, practice_mode, testlet_groups, media_alt.
The passing percent is a fixed 70 (EXAM-010, by design).

## Verdict

publish_ready and practice_ready are never true while EXAM-001,
EXAM-002, EXAM-003 or EXAM-004 is open or exam_v2 is off. Those are
recorded as blocked_by_site.

## Usage

    python3 scripts/check_publish_ready.py <v2 file> --facts <exam facts> --report <report.json>

Output is one JSON report per exam with counts (ready, draft, held by
reason), the verdict, the 10 exam checks, the sqlite cross-check result
and one entry per item. Exit code 0 means the report was written; the
verdict may still be not ready. Read the verdict, not the exit code.

## Tests

`tests/test_check_publish_ready.py` uses synthetic fixtures only, with
a pass case and a fail case for every check.
