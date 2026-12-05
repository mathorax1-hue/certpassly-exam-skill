# Review pack (step 8b Phases 1 to 3)

`scripts/build_review_pack.py` turns a run's held list into a
review pack a human can answer from. It also builds the confirm
queue (ORDER-013 option D): one entry per exported question
whose key is researched_unverified, so the owner can confirm,
correct or reject the key. `scripts/render_review_page.py`
makes the page. `scripts/apply_review_answers.py` applies the
answers. All three are deterministic, use no network and no
paid AI, and write only into the private raw-exam `review/`
directory. The output is never public; add `review/` to
`check_public_safety`.

## Input

- The run directory: `extracted/split.json` (built stem, options,
  marked answer, pages, question and answer images), and
  `export/fidelity.json` (the held list with reasons, key source,
  coverage and OCR confidence).
- The exported site file `<run>/<exam>.site-format.v2.json` and
  `extracted/visual_draft.json` (row order and row text), plus the
  researched-keys overlay: only for the confirm queue, which reads
  its list from the real export and fidelity output. Held items
  also read the overlay for a proposed key and an official source
  (URL and quote) when a row exists for the item.
- Optional: `ocr-ensemble/ensemble.json` for the local OCR best
  guess, `--media-dir` for the page images (default
  `<run>/media/src`), and `--receipts-dir` plus `--vendor` for
  receipt grading: a saved receipt that passes
  `verify_saved_receipts` for the overlay source URL and quote
  links its receipt id and sha256 to the item.

Key forms: the fidelity report keys questions with the exam
prefix ("EXAM-q001") while the split, the visual draft and the
overlay key them bare ("q001"). The builder strips the prefix
for every lookup. On 0.2.64 it looked the split up by the
prefixed key, missed, and shipped held items with empty stem
and options and no marked answer (Runs D and E); 0.2.65 fixes
that, and the confirm queue site lookup had the same miss.

## Output

- `review/<run>/items/<qid>.json`, one per held item:
  `qid`, `exam`, `run`, `queue` ("owner" or "research"),
  `hold_reasons` (list, from the fidelity reason string),
  `question_kind` and `question` (from the fixed table below),
  `stem`, `options` (letter to text), `marked_answer` (or null),
  `stored_key` (the marked answer, same value as
  `marked_answer`), `proposed_key` (the researched key from the
  overlay row when one exists, or null), `question_type`,
  `key_source` (or null), `pages`, `image_paths` (relative,
  `images/<qid>-<n>.png`, at most 3), `source_url`, `quote`,
  `receipt_id`, `receipt_sha256` (from the overlay source and a
  verified saved receipt when they exist), `missing_fields` (a
  field that is missing is listed here and shown as missing,
  never filled by guessing; the receipt fields are listed only
  when receipt grading was asked for), `ocr_best_guess` (free
  models only, or null), `coverage_percent`,
  `ocr_overall_confidence`.
