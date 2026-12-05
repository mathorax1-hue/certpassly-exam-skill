# Site gates

One builder gate per site rule (FULL-PLAN section 23, ORDER-024
addendum A1): G1 to G122 plus own gates OWN-1 to OWN-4. The spec is
the gates file (raw-exam docs/plan/site-acceptance-gates.md, commit
ef95a64f, 122 gates, 27 content types).

## Files

- `config/site_gates.json`: the one copy of every gate limit, enum,
  phrase list and field map, all taken from the gates file.
- `scripts/check_site_gates.py`: the gate engine. `check_all(inputs,
  cfg)` runs all 126 gates and returns rows plus counts. Each row
  carries gate, family, status, item and reason.
- `scripts/check_release.py`: the release check. Runs all 126 gates
  over one exam's built files, sweeps the push set for retired items,
  and writes `release-report.json` and `release-report.md` with one
  row per gate. It never publishes and never writes to the site.

## Statuses

- `pass`: the rule is met.
- `hold`: the item is held with a machine-readable reason; the build
  never stops for a held item.
- `fail`: a hard rule. Only G117 fails: a run input names
  `catalog:import-json` as the import path. A prohibition sentence
  ("never use catalog:import-json") does not count, and neither does
  the config value that names the legacy command for the gate to look
  for.
- `handoff`: an owner or Head team step, listed with its owner.
- `not_used`: the builder never uses this path (bulk CSV G68 to G70,
  ZIP package G71 to G74). The release check records all seven as
  not_used whatever the inputs say.
- `uncertain`: the input is missing or no site rule is stated. The
  engine never guesses; an uncertain gate names the missing input.

## Built-from-gates-file

The site repo msaqlainhaneef1/CertPassly at pinned commit 04ff67b84
is not readable from this environment (the GitHub connector returns
404 for the repo and for the pinned ref), so the real exam.schema.json,
STAGING_IMPORT_CONTRACT.json and PUBLICATION-HOLD.json could not be
read. Every gate built from the rules the gates file states is marked
built-from-gates-file in its reason. When the real kit schema or
contract is available in the sandbox, the builder reads limits from
that file instead:

- `scripts/build_template_v1.py --kit-schema <exam.schema.json>`:
  the schema-only limits (letters A to H, 2 to 8 options, prompt 10
  or more, seo_title 70, seo_description 160, passing_score 1000)
  come from the kit schema; without it they come from
  config/site_gates.json and the report records kit_schema_source as
  gates_file. A question that breaks a per-question limit is left out
  with reason template_schema; a header that breaks a header limit
  holds the whole file with the same reason. Duplicate question keys
  (G40) are left out with question_key_duplicate.
- `scripts/build_catalog_workbook.py --contract
  <STAGING_IMPORT_CONTRACT.json>`: the workbook is built from the
  contract's 16 sheets and exact headers, including the 7 sheets the
  old builder never wrote (Questions, Answer Options, Explanations,
  Question Sources, Reviews, Products, Launch Checklist). No receipt
  columns are written: the site does not know them. Without a
  contract the builder writes no CSVs and returns a held manifest
  with reason workbook_contract_unavailable. A contract in any other
  shape than {"sheets": {name: {"key_field", "fields"}}} or a list of
  {"name", "key_field", "fields"} fails loudly with
  workbook_contract_unreadable.
- `scripts/check_no_retired.py --publication-hold
  <PUBLICATION-HOLD.json>`: the hold file is a list of exam codes,
  or an object with held_codes or exam_codes. An unknown shape
  returns None and the caller records publication_hold_unavailable
  instead of guessing. `check_push_set()` scans the whole push set
  for retired question keys, retired exam codes and retired status
  values (G118).

## publish_ready

The release report's publish_ready is true only when every builder
gate passes, no retired or held item is in the set, EXAM-001 to
EXAM-004 are closed, exam_v2 is on, and every handoff item is listed
with owner and status. While EXAM-001 to EXAM-004 are open or exam_v2
is off, publish_ready stays false (G121) and the report says so. An
uncertain gate also blocks publish_ready: an unchecked rule is not a
passed rule.

## Own gates

- OWN-1: a study guide is ready only with a reviewer who is not the
  author, at least one verified reference, and a summary.
- OWN-2: every question and exhibit carries a rights note (source,
  receipt id, rights status not_checked, allowed, restricted or
  permission_confirmed). Restricted holds, missing holds. Flag only,
  never deletes.
- OWN-3: similarity against the official guide and official sample
  questions only, never a dump site, plus the P10 cross-exam check.
  Report-only until the owner decides the P30 strictness; never holds
  until then.
- OWN-4: an update log row is written for every vendor change and
  every post-publish correction.

## Site-side release checks

`scripts/run_site_import_gate.py` runs the site commands in the
throwaway sandbox only: `--template` runs `exam:template validate`
(G43), `--workbook` runs `certpassly:catalog-workbook-import
--mode=dry_run` (G81), `--launch-check` runs `seo:launch-check`
(G98), `--release-commands` runs the G120 list
(certpassly:publication-preflight, exams:contamination-audit,
seo:launch-check, exams:integrity-audit,
questions:option-explanation-gaps,
certpassly:publication-pilot-report,
certpassly:export-entity-release-matrix). Every command is recorded
with its exit code and a short output excerpt; a command that cannot
run is recorded as not run, never as passed.

## exam_facts payload

`check_site_gates.write_exam_facts_payload()` writes the admin
updateFacts payload file (key, value, source_url, verified date,
status) in the run folder. The builder never writes to the table
itself. Allowed keys and statuses are enforced; a null fact stays
hidden, never written as a fallback value; a CertPassly review date
is never written as an official version date.

## Notes

- G29 weight sum-to-100 is the builder's own rule (P21), labelled as
  such; no site rule states it.
- G66 quality score is an estimate (parts 25/10/20/15/15/10/15,
  threshold 70), labelled so; the site computes the real score.
- G100: the site emits no Course node and no FAQPage node by design.
  scripts/check_writing_rules.py no longer requires them, and
  WR-MC-8 fails when either is present.
- G117 is a hard rule: no script, doc or run input may name the
  legacy catalog:import-json path as the import path.
- G121: the EXAM-001 to EXAM-004 and exam_v2 block stays. Nothing is
  practice_ready or publish_ready while it is open.
