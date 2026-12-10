"""Reconciliation gate: every incoming record accounted for once.

Given the pinned run records for one exam, fail when any record is
unaccounted for, counted twice, or reported under the wrong ID.
The gate compares full question IDs and sets, never totals alone:
a run whose counts balance but whose IDs are wrong still fails,
with the wrong IDs named.

Historical convention (t60u step 4): held totals count held index
rows PLUS removed exact duplicates, which have no index row. An
exact duplicate is kept once in the index under the retained
record and collected separately in the dedupe record; the public
summary's held list therefore holds both the held rows and the
removed duplicate IDs, each exactly once. A duplicate is only
accounted for when it links to its retained record (kept_id in the
index, exported or held) and carries its own reason
("duplicate_of <kept id>").

Checks, all offline on plain data:

- The site file's question IDs must equal the index's exported
  IDs exactly, with no duplicates in the file.
- Every incoming source-record ID appears exactly once across
  index exported rows, index held rows, and removed duplicates.
  A removed duplicate must not also be an index row, and its
  kept_id must be an index row.
- The public summary's held list must equal index held rows plus
  removed duplicate IDs exactly.
- The public summary's flagged list must name only questions in
  the site file. A flagged question absent from the site file is
  the P2-6 defect (CPQ q029, AP-204 q022).
- Every held question (held row or removed duplicate) needs a
  specific public-safe reason code and a stage. A missing or
  empty reason or stage fails; the generic "held" fallback is
  reported separately by generic_reasons(), not failed here,
  because the runner uses it when no specific code exists.

Legacy bare IDs ("q110" for "CISSP-q110") in the summary lists
normalize the same way as in check_package_integrity: only when
every index ID shares exactly one prefix; mixed prefixes leave
the bare form to fail rather than match the wrong question.
"""

from check_package_integrity import _index_prefix, _normalize


def generic_reasons(held_reasons):
    """IDs whose public reason is only the generic "held" fallback.

    held_reasons: dict id -> {"reason": code, "stage": stage}.
    Returns the sorted IDs whose reason code is exactly "held".
    """
    return sorted(
        qid for qid, entry in (held_reasons or {}).items()
        if isinstance(entry, dict) and entry.get("reason") == "held"
    )


def check_reconciliation(incoming_ids, index_exported, index_held,
                         duplicates, site_question_ids, summary_held,
                         summary_flagged, held_reasons):
    """Return a list of failure strings; empty means the run reconciles.

    incoming_ids: set of full IDs, one per incoming source record.
    index_exported / index_held: sets of full IDs from the index rows.
    duplicates: list of dicts {"removed_id", "kept_id", "reason"} for
      exact duplicates with no index row, each linked to the record
      it duplicates.
    site_question_ids: list of full IDs in the site file, in file
      order (duplicates kept, so a duplicated question fails).
    summary_held / summary_flagged: lists of IDs from the public
      summary (bare legacy IDs normalize under one prefix).
    held_reasons: dict id -> {"reason": code, "stage": stage} for
      every held row and every removed duplicate.
    """
    failures = []
    incoming = set(incoming_ids)
    exported = set(index_exported)
    held = set(index_held)
    removed = {}
    for dup in duplicates or []:
        if not isinstance(dup, dict):
            continue
        removed_id = str(dup.get("removed_id") or "").strip()
        if not removed_id:
            continue
        if removed_id in removed:
            failures.append(
                "duplicate %s is recorded twice" % removed_id
            )
        removed[removed_id] = dup

    site_ids = list(site_question_ids)
    site_set = set(site_ids)
    if len(site_ids) != len(site_set):
        seen = set()
        dupes = sorted({q for q in site_ids if q in seen or seen.add(q)})
        failures.append("site file has duplicate questions: %s"
                        % ", ".join(dupes))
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

    overlap = sorted((exported & held) | (exported & set(removed))
                     | (held & set(removed)))
    if overlap:
        failures.append(
            "questions counted in more than one category: %s"
            % ", ".join(overlap)
        )
    accounted = exported | held | set(removed)
    missing = sorted(incoming - accounted)
    if missing:
        failures.append(
            "incoming records with no disposition: %s" % ", ".join(missing)
        )
    unexpected = sorted(accounted - incoming)
    if unexpected:
        failures.append(
            "records with a disposition but no incoming record: %s"
            % ", ".join(unexpected)
        )
    # The totals follow from the set checks above: when the sets
    # cover incoming exactly and are disjoint, the counts balance
    # by construction, so no separate count check is needed.

    for removed_id, dup in sorted(removed.items()):
        kept_id = str(dup.get("kept_id") or "").strip()
        if not kept_id:
            failures.append(
                "duplicate %s names no retained record" % removed_id
            )
        elif kept_id not in exported | held:
            failures.append(
                "duplicate %s links to %s, which is not an index row"
                % (removed_id, kept_id)
            )
        if not str(dup.get("reason") or "").strip():
            failures.append(
                "duplicate %s has no reason" % removed_id
            )

    prefix = _index_prefix(exported | held)
    expected_held = held | set(removed)
    got_held = _normalize(summary_held, prefix)
    wrongly_held = sorted(got_held - expected_held)
    omitted_held = sorted(expected_held - got_held)
    if wrongly_held:
        failures.append(
            "summary holds questions that are not held: %s"
            % ", ".join(wrongly_held)
        )
    if omitted_held:
        failures.append(
            "summary omits held questions: %s" % ", ".join(omitted_held)
        )

    got_flagged = _normalize(summary_flagged, prefix)
    flagged_absent = sorted(got_flagged - site_set)
    if flagged_absent:
        failures.append(
            "summary flags questions absent from the site file: %s"
            % ", ".join(flagged_absent)
        )

    for qid in sorted(expected_held):
        entry = (held_reasons or {}).get(qid)
        if not isinstance(entry, dict):
            failures.append("held question %s has no reason record" % qid)
            continue
        if not str(entry.get("reason") or "").strip():
            failures.append("held question %s has no reason code" % qid)
        if not str(entry.get("stage") or "").strip():
            failures.append("held question %s has no stage" % qid)
    return failures
