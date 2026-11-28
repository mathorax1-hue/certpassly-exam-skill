# OCR ensemble and confidence score

Build order steps 2 and 3 (FULL-PLAN section 4, section 8 item 8).
`scripts/ocr_ensemble.py` is the tiered voting system over the proven
local models. Scripts only, no paid AI. Free local models run to full
strength.

## Tier 1: every image

PaddleOCR (primary, 2.8.1) and docTR (0.10.0) read every image.
Agreement is the normalized character similarity (difflib ratio on
lowercased, whitespace-collapsed text) at or above the threshold in
`config/ensemble.json` (default 0.95). When they agree, the PaddleOCR
text is taken. Measured on the bench: PaddleOCR and docTR agree at
0.95 or above on 5 of 10 images, so Tier 2 runs on about half the
images.

## Tier 2: only on disagreement or held items

RapidOCR (1.4.4, with a word-split step, because it merges words)
and Tesseract (5.5) vote. A cluster of texts wins only with a
strict majority of the votes cast. When the fast votes tie or are
inconclusive, SmolDocling (256M-preview) runs and can break the tie.
No majority: held, reason `ocr_no_majority`, for Musi review then
human review.

The word-split step (`split_merged_words`) splits a token that is
two known words run together ("Operatingsystem" becomes "Operating
system"). It uses the system dictionary when present, else a
built-in common-words list.

Marks are not read by any model. Pixel methods stay the only mark
readers, as the plan says.

## Adapters and cache

Every model call is behind a small adapter interface
(`ModelAdapter` with `name`, `version` and `read(image_path)`), so
the tests use fake models and no real model is needed in the unit
tests. Real adapters import their library lazily and raise a clear
`ModelUnavailable` error when it is not installed. Each adapter is
loaded once per job, not per image. Images run in parallel on all
cores where the model allows (each adapter is called under a lock
unless it reports `thread_safe`).

Every model output is cached by image sha256 plus model name plus
model version, as JSON on disk under the cache directory. A rerun
never re-reads a cached image. The cache key includes the model
version, so an upgrade re-reads the image once.

## Timing

The run report records time per stage (tier1, tier2) and per model,
plus a total. Tier 1 costs about 4.5 seconds per image (PaddleOCR
1.07 plus docTR 3.46, bench run 8). Tier 2 costs about 1.5 seconds
per image for the fast vote (RapidOCR 1.13 plus Tesseract 0.34),
plus SmolDocling only when needed.

## Per-question confidence score

`confidence_score(signals, config)` in `scripts/ocr_ensemble.py`
returns a score from 0 to 100. Weights, source values and the hold
bar come from `config/ensemble.json` (section `confidence`), loaded
by `EnsembleConfig.from_file` into a `ConfidenceConfig`. The
hardcoded `CONFIDENCE_WEIGHTS` and `CONFIDENCE_SOURCE_VALUES` in
the script are defaults only, used when the config section is
missing.

| Input | Weight | Value |
| --- | --- | --- |
| Tier 1 agreement ratio | 30 | 0-1, PaddleOCR/docTR similarity |
| Tier 2 vote margin | 20 | 0-1, winning cluster margin; 1.0 when Tier 1 agreed |
| Mean model confidence | 15 | 0-100 where reported, else skipped |
| Fidelity gate result | 20 | 1.0 pass, 0.0 fail |
| Text layer versus OCR source | 10 | text_layer 1.0, ocr 0.7, musi_read 0.5 |
| Dedupe status | 5 | ok 1.0, held_duplicate 0.0 |

The score is the weighted mean of the inputs that are present,
scaled to 0-100. Missing inputs are skipped and the weights
re-normalised, so a question without a reported model confidence is
not penalised for it.

`confidence_score` only computes the score. Writing it is the job
of `scripts/score_confidence.py`, which reads questions-index.json
plus the ensemble report (and the fidelity and dedupe reports when
given) and writes a confidence object per question (`score`,
`inputs`, `version`) into questions-index.json ONLY. It never
writes the site file: it refuses to run when the target looks like
a site-format file (a top-level `exam` object carrying
`exam_code`), when the target path is the site file given with
`--site-file`, or when the target filename looks like a site file.
A refused run exits non-zero and writes nothing.

The confidence bar for "held, low confidence" lives in config
(`confidence.hold_bar`). When the bar is above 0 and a question's
score is below it, the writer marks the question held with reason
`low_confidence` in the index. It is 0 (off) for now. It is set
from the first 3 batches so the sampled wrong key count is 0, as
the plan says.

## Spot check

See `scripts/spot_check_sample.py` and its section below.

## Golden set check

Run the ensemble on the golden set images with the real models
using `scripts/run_ensemble_golden.py`, which writes
ensemble-golden.json, candidate.json (already in golden_compare
shape) and golden-compare.json (the verdict):

```
python scripts/run_ensemble_golden.py \
  --manifest <raw-exam>/docs/golden/manifest.json \
  --images-dir <dir with the 10 bench images> \
  --out <dir> --config config/ensemble.json --cache <dir>/ocr-cache
```

Score the report with `scripts/golden_compare.py` against
`run8_baseline.json` (the script does this itself). Do not mark the
ensemble passed without real numbers.

Where the 10 bench images live: raw-exam
`exams/AZ-900/runs/46092989201/media/src/` (the AZ-900 exam run
46092989201 media directory). They are NOT committed in
docs/plan/bench/; the manifest's `image_path` field points there,
but the files were never committed. The ocr-bench workflow copies
them from the AZ-900 run media using the manifest's image names,
and the golden run script takes the same `--images-dir`, so the
workflow copies them there first.

## Tests

`tests/test_ocr_ensemble.py` uses fake models only: Tier 1 agree,
Tier 1 disagree with a Tier 2 majority, Tier 1 disagree with no
majority (held), cache hit (no second call), and a tie that calls
SmolDocling. `tests/test_confidence.py` checks fixed inputs give
the expected scores and the bar at 0 holds nothing.
`tests/test_score_confidence.py` checks the writer writes the
confidence object into the index only, the hard check refuses a
site-format file and leaves it byte-identical, the hold bar above
0 holds low scores and bar 0 holds nothing, config weights are
loaded, and the defaults apply when the config section is missing.
`tests/test_run_ensemble_golden.py` checks the golden run script
with fake models. `tests/test_spot_check.py` checks the sample size
rule, the fixed seed, and the expansion on a non-zero error rate.