- `review/<run>/items/<qid>.json`, one per held duplicate (see
  below): `qid`, `exam`, `run`, `queue` ("duplicate"),
  `question_kind` ("duplicate_of"), `question` ("No action
  needed: this question is a duplicate of <qid>."), `stem` (""),
  `options` ({}), `marked_answer` (null), `stored_key` (null),
  `proposed_key` (null), `question_type` (""), `key_source`
  (null), `pages` ([]), `image_paths` ([]), `source_url`,
  `quote`, `receipt_id`, `receipt_sha256` (all null),
  `missing_fields` ([]), `ocr_best_guess` (null),
  `coverage_percent` (null), `ocr_overall_confidence` (null),
  `duplicate_of` (exam-prefixed qid), `duplicate_kind`
  ("exact_text"), `has_fidelity_row` (false),
  `needs_owner_action` (false).
- `review/<run>/items/<qid>.json`, one per confirm item (see
  below): `qid`, `exam`, `run`, `queue` ("confirm"),
  `question_kind` ("confirm_researched_key"), `question`
  ("Is this key right?"), `stem`, `options`, `pages`,
  `image_paths` (same image copy, at most 3), `question_type`,
  `researched_key` (yes/no list in row order),
  `key_rows` (row id and row text), `source_url`, `quote`,
  `receipt_id`, `receipt_sha256`, `confidence`,
  `missing_fields` (a field that is missing is listed here and
  shown as missing, never filled by guessing),
  `coverage_percent`, `ocr_overall_confidence`.
- `review/<run>/images/<qid>-<n>.png`: the question and answer
  images copied from the run media and resized to at most 1600
  px wide as PNG. The source media is never modified.
- `review/<run>/manifest.json`: `exam`, `run`, `held`,
  `owner_queue`, `research_queue`, `duplicate_queue`,
  `confirm_queue`, and the
  per-item `qid` / `queue` / `question_kind` list. Every existing
  field and count stays as it was; `confirm_queue` is added, and
  `duplicate_queue` is added by ORDER-021 X6.

## The duplicate queue (ORDER-021 X6)

A held duplicate has no fidelity row, so the held list never
sees it and the pack builder built no item for it. The record
lives in `extracted/dedupe-held.json` (`question_key`,
`duplicate_of`, `kind`; the runner writes bare keys, the pack
uses exam-prefixed keys). The builder reads that file
(`--dedupe-held`, default `<run-dir>/extracted/dedupe-held.json`)
and gives each duplicate one pack item with queue "duplicate"
and question kind "duplicate_of".

The item states the duplicate target, that no owner action is
needed, that it stays held, and that no fidelity row exists for
it in this run. It claims no key, no stem and no options: those
fields are empty or null, never filled from the split. The page
shows the duplicate note with no answer controls, so no answer
can be given for it, and `apply_review_answers.py` rejects any
answer for the `duplicate_of` kind. A duplicate that already
has a fidelity row already has its own held item, and an
exported question is not held, so neither gets a second item.
A missing dedupe file means no duplicate items, and the pack
builds as before.

## The confirm queue (ORDER-013 option D)
A researched_unverified item is exported, not held, so it never
reached the review pack before. The confirm queue gives the
owner one yes/no question per such item: "Is this key right?".

Which items: after a build, a confirm item is every exported
question whose answer.status is researched_unverified. The list
is read from the real export and fidelity output: a fidelity row
with status exported and researched true, and a site file
question with answer.status researched_unverified. A
researched_official item is not in the queue. A held item is
not in the queue (it already has its own review item). Without
the site file the status cannot be known, so no confirm item
is built. The overlay is never the list on its own: it only
supplies the source URL, the exact quote and the confidence.

The site file is the closed list for answer.status:
owner_key, researched_official, researched_unverified,
answer_not_found. There is no owner_confirmed and no
owner_corrected value in the site schema, so those two are
internal labels only, in answer records, review records and
reports. In the exported site file an owner confirmed or
corrected key has answer.status owner_key, and answer.source
says in plain words that the owner confirmed or corrected it.

The next build reads the owner answers as owner corrections,
with no hand editing. The owner only ever produces
answers.json, and the next build consumes it. The mapping is:

| Owner answer | Site file on the next build |
|---|---|
| yes | The researched key is kept and promoted to owner_confirmed. answer.status owner_key, scoring_excluded false, reviewer_needed false, answer.source says the owner confirmed the key. |
| no plus a corrected_key | The corrected key replaces the researched key and is marked owner_corrected. answer.status owner_key, answer.source says the owner corrected the key. The corrected key is the owner's, so it needs no source receipt. |
| no, no corrected key, type accepts an empty key | The researched key is dropped. The item is exported with answer.status answer_not_found, scoring_excluded true, reviewer_needed true. It is not held and not deleted. Nothing is invented in its place. See the per-type table below: 12 types accept an empty key. |
| no, no corrected key, type rejects an empty key | The item is not exported in this build. It is held with the plain reason owner_rejected_key_needs_research, kept in the run report (rejected_held) and in the next research queue. Nothing is invented in its place. See the per-type table below: 17 types reject an empty key. |

## Which types take an empty key (ORDER-013A Defect B)

Measured from the vendored files only, in the vendor tree at
`reference/site-format/v2/types/<type>.json` (vendored from
`docs/musi/site-types/04ff67b84/`). The check is the real
per-type rule: the empty key the builder emits for the type
(`empty_key` in `build_technical_export.py`: `[]` for
single_choice, true_false, image_based_choice, multiple_select,
hotspot_multi, ordering, scenario_standalone and
case_study_group; `{}` for every other type) is validated
against the type file's `answer_key` rule alone, with the same
jsonschema validator the gate uses. 12 types accept it, 17
reject it.

Accept (12): the empty key passes the type file, so the ORDER-013
rule stands and the item exports with answer_not_found.

| Type | Empty key | answer_key line | Min rule line |
|---|---|---|---|
| audio_response | `{}` | 71 | none: no minProperties or minItems |
| case_study_group | `[]` | 81 | none |
| code_answer | `{}` | 71 | none |
| lab_task | `{}` | 71 | none |
| long_answer | `{}` | 71 | none |
| multimedia_stimulus | `{}` | 81 | none |
| numeric | `{}` | 70 | none |
| scenario_standalone | `[]` | 81 | none |
| short_text | `{}` | 70 | none |
| simulation_ui | `{}` | 71 | none |
| terminal_task | `{}` | 71 | none |
| testlet | `{}` | 86 | none |

Reject (17): the empty key fails the type file, so the item is
held with owner_rejected_key_needs_research instead of being
exported with a key the site rejects. The site type files and
the 04ff bar are fixed and are not edited; validate_site is not
weakened. Vendor rule 5 forbids holding a no-answer item only
where the site can take that item as a draft. Here the site
schema cannot, so this hold is the only honest option.

| Type | Empty key | answer_key line | Min rule line |
|---|---|---|---|
| active_screen | `{}` | 117 | 119: minItems 1 (and the key must be an array, so `{}` also fails the type) |
| categorization | `{}` | 85 | 87: minProperties 1 |
| drag_drop | `{}` | 119 | 121: minProperties 1 |
| hotspot_multi | `[]` | 117 | 119: minItems 1 |
| hotspot_single | `{}` | 117 | 119: minItems 1 (and the key must be an array, so `{}` also fails the type) |
| image_based_choice | `[]` | 73 | 75: minItems 1 |
| inline_dropdown | `{}` | 79 | 81: minProperties 1 |
| matching | `{}` | 88 | 90: minProperties 1 |
| multi_blank_dropdown | `{}` | 79 | 81: minProperties 2 |
| multi_select_matrix | `{}` | 79 | 81: minProperties 1 |
| multiple_select | `[]` | 72 | 74: minItems 2 |
| ordering | `[]` | 83 | 85: minItems 2 |
| single_choice | `[]` | 72 | 74: minItems 1 |
| single_choice_matrix | `{}` | 79 | 81: minProperties 1 |
| text_cloze | `{}` | 79 | 81: minProperties 1 |
| true_false | `[]` | 73 | 75: minItems 1 |
| yes_no_matrix | `{}` | 79 | 81: minProperties 1 |

## The rejected key is remembered (ORDER-013A Defect B item 4)

Either way the rejected item goes back to the research queue
for the next build. A new researched key for it lands in the
confirm queue again. The owner's no is remembered: the same
rejected key is never offered again for that item. The applier
already records which key was rejected: the confirm row in the
owner-corrections file carries it in `researched_key` (see
Phase 3 in the applier doc below). The builder reads that row
and applies the no only when the overlay still carries that
same key for the item; a different key for the same item falls
through to the plain researched path and is offered again. The
confirm-queue builder reads the same remembered keys from the
owner-corrections file and skips an entry whose researched key
equals the remembered rejected key for that item. A different
key is offered.

## The fidelity gate always runs (ORDER-013A Defect A)

An item the owner rejected waives only the missing-key hold
reason. The fidelity gate still runs on it, so its coverage is
a number, not None, and every text check (coverage, missing and
extra words, OCR confidence, type rules) still holds the item.
The waiver is narrow by construction: it applies only when the
exported key is actually empty and every gate reason part only
says the key is absent (the fixed list in patch p042, from the
fidelity key-certainty and shape checks). Any other reason
holds the item. The missing-key hold in the builder is the only
other carve-out for a rejected item, and it stays narrow.

An owner answer is never overridden by the researched key
overlay on a later build. A confirm answer that cannot be
applied to the built rows (the overlay or the corrected key
does not match the rows) is recorded in the run report as
unapplied, so it is visible, not silent. An owner correction
row that already exists (the existing stem form) still works
as before; a confirm row may also carry a stem or options
correction from an earlier owner answer, and that is kept.

Every promoted, replaced or rejected item is recorded in the
run report (`export/technical_report.json`,
`owner_confirmations`) with counts and question keys only,
never key values. The lists are `confirmed`, `corrected`,
`rejected` and `rejected_held` (rejected items held because
their type rejects an empty key), plus `unapplied`, and a
`counts` object with the same four numbers, so a reader need
not count the lists.

The builder change is upstream patch
`patches/upstream/v1.3.1-p040-owner-confirm-queue.patch` (p040)
and `patches/upstream/v1.3.1-p042-owner-confirm-013a.patch`
(p042, ORDER-013A). Both touch only
`scripts/build_technical_export.py`: the confirm row is read
from the owner-corrections file (marked `"confirm": true`), the
confirmed or corrected key is applied to the visual rows, the
site status and source are set from the owner decision, and a
rejected key exports with answer_not_found where the type
accepts an empty key, or is held with
owner_rejected_key_needs_research where it does not. The
fidelity gate and every hold path are unchanged for every other
item; for an owner-rejected item only the missing-key reason is
waived, and the gate still runs. The corrected key travels to
the gate through the researched-key field, but the record says
owner_corrected and the site file says owner_key, so a
corrected key is never reported as researched. The fidelity
row's key_source reads owner_confirmed for a confirmed key and
owner_corrected for a corrected key, inside the internal
records only; the site file keeps answer.status owner_key.

## The fixed question table

One question per item, chosen from the first matching hold
reason, in this order:

| Hold reason | Question kind | Question shown |
|---|---|---|
| held duplicate, no fidelity row | duplicate_of | No action needed: this question is a duplicate of <qid>. |
| nothing built / no type rule matched | type_it | Type the question, choices and answer |
| key not certain / no text key / pixel methods disagree | which_answer | Which answer does the page mark? |
| exhibit file name low confidence | file_name_right | Is this file name right? |
| low OCR words / pass disagreement / anything else | text_right | Is this text right? |

The type-it form is prefilled with the local OCR best guess.
The OCR guess is a prefill, never a key. It is labelled as a
guess on the page, and it never becomes a key on its own.

Only the first hold reason is used to pick the question. An
item with several hold reasons is answered on its first one;
the run report says this plainly.

## Phase 2: the review page

`scripts/render_review_page.py` reads a pack and writes one
self-contained `review/<run>/index.html`. No external scripts,
fonts or URLs. Image on the left, text on the right (stacked
on a narrow screen), clickable answers, an edit box for
corrections, and a button that downloads
`review/<run>/answers.json`.

When the pack holds more than 50 items, the page is split
into sections by question kind (the hold reason), with a
navigation list at the top. Confirm items get their own
section: the researched key with one value per row, the source
shown as plain text without the scheme, the exact quote,
clickable Yes and No, and a box for a corrected key in the same
form as shown. The page still has no external URL: the source
is text, never a link, and the full URL stays in the pack item
file. The downloaded answers.json carries, per confirm item:
qid, answer "yes" or "no", and for a corrected key a
corrected_key in the same form as the researched key shown.

```sh
python scripts/render_review_page.py --pack-dir review/<run> \
  [--out review/<run>/index.html] [--page-size 50]
```

## Phase 3: applying the answers

`scripts/apply_review_answers.py` reads
`review/<run>/answers.json` and the pack's item files,
validates every answer against its item, and merges the
accepted answers into the per-exam corrections file
`exams/<CODE>/review/owner-corrections.json` in the existing
owner-corrections format. An existing corrections file is
merged, never replaced: rows for other questions are kept,
and a new answer replaces the old row for the same question
key. A fully rejected run writes nothing.

Validation, per question kind:
- text_right / file_name_right: the answer is "yes" or "no".
  "yes" confirms the built text. "no" needs a note with the
  corrected text.
- which_answer: the answer is one option letter that exists
  in the item's options.
- type_it: the answer carries the typed stem, options and
  answer_raw as structured fields.

Research queue items need more: a research answer must carry
a source_url, an exact quote and a confidence score (the
03:00 owner rule). A research answer without a citation is
rejected. Research answers are recorded with key_source
"researched" and the citation, never as an owner approval.

Confirm queue items are validated by the confirm rules: the
answer is "yes" or "no". "yes" needs nothing more. "no" needs
either nothing more (reject the key) or a corrected_key that
has the right form for the question type (today only
yes_no_matrix can carry a researched key, so the form is a
yes/no list, one value per row, the same length as the
researched key shown). A "yes" with a corrected key is
rejected, and so is a corrected key on any other kind. An
answer with a wrong form, an unknown qid or a qid that is not
a confirm item is rejected with a plain message and writes
nothing for that row. A confirm answer clears no hold: the
item was exported, not held. The accepted confirm answer is
recorded in the corrections file with `"confirm": true` and
owner_decision "confirmed", "corrected" or "rejected", plus
the researched key, the corrected key when there is one, and
the source URL and quote for the record.

A correction clears only the holds it answers. The upstream
owner-corrections code decides which holds clear on the next
run; each row records what it addresses in its "clears" field
for the run report.

```sh
python scripts/apply_review_answers.py --pack-dir review/<run> \
  --answers <answers.json> \
  --corrections exams/<CODE>/review/owner-corrections.json \
  [--exam-code <CODE>] [--dry-run]
```

Exit code 0 when every answer is accepted, 1 when any answer
is rejected. `--dry-run` validates and writes nothing.

## How answers come back

Two paths, both named here:

1. Main path: Exam shows the owner queue items in chat, one
   at a time, as an image plus a click card, and writes
   `review/<run>/answers.json` from the owner's clicks.
2. Phone and offline view: the owner opens the review page,
   answers there, and downloads answers.json.

Either path produces the same answers.json, and Phase 3
applies it the same way.

## Routing (03:00 owner rule)

- Research queue: the item has no marked answer, or the key is
  uncertain (the which-answer question). The research phase
  finds the answer in official vendor docs, never a guess.
- Owner queue: a built question a person can judge (a marked
  answer to confirm, a page image to read, or the type-it form).
- Duplicate queue (ORDER-021 X6): a held duplicate has no
  fidelity row, so it has no reviewable question and no action
  for anyone. It gets a pack item so every held item is visible,
  with queue "duplicate". It stays held and it never goes to
  the owner queue. The item claims no key, no stem and no
  options, and the page shows it with no answer controls.

## CLI

```sh
python scripts/build_review_pack.py --run-dir <run dir> \
  --exam-code <CODE> --run-id <id> --out-dir review/<run> \
  [--fidelity-report <fidelity.json>] [--split <split.json>] \
  [--ensemble-report <ensemble.json>] [--media-dir <media/src>] \
  [--max-images 3] [--max-width 1600] \
  [--site-file <site file>] [--visual-draft <visual_draft.json>] \
  [--researched-keys <researched-keys.json>] [--root <root>]
```

Exit code 0 on success. It prints a JSON summary with `held`,
`owner_queue`, `research_queue`, `confirm_queue` and `out`. A
missing image is skipped, not fatal. A missing site file means
no confirm items are built.

## Dependencies

Python 3.11+, stdlib, Pillow (for the PNG resize). No network,
no paid AI, no upstream code.

## Tests

- `tests/test_build_review_pack.py` (18 tests, synthetic
  fixtures only, no real exam content): each hold reason in
  the question table, owner/research routing, one item per
  held question, item fields, PNG resize to at most 1600 px
  wide, real PNG header check, a missing image skipped, and
  the OCR best guess from the ocr_table.
- `tests/test_render_review_page.py` (8 tests): all items
  rendered, no external URLs, scripts or fonts, the OCR guess
  label, clickable radios, yes/no for text questions, the
  download button, a missing image note, and the section
  split for a pack over 50 items.
- `tests/test_apply_review_answers.py` (12 tests): yes/no
  validation, the note requirement for "no", the option
  letter check, type-it structured fields, an unknown qid,
  the research citation requirement, merge keeping other
  rows, a new answer replacing the old row, and the dry run.
- `tests/test_owner_confirm_queue.py` (38 tests, synthetic
  fixtures only, no real exam content): the confirm pack
  (one entry for a researched_unverified item with image,
  question, key, source URL and quote; none for a
  researched_official item or a held item; missing fields
  listed, not guessed; existing manifest counts kept), the
  confirm page (clickable Yes and No, corrected-key box, no
  external URL), the confirm applier (yes, no, corrected key,
  wrong form, unknown qid, confirm answer for a non-confirm
  item, existing kinds unchanged), and the three answer paths
  end to end on the real builder with a real PNG and a real
  PDF made with PyMuPDF (yes promotes to owner_key with the
  source saying confirmed and the file validating against the
  vendored 04ff schema; corrected key replaces it with the
  source saying corrected; no on yes_no_matrix is held with
  owner_rejected_key_needs_research, not in the site file, in
  the run report as rejected_held and in the next research
  queue, and the validate_site command exits 0; no on
  scenario_standalone, a type that accepts an empty key,
  exports answer_not_found with scoring excluded and reviewer
  needed, and the validate_site command exits 0; no answers
  leaves the build unchanged; the hold list is unchanged for
  no answers, yes and corrected, with only the planned
  owner_rejected_key_needs_research hold added on the no path;
  the owner answer is never overridden by the overlay; the
  existing stem-form correction still works). Defect A is
  proved on input whose source text no longer matches the
  question: no, corrected and yes are all held, each with
  coverage 75.0, a number, not None. The rejected key is
  never offered again, and a different key for the same item
  is offered. The run report counts confirmations, and the
  fidelity row reads owner_confirmed and owner_corrected.
  run_three_phase on a fixture with one no answer exits 0
  with the summary saying ok (fake upstream running the real
  builder and the real validate_site command).

## Registry

Tool ids `build_review_pack`, `render_review_page` and
`apply_review_answers`, version 0.2.35. No new tool id: the
confirm queue is a feature of these three tools, not a new
script, so the registry entries for the three tools now
describe the confirm queue in their side effects.
