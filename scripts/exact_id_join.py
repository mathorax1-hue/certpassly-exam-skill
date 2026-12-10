"""Exact ID join (CX-01 contract).

Full IDs are the only membership keys. A bare ID never inherits
membership from a suffix. A bare ID resolves only through one
explicit alias entry, and only when that alias names the unique
full ID in the trusted set carrying the bare suffix, in the exam's
own scope when the exam is given. An ambiguous bare ID (no alias,
an alias entry naming more than one target, more than one
candidate in the trusted set, or a foreign-prefix target) goes to
quarantine, and the caller must record a hold or an explicit
error. A bare-only trusted ID can match itself. Repeated rows are
kept, so equal counts with wrong IDs are detected.

This module implements the contract stated in the Codex CX-01
report (reviews/2026-12-10/codex-t84-id-join.md) and the Codex
reference module scripts/codex_t84_exact_id_join.py on branch
codex/t84-id-join at 75d69a0b, re-verified against that module on
10 December 2026 (reviews/2026-12-10/musi-main-t84-cx01-verification.md).
One deliberate difference remains: the reference derives the
legacy alias from the trusted set, so a bare ID with one candidate
resolves even with no explicit alias; this module still requires
one explicit alias, as the MM-09 design decided, and quarantines
a bare ID with no alias. The verifier supplies the aliases from
aliases.json, so the nine-package behavior is unchanged.

Full-universe collision check (t114, ChatGPT section 6, Codex
section 5, Dot section 5): a bare ID is checked against the
whole ID universe (shipped plus held plus removed duplicates),
not only the shipped set. A bare ID with two candidates in the
universe is quarantined even when only one of them is shipped
and even when a single-target alias names the shipped one: the
alias must not silently pick one side of a collision. Callers
pass the universe through the optional full_universe argument;
when it is not given, the trusted set is the universe, as
before. Membership (resolved versus unknown) is still decided
against the trusted set only.
"""

import re

HOLD_FLAG_PREFIX = "held_"

_BARE_ID = re.compile(r"q[0-9]+", re.ASCII)
_FULL_ID = re.compile(r"(.+)-(q[0-9]+)", re.ASCII)


def is_bare(qid):
    """A bare ID is exactly q followed by digits ("q110")."""
    return _BARE_ID.fullmatch(qid) is not None


def _suffix_candidates(trusted, bare):
    """Full IDs in the trusted set carrying the bare suffix, sorted."""
    found = []
    for qid in trusted:
        match = _FULL_ID.fullmatch(qid)
        if match and match[2] == bare:
            found.append(qid)
    return sorted(found)


def _alias_targets(aliases, bare):
    """Normalize one alias entry to a sorted list of targets."""
    targets = (aliases or {}).get(bare)
    if isinstance(targets, (list, tuple, set)):
        return sorted(set(targets))
    if targets:
        return [targets]
    return []


def _resolve_bare(bare, trusted, aliases=None, exam=None, universe=None):
    """Resolve one bare ID. Returns (kind, value).

    kind is "resolved" (value is the full ID), "unknown" (value is
    the alias target, which is not in the trusted set), or
    "quarantined" (value is None). The rules, per the CX-01 spec:
    a bare-only trusted ID matches itself when no full candidate
    exists; an explicit alias resolves only when it names the
    unique candidate in the trusted set, in the exam's own scope
    when the exam is given; multiple candidates or a foreign
    prefix quarantine the row.

    universe (t114): the full ID universe for the collision
    check (shipped plus held plus removed duplicates). When
    given, the candidates are the suffix matches in the universe,
    so a bare ID with two candidates is quarantined even when
    only one of them is shipped. When not given, the trusted
    set is the universe, as before. Membership is always decided
    against the trusted set.
    """
    collision = set(universe) if universe is not None else trusted
    candidates = _suffix_candidates(collision, bare)
    if not candidates and bare in trusted:
        return "resolved", bare
    targets = _alias_targets(aliases, bare)
    if (len(targets) == 1 and len(candidates) == 1
            and targets[0] == candidates[0]):
        if exam is not None and targets[0] != "%s-%s" % (exam, bare):
            return "quarantined", None
        if targets[0] not in trusted:
            return "unknown", targets[0]
        return "resolved", targets[0]
    if len(targets) == 1 and not candidates and targets[0] not in trusted:
        return "unknown", targets[0]
    return "quarantined", None


