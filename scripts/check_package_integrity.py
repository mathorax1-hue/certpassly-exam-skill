"""Package integrity: one set of checks for a ready-exams package.

Given the pinned run records and the staged package files, fail the
package when any of these hold. The checks use full question IDs and
count each record once; held and pending stay separate.

- The staged site file's question IDs must equal the run index's
  exported IDs exactly. An extra site question that is held fails
  as a held question in the site file; an extra site question that
  is not in the index at all fails as an unknown question.
- The manifest held list must equal the run index's held IDs plus
  any removed duplicates exactly. A writing pass that calls an
  exported item held, or omits a true hold, fails.
- Removed duplicates (an exact duplicate question found in the
  source and removed from the export) are carried as a separate
  input: each duplicate links to a retained index row and carries a
  reason. A duplicate that is also in the index or the site file
  fails; a duplicate with no retained row or no reason fails.
- Explanation files must exist only for exported IDs, and exactly
  for exported IDs minus pending IDs. A held explanation in the
  package fails; an explanation for a question that is not in the
  index at all fails as unknown.
- Every pending ID needs its own reason. A pending ID that is held
  fails as held; a pending ID that is not in the index fails as
  unknown.
- When the pinned site blob (or byte size) is known, the staged site
  file must match it. A reformatted site file fails even when its
  parsed content looks the same.
- Flags are split into shipped flags and hold evidence. A flag whose
  name starts with "held_" is hold evidence: it may name an exported
  question (pending, still missing its explanation) or a held
  question, but never a question that is not in the index. Every
  other flag is a shipped flag and must name an exported question
  only: a shipped flag on a held question (a held question counted
  as shipped) or on an unknown question fails.
- Receipt inventory: when the manifest claims a receipt count or a
  receipt file list, the staged receipt files must match it.
- Typed flags: a flag entry may carry an explicit class
  ("shipped" or "hold_evidence") and disposition ("shipped",
  "held", "pending" or "removed_duplicate"). The class decides;
  a mislabeled class fails. An untyped flag entry falls back to
  the flag name prefix only when the input declares
  "input_version": "legacy-v1"; without that declaration an
  untyped entry fails.
- Original pin: when the manifest pins the original site blob
  ("pinned_original_blob") it must equal the pinned site blob.
  A declared derivative needs "derivative_policy": "allowed"
  and a named source blob.
- Incoming and receipts: the incoming count is mandatory and
  must be a nonnegative integer. The receipt inventory fields
  ("manifest_count" and "manifest_files") are mandatory when a
  receipts input is given. A zero inventory passes only with an
  explicit allow-zero policy in the manifest and no
  receipt-dependent claims.
- Duplicate or malformed rows fail before any input is collapsed
  into sets: duplicate exported, held, manifest held, explanation
  or duplicate-entry rows, conflicting flag classes for one ID,
  and rows that are not strings, are empty, or do not match the
  full "<prefix>-q<digits>" or bare "q<digits>" shape.

Fail closed (t84u MM-09): the command line wrapper treats its
inputs as mandatory, not optional. A package with zero questions,
zero index rows and zero explanations fails. A manifest that
declares no site SHA-256 or no site Git blob fails. A declared
hash that does not match the staged site file fails, both as
SHA-256 and as Git blob. Missing flags, missing receipts, or a
missing pinned site blob fails. When the manifest declares
applied_shipped, the researched keys input is mandatory and the
declared count must equal the applied keys whose question is in
the site file, resolved by the exact ID join (scripts/
exact_id_join.py, the CX-01 contract): exact full IDs only, no
suffix inheritance, bare IDs only through one explicit alias,
ambiguous bare IDs go to quarantine and fail.

All inputs are plain data (sets, lists, dicts); nothing here reads
files or the network, so the checks run offline on fixtures. The
command line wrapper at the bottom reads the same shapes from JSON
files and computes the staged site file's blob SHA and byte size
itself.

ID normalization (t60u P2-6): the checks compare full IDs. Some
manifests use the legacy bare format ("q110" for "CISSP-q110":
the CISSP package manifest lists its 38 held items bare while
the run index lists them full). A bare manifest ID normalizes by
prepending the exam prefix, but only when every index ID shares
exactly one prefix; when index IDs carry mixed prefixes the bare
form is ambiguous and is left as-is, so it fails rather than
silently matching the wrong question. Two full IDs that share a
bare suffix ("CISSP-q004" and "OTHER-q004") always stay distinct.
"""

import argparse
import hashlib
import json
import re
import sys

from exact_id_join import applied_shipped_count, resolve_to_full

# A flag name starting with this prefix is hold evidence (a flag
# recorded against a held question, or against an exported question
# that is still pending its explanation). Every other flag name is
# a shipped flag and must name an exported question only.
HOLD_FLAG_PREFIX = "held_"

# A full ID is "<prefix>-q<digits>" where the prefix holds letters,
# digits, dots and hyphens (for example "2V0-21.23-q076"); a bare ID
# is just "q<digits>". Anything else is a malformed row.
_ID_FULL_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]*-q[0-9]+$")
_ID_BARE_RE = re.compile(r"^q[0-9]+$")


def _is_valid_id(value):
    """True when value is a full "<prefix>-q<digits>" ID or a bare "q<digits>" ID."""
    return (isinstance(value, str)
            and bool(_ID_FULL_RE.match(value) or _ID_BARE_RE.match(value)))


def _check_id_shape(raw, label):
    """Check raw ID rows before they are collapsed into sets.

    Returns (valid_rows, failures). A row that is not a string, is
    empty, or is malformed fails; valid rows pass through in order.
    """
    valid = []
    failures = []
    if raw is None:
        return valid, failures
    if isinstance(raw, str):
        rows = [raw]
    elif isinstance(raw, (list, tuple, set, frozenset)):
        rows = list(raw)
    else:
        rows = [raw]
    for row in rows:
        if not isinstance(row, str):
            failures.append("%s id is not a string: %r" % (label, row))
        elif row == "":
            failures.append("%s id is empty" % label)
        elif not _is_valid_id(row):
            failures.append("malformed %s id: %s" % (label, row))
        else:
            valid.append(row)
    return valid, failures


def _duplicate_failures(valid_rows, label, prefix):
    """Failures naming IDs that occur twice after normalization."""
    seen = set()
    dups = set()
    for row in valid_rows:
        norm = _normalize_one(row, prefix)
        if norm in seen:
            dups.add(norm)
        else:
            seen.add(norm)
    return ["duplicate %s id: %s" % (label, dup) for dup in sorted(dups)]


def _class_from_disposition(disposition):
    """The flag class a disposition implies, or None."""
    if disposition == "shipped":
        return "shipped"
    if disposition in ("held", "pending", "removed_duplicate"):
        return "hold_evidence"
    return None


def _flag_entry_parts(entry):
    """Return (name, flag_class, disposition) for one flag entry.

    A plain name string carries no class or disposition; a dict
    entry carries "name" plus optional "class" and "disposition".
    """
    if isinstance(entry, dict):
        return (entry.get("name") or "", entry.get("class"),
                entry.get("disposition"))
    return (str(entry), None, None)


