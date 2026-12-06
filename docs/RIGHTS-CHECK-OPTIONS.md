# Rights check options for the owner (P30)

Draft only. No option is chosen here. Musi does not choose.
Exam takes these options to the owner, and the owner decides
the strictness of the question rights check.

The check is scripts/question_rights_check.py. It compares each
question (stem plus options) against a list of known public dump
texts and scores how similar they are. Above the threshold in
config/rights_check.yaml (0.80) the item is flagged. The check
is a flag only in every option: it never deletes, never drops,
and never changes a key.

## Option 1: strict

Flag above a low threshold and hold the item.

- The threshold is lowered, for example to 0.60.
- An item above the threshold is flagged and held with the
  reason rights_check_flagged. It stays held until the owner
  decides it.
- The build goes on with the other items only.

## Option 2: middle

Flag for review, and the build goes on.

- The threshold stays at 0.80.
- An item above the threshold is flagged and sent to the owner
  review queue, with its score and the closest dump text index.
- The item stays in the build with its flag. The build goes on.

## Option 3: light

Report only, in the batch summary.

- The threshold stays at 0.80.
- Flagged items are listed in the batch summary with their
  scores. Nothing is held and nothing goes to the review queue
  unless the owner asks for it later.

## What the owner is asked to decide

1. Which option: strict, middle, or light.
2. If strict, what the low threshold is.
3. Whether a flagged item that the owner clears is recorded, and
   where that record lives.

Until the owner decides, the middle option is the behaviour of
the script as built: flag at 0.80, keep the item in the build
with its flag, and report the flag counts. That is the script
default, not a choice of option. The choice belongs to the owner.
