# S-APPROVE-01 - Approving pushes

Expand the full file list on every push approval card before you
allow it. Allow once, never always. Check every file against the
allowed paths. Refuse a push that touches .github, the site repo,
or any path outside the allowed list. Refuse a push with a deletion
or a force push. Refuse a push that overwrites an append-only file
instead of appending to it. Refuse a push that carries a secret
value, a real answer key, or a real exam PDF.
