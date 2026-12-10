"""Exact ID join (CX-01 contract).

Full IDs are the only membership keys. A bare ID never inherits
membership from a suffix. A bare ID resolves only through one
explicit alias entry. An ambiguous bare ID (no alias, or an alias
entry naming more than one target) goes to quarantine, and the
caller must record a hold or an explicit error. Repeated rows are
kept, so equal counts with wrong IDs are detected.

This module implements the contract stated in the Codex CX-01
report (reviews/2026-12-10/codex-t84-id-join.md) and the plan
MM-09 rule "legacy IDs only through CX-01". The Codex reference
module itself (scripts/codex_t84_exact_id_join.py on branch
codex/t84-id-join) was not retrievable in this session: the
GitHub connection returned HTTP 429 and the local remote-tracking
refs are stale, so the integration must be re-verified against
the Codex module when GitHub access returns. The contract below
is the one the CX-01 report states, and the tests here pin it.
"""

HOLD_FLAG_PREFIX = "held_"


def is_bare(qid):
    """A bare ID carries no exam prefix ("q110"); a full ID does."""
    return "-" not in qid


def resolve_ids(ids, trusted_ids, aliases=None):
    """Resolve a list of IDs against a trusted set of full IDs.

    ids: list of IDs in input order (full or bare), duplicates kept.
    trusted_ids: set of full IDs that count as members.
    aliases: optional dict bare ID -> full ID, or bare ID -> list of
      full IDs. Exactly one target resolves; zero or more than one
      quarantines the bare ID.
    Returns (resolved, quarantined, unknown):
      resolved: list of full IDs (input order, duplicates kept)
        that exactly match trusted IDs.
      quarantined: list of bare IDs that could not be resolved
        through one explicit alias.
      unknown: list of full IDs that match no trusted ID. Unknown
        full IDs are not quarantined: an applied key whose question
        is not in the site file is simply not shipped, it is not
        an error by itself.
    A bare ID never resolves by suffix: "q004" does not match
    "CISSP-q004" or "OTHER-q004" unless an alias says so.
    """
    aliases = aliases or {}
    trusted = set(trusted_ids)
    resolved, quarantined, unknown = [], [], []
    for qid in ids:
        if not is_bare(qid):
            if qid in trusted:
                resolved.append(qid)
            else:
                unknown.append(qid)
            continue
        targets = aliases.get(qid)
        if isinstance(targets, (list, tuple, set)):
            targets = sorted(set(targets))
        elif targets:
            targets = [targets]
        else:
            targets = []
        if len(targets) == 1:
            # One explicit alias resolves the bare ID to that full
            # ID. If the full ID is not in the trusted set, the key
            # is simply not shipped: it is unknown, not quarantined.
            # Quarantine is only for a bare ID with no alias or
            # with more than one alias target.
            if targets[0] in trusted:
                resolved.append(targets[0])
            else:
                unknown.append(targets[0])
        else:
            quarantined.append(qid)
    return resolved, quarantined, unknown


def resolve_to_full(ids, aliases=None):
    """Resolve each ID to its full form through the alias table.

    Full IDs pass through. A bare ID with exactly one alias
    resolves to that full ID. A bare ID with no alias or with
    more than one alias target is quarantined. Returns
    (full_ids, quarantined) with duplicates kept. Membership is
    not checked here: a resolved full ID that names a held
    question is simply not shipped, it is not an error.
    """
    aliases = aliases or {}
    full, quarantined = [], []
    for qid in ids:
        if not is_bare(qid):
            full.append(qid)
            continue
        targets = aliases.get(qid)
        if isinstance(targets, (list, tuple, set)):
            targets = sorted(set(targets))
        elif targets:
            targets = [targets]
        else:
            targets = []
        if len(targets) == 1:
            full.append(targets[0])
        else:
            quarantined.append(qid)
    return full, quarantined


def applied_shipped_count(applied_ids, site_ids, aliases=None):
    """Count applied keys whose question is in the site file.

    applied_ids: the decided researched key IDs (full or bare).
    site_ids: the site file question IDs (full).
    Returns (count, quarantined): count is the number of applied
    keys that resolve to a site question, counting each input row
    once; quarantined is the list of bare IDs that could not be
    resolved through one explicit alias.
    """
    resolved, quarantined, _unknown = resolve_ids(
        applied_ids, set(site_ids), aliases)
    return len(resolved), quarantined