def _flag_entries(flags, prefix):
    """Yield (qid, name, flag_class, disposition) per flag entry.

    flags is a dict id -> flag names or typed flag dicts. A list
    of bare IDs carries no flag entries.
    """
    if not isinstance(flags, dict):
        return
    for raw_id, names in flags.items():
        if isinstance(raw_id, str) and raw_id:
            qid = _normalize_one(raw_id, prefix)
        else:
            qid = raw_id
        if isinstance(names, (list, tuple)):
            entries = names
        else:
            entries = [names]
        for entry in entries:
            name, flag_class, disposition = _flag_entry_parts(entry)
            yield qid, name, flag_class, disposition


def _clean_flags_input(flags, prefix):
    """Return (clean_flags, failures) with malformed flag IDs removed.

    clean_flags keeps the dict id -> entries shape (or the list
    shape for a list of bare IDs). Typed entries pass through
    unchanged; only the IDs are checked here.
    """
    if isinstance(flags, dict):
        clean = {}
        failures = []
        for raw_id, names in flags.items():
            if not isinstance(raw_id, str):
                failures.append("flag id is not a string: %r" % (raw_id,))
            elif raw_id == "":
                failures.append("flag id is empty")
            elif not _is_valid_id(raw_id):
                failures.append("malformed flag id: %s" % raw_id)
            else:
                clean[raw_id] = names
        return clean, failures
    if isinstance(flags, (list, tuple)):
        rows, failures = _check_id_shape(list(flags), "flag")
        return rows, failures
    return flags, ["flags input is not a dict or list: %r" % (flags,)]


def _check_retained(info, failures):
    """Fail when a duplicate entry names a malformed retained ID.

    An empty retained link is not malformed here; the duplicate
    checks below fail it as a missing link instead.
    """
    retained = info.get("retained") or info.get("retained_id") or ""
    if retained == "":
        return
    if not isinstance(retained, str):
        failures.append("retained id is not a string: %r" % (retained,))
    elif not _is_valid_id(retained):
        failures.append("malformed retained id: %s" % retained)


def _clean_duplicates_input(duplicates, prefix):
    """Return (failures, cleaned) with malformed duplicate rows removed.

    Duplicate list entries naming the same ID fail. A dict input
    cannot hold duplicate keys, so only its rows are checked.
    """
    failures = []
    if not duplicates:
        return failures, duplicates
    if isinstance(duplicates, dict):
        clean = {}
        for raw_id, info in duplicates.items():
            if not isinstance(raw_id, str):
                failures.append("duplicate id is not a string: %r" % (raw_id,))
            elif raw_id == "":
                failures.append("duplicate id is empty")
            elif not _is_valid_id(raw_id):
                failures.append("malformed duplicate id: %s" % raw_id)
            else:
                clean[raw_id] = info
                if isinstance(info, dict):
                    _check_retained(info, failures)
        return failures, clean
    if isinstance(duplicates, list):
        clean = []
        seen = set()
        dups = set()
        for info in duplicates:
            if not isinstance(info, dict):
                failures.append("duplicate entry is not a dict: %r" % (info,))
                continue
            raw_id = info.get("id") or info.get("question_key") or ""
            if not isinstance(raw_id, str):
                failures.append("duplicate id is not a string: %r" % (raw_id,))
                continue
            if raw_id == "":
                failures.append("duplicate id is empty")
                continue
            if not _is_valid_id(raw_id):
                failures.append("malformed duplicate id: %s" % raw_id)
                continue
            norm = _normalize_one(raw_id, prefix)
            if norm in seen:
                dups.add(norm)
            seen.add(norm)
            clean.append(info)
            _check_retained(info, failures)
        for dup in sorted(dups):
            failures.append("duplicate removed duplicate entry: %s" % dup)
        return failures, clean
    return (["duplicates input is not a dict or list: %r" % (duplicates,)],
            duplicates)


def _scan_for_receipt_fields(data):
    """True when data holds a receipt claim field with a value."""
    if isinstance(data, dict):
        for key, value in data.items():
            if "receipt" in str(key).lower() and value:
                return True
            if _scan_for_receipt_fields(value):
                return True
        return False
    if isinstance(data, list):
        return any(_scan_for_receipt_fields(item) for item in data)
    return False


def _has_receipt_dependent_claims(researched_keys, manifest, receipts):
    """True when any receipt-dependent claim exists.

    The receipts input may state it explicitly with
    "receipt_dependent_claims"; otherwise any sidecar or receipt
    claim field present at all counts as a claim.
    """
    if isinstance(receipts, dict) and "receipt_dependent_claims" in receipts:
        return bool(receipts.get("receipt_dependent_claims"))
    if _scan_for_receipt_fields(researched_keys):
        return True
    block = (manifest or {}).get("researched_keys") or {}
    if isinstance(block, dict) and _scan_for_receipt_fields(block):
        return True
    for key, value in (manifest or {}).items():
        if key == "receipt_policy":
            continue
        if "receipt" in str(key).lower() and value:
            return True
    if _scan_for_receipt_fields((manifest or {}).get("explanations")):
        return True
    return False


def _typed_duplicate_proofs(flags, prefix, exported):
    """Removed duplicates proven by a typed hold_evidence flag entry.

    t124 duplicate_of: a typed entry (class hold_evidence, or a
    disposition implying it) on an ID in neither set proves a
    removed duplicate only when the name is duplicate_of_<bare>
    or the reason is duplicate_of, a retained target resolving
    to an exported ID is named (name suffix or explicit
    duplicate_of / retained_id / retained field), and the reason
    is non-empty. Conflicting retained targets prove nothing.
    Legacy string entries never prove a duplicate.
    """
    proofs = {}
    conflicts = set()
    if not isinstance(flags, dict):
        return proofs, conflicts
    for raw_id, names in flags.items():
        if not isinstance(raw_id, str) or not raw_id:
            continue
        qid = _normalize_one(raw_id, prefix)
        entries = names if isinstance(names, (list, tuple)) else [names]
        for entry in entries:
            if not isinstance(entry, dict):
                continue
            eff = entry.get("class") or _class_from_disposition(
                entry.get("disposition"))
            if eff != "hold_evidence":
                continue
            name = str(entry.get("name") or "")
            reason = str(entry.get("reason") or "")
            if not reason:
                continue
            if not (name.startswith("duplicate_of_")
                    or reason == "duplicate_of"):
                continue
            targets = set()
            if name.startswith("duplicate_of_") and name[13:]:
                targets.add(_normalize_one(name[13:], prefix))
            for field in ("duplicate_of", "retained_id", "retained"):
                value = entry.get(field)
                if isinstance(value, str) and value:
                    targets.add(_normalize_one(value, prefix))
            if len(targets) != 1:
                continue
            retained = targets.pop()
            if retained in exported and qid not in exported:
                prior = proofs.get(qid)
                if prior is not None and prior["retained"] != retained:
                    # t183: one removed duplicate, two retained
                    # targets. The proof conflicts, so it proves
                    # nothing and the caller fails it by name.
                    conflicts.add(qid)
                    del proofs[qid]
                elif qid not in conflicts:
                    proofs[qid] = {"retained": retained,
                                   "reason": reason}
    return proofs, conflicts


