# Worker Playbook (P22)

The full end-to-end manual for every phase, and a complete how-to for
any new worker. A worker can be Musi, another AI, or a human. Exam
still approves pushes and verifies runs. The owner sees only
owner-marked items.

If you are new, read this whole file once, then work from the brief
file of the task you claim. Every brief is self-contained and carries
the full rules inline. This playbook is the map. The brief is the job.

## Repo layout

There are four repos, plus the read-only site repo.

- certpassly-exam-skill (public): the skill repo. This is where the
  shared scripts, tests, config, and docs live. You are reading it now.
  Public means no real exam text, no real answer keys, no real
  receipts, and no secrets ever land here.
- exam (public): the runner repo. GitHub Actions runs the builder here.
- raw-exam (private): the working repo. Exam inputs, review files,
  research, authoring, runs, and the queue files live here.
- ready-exams (private): only approved finals go here. A worker never
  writes here.
- The site repo is read-only for a worker. Site bugs belong to Ori.

Skill repo layout:

- scripts/: the builder and helper scripts.
- tests/: tests for the scripts. Every new script needs tests.
- config/: config files, including config/worker_rules/, the single
  source of truth for worker rules.
- docs/: docs, including this playbook and docs/QUEUE-WATCH.md.
- src/, vendor/, patches/upstream/, examples/, knowledge/, tools/:
  builder code, vendor data, upstream patches, examples, lessons,
  and tooling.

Raw-exam layout for one exam (exam code ACM-100 is the fictional
example used in all fixtures):

- exams/ACM-100/NEXT.json and NEXT.md: the work queue.
- exams/ACM-100/next/<task-id>.md: one brief per task.
- exams/ACM-100/review/: review files and claims.json.
- exams/ACM-100/research/: research facts and receipts.
- exams/ACM-100/authoring/: authored explanations and fields.
- exams/ACM-100/runs/<id>/: one folder per run, with a copy of the
  queue files.
- exams/ACM-100/pages/: exam pages, with draft.md, sources.json,
  seo.json, and checks.json.

## Allowed push paths

Skill repo pushes include only files under docs/, scripts/, tests/,
config/, patches/upstream/, plus root pyproject.toml and README.md.

Raw-exam pushes include only:

- docs/musi/REPORTS.md (append only)
- docs/musi/domains/<CODE>.json
- docs/musi/researched-keys/<CODE>.json
- docs/musi/reads/<CODE>/
- exams/<CODE>/review/
- exams/<CODE>/research/
- exams/<CODE>/authoring/
- exams/<CODE>/NEXT.json, exams/<CODE>/NEXT.md, exams/<CODE>/next/
- exams/<CODE>/runs/<id>/

Never push anything else. Never push exams/<CODE>/source/,
exams/<CODE>/runs/ outside the run folder rule above, .github/,
docs/plan/, ORDERS.md, or another exam's folder.

## Push rules

- Fetch the latest REPORTS.md, ORDERS.md, and FULL-PLAN.md right
  before every push. Append only. Never edit an older entry. Verify
  0 deleted lines before asking for approval.
- Batch pushes at checkpoints. Never push one file at a time.
  Raw-exam batches hold at most 15 files.
- No force-push. No deletions.
- Every GitHub write needs an approval click. There is no
  always-allow option.
- After a push lands, verify the remote still contains the pre-push
  head entries. If anything landed during the wait, restore it at
  once with an append, never a rewrite.
- Skill first with CI, then raw-exam. A skill change is not live
  until CI is green on the pushed full sha.

## Official-sources-only rule

- Use vendor docs, exam pages, and official learn pages only.
- Never use forums, blogs, or dump sites.
- Never use a search result snippet as a source. Open the official
  page, save a receipt, and cite the page.
- If no official source settles an item, mark it needs owner. Never
  guess, never invent, never fill the gap with a plausible answer.

## Receipts

Every researched fact needs a saved receipt:

- The official page URL.
- The exact quote from the page that states the fact.
- The date the page was read.
- The vendor and exam version the page covers, when the page says so.

A fact without a receipt is not a fact. It is a guess, and it is held.

If the official pages disagree, record both, hold the item, and mark
it for the owner. Do not pick a side. If the official pages are
silent, hold the item and mark it needs owner. Silence is not evidence.

