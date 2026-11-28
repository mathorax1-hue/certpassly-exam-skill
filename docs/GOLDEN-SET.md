# Golden test set and compare harness (build order step 1)

The golden test set lives in raw-exam docs/golden/ (private). It holds
the ground truth for the OCR bench and the dedupe test set. This skill
holds the code that scores models against it.

## Golden set (raw-exam docs/golden/)

- manifest.json: the 10 bench images from ocr-bench run 46138183269,
  each with its sha256, its truth file and its label. It also lists
  the owner corrections (verified and pending) and the dedupe test set.
- One truth file per image (matrix_q.txt, matrix_a.txt, dropdown1.txt
  and so on). Each file starts with a header (source, question_key,
  image, image_sha256, kind, optional marks and note lines) followed by
  a blank line and the ground truth text, word by word against the
  image, Musi's own read, marked source musi_review. The images
  themselves stay in raw-exam docs/plan/bench/ and are referenced by
  path and sha256, not copied.
- dedupe_test_set.json: 30 pairs from real exam data. 10 near
  duplicate pairs (same question, same key, small wording differences,
  expected duplicate), 10 same stem pairs (different questions sharing
  a stem or the same instruction text, expected not_duplicate), and 10
  same image crop pairs (two crops of the same bench image, expected
  duplicate when both show the full question, not_duplicate when they
  show different halves). Each pair carries the full text (or the crop
  boxes) and the expected label.
- run8_baseline.json: the Tesseract psm6 output on the 10 bench images,
  built from run 46138183269. The baseline for the self-check.
- Owner corrections: q012, q089 (AB-730) and q304 (DEV-401) are listed
  as pending. Their truth is not confirmed, so they are NOT part of the
  golden set until the owner confirms them.

## scripts/golden_compare.py

Compares two OCR result sets against the golden truth and reports per
metric. Metrics: word_accuracy (1 minus word error rate), cer
(character error rate), reading_order (longest common subsequence of
words over truth words), time_s (mean seconds per image), and dedupe
precision and recall on the dedupe test set.

The upgrade rule is in code: a candidate passes only if it is equal or
better on EVERY metric. Otherwise the verdict is reject. A candidate
that is faster and more accurate but worse on reading order is
rejected. A candidate that is more accurate but slower is rejected.

Usage:

    python3 scripts/golden_compare.py <baseline> <candidate> \
        --golden <golden set dir> --report <report.json>

## scripts/compute_dedupe_thresholds.py

Computes the dedupe thresholds from the dedupe test set. It picks the
threshold that gives zero false merges first, then maximum recall, and
writes the thresholds to a JSON file (config/dedupe_thresholds.json).
The thresholds are computed, never guessed.

Text: Jaccard similarity on normalized word sets. A pair is merged
when the similarity is at or above the threshold. Image: average hash
(aHash) on an 8 by 8 grayscale resize, 64 bits. A pair is merged when
the Hamming distance is at or below the threshold. The crops are
generated from the source image with Pillow, using the crop boxes in
the test set.

Current values (computed from the 30 pair test set): text Jaccard
0.9091 (recall 0.3, zero false merges), image Hamming 13 (recall 1.0,
zero false merges). The text threshold has low recall because the
near duplicate similarities (0.75 to 0.97) overlap the same stem
similarities (up to 0.8519). The Jaccard pass alone cannot catch most
near duplicates without also merging same stem questions. The dedupe
(step 5) also uses the exact sha256 pass and the stem collision rule
(same stem plus different choices or key means keep both), which is
what protects the same stem pairs.

## config/bench_models.json

The bench model list for the Florence-2 fp32 retest and TATR. It
names Florence-2 (florence-community/Florence-2-base, dtype fp32) and
TATR (microsoft/table-transformer-structure-recognition, on the table
images), plus the baseline models from run 46138183269. All models are
free. The ocr-bench workflow reads this file for the model list.

## config/dedupe_thresholds.json

The computed dedupe thresholds (see above). Written by
compute_dedupe_thresholds.py. Regenerate it when the dedupe test set
changes; do not edit the numbers by hand.

## Tests

tests/test_golden_compare.py (31 tests) and
tests/test_compute_dedupe_thresholds.py (12 tests). Synthetic fixtures
only, no real exam content.