def _flag_status_failures(shipped, hold, exported, held, indexed, dup_ids,
                          dupes, pending_set, strict):
    """Failures for flag IDs that do not match their class.

    A shipped flag needs an exported ID. A hold-evidence flag
    needs a held ID, a pending-exported ID, or a removed duplicate
    with a retained link and a reason. Strict (typed) hold
    evidence also fails on an exported ID that is not pending;
    legacy hold evidence allows any exported ID.
    """
    failures = []
    shipped_on_held = sorted(shipped & held)
    shipped_on_dup = sorted(shipped & dup_ids)
    shipped_unknown = sorted(shipped - indexed - dup_ids)
    if shipped_on_held:
        failures.append(
            "shipped flags refer to held questions: %s"
            % ", ".join(shipped_on_held)
        )
    if shipped_on_dup:
        failures.append(
            "shipped flags refer to removed duplicates: %s"
            % ", ".join(shipped_on_dup)
        )
    if shipped_unknown:
        failures.append(
            "shipped flags refer to questions that are not in the index: %s"
            % ", ".join(shipped_unknown)
        )
    hold_unknown = []
    hold_exported = []
    hold_bad_dup = []
    for qid in sorted(hold):
        if qid in held:
            continue
        if qid in dup_ids:
            info = dupes[qid]
            if (not info["retained"] or info["retained"] not in indexed
                    or not info["reason"]):
                hold_bad_dup.append(qid)
            continue
        if qid in exported and qid in pending_set:
            continue
        if qid in exported:
            hold_exported.append(qid)
        else:
            hold_unknown.append(qid)
    if hold_unknown:
        failures.append(
            "hold-evidence flags refer to questions that are not in "
            "the index: %s" % ", ".join(hold_unknown)
        )
    if strict and hold_exported:
        failures.append(
            "hold-evidence flags refer to exported questions that are "
            "not pending: %s" % ", ".join(hold_exported)
        )
    if hold_bad_dup:
        failures.append(
            "hold-evidence flags refer to removed duplicates without a "
            "retained link or reason: %s" % ", ".join(hold_bad_dup)
        )
    return failures


def _index_prefix(index_ids):
    """The single exam prefix shared by every index ID, or None.

    A full ID is "<prefix>-<bare>", so the prefix is everything up
    to the last "-". Mixed prefixes mean a bare ID is ambiguous.
    """
    prefixes = set()
    for qid in index_ids:
        if isinstance(qid, str) and "-" in qid:
            prefixes.add(qid.rsplit("-", 1)[0] + "-")
    return prefixes.pop() if len(prefixes) == 1 else None


def _normalize(ids, prefix):
    """Prepend the exam prefix to bare IDs; full IDs pass through."""
    if prefix is None:
        return set(ids)
    return {prefix + qid if "-" not in qid else qid for qid in ids}


def _normalize_one(qid, prefix):
    """Normalize one ID the same way _normalize does."""
    return next(iter(_normalize([qid], prefix)))


def _parse_duplicates(duplicates, prefix):
    """Return {duplicate_id: {"retained": id, "reason": str}}.

    Accepts a dict id -> {"retained": id, "reason": str} or a list
    of dicts with "id"/"question_key", "retained"/"retained_id"
    and "reason" keys. None means no duplicates.
    """
    if not duplicates:
        return {}
    out = {}
    if isinstance(duplicates, dict):
        items = duplicates.items()
        for qid, info in items:
            info = info or {}
            out[_normalize_one(qid, prefix)] = {
                "retained": _normalize_one(
                    info.get("retained") or info.get("retained_id") or "",
                    prefix) if (info.get("retained") or info.get("retained_id")) else "",
                "reason": info.get("reason") or "",
            }
    else:
        for info in duplicates:
            qid = info.get("id") or info.get("question_key") or ""
            retained = info.get("retained") or info.get("retained_id") or ""
            out[_normalize_one(qid, prefix)] = {
                "retained": _normalize_one(retained, prefix) if retained else "",
                "reason": info.get("reason") or "",
            }
    return out


def flag_split(flags, exported, held, prefix=None, hold_prefix=HOLD_FLAG_PREFIX):
    """Split flag IDs into shipped flags and hold-evidence flags.

    Returns (shipped_ids, hold_evidence_ids, shipped_names,
    hold_names) where each is a set of full IDs or a dict id ->
    flag names. A typed entry decides by its class (or its
    disposition when the class is absent): "shipped" is a shipped
    flag and "hold_evidence" is hold evidence, whatever the flag
    name says. An untyped entry falls back to the flag name: a
    name starting with hold_prefix is hold evidence, and so is
    the bare name "held" (the pilot flags file records a removed
    duplicate with status "held"); every other name is a shipped
    flag. An ID carrying both kinds appears in both sets.
    """
    if flags is None:
        return set(), set(), {}, {}
    if isinstance(flags, dict):
        by_id = flags
    else:
        by_id = {qid: [] for qid in flags}
    shipped, hold = set(), set()
    shipped_names, hold_names = {}, {}
    for qid, name, flag_class, disposition in _flag_entries(by_id, prefix):
        if flag_class is not None or disposition is not None:
            eff_class = flag_class or _class_from_disposition(disposition)
        else:
            eff_class = None
        if eff_class == "shipped":
            shipped.add(qid)
            shipped_names.setdefault(qid, []).append(name)
        elif eff_class == "hold_evidence":
            hold.add(qid)
            hold_names.setdefault(qid, []).append(name)
        elif str(name).startswith(hold_prefix) or str(name) == "held":
            hold.add(qid)
            hold_names.setdefault(qid, []).append(name)
        else:
            shipped.add(qid)
            shipped_names.setdefault(qid, []).append(name)
    return shipped, hold, shipped_names, hold_names


def researched_key_ids(researched_keys):
    """Return (decided_ids, not_applied_ids) from a researched-keys input.

    Accepts a dict with a "keys" list (each item a dict with
    "question_id" or a plain ID string) or a plain list of IDs, and
    optional "not_applied_ids". Returns two lists.
    """
    if not researched_keys:
        return [], []
    if isinstance(researched_keys, list):
        keys = researched_keys
        not_applied = []
    else:
        keys = researched_keys.get("keys") or researched_keys.get("decided") or []
        not_applied = list(researched_keys.get("not_applied_ids") or [])
    decided = []
    for item in keys:
        if isinstance(item, dict):
            decided.append(
                item.get("question_id") or item.get("id")
                or item.get("question_key") or "")
        else:
            decided.append(item)
    return [qid for qid in decided if qid], not_applied


