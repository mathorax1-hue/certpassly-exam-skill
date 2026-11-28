# Phase 0 dedupe (build order step 5)

Phase 0 runs before any build step, on every exam, every time, in two
passes. A duplicate never fails the whole exam. The first copy is
kept, the later copy is held with duplicate_of, and a dedupe report
is written. The report holds question ids, hashes and similarity
scores only. No question text.

## Pass 0a (before extract)

Exact sha256 of each image and of the normalized PDF text layer per
question. Exact repeats are caught with no model. The exact match is
the normalised stem plus choices plus key. Two questions with the
same stem and options but a different key are NOT exact duplicates.

An exact-text match only counts when both questions have real
content to match on. The stem is first stripped of instruction
boilerplate (HOTSPOT and DRAG DROP labels, the yes/no matrix
instruction, the sentence-completion and answer-area instructions,
the drag-drop instruction). After stripping, the stem must still be
at least 12 characters, and the match must be backed by matching
options, a matching key, or a shared image hash. Empty or very
short stems are never marked duplicate. Two questions whose stems
are only shared boilerplate are never marked duplicate, even when
their full text is identical, because the real content of those
questions lives in the images, not in the text stem. This fixed the
AZ-900 run 46183517328 false duplicates (skill 0.2.34): 160
questions held as duplicates of 4 boilerplate stems, now 0 held.

An absent key is no key, not an empty-string key. Two questions
with no key do not count as having the same key.

## Pass 0b (after the text layer or Tier 1 read, before Tier 2)

A combined score, not Jaccard alone. Four features:
- Stem similarity: Jaccard on the normalized stem words, after
  instruction boilerplate is stripped. Two questions that share
  only an instruction template score 0.
- Option similarity: soft option match. For each option in A, the best
  word Jaccard with any option in B, averaged both directions, so
  reordered or partly changed option sets still score high. Matrix
  questions use their row texts as the options.
- Same key: whether the answer keys match. An absent key is no key.
- Image hash: Hamming distance between the image hashes (threshold 13
  from config). An image hash match alone is NOT a duplicate; it
  needs a text or option match too.

Rule: duplicate only when the stem similarity and the option
similarity both pass their thresholds and the key matches. Same stem
with different options or a different key is a stem collision: keep
both and record it. A pair is skipped entirely when either stem is
shorter than 12 characters after boilerplate is stripped: a very
short stem has no content to match on.

## Site rule check

The same rule the site uses (normalise the stem only with letters and
digits, minimum 12 characters). A hit with identical choices and key
is a true duplicate. A hit with different choices or key is a stem
collision: keep both, record both in the dedupe report as
stem_collision, because the site will warn on them (and hold them if
the site policy is set to hold). Our validator compares stem plus
choices plus interaction plus content blocks, so it passes a pair
that shares a stem and differs in choices, while the site warns on
the same pair. The site rule check is the proof for the site, not our
validator.

## Pass 0b again on the site file after export

A check, it must find zero duplicates. Run the same script on the
site file with --check-only after the held questions are removed from
the export. The stem collisions remain (the site warns on them, but
they do not fail the file).

## Run path (build order step 5b, skill 0.2.25)

The dedupe is wired into the technical run path as an upstream stage,
so a rerun no longer fails at validate_site on duplicates.

- The technical stage order is intake, extract, dedupe, export,
  validate_site, package. The dedupe stage is patches/upstream/
  v1.3.1-dedupe-stage.patch, which adds scripts/dedupe_stage.py and
  the stage to run_pipeline.py.
- The dedupe stage reads out/<exam>/extracted/split.json and runs the
  skill's scripts/dedupe.py (Pass 0a and Pass 0b) with
  config/dedupe_thresholds.json. It writes out/<exam>/phase-reports/
  dedupe-report.json and out/<exam>/extracted/dedupe-held.json (held
  keys with duplicate_of, ids only, no question text).
- run_three_phase.py sets CERTPASSLY_DEDUPE_SKILL_ROOT to the skill
  root before it calls the pipeline. The dedupe stage reads that env
  var first. On the runner the skill and the upstream are separate
  folders, and paths.skill_root() points at the upstream folder (it
  has reference/site-format), not at the skill, so the env var is the
  only reliable path. The stage falls back to paths.skill_root() for
  a local checkout where the skill and the upstream share one tree.
- The export stage (build_technical_export.py, same patch) reads
  dedupe-held.json and skips those keys: each held copy is recorded
  with reason duplicate_of <first key> and is never written to the
  site file as an active question. The first copy is kept.
- The validate_site stage runs the dedupe check-only pass on the site
  file after validate_question_v2.py. It must find zero duplicates;
  if it finds any, the run fails with a clear count (no question text).
- run_three_phase.py adds the dedupe counts to public-summary.json:
  duplicates_held, dedupe_exact, dedupe_near, dedupe_stem_collision.
  The change-report duplicate count (question_fingerprint.py) is a
  different number: it counts only exact fingerprint matches (stem
  plus choices in order plus answer) within the same run, while the
  dedupe counts exact (order-free) plus near duplicates. The dedupe
  number is higher whenever a near duplicate or a reordered-choices
  exact duplicate is held. The two counts agree only when every held
  duplicate is an exact fingerprint match.

## Thresholds

config/dedupe_thresholds.json, computed by
scripts/compute_dedupe_thresholds.py from the dedupe test set
(raw-exam docs/golden/dedupe_test_set.json), never guessed. Current
values: stem Jaccard 0.619, option Jaccard 0.6208, image Hamming 13.
Combined recall 1.0 (15 of 15 expected duplicates, zero false
merges). The single full-text Jaccard threshold is kept in the file
for comparison: 0.9091, recall 0.3. The combined score is what
separates near duplicates from same-stem questions, because
same-stem pairs differ in their options or their key.

## Usage

    python3 scripts/dedupe.py <questions.json or site file> \
        --exam <code> \
        --thresholds config/dedupe_thresholds.json \
        --report <report.json>

    python3 scripts/dedupe.py <site file> --exam <code> \
        --thresholds config/dedupe_thresholds.json --check-only

## Tests

tests/test_dedupe.py (28 tests) and
tests/test_compute_dedupe_thresholds.py (16 tests). Synthetic fixtures
only, no real exam content.
