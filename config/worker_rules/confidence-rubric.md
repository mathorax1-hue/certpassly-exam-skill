# Z7 confidence rubric (review confidence)

This file is the single source of truth for the confidence rubric.
The rubric is config, not a model judgment. The AI supplies only the
per-option verdicts and the mapping of each reason to a saved receipt
quote. scripts/calc_review_confidence.py reads
config/review_confidence.yaml and computes the percentage. The same
evidence set gives the same percentage every time, and the percentage
never reaches 100.

## Bands

The band is set by the weakest evidence class across ALL options, not
only across the suggested key. A choose-two or choose-three key is
wrong if any distractor is actually correct, so a weak verdict on any
option weakens the whole suggestion. The start of each band is its top.
Deductions subtract from it, floored at the band bottom, so the basis
text always matches the number.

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

## Evidence classes, weakest first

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

## Deductions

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

## Owner review threshold

Only items below the config threshold in config/review_confidence.yaml
(starts at 75) go in the owner queue, sorted lowest first. A worker
never sends an item to the owner queue on a feeling. The number
decides, and the number comes from the rubric above.
