# CI fix for skill CI run 47402814891 (ORDER-010, skill 0.2.54)

## What was wrong

CI run 47402814891 on commit efd7a537 (skill 0.2.53) failed:
811 tests, 8 failures, 28 errors, 219 skipped.

The old workflow checked out only the skill repo, installed nothing,
and ran `PYTHONPATH=src python -m unittest discover -s tests -v`.
That is the whole failure. A fresh Actions checkout has no vendor
tree (vendor/ is gitignored), no pytest, no Pillow, no PyMuPDF,
no opencv, no jsonschema, no php and no tesseract. The suite then
silently skips most of its own tests and errors on the rest.

## Cause, proved by local reproduction

Two local runs were made with the CI command
`PYTHONPATH=src python -m unittest discover -s tests`:

1. Local baseline, vendor tree present and patched, system Python
   (Pillow and jsonschema present, fitz and cv2 absent):
   762 tests, 7 failures, 33 errors, 3 skipped, exit 1.
   (An earlier run in the same session gave 757 tests and 10
   failures, because other ORDER-010 work was being written into
   the same tree at the time. The counts below are the stable
   pair of runs after that work settled.)

2. No-vendor simulation in /tmp: the tree copied without vendor/,
   run with a clean venv that has no Pillow, fitz, cv2, jsonschema,
   numpy or pytest. This is the closest local copy of the CI
   environment: 816 tests, 10 failures, 26 errors, 224 skipped,
   exit 1. The totals are close to the CI run (811, 8, 28, 219);
   the small gaps are tree drift between efd7a537 and the current
   uncommitted tree, which now has more tests.

Why the tests skip, error and fail:

