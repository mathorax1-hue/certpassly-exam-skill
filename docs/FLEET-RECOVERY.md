# Private fleet recovery

`scripts/fleet_recovery.py` creates a separate private diagnostic draft from an owner manifest and its hash-verified source PDFs.

```sh
python scripts/fleet_recovery.py --manifest MANIFEST --source-dir DIR \
  --output PRIVATE_NEW_DIR --schema QUESTION_SCHEMA \
  [--existing SITE_JSON] [--domain-mapping REVIEWED_MAPPING] \
  [--protect-question QUESTION_KEY] [--hold REASON]
```

The output directory must be new and outside the public builder repository. The tool preserves original manifests, existing packages and source PDFs, records every parsed question occurrence, and writes hash-linked phase records. CKA is rejected.

It can restore words changed by an earlier leading-ligature insertion only when the same-numbered native source question otherwise matches exactly and has the same answer. Each restoration is recorded as an overlay. Domain mappings must be reviewed and bound to the exact question content.

Identity checks recognize formatting aliases, explicit alternate packages and Salesforce catalog names that agree with both the manifest filename and the PDF header. Different exam versions remain held.

A diagnostic Phase 1 pass does not replace the signed production pipeline. This tool always holds Phases 2–4 because authenticated handoff, independent verification, final signatures and a release canary must come from the existing pipeline. It never promotes, imports or publishes an exam.

Run the synthetic regression tests:

```sh
python -m pytest -q tests/test_fleet_recovery.py
```
