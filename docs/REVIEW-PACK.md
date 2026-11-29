# Review pack (step 8b Phases 1 to 3)

`scripts/build_review_pack.py` turns a run's held list into a
review pack a human can answer from. `scripts/render_review_page.py`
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
- Optional: `ocr-ensemble/ensemble.json` for the local OCR best
  guess, and `--media-dir` for the page images (default
  `<run>/media/src`).

## Output

- `review/<run>/items/<qid>.json`, one per held item:
  `qid`, `exam`, `run`, `queue` ("owner" or "research"),
  `hold_reasons` (list, from the fidelity reason string),
  `question_kind` and `question` (from the fixed table below),
  `stem`, `options` (letter to text), `marked_answer` (or null),
  `key_source` (or null), `pages`, `image_paths` (relative,
  `images/<qid>-<n>.png`, at most 3), `ocr_best_guess` (free
  models only, or null), `coverage_percent`,
  `ocr_overall_confidence`.
- `review/<run>/images/<qid>-<n>.png`: the question and answer
  images copied from the run media and resized to at most 1600
  px wide as PNG. The source media is never modified.
- `review/<run>/manifest.json`: `exam`, `run`, `held`,
  `owner_queue`, `research_queue`, and the per-item
  `qid` / `queue` / `question_kind` list.

## The fixed question table

One question per item, chosen from the first matching hold
reason, in this order:

| Hold reason | Question kind | Question shown |
|---|---|---|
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
navigation list at the top.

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

## CLI

```sh
python scripts/build_review_pack.py --run-dir <run dir> \
  --exam-code <CODE> --run-id <id> --out-dir review/<run> \
  [--fidelity-report <fidelity.json>] [--split <split.json>] \
  [--ensemble-report <ensemble.json>] [--media-dir <media/src>] \
  [--max-images 3] [--max-width 1600]
```

Exit code 0 on success. It prints a JSON summary with `held`,
`owner_queue`, `research_queue` and `out`. A missing image is
skipped, not fatal.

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

## Registry

Tool ids `build_review_pack`, `render_review_page` and
`apply_review_answers`, version 0.2.35.