A single missing or unverifiable receipt never fails the whole run.
Hold only the items or facts that depend on it, and build everything
else.

## The writing guideline (P18) and the owner style guideline, in full

Write as an expert content writer and copywriter, in perfect
professional but simple English, with human emotion. Use short
sentences, each with one meaning. Write in the first person,
confident, like explaining to another person. Never write templated
content. Follow Google and expert guidance for clear, helpful writing.

What that means in practice:

- Simple English. Short words where a short word works. No jargon
  unless the exam term itself is jargon, and then explain it in plain
  words the first time.
- Short sentences. One meaning per sentence. If a sentence has two
  ideas, split it.
- First person. Say "I" where a person would. Do not write in the
  third person about the reader, and do not write in a flat manual
  voice.
- Human emotion. Sound like a person who knows the subject and cares
  that the reader understands it. Never sound like a form letter.
- No templates. Every explanation is written for its own question.
  A templated or copy-paste explanation is held, not shipped.
- Every fact is cited from an official source. An uncited fact is
  held, not shipped.

P18 style check. Every explanation must pass it before it ships:

- No em dashes and no en dashes. Use a comma, a full stop, or a
  short sentence instead.
- No emoji.
- Plain ASCII only.
- Short sentences. No sentence runs on past a clear single idea.
- The explanation explains why the correct answer is correct, and
  why each wrong option is wrong, in the reader's own terms.
- The explanation never names or hints the answer in a way that
  gives it away before the reader has thought. It teaches, it does
  not leak.
- The explanation never invents a fact. Every claim in it traces to
  a saved official receipt.

Self-check command:

  python3 scripts/check_explanation_style.py --exam <CODE>

A failed style check holds the explanation. Fix the words, never
lower the bar, and never mark a failed explanation as passed.

## The Z7 confidence rubric

The rubric is config, not a model judgment. The AI supplies only the
per-option verdicts and the mapping of each reason to a saved receipt
quote. scripts/calc_review_confidence.py reads
config/review_confidence.yaml and computes the percentage. The same
evidence set gives the same percentage every time, and the percentage
never reaches 100.

Bands. The band is set by the weakest evidence class across ALL
options, not only across the suggested key. A choose-two or
choose-three key is wrong if any distractor is actually correct, so a
weak verdict on any option weakens the whole suggestion. The start of
each band is its top. Deductions subtract from it, floored at the band
bottom, so the basis text always matches the number.

- direct, 90 to 97: an official current-version page states the
  deciding fact directly for every option.
- inference, 75 to 89: official docs support the verdict but need
  inference.
- partial, 50 to 74: the verdict rests on an older-version or
  newer-version receipt, or no saved official receipt supports it
  (verdict unsure), or the official sources are ambiguous.
- pdf_only, 30 to 49: the verdict rests only on the PDF or other
  source material, or on unofficial material. The pdf_only band floor
  is 30. Below 30 the number carries no information beyond
  "no evidence".

Evidence classes, weakest first:

- direct: a saved official current-version receipt whose quote states
  the deciding fact directly for that option.
- inference: a saved official receipt supports the verdict, but the
  verdict needs inference. The fact is shown by absence of mention
  on the page, by reading the scope of a statement, or by a step
  stated elsewhere on the saved page rather than in the quoted text.
- partial: the verdict rests on an older-version or newer-version
  receipt, or no saved official receipt supports it (verdict unsure),
  or the official sources are ambiguous.
- pdf_only: the verdict rests only on the PDF or other source
  material, or on unofficial material.

Deductions are counted once per weakness under the most specific type.
No double count: a receipt flagged version_mismatch is not also
counted as an inference step for the same option, and an unsure option
is not also counted as an inference step.

- version_mismatch covers a newer-version receipt as well as an
  older-version one. The exam tests the exam version, so a
  newer-version page may describe changed behaviour.
- An unsure option always costs its points, even when it is a
  distractor whose exclusion does not change the suggested key
  letters. An unsure distractor leaves open the chance that the key
  has one more correct option than suggested.

Owner review threshold. Only items below the config threshold in
config/review_confidence.yaml (starts at 75) go in the owner queue,
sorted lowest first. A worker never sends an item to the owner queue
on a feeling. The number decides, and the number comes from the
rubric above.

## Domain research (P21)

