# Fail-closed technical retries and actionable hold reasons

Observed: the image retry could misidentify derivative OCR as original attachment evidence, accept an incomplete retry, or discard better original evidence. The export-only count waiver also allowed a multiple-select draft with fewer than two answer entries to reach site validation. Three specific producer failures were collapsed into a generic hold.

Changes: p088 preserves source identities and original/derived digests, and refuses replacement unless the configured reads preserve the original evidence. If a pass or a no-text source is incomplete, keep the prior evidence. p089 restricts the answer-count waiver to the existing minimum multiple-select key shape; type validation and truth checks still apply. Keep the original key as evidence for an early hold. Fixed-format exporter notices receive specific safe labels without copying question text. None of these changes authorizes guessing, auto-clearing a hold, or changing OCR thresholds.

Tests: run the full pinned and patched runtime test suite plus the p030, p068, p077 and p088 regressions. Add held-reason cases for exact producer strings, negative variants, and suppression of trailing source details. Commands and source-specific replay evidence belong in the private investigation. Existing site contracts, promotion and workflow settings are unchanged.
