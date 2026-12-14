# Distinguish two technical hold reasons

Observed: the private summary could report only a broad conversion or multiple-select category even when the producer already identified a precise cause. This made the next operator unable to distinguish an unsupported source layout from an unrecognized or empty answer key.

Cause: the shared coordinator's public-safe reason normalizer did not match the exact two-clause no-type message or the exact empty-key message before its general token fallback.

Repair: match only the producer's fixed clauses and emit allowlisted codes and actionable hints. Do not emit any trailing source material, infer a type or key, change question dispositions, or change workflow settings. Other conversion and multiple-select failures keep their existing classification.

Reproduce and verify: `PYTHONPATH=src python -m pytest -q tests/test_no_type_producer_hold_reason.py`. The synthetic tests check exact messages, near-misses, and payload suppression. Private same-source replay evidence is stored separately. No new dependency or runtime pin is needed for the change itself. Review and exact-commit CI are required before selecting it in a runner.
