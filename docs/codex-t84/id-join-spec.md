# Exact question IDs in historical evidence

Load each run separately. The trusted universe includes final site IDs, index IDs,
cannot-convert IDs and duplicate sources and targets. Use the exact exam code for
the run, including its ALT suffix when present. Keep the raw ID, source file and
row number in the ledger. Store duplicate source and retained IDs as separate
fields. An index may already count duplicates in its hold total. Count each
source occurrence once under the applicable convention.

A full ID must exist exactly in the universe. A bare q ID can match the exact
run prefix only if it has one full candidate. Multiple candidates or a foreign
prefix leave the row quarantined. A bare-only trusted ID can match itself.
Never strip a prefix from an input full ID. Membership of a shipped flag must
be proved against the final site set. Preserve other flag rows as hold evidence
or as errors, with their membership status. Count repeated flags separately from
unique flagged IDs.

Do not use the public summary to define the trusted site set. Compare its
dispositions with the index and site. Report missing, extra, ambiguous and
duplicate occurrences with provenance. The reference module only handles
identity and membership; callers own schema parsing, reasons and aggregation.

Historical targets include CISSP q004 and q904, CISSP q469 and q504, SF-ADM
duplicate links q160/q159, q265/q047 and q279/q061, and ADV-ADMIN q181/q179
and q182/q180. Store package and run hashes alongside any batch results.
