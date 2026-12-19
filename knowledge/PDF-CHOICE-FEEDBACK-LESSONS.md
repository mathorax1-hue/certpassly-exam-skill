# PDF choice views and feedback views are separate evidence

**Failure:** Flat per-page parsing can lose options below a page break. Matching
a question number, matching a near paraphrase, or trusting a selected radio
button can attach the wrong key across shuffled sessions.

**Change:** Preserve original source coordinates and join only exact stem and
unambiguous explicit feedback. Permit a tightly bounded visual-layout
continuation. Record the matched key as a review-only transcription.

**Reproduce:** Run the synthetic continuation, wrong-stem and missing-sign tests
listed in the [operator guide](../docs/PHASE1-PDF-INTAKE.md). For any authorized
private replay, independently compare the full stem, ordered options, and
feedback to the cited pages, then compare saved hashes and account for held
and unsupported records. No real source artifacts belong in this repository.
