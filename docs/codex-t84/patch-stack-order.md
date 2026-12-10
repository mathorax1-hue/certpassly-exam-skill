# Patch order and domain aliases

Base the integration on upstream c8d4400598c225c6a32f029f28ca24429649edd6.
Apply the existing prerequisites in the skill's usual order. Retain p047 for
reviewed domains and the patches that introduce out-of-scope loading.
Then apply the following changes in order.

1. p076: use the identical case-study child-type patch once.
2. p077: use the candidate's public-safe hold details. Retain the fixes
   branch's comment that documents the deferred waiver. The comment must
   not relax the one-entry multiple-select rule.
3. p078: use the candidate's header recount once. At coordinator level,
   require shipped flags to be members of the exact final site set. Retain
   the reason for every export or validator hold. The candidate's test at
   lines 171 to 198 encodes the opposite export hold behavior.
4. p079: read mappings rows in both vendor loaders. In both mapping paths,
   allow a bare row only within the exact exam scope. Identical aliases may
   collapse. Different domains for the same full ID must stop the mapping
   or return a blocking error before writing a domain. Apply the same rule
   to domain and out-of-scope contradictions. Never borrow an ALT alias.
5. p081: the visible patch is an apply baseline only. Replace the first-row
   comparison with whole-group type-aware conflict detection before approval.

A local apply test used three source blobs fetched at the upstream pin:
build_technical_export.py, validate_question_v2.py and run_pipeline.py.
It applied 47 earlier patch slices for those files, then applied p076,
candidate p077, candidate p078, p079 and visible p081 without a context
failure. Applying the five directly to pristine files misses prerequisite
context. The second p078 is a duplicate header hunk. This is a scoped
apply proof, not a full vendor-tree rebuild or an integration merge.

Alias contract tests exercise the candidate mapper and the patched vendor
helper using their actual function bodies. They expose the opposed alias
precedence. The tests are expected to fail prior to the integration fix.
