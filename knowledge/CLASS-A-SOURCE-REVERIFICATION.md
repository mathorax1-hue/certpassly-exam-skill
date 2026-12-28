# Rechecking legacy PDF drafts

A source mismatch can block an entire exam even when its printed answer is intact.
The failures below were reproduced with synthetic data. The fixes are opt-in for
private draft recovery. No release, review or site acceptance follows from a match.

| Observed failure | Cause | Repair and regression coverage |
|---|---|---|
| Headings had no body or key | Native drawing order separated text regions | Rebuild geometric order only when most parsed stems are empty. Require page count, complete blocks, the same multiset of numbers and retention of readable native records. See `test_layout_requires_all_numbered_occurrences`. |
| A scenario disappeared from a fingerprint | A separate case block preceded a prompt across a page boundary | Compare the complete scenario, printed delimiter, prompt and ordered options. See `test_q264_case_study_across_pages`. |
| A body line or option vanished | Filtering contact-like text can discard real content anywhere in a block | Never discard in-block lines as footers. Restore complete native lines or a uniquely missing labelled option with an explicit versioned overlay. See `test_q202_labelled_option_restoration` and `test_exact_native_line_and_glyph_boundaries`. |
| Tokens in code or hostnames changed | A ligature repair can insert a prefix at a component boundary | Require native evidence at that exact token position. Source gaps remain unresolved. See `test_exact_native_line_and_glyph_boundaries`. |
| A structured item lacked comparable flat choices | The interaction carries its own fields, or the PDF only shows pixels | Check explicit text and printed selections together. Missing image details stay held. See `test_explicit_structured_text_requires_complete_key` and `test_labelled_text_required_for_visual_choices`. |
| A parser upgrade changed option boundaries on an existing match | A later label was previously embedded in the preceding option | Bind prior interpretations to the verified receipt, source hash, raw block, identical labelled transcript and key. Preserve both interpretations for review. See `test_previous_boundaries_require_identical_source_and_transcript`. |

Reproduce with `PYTHONDONTWRITEBYTECODE=1 python -m pytest -q tests/test_fleet_recovery.py`.
The negative prompt and disputed-key cases must remain held.

Use the existing `fleet_recovery` command with `--existing PRIVATE_DRAFT --reverify --prior-recovery PRIVATE_RECOVERY --no-ocr`
alongside its required manifest, source directory, schema and new private output
arguments. Input and output schemas and exit codes are unchanged. This mode
retains the existing question set, records other source occurrences in dispositions,
and never writes input files. A shifted index requires the identical selected
text at the printed position and a unique missing option. The original draft,
before/after overlay, PDF hash and pages remain private. Inspect any change to
selected text before downstream use. Protected and later-version learners are
not rewritten.

The layout branch additionally needs local Poppler `pdftotext` with UTF-8 and
`-layout` support (tested on 25.03.0). It reads PDF bytes on stdin, without a
shell or network, and fails closed on tool error. No new Python package is
needed. Resolution is limited to exact evidence. Unsupported interaction types,
visual dependencies, duplicate options, missing prompts and conflicting keys
retain their separate checks. No OCR-only visual answer is certified.
