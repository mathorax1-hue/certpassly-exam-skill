# Release path from ready-exams to the site (P31)

Draft only. This document never runs a publish step. No code is
built for this. Exam takes this draft to the CertPassly Head team
at release, and the Head team approves the real release path.

The release has three steps, in order. Each step names who
approves it and what stops the release.

## Step 1: staging import

What happens: the ready package from ready-exams is imported
into the staging site only. Nothing is imported into the live
site at this step.

Approver: the CertPassly Head team member on release duty. The
import runs only after that person says yes in writing.

What stops the release: the package fails the import checks, a
file is missing from the package, a held or retired item is
found in the package, or the package does not match the approved
ready-exams version. The release stops and the package goes
back to the queue for fixing.

## Step 2: QA bot check on staging

What happens: a QA bot checks the staged content on the staging
site. It checks that the pages render, the questions and options
show as approved, the links work, and no held or retired item
is visible.

Approver: the QA lead. The QA bot result is a report, not an
approval. A person, the QA lead, reads the report and approves
the step.

What stops the release: any failed QA check stops the release
before publish. A failed check means the release does not move
to step 3. The failed items go back to the queue with the QA
report attached. The release waits until the fix passes the QA
bot check again.

## Step 3: publish

What happens: the approved staged content is published to the
live site.

Approver: the CertPassly Head team. Publish runs only after the
Head team approves it in writing, after step 1 and step 2 both
passed with their approvers named.

What stops the release: no written Head team approval, any
step 1 or step 2 approval missing, a new hold raised after the
QA check, or a retired item found at publish time. The release
stops and nothing is published.

## What this draft never does

- It never imports into the live site by itself.
- It never publishes by itself.
- A failed QA check never leads to a publish. The release stops before publish.
- Nothing here marks an exam ready, marks human review complete,
  or promotes an exam. Those are separate human decisions.