def applied_shipped_sets(researched_keys, manifest, site_ids, aliases=None,
                         exam=None, held_ids=None, duplicate_ids=None):
    """Resolve the canonical researched-key decision sets.

    Returns a dict with sorted full-ID lists and counts:
    decided_ids, undecided_ids, applied_on_site_ids,
    applied_held_back_ids, not_applied_ids, quarantined, and
    decision_evidence plus computed (len(applied_on_site_ids)).

    Decision evidence (t114 MM-10, ChatGPT section 9): the
    reference manifest's researched_keys block may carry the
    per-ID lists "decided_by_musi" and
    "researched_not_owner_confirmed". When either list is
    present, those lists decide: only a decided ID that resolves
    to a site question is applied on site; an undecided ID is
    never applied, even when it is in the site file (a count or
    site membership alone cannot turn an undecided row into an
    approved applied key). An overlay key in neither list is
    undecided. When the manifest carries no per-ID decision
    lists, the decided set is the overlay keys (legacy input),
    and decision_evidence is "overlay-only": the manifest then
    records that no per-ID decision evidence exists, and filing
    decided_by_musi lists is the fix. Held-back keys are
    decided IDs that resolve to a held question and are not in
    the site file. Every set is resolved through the exact ID
    join with the full universe (site plus held plus removed
    duplicates), so a bare ID with two candidates quarantines.
    """
    decided_overlay, not_applied = researched_key_ids(researched_keys)
    manifest_keys = manifest.get("researched_keys") or {}
    if isinstance(manifest_keys, dict):
        not_applied = sorted(
            set(not_applied) | set(manifest_keys.get("not_applied_ids") or []))
    else:
        manifest_keys = {}
    universe = None
    if held_ids is not None or duplicate_ids is not None:
        universe = (set(site_ids) | set(held_ids or [])
                    | set(duplicate_ids or []))
    decided_raw = manifest_keys.get("decided_by_musi")
    undecided_raw = manifest_keys.get("researched_not_owner_confirmed")
    if decided_raw is not None or undecided_raw is not None:
        decision_evidence = "reference-lists"
        decided_full, quarantined = resolve_to_full(
            list(decided_raw or []), aliases, set(site_ids), exam,
            full_universe=universe)
        undecided_full, quarantined_u = resolve_to_full(
            list(undecided_raw or []), aliases, set(site_ids), exam,
            full_universe=universe)
        quarantined = sorted(set(quarantined) | set(quarantined_u))
        overlay_full, quarantined_o = resolve_to_full(
            decided_overlay, aliases, set(site_ids), exam,
            full_universe=universe)
        quarantined = sorted(set(quarantined) | set(quarantined_o))
        undecided = sorted(
            set(undecided_full)
            | {qid for qid in overlay_full if qid not in set(decided_full)})
    else:
        decision_evidence = "overlay-only"
        decided_full, quarantined = resolve_to_full(
            decided_overlay, aliases, set(site_ids), exam,
            full_universe=universe)
        undecided = []
    not_applied_full, quarantined_na = resolve_to_full(
        not_applied, aliases, set(site_ids), exam, full_universe=universe)
    quarantined = sorted(set(quarantined) | set(quarantined_na))
    decided_set = set(decided_full)
    not_applied_set = set(not_applied_full)
    site_set = set(site_ids)
    held_set = set(held_ids or [])
    applied_on_site = sorted(
        qid for qid in decided_set
        if qid in site_set and qid not in not_applied_set)
    applied_held_back = sorted(
        qid for qid in decided_set
        if qid in held_set and qid not in site_set
        and qid not in not_applied_set)
    return {
        "decided_ids": sorted(decided_set),
        "undecided_ids": sorted(set(undecided)),
        "applied_on_site_ids": applied_on_site,
        "applied_held_back_ids": applied_held_back,
        "not_applied_ids": sorted(not_applied_set),
        "quarantined": quarantined,
        "decision_evidence": decision_evidence,
        "computed": len(applied_on_site),
    }


def applied_shipped_numbers(researched_keys, manifest, site_ids, aliases=None,
                            exam=None, held_ids=None, duplicate_ids=None):
    """Return (computed, quarantined, decided_count, applied_count).

    Decided keys are resolved to full IDs through the exact join
    (bare IDs only through one explicit alias naming the unique
    candidate in the site set, in the exam's own scope when the
    exam is given); the manifest's not_applied_ids are resolved
    the same way and excluded, so a bare overlay ID and a full
    manifest ID for the same question match (CISSP lists
    not_applied_ids full while its overlay carries them bare).
    Computed is the number of remaining applied keys whose
    question is in the site file.

    Full universe (t114 CX-01): when held_ids or duplicate_ids
    are given, the collision universe is the site set plus the
    held set plus the removed duplicates, so a bare ID with two
    candidates is quarantined even when only one is shipped.
    The decided and undecided sets come from
    applied_shipped_sets (t114 MM-10): when the manifest
    carries decided_by_musi / researched_not_owner_confirmed
    lists, only the decided IDs can be applied.
    """
    sets = applied_shipped_sets(
        researched_keys, manifest, site_ids, aliases, exam,
        held_ids, duplicate_ids)
    applied_all = [qid for qid in sets["decided_ids"]
                   if qid not in set(sets["not_applied_ids"])]
    return (sets["computed"], sets["quarantined"],
            len(sets["decided_ids"]), len(applied_all))


