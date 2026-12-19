# Phase 1 private PDF evidence intake

Use this alongside the existing native Phase 1 pipeline. It is an opt-in, local-only
entry point for source fidelity review, not a replacement for extraction validation,
the exact input/output reconciliation gate, or the private handoff. No workflow
dispatch, network calls, provider accounts, signatures, or promotion are built in.

## Run

With Python 3.11+, the existing PDF extra, and Tesseract with the selected language
data installed where OCR is needed, use the owner's exact manifest and PDF bytes:

```bash
install -d -m 700 "$PRIVATE_WORK"
python scripts/phase1_pdf_intake.py \
  --manifest "$SOURCE_MANIFEST" --source-dir "$SOURCE_DIRECTORY" \
  --private-root "$PRIVATE_WORK" --run first-review \
  --profile cfi-feedback --ocr all --workers 4 --save-image-crops
```

The manifest must provide `exam_code` and `pdf_files` entries with basename
`name`, byte count `bytes`, and exact `sha256`. An arbitrary PDF does not
become an approved source by passing this technical input check. Use `--profile audit`
(default) on unknown layouts. `--ocr missing` scans image-bearing or sparse pages,
`all` reads every page, and `off` performs native inspection only. If needed,
`--language eng+ara` requires separate Arabic Tesseract data. The existing PDF extra
uses PyMuPDF; review its license for the intended deployment. Use the local runner,
not a public CI job, for owner inputs.

## Output and limits

- Each PDF is verified before extraction. No PDF links, attachments, or macros
  are followed. Native text boxes, image placements, and OCR word boxes remain
  separate. OCR boxes are in rendered-page coordinates; native boxes are in the
  PDF reader's unrotated page coordinates. Do not compare them without accounting
  for page rotation. Optional image crops are content-addressed private evidence;
  they are not exported as learner assets.
- A private cache keys exact input bytes, tool versions, reader implementation, DPI
  and OCR/image settings. Cache/result bytes are checked. Change the run name to
  resume against the same cache without overwriting an audit. Cache digests detect
  accidental damage, not a malicious writer with access to the private workspace.
- The `cfi-feedback` profile supports two profiled printable layouts with native
  text, one with choices and explicit feedback sections and one with on-screen
  choice cards. Its narrow continuation rule demands the next page, the next
  visible card boundary, aligned option rows, and no intervening unrecognized text.
  Explicit feedback is joined by full normalized stem, not question number. Option
  order, numeric signs, and punctuation are not normalized away. Unsupported
  interactions, incomplete choices, and conflicting or unlinked keys are held.
- Image-only pages are OCR'd and preserved for visual review; OCR does not
  automatically manufacture a key, include a chart in learner output, or fill a
  missing workbook. Rich cases and unsupported layouts remain for review. A
  case-context marker flags likely dependencies, not proof that context is complete.
- The optional `DO-NOT-IMPORT.review-only.site-v2.json` is checked against the
  vendored pinned schema and read back byte-for-byte. Every row still needs
  review and is excluded from scoring. Its IDs are review IDs, not replacements
  for established simulator IDs. Native input bytes and all raw evidence remain
  private. Only the aggregate receipt is printed; do not commit the workspace.
- `receipt.json` counts **detected windows**, not all source questions. It always
  leaves `phase1_pass`, `importable`, and `promotion` false. Verify content rights,
  source exhibits, exact item accounting, actual importer requirements and the
  private handoff separately. No change to the default native builder or Actions.

## Regression

`python -m unittest discover -s tests -p test_phase1_pdf_intake.py -v`

Synthetic examples cover cross-page options, a false ordinal match, conflicting
feedback, a lost minus sign, six choices, a missing card boundary, cache
integrity, and selection without an answer label. The underlying evidence
reader and the site schema validator are separate from answer verification.
