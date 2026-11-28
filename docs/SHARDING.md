# Sharded OCR (step 8, skill 0.2.32)

For exams with too many images for one 90-minute job. AZ-900 has
1054 src images; Tier 1 alone is about 80 minutes on one job, over
the limit. So the page range split comes first, each shard runs as
its own job, and the merge puts the results back together.

## The four scripts

1. `scripts/split_page_ranges.py` — split the exam into page-range shards.
2. `scripts/run_ocr_shard.py` — run the ensemble on one shard.
3. `scripts/merge_ocr_shards.py` — merge the shard outputs into one report.
4. `scripts/apply_ensemble_ocr.py` — overlay the ensemble text onto the extracted items.

## Split

Input: `extracted/split.json`, the extracted item list, which the
pipeline has before OCR. Each question carries its pages and its
question and answer image filenames. When `--media-dir` is given
(the src image directory), the shard images are the src page images
in the shard's page range, with sha256 computed from the files.
Without it, the shard images are the question and answer images
listed in split.json, with sha256 left empty.

Output: `shards.json` with N shards. Config: max images per shard
(default 250, so AZ-900 with 1054 src images is 5 shards). A
question is never split across shards: a shard boundary only falls
between questions, in page order. A single question that alone
exceeds the max gets its own shard, with a warning. Deterministic:
same input gives the same shards.

```
python scripts/split_page_ranges.py --split <out>/<exam>/extracted/split.json \
  --media-dir <raw>/exams/<exam>/runs/<run>/media/src \
  --max-images-per-shard 250 --exam <code> --output <out>/shards.json
```

## Shard job

Runs the ensemble (`scripts/ocr_ensemble.py`) on one shard's images
only, with the cache keyed by image sha256 plus model plus version.
Writes `shard-<k>/ensemble.json` (the ensemble report for this
shard, same shape as the single-job report), `shard-<k>/timing.json`
(wall time, images read, images held, per-model seconds), and a
cache folder the workflow can upload as an artifact.

Hard time guard: stop cleanly before the job limit (config,
default 80 minutes). Before each image, the job checks the
remaining budget against the average time per image so far. When
the budget is about to run out, it stops, marks the unread images
as held with reason `ocr_time_budget`, and still writes the
outputs. A shard that hits the guard is not a failure; the merge
carries the held images forward for Musi review.

```
python scripts/run_ocr_shard.py --shards-file <out>/shards.json \
  --shard-index <k> --images-dir <raw>/exams/<exam>/runs/<run>/media/src \
  --out <out> --config skill/config/ensemble.json \
  --cache <out>/ocr-cache --time-budget-minutes 80
```

## Merge

Reads all shard outputs, checks every question id appears exactly
once and no shard is missing (fails loudly when one is), and writes
one merged `ensemble.json` in the same shape the single-job path
uses. Then the normal path continues: dedupe Pass 0b, fidelity
gate, export, validate_site, score_confidence (index only),
spot_check_sample.

```
python scripts/merge_ocr_shards.py --shards-file <out>/shards.json \
  --shards-dir <out> --output <out>/ensemble.json
```

## Wiring into the run path

`scripts/run_three_phase.py` takes `--ocr ensemble` (default is
`tesseract`, so old runs do not change) and `--ensemble-report`
(the merged ensemble.json, required when `--ocr ensemble`). When
set, it runs the pipeline in two parts:

1. `--stage intake --stage extract` — produces split.json, ocr.json
   and the items, with the old Tesseract read.
2. `scripts/apply_ensemble_ocr.py` — overlays the ensemble text
   onto ocr.json and split.json, in place of the old Tesseract
   read. Held items (no majority, time budget) are not filled.
   The original ocr.json is kept as `extracted/ocr-tesseract.json`.
3. `--stage dedupe --stage export --stage validate_site --stage package` —
   the export stage reads the overlaid ocr.json, so the site file
   gets the ensemble text, and the fidelity gate still holds what
   fails.
4. `scripts/score_confidence.py` — writes the confidence score
   into questions-index.json (index only, never the site file).

Image text from the ensemble must still pass the fidelity gate.
No guessing. Items with no majority or failing the gate go to held
with a reason.

```
python scripts/run_three_phase.py --exam <code> --workspace <ws> \
  --upstream <upstream> --raw-dir <raw>/exams/<exam> \
  --ocr ensemble --ensemble-report <out>/ensemble.json
```

## AZ-900 numbers

- 222 questions, 1054 src images, max 250 per shard: 5 shards.
- Estimated time per shard: Tier 1 is about 4.5 seconds per image
  (PaddleOCR about 1.1 s, docTR about 3.5 s, serialized behind a
  lock). 250 images is about 19 minutes per shard, well inside the
  80-minute guard. The 5 shards run in parallel as matrix jobs.
- Goal: at least 80 percent of the 222 questions exported, or the
  rest go to Musi review then the human queue with reasons.
