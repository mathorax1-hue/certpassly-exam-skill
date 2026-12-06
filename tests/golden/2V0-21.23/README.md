# Golden set: Run I, exam 2V0-21.23 (P13)

Frozen reference for skill releases (FULL-PLAN 21.3, P13). Every skill
release must reproduce this set exactly, or list each difference with
its reason in REPORTS.

Source: Run I 2V0-21.23 outputs from results commit
c54e116eb16d82a0107f8c0e2ca92d91c209fddd (short sha c54e116e). The
stored inputs are in raw-exam (results commit) and in the local
workspace order023/rune/. The golden files here were derived from
those stored inputs with scripts/check_golden.py (its derive
functions), so the check reproduces them exactly from the same
inputs.

Files:
- counts.json: change counts (new 107, same 0, changed 0, held 3,
  duplicate 1, exported 107, incoming 110), held question ids,
  duplicate kept id, site question count 107, source version
  2024-01-25.
- fingerprints.json: one entry per question (109): question id,
  fingerprint, stem fingerprint, image fingerprint, status,
  export status. Hashes and ids only.
- validator.json: validator results (pass true, 107 questions,
  0 failures, 0 held).

These files contain no question text, no answer keys, no receipts
and no secrets: only counts, question ids, hashes and statuses.
Large or raw data stays in raw-exam.

Check: python scripts/check_golden.py --golden tests/golden/2V0-21.23
--run-dir <run dir with questions-index.json,
phase-reports/change-report.json, validate-site.json and the
<CODE>.site-format.v2.json site file>. A difference is a release
blocker unless it is listed in an --allow file with its reason.
