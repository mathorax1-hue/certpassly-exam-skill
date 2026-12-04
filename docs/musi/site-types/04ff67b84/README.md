# Site main question.schema.json at 04ff67b84

This folder now holds the live site main `question.schema.json`,
vendored in the skill (ORDER-010, 5 Dec 2026).

## The file

- Path in this folder: `question.schema.json`
- Source in the site tree: `reference/site-format/v2/question.schema.json`
  at site commit `04ff67b84`, the same source the 29 type files in
  `vendor/certpassly-exam-pipeline/reference/site-format/v2/types/`
  came from.
- Vendored from: `~/workspace/projects/certpassly/order010/04ff-question.schema.json`
  (exact bytes, copied without reformat or edit).
- sha256 after the copy:
  `a946be9df045ee5c335b56a91723c81dfd10242d06af4f70436d2cbde2d8c55d`
  (22,116 bytes, verified by `sha256sum` and `cmp` against the source).
- That hash is what live 8330 matches. The gate
  (`scripts/site_schema.py`, used by the pipeline `validate_site`
  stage through patch p032) accepts no other file, and
  `scripts/check_site_sync.py` fails with `schema_not_04ff_live_8330`
  when the schema is any other file.

## Who vendors it

Exam vendors the file from the site tree, the same way the 29 type
files were vendored. Copy the exact bytes; do not reformat, do not
edit, do not merge in fields from another commit. After copying,
check the sha256 against the expected hash above before pushing.

## Files that are NOT the site copy

- The patched pin schema, sha256
  `caa0af25383aa0e25d9eca7131e96b99f93fb1920678d2007946b2931de23177`.
  It is not the site copy. Never call it the site copy.
- The pin working-tree schema, sha256
  `da9331c562a0e08cd156cc5efe6181cb8910ec19c523ff83dc43687190dc728e`.
  It is neither site file.
- The ad73ca751 main schema, sha256
  `09eec887eec5633bead3843152e007369d4facc2316522e4172a6c6d9685ce86`.
  It only adds optional fields and is not what live 8330 serves. A
  pass on only the ad73ca751 main schema is not a pass for live 8330.

## Until the file is here

This section applied before ORDER-010. The file is vendored now,
so the gate runs: the pipeline `validate_site` stage resolves it
through `scripts/site_schema.py`, and `scripts/check_site_sync.py`
passes with it as `--schema`. The gate still refuses to run
validation against any other schema: with the patched pin schema
the pipeline stage fails fast with exit 2 and a clear message, and
`scripts/check_site_sync.py` run against the default schema path
fails with exit 1 and a drift entry naming the schema. That is the
intended behaviour, not a bug.
