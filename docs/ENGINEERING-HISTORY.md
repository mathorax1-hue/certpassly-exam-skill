# Engineering history

Confirmed bugs and fixes, with the observed failure, the cause, the patch, the tests, a reproduction and the resolution. Kept here (docs/) because knowledge/ is outside the folders the skill push allows.

## 2026-11-29: structure builder for unbuilt screenshot questions (AZ-900 run 46200368944, order 0.2.37)

**Observed:** Run 46200368944 exported 43 of 222. The held items were unbuilt because their structure was missing: 29 DRAG DROP (pairs not read), 16 Yes/No (rows not read), 6 HOTSPOT (regions not read), 4 drop-down (blanks not read), and 96 with no type rule matched. The split items have a boilerplate stem, empty options and an empty key; the real content is only in the page images. The upstream type rules read structure from the visual layout (visual_draft.json) and from the item's _structure field, and both were empty, so build_learner held them.

**Root cause:** Two gaps. First, the visual analysis (analyze_visual.py) reads the question image with Tesseract and pairs radio controls by layout, but it fails on screenshot matrices: for q040 it found 4 yes and 3 no radio controls that do not pair into 3 rows, and for q001 it found kind "unknown" with no pairs at all. Second, the ensemble text is flat (no coordinates), so it cannot by itself tell a row boundary from a wrapped line, or a DRAG DROP term from a definition fragment.

**Fix:** scripts/build_structure_from_ensemble.py, run as stage 2b in run_three_phase.py --ocr ensemble (after the overlay, before dedupe/export). Yes/No rows come from the Tesseract OCR lines in visual_draft.json (x/y): lines in the statement column are grouped by y (gap 0.12), and a group merges with the next only when it has no terminal punctuation and the next starts lowercase (a wrapped line). DRAG DROP pairs come from word alignment: the terms are the short clean lines in the question image's left column, the definitions are the right-column lines grouped the same way, and each definition's words are aligned to the answer image ensemble text with difflib; the words inserted between the matched definition words must equal exactly one term, and every term must be used exactly once. Choice options are parsed from A/B/C/D lines in the ensemble text. Only exact parses are written (rows into visual_draft.json, drag_drop _structure into split.json); anything else stays held with a reason. A missing visual_draft.json is tolerated (the run continues, coordinate parsers skip).

**Tests:** tests/test_build_structure_from_ensemble.py (13 tests): Yes/No row grouping, wrapped-line merge rule, header skipping, ensemble-sentence preference, DRAG DROP term extraction and validation, word-alignment pairing, wrong-term and count-mismatch rejection, choice option parsing, and the per-item builder. The run_three_phase ensemble test was updated for the new stage 2b call and for the missing-visual-draft tolerance.

**Reproduction:** Run the builder with --dry-run on a run out dir with extracted/split.json, extracted/visual_draft.json and ocr-ensemble/ensemble.json; read structure.json. On run 46200368944 it builds 87 yes_no, 1 drag_drop (q001, all 4 pairs correct), 0 choice; 134 held.

**Resolution:** Fixed in skill 0.2.37. Offline re-score of run 46200368944 with fid-8, the dedupe fix and this builder: 54 of 222 exported (43 already + 11 new: q001 and 10 Yes/No items with a pixel key and good ensemble reads). The 80 percent target is not reached. The remaining first-reason buckets are: answer key not certain 49, OCR confidence below 40 (36), missing words 32, DRAG DROP pairs 28, extra words 8, HOTSPOT regions 6, drop-down blanks 4, no type rule 4, hotspot key 1. The research queue (built, only the key uncertain) is 18 items. The DRAG DROP parser is correct but low-yield (1 of 29): the other 28 have layouts where the definitions and terms do not extract cleanly with fixed coordinate thresholds, and need per-layout work. Status: resolved for Yes/No rows and the DRAG DROP alignment method; the DRAG DROP layout coverage, the key research, and the low-confidence OCR are separate follow-ups.

## 2026-11-29: fid-8, ensemble text never reached the fidelity gate (AZ-900 run 46200368944)

**Observed:** AZ-900 run 46200368944 (skill 0.2.34) exported 43 of 222. The fidelity report showed q001 with coverage 0.0 and min word confidence 0.0, while the ensemble had read its images well (Tier 1 agreement 0.9986/0.9972, confidence 96.4/96.7, 354/353 chars of text). The same pattern held for q004 and 5 more fixtures (q002, q003, q005, q006, q007): coverage 0.0, min word confidence 0.0 to 28.0, ensemble agreement 0.96 to 1.0 and confidence 94 to 98.

**Root cause:** The overlay (apply_ensemble_ocr.py, 0.2.33) updated only the top-level ocr_item confidence and min_confidence. The fidelity check (check_image_ocr, ocr_words_text) reads the per-image words and passes, which were still Tesseract's: per-word confidences as low as 0.0, and disagreeing Tesseract passes. The ensemble consensus never reached the per-image level. A second, separate cause: coverage is 0.0 for an unbuilt question because the export is empty (dest is empty), not because the OCR failed; the coverage hold is a build signal, not an OCR signal.

