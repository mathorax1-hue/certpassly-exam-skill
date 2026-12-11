"""Package integrity: one set of checks for a ready-exams package.

Given the pinned run records and the staged package files, fail the
package when any of these hold. The checks use full question IDs and
count each record once; held and pending stay separate.

- The staged site file's question IDs must equal the run index's
  exported IDs exactly.
- The manifest held list must equal the run index's held IDs exactly.
  A writing pass that calls an exported item held, or omits a true
  hold, fails.
- Explanation files must exist only for exported IDs, and exactly for
  exported IDs minus pending IDs. A held explanation in the package
  fails.
- Every pending ID needs its own reason.
- When the pinned site blob (or byte size) is known, the staged site
  file must match it. A reformatted site file fails even when its
  parsed content looks the same.
- Flag entries are typed. A flag entry is either a legacy name
  string or a dict {"name", "class", "reason", ...} with an
  optional entry-level "disposition". The typed class decides,
  never the flag name: "shipped" and "pending" flags must refer
  to exported IDs, "hold_evidence" flags must refer to held IDs,
  and a "hold_evidence" flag may refer to a removed duplicate
  (an ID in neither set) only when the entry proves it: the name
  is "duplicate_of_<bare>" or the reason is "duplicate_of", a
  retained target resolving to an exported ID is named (from the
  name suffix or an explicit duplicate_of / retained_id /
  retained field), and the reason is non-empty. A legacy string
  entry keeps the old rule (exported or held IDs only) and never
  gains the removed-duplicate allowance, so an untyped
  "duplicate_of_*" name on an unknown ID still fails: the class
  must be consumed, not guessed from the name. Unknown classes
  and malformed entries fail; nothing passes silently.

All inputs are plain data (sets, lists, dicts); nothing here reads
files or the network, so the checks run offline on fixtures.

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

def _index_prefix(index_ids):
    """The single exam prefix shared by every index ID, or None.

    A full ID is "<prefix>-<bare>", so the prefix is everything up
    to the last "-". Mixed prefixes mean a bare ID is ambiguous.
    """
    prefixes = set()
    for qid in index_ids:
        if "-" in qid:
            prefixes.add(qid.rsplit("-", 1)[0] + "-")
    return prefixes.pop() if len(prefixes) == 1 else None


def _normalize(ids, prefix):
    """Prepend the exam prefix to bare IDs; full IDs pass through."""
    if prefix is None:
        return set(ids)
    return {prefix + qid if "-" not in qid else qid for qid in ids}


def _normalize_one(qid, prefix):
    """Prepend the exam prefix to one bare ID; full IDs pass through."""
    if prefix is not None and isinstance(qid, str) and "-" not in qid:
        return prefix + qid
    return qid


# Typed flag classes and the class each entry-level disposition
# implies. A dict entry's class decides; a disposition alone (no
# class) implies its class, and a class that contradicts the
# disposition fails rather than being guessed at.
_FLAG_CLASSES = ("shipped", "hold_evidence", "pending")
_DISPOSITION_CLASSES = {
    "shipped": "shipped",
    "held": "hold_evidence",
    "pending": "pending",
    "removed_duplicate": "hold_evidence",
}


def _duplicate_proof_failures(qid, entry, name, exported, prefix):
    """Failures for a hold_evidence entry on an unknown ID.

    The only allowance is a proven removed duplicate: the name is
    "duplicate_of_<bare>" or the reason is "duplicate_of", the
    reason is non-empty, and a retained target (from the name
    suffix or an explicit duplicate_of / retained_id / retained
    field) resolves to an exported ID. Anything less fails.
    """
    failures = []
    reason = entry.get("reason")
    name_suffix = None
    if name.startswith("duplicate_of_") and len(name) > len("duplicate_of_"):
        name_suffix = name[len("duplicate_of_"):]
    if name_suffix is None and reason != "duplicate_of":
        failures.append(
            "hold_evidence flags refer to unknown questions: %s (%s); "
            "only a proven removed duplicate may be absent from the index"
            % (qid, name)
        )
        return failures
    if not isinstance(reason, str) or not reason.strip():
        failures.append(
            "duplicate_of hold_evidence flag for %s (%s) has no reason"
            % (qid, name)
        )
    retained_values = []
    for field in ("duplicate_of", "retained_id", "retained"):
        if entry.get(field) is not None:
            retained_values.append(entry[field])
    if name_suffix is not None:
        retained_values.append(name_suffix)
    retained = set()
    for value in retained_values:
        if not isinstance(value, str) or not value.strip():
            failures.append(
                "duplicate_of hold_evidence flag for %s (%s) names a "
                "malformed retained question: %r" % (qid, name, value)
            )
        else:
            retained.add(_normalize_one(value.strip(), prefix))
    if not retained_values:
        failures.append(
            "duplicate_of hold_evidence flag for %s (%s) does not name "
            "a retained question" % (qid, name)
        )
    elif len(retained) > 1:
        failures.append(
            "duplicate_of hold_evidence flag for %s (%s) names "
            "conflicting retained questions: %s"
            % (qid, name, ", ".join(sorted(retained)))
        )
    elif retained:
        target = next(iter(retained))
        if target not in exported:
            failures.append(
                "duplicate_of hold_evidence flag for %s (%s) retained "
                "question %s is not exported" % (qid, name, target)
            )
    return failures


def _flag_failures(flags, exported, held, prefix):
    """Failures for the flags input; typed classes decide.

    flags is a dict id -> list of entries (legacy name strings or
    typed dicts) or a legacy list of IDs. Legacy entries must
    refer to exported or held IDs. Typed entries follow their
    class; see the module docstring. Malformed input fails.
    """
    failures = []
    if isinstance(flags, (list, tuple)):
        unknown = sorted(
            {_normalize_one(qid, prefix) for qid in flags
             if isinstance(qid, str)}
            - exported - held
        )
        for qid in flags:
            if not isinstance(qid, str) or not qid:
                failures.append("malformed flag id: %r" % (qid,))
        if unknown:
            failures.append(
                "flags refer to unknown questions: %s" % ", ".join(unknown)
            )
        return failures
    if not isinstance(flags, dict):
        return ["malformed flags input: expected a dict or list, got %r"
                % (flags,)]

    legacy_unknown = set()
    for raw_id, entries in flags.items():
        if not isinstance(raw_id, str) or not raw_id:
            failures.append("malformed flag id: %r" % (raw_id,))
            continue
        qid = _normalize_one(raw_id, prefix)
        if not isinstance(entries, (list, tuple)):
            failures.append(
                "malformed flags for %s: expected a list of flag entries"
                % qid
            )
            continue
        if not entries and qid not in exported and qid not in held:
            legacy_unknown.add(qid)
        for entry in entries:
            if isinstance(entry, str):
                # Legacy name string: exported or held only. It
                # never gains the removed-duplicate allowance.
                if not entry:
                    failures.append(
                        "malformed flag entry for %s: empty flag name" % qid
                    )
                elif qid not in exported and qid not in held:
                    legacy_unknown.add(qid)
                continue
            if not isinstance(entry, dict):
                failures.append(
                    "malformed flag entry for %s: %r" % (qid, entry)
                )
                continue
            name = entry.get("name")
            if not isinstance(name, str) or not name:
                failures.append(
                    "flag entry for %s is missing a name" % qid
                )
                continue
            flag_class = entry.get("class")
            disposition = entry.get("disposition")
            if disposition is not None and disposition not in _DISPOSITION_CLASSES:
                failures.append(
                    "flag for %s (%s) has unknown disposition %r"
                    % (qid, name, disposition)
                )
                continue
            if flag_class is None and disposition is None:
                failures.append(
                    "flag entry for %s (%s) is missing a class"
                    % (qid, name)
                )
                continue
            if flag_class is not None and flag_class not in _FLAG_CLASSES:
                failures.append(
                    "flag for %s (%s) has unknown class %r"
                    % (qid, name, flag_class)
                )
                continue
            if flag_class is None:
                flag_class = _DISPOSITION_CLASSES[disposition]
            elif (disposition is not None
                    and _DISPOSITION_CLASSES[disposition] != flag_class):
                failures.append(
                    "flag for %s (%s) has conflicting class %r and "
                    "disposition %r" % (qid, name, flag_class, disposition)
                )
                continue
            if flag_class == "shipped":
                if qid in held:
                    failures.append(
                        "shipped flags refer to held questions: %s (%s)"
                        % (qid, name)
                    )
                elif qid not in exported:
                    failures.append(
                        "shipped flags refer to questions that are not "
                        "in the index: %s (%s)" % (qid, name)
                    )
            elif flag_class == "pending":
                if qid not in exported:
                    failures.append(
                        "pending flags refer to questions that are not "
                        "exported: %s (%s)" % (qid, name)
                    )
            else:  # hold_evidence
                if qid in exported:
                    failures.append(
                        "hold_evidence flags refer to exported "
                        "questions: %s (%s)" % (qid, name)
                    )
                elif qid not in held:
                    failures.extend(_duplicate_proof_failures(
                        qid, entry, name, exported, prefix))
            # A disposition must also match where the question sits.
            if disposition == "held" and qid not in held:
                failures.append(
                    "flag for %s (%s) has disposition 'held' but the "
                    "question is not held" % (qid, name)
                )
            elif disposition == "removed_duplicate" and (
                    qid in exported or qid in held):
                failures.append(
                    "flag for %s (%s) has disposition "
                    "'removed_duplicate' but the question is in the index"
                    % (qid, name)
                )
    if legacy_unknown:
        failures.append(
            "flags refer to unknown questions: %s"
            % ", ".join(sorted(legacy_unknown))
        )
    return failures

def check_package(index, site_question_ids, manifest, explanation_ids,
                  flags=None, pinned_site_blob=None, staged_site_blob=None,
                  pinned_site_bytes=None, staged_site_bytes=None):
    """Return a list of failure strings; empty means the package passes.

    index: dict with 'exported' (set of full IDs), 'held' (set of full
      IDs) and 'incoming' (int).
    site_question_ids: list of full IDs in the staged site file, in
      file order (duplicates kept, so a duplicated question fails).
    manifest: dict with 'held_items' (list), 'pending_items' (list)
      and 'pending_reasons' (dict id -> reason string).
    explanation_ids: set of full IDs with an explanation file staged.
    flags: optional dict id -> list of flag entries, or list of
      ids. An entry is a legacy flag-name string or a typed dict
      {"name", "class", "reason", ...} with an optional
      entry-level "disposition"; the typed class decides where
      the flag may point (see the module docstring).
    pinned_site_blob / staged_site_blob: git blob SHAs of the stored
      run site file and the staged site file. pinned_site_bytes /
      staged_site_bytes: their byte sizes.
    """
    failures = []
    exported = set(index["exported"])
    held = set(index["held"])

    site_ids = list(site_question_ids)
    site_set = set(site_ids)
    if len(site_ids) != len(site_set):
        seen = set()
        dupes = sorted({q for q in site_ids if q in seen or seen.add(q)})
        failures.append("site file has duplicate questions: %s" % ", ".join(dupes))
    missing_from_site = sorted(exported - site_set)
    extra_in_site = sorted(site_set - exported)
    if missing_from_site:
        failures.append(
            "exported questions missing from the site file: %s"
            % ", ".join(missing_from_site)
        )
    if extra_in_site:
        failures.append(
            "site file has questions that are not exported: %s"
            % ", ".join(extra_in_site)
        )

    manifest_held = _normalize(manifest.get("held_items", []),
                                _index_prefix(exported | held))
    if manifest_held != held:
        wrongly_held = sorted(manifest_held - held)
        omitted = sorted(held - manifest_held)
        if wrongly_held:
            failures.append(
                "manifest holds exported questions: %s" % ", ".join(wrongly_held)
            )
        if omitted:
            failures.append(
                "manifest omits held questions: %s" % ", ".join(omitted)
            )

    prefix = _index_prefix(exported | held)
    pending = list(manifest.get("pending_items", []))
    pending_set = _normalize(pending, prefix)
    reasons = {next(iter(_normalize([k], prefix))): v
               for k, v in (manifest.get("pending_reasons", {}) or {}).items()}
    if len(pending) != len(pending_set):
        failures.append("manifest pending list has duplicate ids")
    wrongly_pending = sorted(pending_set - exported)
    if wrongly_pending:
        failures.append(
            "manifest pending lists questions that are not exported: %s"
            % ", ".join(wrongly_pending)
        )
    without_reason = sorted(q for q in pending_set if not reasons.get(q))
    if without_reason:
        failures.append(
            "pending questions without a reason: %s" % ", ".join(without_reason)
        )

    explanations = set(explanation_ids)
    held_explanations = sorted(explanations & held)
    if held_explanations:
        failures.append(
            "explanations staged for held questions: %s"
            % ", ".join(held_explanations)
        )
    unknown_explanations = sorted(explanations - exported - held)
    if unknown_explanations:
        failures.append(
            "explanations staged for unknown questions: %s"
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
        failures.extend(_flag_failures(flags, exported, held, prefix))

    incoming = index.get("incoming")
    if incoming is not None and len(exported) + len(held) != incoming:
        failures.append(
            "index does not reconcile: exported %d + held %d != incoming %d"
            % (len(exported), len(held), incoming)
        )
    return failures
