# Domain rules (P21)

This file is the single source of truth for domain research and domain
mapping. Every brief for a domain task carries this file in full.

## Domain research

- Research the official exam guide and the official learn pages for
  the exam version being built.
- Record each domain with its official name, its weight when the
  official guide gives one, and the receipt that supports it.
- Never invent a weight. The guide gives no weight per section, so
  no weight is recorded. A domain without an official weight stays
  weightless, never guessed.
- Derived weights come only from the approved derivation in
  scripts/derive_domain_weights.py, never from a feeling.
- If the official guide changes, flag every page that cites the
  changed fact. A changed fact flags every citing page in the P22
  queue as a domain_update task.

## Domain mapping

- Every question maps to exactly one domain from the official guide.
- A question whose domain is uncertain is held as
  domain_mapping_uncertain. Never guess a domain.
- The mapping is checked by scripts/check_domain_map.py. A failed
  check holds the question, never ships it.
- A domain that is thin, with few questions against the official
  blueprint, is flagged with counts and the gap. A thin domain never
  blocks a build and never invents questions.

## Domain updates

- A vendor guide change opens a domain_update task for each affected
  domain.
- The worker re-reads the official guide, records the new receipt,
  and lists every question and page that cites the old fact.
- The old fact is never silently replaced. The change is recorded
  with both receipts, old and new.