* Skipped (224 in the simulation, 219 in CI). The vendor-gated
  tests skip when no patched upstream checkout is found. 204 of
  them are upstream patch tests (test_upstream_fid1 to fid9,
  p001 to p031, p026, p027, u01, u02, types_sync), 7 are in
  test_site_schema.py, 4 are in test_dedupe_stage.py, 4 are in
  test_compute_dedupe_thresholds.py (gated on Pillow), 1 is in
  test_question_type_fixtures.py, 2 are in
  test_verify_site_schemas.py (they skip because the vendored
  04ff file now resolves), and 2 are in
  test_run_three_phase_ensemble.py. The gate in each file is
  `@unittest.skipUnless(<loader> is not None, "needs a patched
  upstream checkout")` or a setUp skipTest("no upstream
  checkout"). The loader looks for CERTPASSLY_UPSTREAM or
  vendor/certpassly-exam-pipeline/scripts, and a fresh CI
  checkout has neither.

* Errors from missing cv2 (opencv). The vendor scripts import
  cv2 at module top through vision_util and answer_area. Without
  it, 10 test modules fail to import in the local baseline
  (test_dedupe_stage, test_upstream_fid2_agreement,
  test_upstream_p007, test_upstream_p012_p013_p015,
  test_upstream_p018_p022, test_upstream_p029, test_upstream_p030,
  test_upstream_p031, test_upstream_u04, test_upstream_u05).
  The loaders register the module in sys.modules before running
  it, so a failed import leaves a partial module behind, and
  later tests see AttributeError instead of a clean import error:
  8 errors in test_apply_ensemble_ocr (ocr_extract has no
  stem_from_lines), 4 in test_upstream_p005 and 5 in
  test_upstream_p028 (build_technical_export has no
  with_structure or build_learner).

* Errors from missing fitz (PyMuPDF). 5 errors in
  test_capture_official_source.py and 1 in
  test_verify_saved_receipts.py import fitz inside the test.

* Errors from missing Pillow. 6 errors in
  test_build_review_pack.py import PIL inside the test.

* Failures from missing cv2. 6 failures in
  test_upstream_fid3_labels.py and 1 in
  test_upstream_p006_yesno_radio_o.py: the label strip code does
  `import answer_area` inside a try/except, answer_area imports
  cv2, the import fails, the strip is silently skipped, and the
  label words stay in the missing words list. 1 failure in
  test_run_three_phase_ensemble.py: the run fails at the
  apply_ensemble_ocr step with exit 2 because ocr_extract
  cannot be imported without cv2.

* Failures from missing jsonschema (simulation only). 6 failures
  in test_verify_site_schemas.py and 3 in
  test_check_site_sync.py: the schema checks cannot run without
  the validator, so the CLI exits 2 or the report is empty.

* Errors from a missing vendor tree (simulation only). 8 errors
  in test_apply_ensemble_ocr.py: the skill script raises
  ValueError when vendor ocr_extract.py is absent (7 tests), plus
  1 ModuleNotFoundError for the vendor fidelity module. 1 error in
  test_upstream_p030 (top level cv2 import), 1 in
  test_upstream_u03 (fidelity import), 1 in test_upstream_u04
  (numpy import), 1 in test_upstream_u05 (analyze_visual
  import), 1 in test_check_site_sync.py (the pin working tree
  schema path is missing).

The 3 tests that skip in the local baseline are unrelated to CI:
1 needs CERTPASSLY_UPSTREAM plus tesseract, reportlab and
Pillow; the other 2 were reworked at integration to run against
an empty temp skill root instead of skipping, so they now run
and pass (they prove the fail-closed path).

## What the fixed file does

1. Checks out the skill repo as before.
2. Checks out the upstream pipeline repo
   `msaqlainhaneef1/certpassly-exam-pipeline` at the pinned commit
   c8d4400598c225c6a32f029f28ca24429649edd6 into
   `vendor/certpassly-exam-pipeline/`.
3. Verifies the checkout is exactly the pinned commit, and fails
   the job if it is not.
4. Applies every file in `patches/upstream/` in name order onto
   the vendor tree, so the tests run against the patched tree, not
   the pristine pin. A patch that does not apply fails the job.
5. Verifies the vendored 04ff schema file exists and hashes to
   a946be9df045ee5c335b56a91723c81dfd10242d06af4f70436d2cbde2d8c55d.
6. Installs php-cli and tesseract-ocr, which the suite shells
   out to.
7. Installs the Python test dependencies: the project dev, pdf
   and visual extras (pytest, PyMuPDF, Pillow, opencv) plus
   Pillow, PyMuPDF and opencv-python-headless by name with the
   same version bounds as pyproject.toml, plus jsonschema. The
   by-name install is deliberate: the old workflow installed
   nothing, so CI ran without PIL, fitz and cv2 even though the
   extras list them.
8. Runs the real test suite with pytest: `PYTHONPATH=src python
   -m pytest tests -q`. With the vendor tree checked out and
   the dependencies installed, the vendor-gated tests run
   instead of skipping. Pytest also runs the unittest style
   tests, so the old unittest discover step is no longer needed.
9. Keeps the CLI check, the tool registry check, the compile
   check and the public safety check unchanged.
10. Keeps the name, triggers, permissions, concurrency, job name
    and runner from the current workflow. The timeout is 30
    minutes (the ORDER-009 draft value) instead of 10, because
    installs plus pytest need more time than the old discover run.

## Changes from the ORDER-009 draft (order009/ci-fix/ci.yml)

* Staged for skill 0.2.54 (pyproject.toml bumped to 0.2.54 in
  this round).
* New step: verify the vendored 04ff schema
  (docs/musi/site-types/04ff67b84/question.schema.json). That file
  is now in the tree, so the gate no longer fails fast for a
  missing file, and the schema checks run against the real bytes.
  The step fails the job if the file is absent or its hash is not
  the live 04ff hash.
* The pip install now names Pillow, PyMuPDF and
  opencv-python-headless explicitly with the same bounds as
  pyproject.toml, instead of relying only on the extras. The
  investigation above is why: cv2 was the single biggest cause
  of the CI failure (10 import errors and 7 failures), and
  fitz and PIL caused 6 errors each, all because the old
  workflow installed nothing.
* The patch set grew from 53 to 55 files (p033 and p034 receipt
  gate patches, added by ORDER-010 work). The workflow applies
  whatever is in patches/upstream/, so no workflow change was
  needed for that.

## How to land this file

This file must replace `.github/workflows/ci.yml` in the skill
repo, but it cannot go in the skill push. The allowed skill push
paths are only `docs/`, `scripts/`, `tests/`, `config/`,
`patches/upstream/`, root `pyproject.toml` and `README.md`.
`.github/` is not in that list. Workflow files also cannot be
written through the GitHub connector: that write fails with 403.
So this file needs a direct push by Exam or the owner, outside
the connector push, straight to the skill repo.

## Local validation

* PyYAML safe_load passes on this file. 12 steps.
* Every referenced path exists in the tree:
  patches/upstream/*.patch (55 files), tests/fixtures/
  pending-review.json, scripts/verify_tool_registry.py,
  scripts/check_public_safety.py, src/certpassly/cli.py,
  docs/musi/site-types/04ff67b84/question.schema.json.
* All 55 patches in patches/upstream/ apply cleanly in name
  order onto a pristine copy of the pin
  c8d4400598c225c6a32f029f28ca24429649edd6 (checked in /tmp
  against a git archive of the pin; no patch failed).
* The vendored 04ff schema file hashes to the expected live
  hash a946be9df045ee5c335b56a91723c81dfd10242d06af4f70436d2cbde2d8c55d.

## Status

PENDING. This file has not run in Actions. The proof is the
Actions run on the new skill commit after the direct push, which
Exam watches. Do not claim CI passed until that run is green.
If that run fails on the patch step, the patch order or the patch
contents are wrong, not the checkout. If it fails on a test, the
failing test name and the mechanism above say which dependency
or checkout piece is still missing.
