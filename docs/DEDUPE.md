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

## Pass 0b (after the text layer or Tier 1 read, before Tier 2)

A combined score, not Jaccard alone. Four features:
- Stem similarity: Jaccard on normalized stem words.
- Option similarity: soft option match. For each option in A, the best
  word Jaccard with any option in B, averaged both directions, so
  reordered or partly changed option sets still score high. Matrix
  questions use their row texts as the options.
- Same key: whether the answer keys match.
- Image hash: Hamming distance between the image hashes (threshold 13
  from config). An image hash match alone is NOT a duplicate; it
  needs a text or option match too.

Rule: duplicate only when the stem similarity and the option
similarity both pass their thresholds and the key matches. Same stem
with different options or a different key is a stem collision: keep
both and record it.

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
