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
- Flag entries must refer to exported or held IDs only.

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
    flags: optional dict id -> list of flag names, or list of ids.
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
        raw_flag_ids = flags.keys() if isinstance(flags, dict) else flags
        flag_ids = _normalize(raw_flag_ids, _index_prefix(exported | held))
        unknown_flag_ids = sorted(flag_ids - exported - held)
        if unknown_flag_ids:
            failures.append(
                "flags refer to unknown questions: %s" % ", ".join(unknown_flag_ids)
            )

    incoming = index.get("incoming")
    if incoming is not None and len(exported) + len(held) != incoming:
        failures.append(
            "index does not reconcile: exported %d + held %d != incoming %d"
            % (len(exported), len(held), incoming)
        )
    return failures
