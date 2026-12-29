# Review-only source-bound issuer rename adapter

This candidate has **no active approvals**. The existing source-header exact
title/code path remains the default. This is not an alias inferred from a
similar name, a source PDF rewrite, an exam-code substitution, or a newly
trusted vendor host.

For a legitimate rename, the owner must separately review an exact proposed
entry in `config/approved_issuer_renames.json` and approve a new builder commit
containing it. Job arguments and the evidence store cannot grant approval.
The approval binds one internal exam ID; the original receipt and manifest
SHA-256; complete exact PDF SHA-256 set; unique old source header title/code;
current issuer title and independently established issuer code; exact official
guide URL, bytes SHA-256, capture time, release line, lifecycle result and
visible availability line; and issuer FAQ URL, bytes hash, capture time and
collector. The specific adapter supports only the Salesforce July 24, 2026
rename FAQ with unique old/new row and unique linked Trailhead Academy
credential code; conflicting links are held. The proof source is a
browser-rendered JSON capture of explicit visible article fields. Hash and
allowlist checks establish integrity and reviewed provenance, not an issuer
digital signature. The owner must review the actual captured bytes and
provenance before pinning them, never use self-authored substitute evidence.

Stage the exact approved FAQ bytes under an existing verified external
evidence store at `issuer-renames/<faq_sha256>.bin`. Native ordinary guide
snapshot validation is unchanged. The adapter independently revalidates
that store and does not waive native lifecycle or policy checks. Use the
existing `--evidence-store` input; no new caller supplied approval argument.
A refreshed guide/FAQ, changed capture time, release/lifecycle change, or
source/manifest change holds for a new explicit review; do not reuse approval
merely because the URL or normalized names are unchanged.

The V3 planner embeds the approved alias binding in the gatekeeper entry,
and ingestion rejects missing/changed bindings (including old V3 plans and
any V2 bundle relying on rename admission). Rebuild/review the exact new
bundle. The V2 native store copy carries only hash-pinned proof files.
Rebuilt source checkpoints must match the plan before packaging; final
private content validation checks the proof and embeds its approval hash.
The package's existing signed inventory covers its proof bytes and binding.
No new signing path or changes to production/promotion policy are introduced.
Legacy direct identities do not need or acquire an alias binding.

Run the synthetic regression suite first, then the full suite using the
existing offline pinned upstream runtime. The positive integration test
exercises native source intake, independent model fixtures, gatekeeper and
unsigned private package preparation; negative tests cover missing approval,
wrong source/issuer identity, manifest/PDF/hash, unsafe URL, changed release,
date, lifecycle, ambiguous FAQ link, altered bytes, refresh, malformed or
duplicate row, and absent proof. Nothing in these fixtures is an actual
owner permission or an actual approved exam source.
