# Dot checklist: practical-question builder

This is a separate Phase 1 lane for written practical tasks. A recognized prompt is
not proof of current exam coverage, a proper rubric, learner-use rights, or a
working environment. Do not route lab task cards into the quiz exporter or count
them as quiz Phase 1 passes. Keep the default PDF and quiz entry points unchanged.

The site counterpart is the [Dot simulator update checklist](https://github.com/msaqlainhaneef1/CertPassly/blob/00ca2807968ea1f22fb1fc542857e0af036b46fe/docs/simulator/dot-practical-question-updates-20261219.md).

| ID | Status | Upgrade and acceptance proof |
| --- | --- | --- |
| BLD-P01 | Built | Verify exact manifest, source bytes and private output paths. Reject unreviewed source profiles, symlinks and wrong digests before extraction. Use the existing PDF/OCR reader. |
| BLD-P02 | Built for the pinned CKA layout | Parse numbered task boundaries across pages, preserve line order and coordinates, and stop learner-side draft text before explicit solution labels. Save unclassified image-crop references and hold unknown scopes. Verify anchors against the untouched PDF and check saved output after readback. |
| BLD-P03 | Built | Private versioned task schema with stable source-bound IDs, explicit holds, draft scope and written review. Reject scoring keys, execution/publication/import flags and unbounded learner prompts. Preserve repeated headings as separate unresolved records. |
| BLD-P04 | Built | Negative tests cover missing boundaries, missing assets, matching ordinal without shared identity, duplicate headings, unsafe promotion, and unknown source profiles. Require a real authorized CKA preparation source and an independently authored defensive fixture in local integration tests. |
| BLD-P05 | Private proposal validator | Add reviewed, explicit task and evidence roles for tables, diagrams, screenshots and required files. Compare OCR to exact page crops. Keep screenshot solutions private and hold missing prerequisites and exhibits. |
| BLD-P06 | Private proposal validator; independent review pending | Add a private non-executing rubric schema and independent review for task scope, observable outcomes, source and rights. Do not infer success criteria from a worked solution. When certification material cannot be used by learners, build an original scenario separately. |
| BLD-P07 | Next, after site work | Add an explicit Site Format adapter for written-review items. Validate against the exact importer pin and test draft import in an isolated site, not production. Drop solution evidence from learner views. Do not add fake answer keys to satisfy old schema. Gate on matching IDs, media allowlist, authorization, and no default publication. |
| BLD-P08 | Next, after site work | Prove submission once, pending-review state, audited review, one scoring calculation, reopen behavior, and no double scoring. Verify stale attempts and unscored drafts. Use synthetic records first. |
| BLD-P09 | Deferred | Pilot an original administrative Kubernetes exercise on a disposable local cluster. Grade actual resource state with a read-only checker, not command-string matching. No production credentials, host access, external targets, or source-document command execution. Live multi-user delivery requires a separate lab service and isolation approval. |
| BLD-P10 | Original written practice implemented; independent content review remains separate | Two author-created scenarios cover interpreting fictional sign-in logs and reviewing fictional access with least privilege. These are not vendor, converted CEH Practical, or executable lab materials. |

## Local tools and commands

Use Python 3.11+, the existing pinned PDF extra (PyMuPDF), jsonschema, and
Tesseract with English language data. Verify availability with `python -c
'import pymupdf, jsonschema'` and `tesseract --version`. Pytest is optional for
local test running; the tests also use unittest. The intake needs no API key,
external OCR service, browser automation, Docker, kind, or kubectl. Those last
tools are deferred to separately reviewed site/runtime pilots, not installed as
a prerequisite for parsing PDFs.

```bash
install -d -m 700 "$PRIVATE_ROOT"
python scripts/phase1_practical_intake.py --profile cka-numbered \
  --manifest "$CKA_MANIFEST" --source-dir "$CKA_SOURCE_DIR" \
  --private-root "$PRIVATE_ROOT" --run cka-review --workers 4
python scripts/phase1_practical_intake.py --profile synthetic-defensive \
  --private-root "$PRIVATE_ROOT" --run defensive-review
python -m unittest discover -s tests -p test_phase1_practical_intake.py -v
```

The CKA route admits only the exact approved preparation source. The defensive
route creates its own fictional PDF and refuses external PDFs. Both run the
existing private PDF audit, save a typed review packet and validate its saved
bytes. Separate receipts carry counts and checksums, not source text or keys.
Neither route executes code, starts a lab, grades answers, creates a learner
export, publishes content or advances the existing phase count.

## Independent verification

Verify the source PDF digests against the private manifest. Recount native task
headings using a second PDF reader, and inspect prompt boundaries before approving
cards. Confirm image references match their exact page crops and are not learner
media. Check all IDs and role-specific holds after local saved-file readback.
Confirm no imported item contains private solution text, raw shell execution, or
a learner-facing release flag. Verify a rights-cleared original item on the
actual site test lane separately; do not conflate JSON validation with import.


## P05/P06: evidence and rubric proposal review

After capture, keep a mode-0600 reviewer proposal under `PRIVATE_ROOT` that
conforms to `schemas/practical-evidence-review.schema.json`. Bind it to
`private_packet_sha256` in the saved receipt, and reference exact card
`review_id` values. This is append-only for a capture; to prepare another
proposal, start a separately named private capture.

```bash
python scripts/phase1_practical_intake.py --profile synthetic-defensive \
  --private-root "$PRIVATE_ROOT" --run defensive-review \
  --review-spec "$PRIVATE_ROOT/proposal.json"
python -m unittest discover -s tests -p test_practical_evidence_review.py -v
```

The proposal classifies tables, diagrams and screenshots as task exhibits,
prerequisites, or private solutions. Crop coordinates refer to the exact
original page in PDF points and must match the SHA-256 of its 270 dpi PNG.
Tesseract independently extracts text from those verified pixels: a mismatch
or no text remains held. A text match is not diagram or semantic verification.
A non-solution crop may not touch the solution marker, extend beyond the
bounded prompt, or use an unbounded task. All proposals remain private,
including potential task-exhibit images. No crop is exported or shown to a
learner. Required files can be checked by digest and are never opened by an
interpreter or executed. Store them as owner-only files in
`PRIVATE_ROOT/practical-evidence-inputs` named by SHA-256 and the allowed
suffix. Missing requirements and scope evidence remain held.

Rubric entries describe observable outcomes and cite non-solution scope
evidence; they never contain a score, command, grading script, or answer key
field. The proposer is not the independent reviewer. The independent reviewer
must separately attest task scope, observable outcomes, original provenance,
and learner-use rights. If rights do not allow learner use, draft a separate
original scenario and review it under its own provenance. No claimed license
or reviewer flag in an input can authorize release. The CLI returns exit 0
only for a saved private proposal and digest readback; exit 2 fails closed.
Neither result authorizes import, execution, publication, or Phase 2. This
adds no network calls; OCR is local and bounded.


### BLD-P10 written-only original defensive lane

```bash
python scripts/phase1_practical_intake.py --profile synthetic-defensive \
  --defensive-scenario access-review --private-root "$PRIVATE_ROOT" \
  --run access-review --ocr off
```

`signin-triage` is the unchanged default. `access-review` uses wholly fictional
people and permissions authored for this project. Before learner delivery,
reviewers separately confirm the approved roster, ambiguous authorization,
a proportionate reversible recommendation, and scope/rights. This is
evidence interpretation on paper, not application administration or live
access change. The implementation does not admit supplied PDFs, actions
against a real target, or offensive lab instructions into this lane.
