# Technical reconciliation requires an exported duplicate target

A removed duplicate used to count as reconciled when its retained target
was in the held index. This counted both copies as unavailable to the
learner and could leave a successful technical status with no exported
representative. Strict package verification also accepted an explicit
removed-to-held link.

The final-artifact checker now requires the retained ID in the exported
set; the strict package checker additionally requires that ID in the
site artifact. The non-strict package profile is unchanged for historical
readback. This does not modify source records, change OCR/fidelity
thresholds, or allow promotion. A rejected candidate remains private and
must be reviewed before rebuilding affected records.

Synthetic regressions:
```sh
PYTHONPATH=src python -m pytest -q tests/test_check_reconciliation.py \
  tests/test_reconcile_final_artifacts.py tests/test_t183_builder_strict_gate.py \
  tests/test_candidate_version_metadata.py
```

Expected result: held-target links are rejected, exported-target controls
pass, and the Python runtime reports the declared package version.
The declared candidate version is not evidence of a release tag.

## Synthetic question-type fixture correction

The fully patched upstream emits named item/target or item/slot IDs,
but the synthetic truth still expected bare numeric object keys for
matching, categorization and drag/drop. Update only the expected wire
IDs, preserving every labeled pairing and the generated PDF page content.
PHP interprets a sequential numeric-key object as a list; the pinned
upstream tests independently check the named shape and wrong-response
control. Declare the fixture generator dependency in the dev extra so
the unchanged CI workflow can run the end-to-end fixture from the
patched vendor checkout when Tesseract and Pillow are present.

## Malformed drag and categorization keys

The builder PHP preflight previously depended on a PHP array conversion
warning for an object-valued slot key. It now rejects the malformed slot
as a semantic error without casting it. The synthetic PHP tests cover
the malformed value and still accept valid scalar slot IDs. This is a
builder preflight change only, not a change to a deployed site.
