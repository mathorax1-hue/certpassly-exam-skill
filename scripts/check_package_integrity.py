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
import sys

# A flag name starting with this prefix is hold evidence (a flag
# recorded against a held question, or against an exported question
# that is still pending its explanation). Every other flag name is
# a shipped flag and must name an exported question only.
HOLD_FLAG_PREFIX = "held_"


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
    flag names. A flag name starting with hold_prefix is hold
    evidence; every other name is a shipped flag. An ID carrying
    both kinds appears in both sets.
    """
    if flags is None:
        return set(), set(), {}, {}
    if isinstance(flags, dict):
        by_id = flags
    else:
        by_id = {qid: [] for qid in flags}
    shipped, hold = set(), set()
    shipped_names, hold_names = {}, {}
    for raw_id, names in by_id.items():
        qid = _normalize_one(raw_id, prefix)
        names = list(names) if isinstance(names, (list, tuple)) else [names]
        for name in names:
            if str(name).startswith(hold_prefix):
                hold.add(qid)
                hold_names.setdefault(qid, []).append(name)
            else:
                shipped.add(qid)
                shipped_names.setdefault(qid, []).append(name)
    return shipped, hold, shipped_names, hold_names


def check_package(index, site_question_ids, manifest, explanation_ids,
                  flags=None, pinned_site_blob=None, staged_site_blob=None,
                  pinned_site_bytes=None, staged_site_bytes=None,
                  duplicates=None, receipts=None,
                  hold_flag_prefix=HOLD_FLAG_PREFIX):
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
    duplicates: optional removed duplicates, dict id ->
      {"retained": id, "reason": str} or list of dicts with
      "id"/"question_key", "retained"/"retained_id", "reason".
    receipts: optional dict with "manifest_count" (int or None),
      "manifest_files" (list or None) and "actual_files" (list).
    hold_flag_prefix: flag names starting with this prefix are hold
      evidence; every other flag name is a shipped flag.
    """
    failures = []
    exported = set(index["exported"])
    held = set(index["held"])
    prefix = _index_prefix(exported | held)
    indexed = exported | held

    dupes = _parse_duplicates(duplicates, prefix)
    dup_ids = set(dupes)

    site_ids = list(site_question_ids)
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

    manifest_held = _normalize(manifest.get("held_items", []), prefix)
    expected_held = held | dup_ids
    if manifest_held != expected_held:
        wrongly_held = sorted(manifest_held - expected_held)
        omitted = sorted(expected_held - manifest_held)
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
        if not info["reason"]:
            failures.append(
                "removed duplicate %s has no reason" % dup_id
            )

    pending = list(manifest.get("pending_items", []))
    pending_set = _normalize(pending, prefix)
    reasons = {next(iter(_normalize([k], prefix))): v
               for k, v in (manifest.get("pending_reasons", {}) or {}).items()}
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

    explanations = set(explanation_ids)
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
        shipped, hold, _, _ = flag_split(flags, exported, held, prefix,
                                         hold_flag_prefix)
        shipped_on_held = sorted(shipped & held)
        shipped_unknown = sorted(shipped - indexed)
        hold_unknown = sorted(hold - indexed)
        if shipped_on_held:
            failures.append(
                "shipped flags refer to held questions: %s"
                % ", ".join(shipped_on_held)
            )
        if shipped_unknown:
            failures.append(
                "shipped flags refer to questions that are not in the index: %s"
                % ", ".join(shipped_unknown)
            )
        if hold_unknown:
            failures.append(
                "hold-evidence flags refer to questions that are not in "
                "the index: %s" % ", ".join(hold_unknown)
            )

    if receipts is not None:
        actual = set(receipts.get("actual_files") or [])
        claimed_count = receipts.get("manifest_count")
        if claimed_count is not None and claimed_count != len(actual):
            failures.append(
                "receipt inventory count differs: manifest claims %d "
                "receipt files, found %d" % (claimed_count, len(actual))
            )
        claimed_files = receipts.get("manifest_files")
        if claimed_files is not None:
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

    incoming = index.get("incoming")
    if incoming is not None and len(exported) + len(held) != incoming:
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
    """Normalize a flags JSON shape to the dict the checker takes."""
    if flags_data is None:
        return None
    if isinstance(flags_data, dict):
        inner = flags_data.get("flags")
        if isinstance(inner, list):
            out = {}
            for entry in inner:
                qid = entry.get("question_key")
                names = entry.get("flags") or []
                if qid:
                    out[qid] = names
            return out
        return flags_data
    return flags_data


def main(argv=None):
    """Check one staged package from JSON files and print PASS or FAIL.

    --index: JSON with exported (list), held (list), incoming (int).
    --site: the staged site file (JSON with questions[].question_key)
      or a JSON list of IDs. Its blob SHA and byte size are computed
      here, so a reformatted file fails against --pinned-site-blob.
    --manifest: JSON with held_items, pending_items, pending_reasons.
    --explanations: JSON list of IDs with a staged explanation file.
    --flags: JSON dict id -> flag names, or the flags.json shape
      {"flags": [{"question_key": ..., "flags": [...]}]}.
    --duplicates: JSON dict id -> {"retained": id, "reason": str},
      or a list of {"id", "retained", "reason"} dicts.
    --receipts: JSON with manifest_count, manifest_files, actual_files.
    --pinned-site-blob / --pinned-site-bytes: the stored run file's
      blob SHA and byte size. Exit 0 on PASS, 1 on FAIL.
    """
    parser = argparse.ArgumentParser(description="Check a staged ready-exams package.")
    parser.add_argument("--index", required=True)
    parser.add_argument("--site", required=True)
    parser.add_argument("--manifest", required=True)
    parser.add_argument("--explanations", required=True)
    parser.add_argument("--flags")
    parser.add_argument("--duplicates")
    parser.add_argument("--receipts")
    parser.add_argument("--pinned-site-blob")
    parser.add_argument("--pinned-site-bytes", type=int)
    args = parser.parse_args(argv)

    index_data = _load_json(args.index)
    index = {
        "exported": set(index_data.get("exported") or []),
        "held": set(index_data.get("held") or []),
        "incoming": index_data.get("incoming"),
    }
    with open(args.site, "rb") as fh:
        site_bytes = fh.read()
    site_data = json.loads(site_bytes.decode("utf-8"))
    manifest = _load_json(args.manifest)
    explanations = set(_load_json(args.explanations))
    flags = _flag_ids(_load_json(args.flags)) if args.flags else None
    duplicates = _load_json(args.duplicates) if args.duplicates else None
    receipts = _load_json(args.receipts) if args.receipts else None

    failures = check_package(
        index, _site_ids(site_data), manifest, explanations, flags,
        pinned_site_blob=args.pinned_site_blob,
        staged_site_blob=_blob_sha(site_bytes),
        pinned_site_bytes=args.pinned_site_bytes,
        staged_site_bytes=len(site_bytes),
        duplicates=duplicates, receipts=receipts,
    )
    shipped, hold, _, _ = flag_split(flags, index["exported"], index["held"])
    print("shipped flags: %d questions; hold-evidence flags: %d questions; "
          "removed duplicates: %d" % (len(shipped), len(hold), len(duplicates or {})))
    if failures:
        print("FAIL")
        for failure in failures:
            print("- %s" % failure)
        return 1
    print("PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