def resolve_ids(ids, trusted_ids, aliases=None, exam=None, full_universe=None):
    """Resolve a list of IDs against a trusted set of full IDs.

    ids: list of IDs in input order (full or bare), duplicates kept.
    trusted_ids: set of full IDs that count as members.
    aliases: optional dict bare ID -> full ID, or bare ID -> list of
      full IDs. Exactly one target resolves, and only when it is
      the unique full ID in the trusted set carrying the bare
      suffix; zero or more than one quarantines the bare ID.
    exam: optional exam code (for example "CISSP"). When given, an
      alias must name the exam's own full ID; a foreign-prefix
      target quarantines the bare ID.
    full_universe: optional set of full IDs for the collision
      check (shipped plus held plus removed duplicates). A bare
      ID with two candidates in the universe is quarantined even
      when only one is in the trusted set. When not given, the
      trusted set is the universe. Membership is still decided
      against trusted_ids only. The parameter is optional and the
      return shape is unchanged, so existing callers (including
      run_three_phase.py) keep working.
    Returns (resolved, quarantined, unknown):
      resolved: list of full IDs (input order, duplicates kept)
        that exactly match trusted IDs.
      quarantined: list of bare IDs that could not be resolved
        through one explicit alias naming the unique candidate.
      unknown: list of full IDs that match no trusted ID. Unknown
        full IDs are not quarantined: an applied key whose question
        is not in the site file is simply not shipped, it is not
        an error by itself.
    A bare ID never resolves by suffix: "q004" does not match
    "CISSP-q004" or "OTHER-q004" unless an alias says so, and an
    alias must not silently pick one side of a suffix collision.
    """
    trusted = set(trusted_ids)
    resolved, quarantined, unknown = [], [], []
    for qid in ids:
        if not is_bare(qid):
            if qid in trusted:
                resolved.append(qid)
            else:
                unknown.append(qid)
            continue
        kind, value = _resolve_bare(qid, trusted, aliases, exam, full_universe)
        if kind == "resolved":
            resolved.append(value)
        elif kind == "unknown":
            unknown.append(value)
        else:
            quarantined.append(qid)
    return resolved, quarantined, unknown


def resolve_to_full(ids, aliases=None, trusted_ids=None, exam=None,
                    full_universe=None):
    """Resolve each ID to its full form through the alias table.

    Full IDs pass through. A bare ID with exactly one alias
    resolves to its full ID. A bare ID with no alias or with
    more than one alias target is quarantined. Returns
    (full_ids, quarantined) with duplicates kept. Membership is
    not checked here: a resolved full ID that names a held
    question is simply not shipped, it is not an error.

    When trusted_ids is given, the CX-01 candidate rules also
    apply: the alias must name the unique full ID in the trusted
    set carrying the bare suffix, in the exam's own scope when
    the exam is given; multiple candidates or a foreign prefix
    quarantine the row, and a bare-only trusted ID passes
    through as itself. When trusted_ids is not given, only the
    alias table decides, as before.

    full_universe (t114): when given, the collision candidates
    are the suffix matches in the universe (shipped plus held
    plus removed duplicates), so a bare ID with two candidates
    is quarantined even when only one is in the trusted set.
    """
    aliases = aliases or {}
    trusted = set(trusted_ids) if trusted_ids is not None else None
    full, quarantined = [], []
    for qid in ids:
        if not is_bare(qid):
            full.append(qid)
            continue
        if trusted is None:
            targets = _alias_targets(aliases, qid)
            if len(targets) == 1:
                full.append(targets[0])
            else:
                quarantined.append(qid)
            continue
        kind, value = _resolve_bare(qid, trusted, aliases, exam, full_universe)
        if kind == "quarantined":
            quarantined.append(qid)
        else:
            # Resolved, or an alias to an unknown target: keep the
            # full form; the membership check fails it later.
            full.append(value)
    return full, quarantined


def applied_shipped_count(applied_ids, site_ids, aliases=None, exam=None,
                          full_universe=None):
    """Count applied keys whose question is in the site file.

    applied_ids: the decided researched key IDs (full or bare).
    site_ids: the site file question IDs (full).
    exam: optional exam code for the CX-01 scope rule.
    full_universe: optional full ID universe for the collision
      check (shipped plus held plus removed duplicates).
    Returns (count, quarantined): count is the number of applied
    keys that resolve to a site question, counting each input row
    once; quarantined is the list of bare IDs that could not be
    resolved through one explicit alias.
    """
    resolved, quarantined, _unknown = resolve_ids(
        applied_ids, set(site_ids), aliases, exam, full_universe)
    return len(resolved), quarantined
