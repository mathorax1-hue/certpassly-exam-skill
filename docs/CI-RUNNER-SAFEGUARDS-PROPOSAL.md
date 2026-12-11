# CI and runner safeguards proposal (text only, t183 Builder)

Status: proposal for owner decision OD-10. Nothing here changes
`.github`, a workflow, a runner, or a dispatch. Each named action
needs its own separate owner approval.

## Proposed safeguards

1. Exact pin only. Every CI or exam run names the full 40 character
   skill commit. A branch name is never an execution pin, and a moved
   head needs fresh approval wording for the new SHA.
2. One run per approval. Approval covers one named workflow, one
   exact SHA, promote false. It never covers merge, release, rerun,
   or a second dispatch.
3. Fail on zero and on skip. A run that discovers zero items, or
   skips its scanner or verifier step, is red, never green. Skipped
   is not passed.
4. Patch stack gate. CI applies `patches/upstream/*.patch` in name
   order onto the pinned vendor commit with plain `git apply` and
   fails naming the first patch that does not apply.
5. Strict gates before destination. Reconciliation and strict
   package integrity must pass before any promotion or destination
   write, including direct callers. Invalid input means zero
   destination calls.
6. Paced shared credential. One paced reader per shared credential,
   batched reads with pauses, local cache, durable checkpoint. HTTP
   429 stops all GitHub calls in the affected lanes; resume only on
   explicit owner instruction. No retry, tool switch, or delegation
   around a 429.
7. No second matrix without review. Parallelism stays capped
   (max parallel 2 on the free account) and any matrix workflow is a
   separate owner decision with a cap review.
8. Offline packager first. Package assembly and manifest
   regeneration run offline from pinned inputs and are compared by
   digest before any hosted step is proposed.
9. Least privilege scopes. Workflow tokens get the smallest scope
   that fits the named action; legacy write paths are fenced so old
   jobs cannot write outside their lane.
10. Diagnostics without secrets. A failed run stores stage, exit
    code, sanitized cause, and counts. No secrets, signed links,
    question text, or keys in logs or stored diagnostics.

## What stays separate

Hosted CI (OD-01), merge (OD-02), runner or workflow change (OD-10),
exam dispatch and rerun, release, publish, and promotion each remain
separate named owner decisions. This proposal approves none of them.