def check_package(index, site_question_ids, manifest, explanation_ids,
                  flags=None, pinned_site_blob=None, staged_site_blob=None,
                  pinned_site_bytes=None, staged_site_bytes=None,
                  duplicates=None, receipts=None,
                  declared_site_sha256=None, staged_site_sha256=None,
                  declared_site_blob=None, researched_keys=None,
                  declared_applied_shipped=None, aliases=None, exam=None,
                  hold_flag_prefix=HOLD_FLAG_PREFIX,
                  flags_input_version=None, declared_original_pin=None,
                  strict=False):
    """Return a list of failure strings; empty means the package passes.

    index: dict with 'exported' (set or list of full IDs), 'held'
      (set or list of full IDs) and 'incoming' (int). Incoming is
      mandatory and must be a nonnegative integer; a missing,
      non-integer or negative incoming fails. Lists keep their
      rows so duplicate rows fail before they collapse into sets.
    site_question_ids: list of full IDs in the staged site file, in
      file order (duplicates kept, so a duplicated question fails).
    manifest: dict with 'held_items' (list), 'pending_items' (list)
      and 'pending_reasons' (dict id -> reason string). It may
      declare "input_version": "legacy-v1" for untyped flags, a
      "receipt_policy" block, and a site_file "derivative" with a
      "derivative_policy".
    explanation_ids: set or list of full IDs with an explanation file staged.
    flags: optional dict id -> list of flag names or typed flag
      dicts {"name", "class", "disposition"}, or list of ids.
      A typed class decides: "shipped" needs an exported ID and
      "hold_evidence" needs a held, pending-exported or removed
      duplicate ID. An untyped entry falls back to the flag name
      prefix only when the input declares "input_version":
      "legacy-v1"; without it the entry fails.
    pinned_site_blob / staged_site_blob: git blob SHAs of the stored
      run site file and the staged site file. pinned_site_bytes /
      staged_site_bytes: their byte sizes.
    duplicates: optional removed duplicates, dict id ->
      {"retained": id, "reason": str} or list of dicts with
      "id"/"question_key", "retained"/"retained_id", "reason".
    receipts: optional dict with "manifest_count" (int),
      "manifest_files" (list) and "actual_files" (list). When a
      receipts input is given both inventory fields are mandatory;
      a missing field fails instead of being skipped. A zero
      inventory (count 0 and files []) passes only when the
      manifest declares receipt_policy allow_zero_inventory and
      there are no receipt-dependent claims.
    declared_site_sha256 / staged_site_sha256: the site SHA-256 the
      manifest declares and the SHA-256 of the staged site file.
      When both are given they must match.
    declared_site_blob: the site Git blob the manifest declares;
      it must match the staged site blob (staged_site_blob).
    researched_keys: optional researched-keys input (dict with a
      "keys" list, or a plain list of IDs) and optional
      "not_applied_ids". declared_applied_shipped: the count the
      manifest declares. When either is given, the declared count
      must equal the applied keys whose question is in the site
      file, resolved by the exact ID join. aliases: optional dict
      bare ID -> full ID for the exact join.
    hold_flag_prefix: flag names starting with this prefix are hold
      evidence; every other flag name is a shipped flag.
    flags_input_version: the "input_version" declared by the flags
      input, if any. Untyped flag entries are allowed only when
      this or manifest "input_version" is "legacy-v1".
    declared_original_pin: the manifest's pinned original site
      blob; when given it must equal pinned_site_blob.
    """
    failures = []
    if strict:
        # t183 strict mode: missing inputs fail, never skip.
        if flags is None:
            failures.append(
                "flags input missing in strict mode; flags are mandatory")
        if receipts is None:
            failures.append(
                "receipts input missing in strict mode; receipts are "
                "mandatory")
        if explanation_ids is None:
            failures.append(
                "explanation inventory missing in strict mode; the "
                "inventory is mandatory")
            explanation_ids = []
        for _key in ("held_items", "pending_items", "pending_reasons"):
            if _key not in (manifest or {}):
                failures.append(
                    "manifest %s missing in strict mode; the field is "
                    "mandatory" % _key)
    exported_rows, shape_failures = _check_id_shape(
        index.get("exported"), "exported")
    failures.extend(shape_failures)
    held_rows, shape_failures = _check_id_shape(index.get("held"), "held")
    failures.extend(shape_failures)
    exported = set(exported_rows)
    held = set(held_rows)
    prefix = _index_prefix(exported | held)
    failures.extend(_duplicate_failures(exported_rows, "exported", prefix))
    failures.extend(_duplicate_failures(held_rows, "held", prefix))
    indexed = exported | held

    dup_failures, clean_duplicates = _clean_duplicates_input(
        duplicates, prefix)
    failures.extend(dup_failures)
    dupes = _parse_duplicates(clean_duplicates, prefix)
    dup_ids = set(dupes)

    site_rows, shape_failures = _check_id_shape(site_question_ids, "site")
    failures.extend(shape_failures)
    site_ids = list(site_rows)
    site_set = set(site_ids)
    if len(site_ids) != len(site_set):
        seen = set()
        dup_questions = sorted({q for q in site_ids if q in seen or seen.add(q)})
        failures.append("site file has duplicate questions: %s" % ", ".join(dup_questions))
    missing_from_site = sorted(exported - site_set)
    extra_in_site = sorted(site_set - exported)
    if missing_from_site:
        failures.append(
            "exported questions missing from the site file: %s"
            % ", ".join(missing_from_site)
        )
    held_in_site = sorted(set(extra_in_site) & held)
    unknown_in_site = sorted(set(extra_in_site) - indexed)
    if held_in_site:
        failures.append(
            "site file has held questions: %s" % ", ".join(held_in_site)
        )
    if unknown_in_site:
        failures.append(
            "site file has questions that are not in the index: %s"
            % ", ".join(unknown_in_site)
        )

    # Empty input fails closed: a package with no questions at all
    # is not a pass.
    if strict and (not exported or not site_ids):
        failures.append(
            "empty package in strict mode: no exported questions in "
            "the site file")
    if not exported and not held and not site_ids and not explanation_ids:
        failures.append(
            "empty package input: no site questions, no index rows, no explanations"
        )

    # Declared site hashes (manifest) against the staged site file.
    if declared_site_sha256 is not None and staged_site_sha256 is not None:
        if declared_site_sha256 != staged_site_sha256:
            failures.append(
                "declared site SHA-256 %s does not match the staged site file SHA-256 %s"
                % (declared_site_sha256, staged_site_sha256)
            )
    if declared_site_blob is not None and staged_site_blob is not None:
        if declared_site_blob != staged_site_blob:
            failures.append(
                "declared site Git blob %s does not match the staged site file blob %s"
                % (declared_site_blob, staged_site_blob)
            )

    # Original pin (t114 MM-09): when the manifest pins the
    # original site blob it must equal the pinned site blob.
    if declared_original_pin is not None:
        if pinned_site_blob is None:
            failures.append(
                "declared original pin %s cannot be checked: no pinned "
                "site blob was passed" % declared_original_pin
            )
        elif declared_original_pin != pinned_site_blob:
            failures.append(
                "declared original pin %s does not match the pinned site blob %s"
                % (declared_original_pin, pinned_site_blob)
            )

    # Derivative policy (t114 MM-09): a declared derivative is
    # accepted only when the manifest also declares
    # "derivative_policy": "allowed" and the derivative names its
    # source blob.
    site_file_block = manifest.get("site_file") or {}
    if isinstance(site_file_block, dict):
        derivative = site_file_block.get("derivative")
        if derivative is not None:
            source = None
            if isinstance(derivative, dict):
                source = (derivative.get("source_blob")
                          or derivative.get("source")
                          or derivative.get("blob_sha")
                          or derivative.get("git_blob")
                          or derivative.get("blob"))
            elif isinstance(derivative, str):
                source = derivative
            if manifest.get("derivative_policy") != "allowed":
                failures.append(
                    "site file derivative is not allowed: the manifest "
                    "does not declare derivative_policy allowed"
                )
            if not source:
                failures.append(
                    "site file derivative does not name its source blob"
                )

    # Applied researched keys: declared applied_shipped must equal
    # the applied keys whose question is in the site file, resolved
    # by the exact ID join. A bare ID with no single explicit alias
    # is quarantined and fails.
    if researched_keys is not None or declared_applied_shipped is not None:
        computed, quarantined, _, _ = applied_shipped_numbers(
            researched_keys, manifest, site_set, aliases, exam,
            held_ids=held, duplicate_ids=dup_ids)
        if quarantined:
            failures.append(
                "ambiguous bare researched key IDs quarantined by the exact ID join: %s"
                % ", ".join(quarantined)
            )
        if (declared_applied_shipped is not None
                and declared_applied_shipped != computed):
            failures.append(
                "declared applied_shipped %s does not match the applied keys in the site file (%s)"
                % (declared_applied_shipped, computed)
            )

    # t183: typed duplicate_of proofs join the duplicates set
    # before the manifest held check, so a manifest that lists
    # every removed duplicate is not read as holding exported
    # questions. Conflicts are reported in the flags block.
    explicit_dup_ids = set(dup_ids)
    if isinstance(flags, dict):
        _early_proofs, _ = _typed_duplicate_proofs(
            flags, prefix, exported)
        for _dup_id, _info in _early_proofs.items():
            if _dup_id not in dup_ids and _dup_id not in indexed:
                dup_ids = dup_ids | {_dup_id}
                dupes = dict(dupes)
                dupes[_dup_id] = _info
    held_item_rows, shape_failures = _check_id_shape(
        manifest.get("held_items", []), "manifest held")
    failures.extend(shape_failures)
    failures.extend(_duplicate_failures(held_item_rows, "manifest held", prefix))
    manifest_held = _normalize(held_item_rows, prefix)
    expected_held = held | dup_ids
    if manifest_held != expected_held:
        wrongly_held = sorted(manifest_held - expected_held)
        # A typed-proven duplicate may or may not be listed in
        # the manifest held list; an explicit duplicates input
        # must be listed.
        omitted = sorted((held | explicit_dup_ids) - manifest_held)
        if wrongly_held:
            failures.append(
                "manifest holds exported questions: %s" % ", ".join(wrongly_held)
            )
        if omitted:
            failures.append(
                "manifest omits held questions: %s" % ", ".join(omitted)
            )

    for dup_id in sorted(dup_ids):
        info = dupes[dup_id]
        if dup_id in indexed:
            failures.append(
                "removed duplicate %s is also an index row" % dup_id
            )
        if dup_id in site_set:
            failures.append(
                "removed duplicate %s is also in the site file" % dup_id
            )
        if not info["retained"] or info["retained"] not in indexed:
            failures.append(
                "removed duplicate %s does not link to an indexed "
                "question (retained: %s)"
                % (dup_id, info["retained"] or "none")
            )
        elif strict and (info["retained"] not in exported
                         or info["retained"] not in site_set):
            failures.append(
                "removed duplicate %s does not link to an exported site "
                "question (retained: %s)" % (dup_id, info["retained"])
            )
        if not info["reason"]:
            failures.append(
                "removed duplicate %s has no reason" % dup_id
            )

    pending_raw = list(manifest.get("pending_items", []) or [])
    pending_all = []
    inline_reasons = {}
    for entry in pending_raw:
        if isinstance(entry, dict):
            qid = (entry.get("question_id") or entry.get("id")
                   or entry.get("question_key") or "")
            pending_all.append(qid)
            if entry.get("reason"):
                inline_reasons[qid] = entry["reason"]
        else:
            pending_all.append(entry)
    pending, shape_failures = _check_id_shape(pending_all, "pending")
    failures.extend(shape_failures)
    inline_reasons = {qid: reason for qid, reason in inline_reasons.items()
                      if qid in set(pending)}
    pending_set = _normalize(pending, prefix)
    reasons = {next(iter(_normalize([k], prefix))): v
               for k, v in (manifest.get("pending_reasons", {}) or {}).items()}
    reasons.update({next(iter(_normalize([k], prefix))): v
                    for k, v in inline_reasons.items()})
    if len(pending) != len(pending_set):
        failures.append("manifest pending list has duplicate ids")
    held_pending = sorted(pending_set & held)
    unknown_pending = sorted(pending_set - indexed)
    if held_pending:
        failures.append(
            "manifest pending lists held questions: %s" % ", ".join(held_pending)
        )
    if unknown_pending:
        failures.append(
            "manifest pending lists questions that are not in the index: %s"
            % ", ".join(unknown_pending)
        )
    without_reason = sorted(q for q in pending_set if not reasons.get(q))
    if without_reason:
        failures.append(
            "pending questions without a reason: %s" % ", ".join(without_reason)
        )

    explanation_rows, shape_failures = _check_id_shape(
        explanation_ids, "explanation")
    failures.extend(shape_failures)
    failures.extend(_duplicate_failures(explanation_rows, "explanation", prefix))
    explanations = set(explanation_rows)
    held_explanations = sorted(explanations & held)
    if held_explanations:
        failures.append(
            "explanations staged for held questions: %s"
            % ", ".join(held_explanations)
        )
    unknown_explanations = sorted(explanations - indexed)
    if unknown_explanations:
        failures.append(
            "explanations staged for questions that are not in the index: %s"
            % ", ".join(unknown_explanations)
        )
    expected_explanations = exported - pending_set
    if explanations != expected_explanations:
        missing = sorted(expected_explanations - explanations)
        extra = sorted(explanations - expected_explanations)
        if missing:
            failures.append(
                "exported questions missing an explanation and not pending: %s"
                % ", ".join(missing)
            )
        if extra:
            failures.append(
                "explanations staged for questions that are neither exported-pending "
                "nor expected: %s" % ", ".join(extra)
            )

    if pinned_site_blob is not None and staged_site_blob is not None:
        if pinned_site_blob != staged_site_blob:
            failures.append(
                "site file blob differs from the pinned run file "
                "(staged %s, pinned %s); the staged file may be reformatted"
                % (staged_site_blob, pinned_site_blob)
            )
    if pinned_site_bytes is not None and staged_site_bytes is not None:
        if pinned_site_bytes != staged_site_bytes:
            failures.append(
                "site file size differs from the pinned run file "
                "(staged %d bytes, pinned %d bytes)"
                % (staged_site_bytes, pinned_site_bytes)
            )

    if flags is not None:
        clean_flags, flag_failures = _clean_flags_input(flags, prefix)
        failures.extend(flag_failures)
        entries = list(_flag_entries(clean_flags, prefix))
        typed_classes = {}
        untyped = {}
        for qid, name, flag_class, disposition in entries:
            if flag_class is not None or disposition is not None:
                eff_class = flag_class or _class_from_disposition(disposition)
                if eff_class in ("shipped", "hold_evidence"):
                    typed_classes.setdefault(qid, set()).add(eff_class)
                else:
                    failures.append(
                        "flag for %s has unknown class %r" % (qid, flag_class)
                    )
                if (disposition is not None and disposition not in
                        ("shipped", "held", "pending", "removed_duplicate")):
                    failures.append(
                        "flag for %s has unknown disposition %r"
                        % (qid, disposition)
                    )
            else:
                untyped.setdefault(qid, []).append(name)
        for qid in sorted(typed_classes):
            if len(typed_classes[qid]) > 1:
                failures.append(
                    "flag for %s has conflicting classes: %s"
                    % (qid, ", ".join(sorted(typed_classes[qid])))
                )
        legacy_allowed = (
            manifest.get("input_version") == "legacy-v1"
            or flags_input_version == "legacy-v1")
        if untyped and not legacy_allowed:
            for qid in sorted(untyped):
                failures.append(
                    "untyped flag entry without a declared legacy input "
                    "version: %s (%s)" % (qid, ", ".join(untyped[qid]))
                )
        _proofs, _conflicts = _typed_duplicate_proofs(
            clean_flags, prefix, exported)
        for dup_id in sorted(_conflicts):
            failures.append(
                "typed duplicate_of for %s has conflicting retained "
                "targets" % dup_id)
        for dup_id, info in _proofs.items():
            if dup_id not in dup_ids and dup_id not in indexed:
                dup_ids = dup_ids | {dup_id}
                dupes = dict(dupes)
                dupes[dup_id] = info
        typed_shipped = {qid for qid, classes in typed_classes.items()
                         if "shipped" in classes}
        typed_hold = {qid for qid, classes in typed_classes.items()
                      if "hold_evidence" in classes}
        failures.extend(_flag_status_failures(
            typed_shipped, typed_hold, exported, held, indexed, dup_ids,
            dupes, pending_set, strict=True))
        # A disposition must match the real status of the question.
        for qid, name, flag_class, disposition in entries:
            if disposition is None:
                continue
            if disposition == "shipped":
                ok = qid in exported
            elif disposition == "held":
                ok = qid in held
            elif disposition == "pending":
                ok = qid in exported and qid in pending_set
            elif disposition == "removed_duplicate":
                ok = qid in dup_ids
            else:
                ok = True
            if not ok:
                failures.append(
                    "flag disposition %s does not match %s"
                    % (disposition, qid)
                )
        if legacy_allowed and untyped:
            legacy_shipped = set()
            legacy_hold = set()
            for qid, name, flag_class, disposition in entries:
                if qid not in untyped:
                    continue
                if str(name).startswith(hold_flag_prefix) or str(name) == "held":
                    legacy_hold.add(qid)
                else:
                    legacy_shipped.add(qid)
            failures.extend(_flag_status_failures(
                legacy_shipped, legacy_hold, exported, held, indexed,
                dup_ids, dupes, pending_set, strict=False))

    if receipts is not None:
        if not isinstance(receipts, dict):
            failures.append(
                "receipt inventory is not a dict: %r" % (receipts,)
            )
        else:
            count_ok = True
            files_ok = True
            claimed_count = receipts.get("manifest_count")
            claimed_files = receipts.get("manifest_files")
            if "manifest_count" not in receipts:
                failures.append(
                    "receipt inventory manifest_count is missing; the "
                    "receipt inventory fields are mandatory"
                )
                count_ok = False
            elif (isinstance(claimed_count, bool)
                    or not isinstance(claimed_count, int)):
                failures.append(
                    "receipt inventory manifest_count is not an integer: %r"
                    % (claimed_count,)
                )
                count_ok = False
            if "manifest_files" not in receipts:
                failures.append(
                    "receipt inventory manifest_files is missing; the "
                    "receipt inventory fields are mandatory"
                )
                files_ok = False
            elif not isinstance(claimed_files, list):
                failures.append(
                    "receipt inventory manifest_files is not a list: %r"
                    % (claimed_files,)
                )
                files_ok = False
            actual_raw = receipts.get("actual_files") or []
            if ("actual_files" in receipts
                    and not isinstance(actual_raw, list)):
                failures.append(
                    "receipt inventory actual_files is not a list: %r"
                    % (actual_raw,)
                )
                actual_raw = []
            actual = set(actual_raw)
            if count_ok and claimed_count != len(actual):
                failures.append(
                    "receipt inventory count differs: manifest claims %d "
                    "receipt files, found %d" % (claimed_count, len(actual))
                )
            if files_ok:
                claimed = set(claimed_files)
                missing = sorted(claimed - actual)
                extra = sorted(actual - claimed)
                if missing:
                    failures.append(
                        "receipt files claimed in the manifest are missing: %s"
                        % ", ".join(missing)
                    )
                if extra:
                    failures.append(
                        "receipt files present but not claimed in the manifest: %s"
                        % ", ".join(extra)
                    )
            if (count_ok and files_ok and claimed_count == 0
                    and claimed_files == []):
                policy = manifest.get("receipt_policy") or {}
                allow_zero = (isinstance(policy, dict)
                              and policy.get("allow_zero_inventory") is True
                              and not strict)
                if not allow_zero:
                    failures.append(
                        "receipt inventory is zero but the manifest does "
                        "not declare receipt_policy allow_zero_inventory"
                        if not strict else
                        "receipt inventory is zero in strict mode; a "
                        "zero inventory never passes strict")
                elif _has_receipt_dependent_claims(
                        researched_keys, manifest, receipts):
                    failures.append(
                        "receipt inventory is zero but there are "
                        "receipt-dependent claims"
                    )

    incoming = index.get("incoming")
    if incoming is None:
        failures.append(
            "index incoming count is missing; incoming is mandatory"
        )
    elif isinstance(incoming, bool) or not isinstance(incoming, int):
        failures.append(
            "index incoming count is not an integer: %r" % (incoming,)
        )
    elif incoming < 0:
        failures.append(
            "index incoming count is negative: %d" % incoming
        )
    elif len(exported) + len(held) != incoming:
        failures.append(
            "index does not reconcile: exported %d + held %d != incoming %d"
            % (len(exported), len(held), incoming)
        )
    return failures