- Research the official exam guide and the official learn pages for
  the exam version being built.
- Record each domain with its official name, its weight when the
  official guide gives one, and the receipt that supports it.
- Never invent a weight. The guide gives no weight per section, so
  no weight is recorded. A domain without an official weight stays
  weightless, never guessed.
- Derived weights come only from the approved derivation in
  scripts/derive_domain_weights.py, never from a feeling.
- If the official guide changes, flag every page that cites the
  changed fact. A changed fact flags every citing page in the P22
  queue as a domain_update task.
- Every question maps to exactly one domain from the official guide.
- A question whose domain is uncertain is held as
  domain_mapping_uncertain. Never guess a domain.
- The mapping is checked by scripts/check_domain_map.py. A failed
  check holds the question, never ships it.
- A domain that is thin, with few questions against the official
  blueprint, is flagged with counts and the gap. A thin domain never
  blocks a build and never invents questions.

## Every pipeline step and its dependencies

The steps, in order, are:

| # | Step | Depends on |
|---|------|------------|
| 1 | Research | (none) |
| 2 | Domain research | Research |
| 3 | Key verification | Research |
| 4 | Domain mapping | Domain research |
| 5 | Explanation writing | Key verification, Domain mapping |
| 6 | Review suggestions | Explanation writing |
| 7 | Spot-checks | Explanation writing |
| 8 | Page prose | Domain mapping, Explanation writing |
| 9 | Packaging | Page prose, Spot-checks |
| 10 | Final checks | Packaging |

Statuses: not_started, blocked, claimed, done, failed.

- A step is done only when every task of that step passed its
  self-check.
- A later step stays blocked until its earlier dependencies are done,
  or until the blocking item is marked owner.
- Owner-marked items never block a worker step. They stay in the
  owner queue until the owner decides.
- A failed task keeps its step open. The failure reason is recorded
  on the task, and the task goes back to the queue with its reason.

The full step table is the single source of truth in
config/worker_rules/queue-steps.md. scripts/write_next_queue.py
reads it to build the queue.

Task types: domain_research_missing, answer_key_to_verify,
explanation_missing, explanation_style_failed,
domain_mapping_uncertain, spot_check_to_fill,
review_suggestion_to_fill, page_prose_to_write,
packaging_to_complete, final_checks, owner_decision_needed,
correction_to_verify, domain_update, difficulty_review.

## How to claim a task

1. Read exams/<CODE>/NEXT.json and find a task with status
   not_started or failed, with owner false.
2. Read exams/<CODE>/review/claims.json. If the task id is already
   claimed by another worker and the claim has not expired, do not
   claim it. Pick another task.
3. Write your claim into claims.json with your worker name and the
   current UTC time. Set the task status to claimed in NEXT.json.
4. Do the task by following its brief file
   exams/<CODE>/next/<task-id>.md.
5. Run the task self-check. Only a passed self-check marks the task
   done. A failed self-check returns the task to the queue with its
   reason recorded, and releases the claim.

Claims expire after 2 hours without a heartbeat. A claim whose
claimed_at is more than 2 hours old is treated as unclaimed, and
another worker may claim the task. Refresh claimed_at at least once
an hour while you are still working. See
config/worker_rules/claims.md.

## How to self-check

- Every task lists its self-check command in NEXT.json and in its
  brief. Run it from the skill repo root.
- A task is done only when its self-check passes.
- A failed self-check returns the task to the queue with its reason.
  Fix the work, never lower the bar, and never mark a failed task as
  passed.
- If the same fix, run, or step fails twice for the same cause, stop
  retrying it. Hold that item with its reason in REPORTS, move on to
  the next items, and fix all holds together later in one push.

## How to report in REPORTS

- Each report states the exact runner command, the stored files used,
  the before and after counts, and every file pushed.
- Report measured counts only. Reproduce the last real run exactly
  before predicting any count.
- A failure caused only by the source material never stops a build.
  Hold that item with a reason and build everything else.
- Append only. Never edit an older entry. Fetch fresh right before
  every push and verify 0 deleted lines.

## What never to do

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
- Never claim a task that another worker has claimed.
- Never mark a task done unless its self-check passes.

The full never-do list is the single source of truth in
config/worker_rules/never-do.md. Every brief carries it in full.
