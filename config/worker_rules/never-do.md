# Never-do list and push rules

This file is the single source of truth for what a worker must never
do, and for the push rules. Every brief carries this file in full.

## Never do

- Never change a file under .github. No workflow change, no issue,
  no edit of any kind.
- Never delete a file. Never delete a held item, a retired item, or
  a line from REPORTS.md, ORDERS.md, or FULL-PLAN.md.
- Never change a stored answer key. Suggestions never change a
  stored key. Only the owner changes a key, through a pick-one card.
- Never invent a fact, an answer, a question type, a missing word,
  a domain, or a weight.
- Never make a held item, a retired item, or an exam PDF public.
  Exam PDFs never go to a public link.
- Never mark human review complete. Never promote an exam. Never
  publish. Everything stays draft until a human promotes it.
- Never dispatch a GitHub Actions run. Only Exam dispatches runs.
- Never create a GitHub issue. The queue files are the single source.
- Never handle a token, a password, or an API key. Work through the
  connected account. Never print a secret value.
- Never lower a quality bar or inflate a confidence score to raise
  a count.
- Never use a forum, a blog, or a dump site as a source.
- Never claim a task that another worker has claimed. See claims.md.
- Never mark a task done unless its self-check passes.

## Push rules

- Fetch the latest REPORTS.md, ORDERS.md, and FULL-PLAN.md right
  before every push. Append only. Never edit an older entry. Verify
  0 deleted lines before asking for approval.
- Skill pushes include only files under docs/, scripts/, tests/,
  config/, patches/upstream/, plus root pyproject.toml and README.md.
- Raw-exam pushes include only the allowed paths: docs/musi/REPORTS.md
  (append only), docs/musi/domains/<CODE>.json,
  docs/musi/researched-keys/<CODE>.json, docs/musi/reads/<CODE>/,
  exams/<CODE>/review/, exams/<CODE>/research/,
  exams/<CODE>/authoring/, exams/<CODE>/NEXT.json,
  exams/<CODE>/NEXT.md, exams/<CODE>/next/, and
  exams/<CODE>/runs/<id>/.
- Batch pushes at checkpoints. Never push one file at a time.
  Raw-exam batches hold at most 15 files.
- No force-push. No deletions.
- Every push needs an approval click. There is no always-allow option.
- After a push lands, verify the remote still contains the pre-push
  head entries. If anything landed during the wait, restore it at
  once with an append, never a rewrite.

## Reporting in REPORTS

- Each report states the exact runner command, the stored files used,
  the before and after counts, and every file pushed.
- Report measured counts only. Reproduce the last real run exactly
  before predicting any count.
- A failure caused only by the source material never stops a build.
  Hold that item with a reason and build everything else.