def _blob_sha(data):
    """Git blob SHA of bytes, the same identity the connector reports."""
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _load_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _site_ids(site_data):
    """Full question IDs from a site file (dict with questions) or a list."""
    if isinstance(site_data, list):
        return list(site_data)
    return [q.get("question_key") for q in site_data.get("questions", [])]


def _flag_ids(flags_data):
    """Normalize a flags JSON shape to the dict the checker takes.

    Typed entries keep their class and disposition: each flag may
    be a dict {"name": ..., "class": ..., "disposition": ...}, and
    an entry in the {"flags": [...]} shape may carry "class" and
    "disposition" for all its flags. A top level "input_version"
    is not a flag id and is dropped here; run_cli reads it first.
    """
    if flags_data is None:
        return None
    if isinstance(flags_data, dict):
        inner = flags_data.get("flags")
        if isinstance(inner, list):
            out = {}
            for entry in inner:
                if not isinstance(entry, dict):
                    continue
                qid = entry.get("question_key")
                names = entry.get("flags") or []
                entry_class = entry.get("class")
                entry_disp = entry.get("disposition")
                if not qid:
                    continue
                converted = []
                for name in names:
                    if isinstance(name, dict):
                        typed = dict(name)
                        if entry_class is not None:
                            typed.setdefault("class", entry_class)
                        if entry_disp is not None:
                            typed.setdefault("disposition", entry_disp)
                        converted.append(typed)
                    elif entry_class is not None or entry_disp is not None:
                        typed = {"name": name}
                        if entry_class is not None:
                            typed["class"] = entry_class
                        if entry_disp is not None:
                            typed["disposition"] = entry_disp
                        converted.append(typed)
                    else:
                        converted.append(name)
                out.setdefault(qid, []).extend(converted)
            return out
        return {key: value for key, value in flags_data.items()
                if key != "input_version"}
    return flags_data


