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
import sys

from exact_id_join import applied_shipped_count, resolve_to_full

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
    evidence, and so is the bare name "held" (the pilot flags
    file records a removed duplicate with status "held"); every
    other name is a shipped flag. An ID carrying both kinds
    appears in both sets.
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
            if str(name).startswith(hold_prefix) or str(name) == "held":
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


def applied_shipped_numbers(researched_keys, manifest, site_ids, aliases=None,
                            exam=None):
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
    """
    decided, not_applied = researched_key_ids(researched_keys)
    manifest_keys = manifest.get("researched_keys") or {}
    if isinstance(manifest_keys, dict):
        not_applied = sorted(
            set(not_applied) | set(manifest_keys.get("not_applied_ids") or []))
    decided_full, quarantined = resolve_to_full(
        decided, aliases, set(site_ids), exam)
    not_applied_full, quarantined_na = resolve_to_full(
        not_applied, aliases, set(site_ids), exam)
    quarantined = sorted(set(quarantined) | set(quarantined_na))
    applied_ids = [qid for qid in decided_full
                   if qid not in set(not_applied_full)]
    computed, _ = applied_shipped_count(
        applied_ids, set(site_ids), aliases, exam)
    return computed, quarantined, len(decided_full), len(applied_ids)


def check_package(index, site_question_ids, manifest, explanation_ids,
                  flags=None, pinned_site_blob=None, staged_site_blob=None,
                  pinned_site_bytes=None, staged_site_bytes=None,
                  duplicates=None, receipts=None,
                  declared_site_sha256=None, staged_site_sha256=None,
                  declared_site_blob=None, researched_keys=None,
                  declared_applied_shipped=None, aliases=None, exam=None,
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

    # Empty input fails closed: a package with no questions at all
    # is not a pass.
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

    # Applied researched keys: declared applied_shipped must equal
    # the applied keys whose question is in the site file, resolved
    # by the exact ID join. A bare ID with no single explicit alias
    # is quarantined and fails.
    if researched_keys is not None or declared_applied_shipped is not None:
        computed, quarantined, _, _ = applied_shipped_numbers(
            researched_keys, manifest, site_set, aliases, exam)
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

    pending_raw = list(manifest.get("pending_items", []) or [])
    pending = []
    inline_reasons = {}
    for entry in pending_raw:
        if isinstance(entry, dict):
            qid = (entry.get("question_id") or entry.get("id")
                   or entry.get("question_key") or "")
            pending.append(qid)
            if entry.get("reason"):
                inline_reasons[qid] = entry["reason"]
        else:
            pending.append(entry)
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
        # A removed duplicate is not an index row, but a hold-evidence
        # flag on it is legitimate: it records why the duplicate was
        # removed (the pilot q076 "held" flag).
        hold_unknown = sorted(hold - indexed - dup_ids)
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


def _manifest_site_hashes(manifest):
    """Return (declared_sha256, declared_blob) from a manifest.

    The manifest declares its site file hashes under "site_file"
    as {"sha256": ..., "git_blob": ...}. The blob is also spelled
    "blob_sha" in some manifests (the pilot uses "blob_sha"); both
    spellings are accepted. A null or string site_file declares
    no hash. Missing hashes are a failure, not a skip: the
    declared hash is mandatory.
    """
    site_file = manifest.get("site_file") or {}
    if not isinstance(site_file, dict):
        return None, None
    blob = site_file.get("git_blob") or site_file.get("blob_sha")
    return site_file.get("sha256"), blob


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
    index = {
        "exported": set(index_data.get("exported") or []),
        "held": set(index_data.get("held") or []),
        "incoming": index_data.get("incoming"),
    }
    with open(args.site, "rb") as fh:
        site_bytes = fh.read()
    site_data = json.loads(site_bytes.decode("utf-8"))
    site_ids = _site_ids(site_data)
    manifest = _load_json(args.manifest)
    explanations = set(_load_json(args.explanations))
    flags = _flag_ids(_load_json(args.flags)) if args.flags else None
    duplicates = _load_json(args.duplicates) if args.duplicates else None
    receipts = _load_json(args.receipts) if args.receipts else None
    researched = _load_json(args.researched_keys) if args.researched_keys else None
    aliases = _load_json(args.aliases) if args.aliases else None

    staged_blob = _blob_sha(site_bytes)
    staged_sha256 = hashlib.sha256(site_bytes).hexdigest()
    declared_sha256, declared_blob = _manifest_site_hashes(manifest)
    declared_applied = _manifest_declared_applied(manifest)

    failures = []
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
        index, site_ids, manifest, explanations, flags,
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
    ))
    shipped, hold, _, _ = flag_split(
        flags, index["exported"], index["held"],
        _index_prefix(index["exported"] | index["held"]))
    computed_applied, quarantined = applied_shipped_numbers(
        researched, manifest, site_ids, aliases, args.exam)[:2]
    return {
        "exit_code": 1 if failures else 0,
        "failures": failures,
        "shipped_flag_count": len(shipped),
        "hold_evidence_flag_count": len(hold),
        "duplicate_count": len(duplicates or {}),
        "exported_count": len(index["exported"]),
        "held_count": len(index["held"]),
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