**Fix:** The overlay now updates each image's per-image OCR data with the ensemble consensus when the read is good (not held, non-empty text, a model confidence): text, words (each at the model confidence), mean/min confidence, word count, agree True when Tier 1 agreement is at or above 0.95, and a single ensemble pass replacing the disagreeing Tesseract passes. A held image keeps its Tesseract data. No upstream patch: the fidelity gate reads ocr.json, so the fix flows through the existing data path.

**Tests:** tests/test_apply_ensemble_ocr.py PerImageOverlayTests (3 tests): a good read replaces the per-image Tesseract data; a held image keeps it; the upstream fidelity check on the overlaid item gives min/overall confidence at or above 96 and agree True. Fixtures mirror the 7 real run items in shape (image names, tier, agreement, confidence, held status) with synthetic text only.

**Reproduction:** Run the overlay on a run out dir with a merged ensemble report, then read the per-image words in extracted/ocr.json and run the upstream fidelity check_image_ocr on the item. Before the fix the min word confidence is the Tesseract value (0.0); after it is the ensemble model confidence.

**Resolution:** Fixed in skill 0.2.36. Offline re-score of run 46200368944 with the fix removes 109 low-word holds, 110 pass-disagree holds and about 80 low-overall holds, but exports 0 new items: every held item still has a non-OCR hold (missing words for unbuilt questions, answer key not certain, or a structure hold). The exported count moves only when the structure/type-rule fix lands. Status: resolved for the OCR signal; the build gap is a separate order.

## 2026-11-29: dedupe missed a true matrix duplicate (AZ-900 q166/q178, run 46200368944)

**Observed:** Run 46200368944 exported 43 questions, including q166 and q178, which are the same yes/no matrix question (same boilerplate stem, same three statements, same key {r1: no, r2: no, r3: yes}). The site validator failed the run: "questions[38]: duplicate question text of AZ-900-q166". The dedupe held 0 duplicates. The run exited 1 and public-summary.json was never written.

**Root cause:** For split items the dedupe never populated `rows`: normalize_question set rows to an empty list for the extracted format, and the matrix rows live only in the extract-stage ocr_table. The 0.2.34 guard then blocked the exact-text match because the boilerplate stem strips to nothing. So two questions with the same stem and the same statements looked identical to the dedupe (empty full text) but had no identifying content to match on.

**Fix:** normalize_question now reads the matrix row texts from the split item's ocr_table (first cell of each row, header rows skipped: Statements, Answer Area, Answer Options, Hot Area, bare option letters). The Pass 0a guard now counts matrix rows as real content alongside a stem of at least 12 characters: a boilerplate stem with the same rows is a duplicate, a boilerplate stem with different rows is not, and a short stem with matching options and key is still not a duplicate.

**Tests:** tests/test_dedupe.py TestMatrixRowsFromOcrTable (3 tests): header rows are skipped; same rows with the same boilerplate stem is an exact_text duplicate (q166/q178 shape, synthetic row text); same stem with different rows is not a duplicate. Verified on the real run split.json: 222 in, 220 kept, 2 held (q166/q178 and q067/q114), 216 stem collisions.

**Resolution:** Fixed in skill 0.2.36. With the fix the run would export 41 (q178 and q114 held as duplicates) and validate_site would pass. Status: resolved.

## 2026-11-29: run_three_phase exited 1 without writing public-summary.json (AZ-900 run 46200368944)

**Observed:** The run job exited 1 (run_three_phase_failed exit=1) and phase-reports/public-summary.json was not written, so the Public-safe summary step failed. Results were still saved. Only phase-reports/dedupe-report.json existed; no change-report, worklist, content-gate or promotion file.

**Root cause:** run_three_phase.py called the pipeline and the post-steps with run(), which raises SystemExit on the first non-zero child exit. The public-summary.json write was the last step of main(), so any failure before it (here: validate_site failing on the q166/q178 duplicate) skipped the summary entirely.

**Fix:** The summary is now written by a _write_public_summary() helper that reads whatever reports exist (missing files read as empty) and always writes phase-reports/public-summary.json, with run_status (ok/failed), run_exit_code and run_failed_step (the child command that failed). The pipeline and post-steps run inside a try/except SystemExit; on failure the run still exits non-zero, but only after the summary is written. The two preflight errors (missing upstream runner, missing ensemble report) also write the summary before returning 2.

**Tests:** tests/test_run_three_phase_ensemble.py test_summary_written_when_validate_site_fails: a fake pipeline that exits 1 at validate_site; the script exits 1 and public-summary.json exists with run_status failed, run_exit_code 1 and the failing command named.

**Resolution:** Fixed in skill 0.2.36. Status: resolved.