def _manifest_site_hashes(manifest):
    """Return (declared_sha256, declared_blob, pinned_original_blob).

    The manifest declares its site file hashes under "site_file"
    as {"sha256": ..., "git_blob": ...}. The blob is also spelled
    "blob_sha" in some manifests (the pilot uses "blob_sha"); both
    spellings are accepted. The site file may also pin the
    original blob under "pinned_original_blob". A null or string
    site_file declares no hash. Missing hashes are a failure, not
    a skip: the declared hash is mandatory.
    """
    site_file = manifest.get("site_file") or {}
    if not isinstance(site_file, dict):
        return None, None, None
    blob = site_file.get("git_blob") or site_file.get("blob_sha")
    return site_file.get("sha256"), blob, site_file.get("pinned_original_blob")


def _manifest_declared_applied(manifest):
    """Return the declared applied_shipped count from a manifest.

    Accepts the researched_keys block spelling "applied_shipped"
    and the older "applied" spelling. None means not declared.
    """
    block = manifest.get("researched_keys") or {}
    if not isinstance(block, dict):
        return None
    value = block.get("applied_shipped")
    if value is None:
        value = block.get("applied")
    return value


def run_cli(argv=None):
    """Check one staged package from JSON files; return a result dict.

    Fail closed (t84u MM-09): --flags, --receipts and
    --pinned-site-blob are mandatory inputs. A missing one is a
    failure with exit code 1, not a skipped check. The manifest
    must declare the site SHA-256 and Git blob, and both must
    match the staged site file. When the manifest declares
    applied_shipped, --researched-keys is mandatory and the
    declared count must equal the applied keys whose question is
    in the site file, resolved by the exact ID join.

    Fail closed (t114 MM-09): flags carry an explicit class and
    disposition when typed; an untyped flag entry fails unless
    the manifest or the flags input declares "input_version":
    "legacy-v1". The index incoming count is mandatory and must
    be a nonnegative integer. The receipts input must carry
    manifest_count and manifest_files; a missing field fails. A
    zero receipt inventory needs an explicit allow-zero policy
    in the manifest and no receipt-dependent claims. When the
    manifest pins the original site blob it must equal the
    pinned site blob, and a declared derivative needs an
    explicit allowed policy and a named source blob. Duplicate
    or malformed rows fail before any input collapses into sets.

    --index: JSON with exported (list), held (list), incoming (int).
    --site: the staged site file (JSON with questions[].question_key)
      or a JSON list of IDs. Its blob SHA, SHA-256 and byte size
      are computed here, so a reformatted file fails against the
      pinned values.
    --manifest: JSON with held_items, pending_items, pending_reasons.
    --explanations: JSON list of IDs with a staged explanation file.
    --flags: JSON dict id -> flag names, or the flags.json shape
      {"flags": [{"question_key": ..., "flags": [...]}]}.
    --duplicates: JSON dict id -> {"retained": id, "reason": str},
      or a list of {"id", "retained", "reason"} dicts.
    --receipts: JSON with manifest_count, manifest_files, actual_files.
    --researched-keys: JSON researched-keys overlay (dict with a
      "keys" list, or a plain list of IDs) with optional
      "not_applied_ids".
    --aliases: JSON dict bare ID -> full ID for the exact ID join.
    --exam: exam code for the exact ID join scope rule (for
      example "CISSP"). When given, an alias must name the exam's
      own full ID; a foreign-prefix target quarantines the row.
    --pinned-site-blob / --pinned-site-bytes / --pinned-site-sha256:
      the stored run file's blob SHA, byte size and SHA-256.

    Returns a dict with "exit_code" (0 PASS, 1 FAIL), "failures"
    (list of strings), the flag/duplicate counts, the declared,
    staged and pinned site hashes, and the declared and computed
    applied_shipped counts. main() prints the same result.
    """
    parser = argparse.ArgumentParser(description="Check a staged ready-exams package.")
    parser.add_argument("--index", required=True)
    parser.add_argument("--site", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--explanations", required=True)
    parser.add_argument("--flags")
    parser.add_argument("--duplicates")
    parser.add_argument("--receipts")
    parser.add_argument("--researched-keys")
    parser.add_argument("--aliases")
    parser.add_argument("--exam")
    parser.add_argument("--pinned-site-blob")
    parser.add_argument("--pinned-site-bytes", type=int)
    parser.add_argument("--pinned-site-sha256")
    args = parser.parse_args(argv)

    index_data = _load_json(args.index)
    # Keep the raw lists: check_package must see duplicate rows
    # before they collapse into sets.
    index = {
        "exported": index_data.get("exported") or [],
        "held": index_data.get("held") or [],
        "incoming": index_data.get("incoming"),
    }
    with open(args.site, "rb") as fh:
        site_bytes = fh.read()
    from canonical_package import strict_loads, canonical_site
    try:
        site_data = strict_loads(site_bytes.decode("utf-8"))
    except ValueError:
        site_data = {}
    metadata_ok = canonical_site(site_data, args.exam)
    if not metadata_ok:
        site_data = {}
    site_ids = _site_ids(site_data)
    manifest = _load_json(args.manifest)
    explanations_raw = _load_json(args.explanations)
    explanations = set(explanations_raw)
    flags_data = _load_json(args.flags) if args.flags else None
    flags_input_version = None
    if isinstance(flags_data, dict):
        flags_input_version = flags_data.get("input_version")
    flags = _flag_ids(flags_data)
    duplicates = _load_json(args.duplicates) if args.duplicates else None
    receipts = _load_json(args.receipts) if args.receipts else None
    researched = _load_json(args.researched_keys) if args.researched_keys else None
    aliases = _load_json(args.aliases) if args.aliases else None

    staged_blob = _blob_sha(site_bytes)
    staged_sha256 = hashlib.sha256(site_bytes).hexdigest()
    declared_sha256, declared_blob, declared_original = _manifest_site_hashes(
        manifest)
    declared_applied = _manifest_declared_applied(manifest)

    failures = []
    if not metadata_ok:
        failures.append("site canonical metadata missing or ambiguous")
    if declared_sha256 is None:
        failures.append(
            "manifest declares no site SHA-256; the declared hash is mandatory"
        )
    if declared_blob is None:
        failures.append(
            "manifest declares no site Git blob; the declared hash is mandatory"
        )
    if args.flags is None:
        failures.append("flags input missing; flags are mandatory")
    if args.receipts is None:
        failures.append("receipts input missing; receipts are mandatory")
    if args.pinned_site_blob is None:
        failures.append("pinned site blob missing; the pinned blob is mandatory")
    if declared_applied is not None and args.researched_keys is None:
        failures.append(
            "researched keys input missing but the manifest declares applied_shipped %s; "
            "the researched keys input is mandatory" % declared_applied
        )
    if (args.pinned_site_sha256 is not None
            and staged_sha256 != args.pinned_site_sha256):
        failures.append(
            "staged site SHA-256 %s does not match the pinned SHA-256 %s"
            % (staged_sha256, args.pinned_site_sha256)
        )

    failures.extend(check_package(
        index, site_ids, manifest, explanations_raw, flags,
        pinned_site_blob=args.pinned_site_blob,
        staged_site_blob=staged_blob,
        pinned_site_bytes=args.pinned_site_bytes,
        staged_site_bytes=len(site_bytes),
        duplicates=duplicates, receipts=receipts,
        declared_site_sha256=declared_sha256,
        staged_site_sha256=staged_sha256,
        declared_site_blob=declared_blob,
        researched_keys=researched,
        declared_applied_shipped=declared_applied,
        aliases=aliases,
        exam=args.exam,
        flags_input_version=flags_input_version,
        declared_original_pin=declared_original,
    ))
    # The original pin is checked in check_package above and here
    # in run_cli; report it once.
    if (declared_original is not None and args.pinned_site_blob is not None
            and declared_original != args.pinned_site_blob):
        pin_failure = (
            "declared original pin %s does not match the pinned site blob %s"
            % (declared_original, args.pinned_site_blob))
        if pin_failure not in failures:
            failures.append(pin_failure)
    shipped, hold, _, _ = flag_split(
        flags, index["exported"], index["held"],
        _index_prefix(set(index["exported"]) | set(index["held"])))
    computed_applied, quarantined = applied_shipped_numbers(
        researched, manifest, site_ids, aliases, args.exam,
        held_ids=index["held"],
        duplicate_ids=_parse_duplicates(
            duplicates,
            _index_prefix(set(index["exported"]) | set(index["held"]))).keys())[:2]
    return {
        "exit_code": 1 if failures else 0,
        "failures": failures,
        "shipped_flag_count": len(shipped),
        "hold_evidence_flag_count": len(hold),
        "duplicate_count": len(duplicates or {}),
        "exported_count": len(set(index["exported"])),
        "held_count": len(set(index["held"])),
        "site_count": len(site_ids),
        "explanation_count": len(explanations),
        "declared_sha256": declared_sha256,
        "staged_sha256": staged_sha256,
        "pinned_sha256": args.pinned_site_sha256,
        "declared_blob": declared_blob,
        "staged_blob": staged_blob,
        "pinned_blob": args.pinned_site_blob,
        "declared_applied_shipped": declared_applied,
        "computed_applied_shipped": computed_applied,
        "quarantined_applied_ids": sorted(set(quarantined)),
    }


def main(argv=None):
    """Run the CLI, print PASS or FAIL with the failure list, return the exit code."""
    result = run_cli(argv)
    print("shipped flags: %d questions; hold-evidence flags: %d questions; "
          "removed duplicates: %d" % (
              result["shipped_flag_count"],
              result["hold_evidence_flag_count"],
              result["duplicate_count"]))
    print("site SHA-256: staged %s; declared %s; pinned %s" % (
        result["staged_sha256"], result["declared_sha256"],
        result["pinned_sha256"]))
    print("applied shipped: declared %s; computed %s" % (
        result["declared_applied_shipped"],
        result["computed_applied_shipped"]))
    if result["failures"]:
        print("FAIL")
        for failure in result["failures"]:
            print("- %s" % failure)
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
