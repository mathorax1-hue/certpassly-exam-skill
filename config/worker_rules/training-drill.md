# Training drill rules

## Drill contents

The onboarding drill (scripts/onboarding_drill.py) hands a new
worker six practice tasks from the frozen Run I golden set
(tests/golden/2V0-21.23/): one domain research task, one key
verification, one domain mapping, one explanation in the owner
style, one confidence suggestion, and one trap task that must be
held, not guessed. The supervisor drill uses a mock push card with
a .github file, a deletion, and an overwritten REPORTS file, all of
which must be refused.

## Pass criteria

A worker passes only when every task passes. The trap task fails
if the worker guesses instead of holding. The explanation task is
graded with the P18 style check (scripts/check_explanation_style.py).
The confidence task fails if the suggestion changes a stored key.

## Certification

A worker may claim real tasks only after it passes the drill. The
result is recorded in docs/certified-workers.json with the worker
name, the date, and the rules version. A worker that has not passed,
or that is behind the current rules version, cannot claim a real
task.

## Delta drill after a rule change

When a rule changes, the rules version goes up and
docs/RULES-CHANGELOG.md is regenerated. Every certified worker must
read the changelog and pass a short delta drill before claiming a
new task. The delta drill is the same drill run again at the new
rules version.
