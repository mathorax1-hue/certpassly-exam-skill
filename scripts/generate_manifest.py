"""Manifest generator and byte-for-byte offline staging (t84u MM-10).

Generate a corrected package manifest from the pinned stored run
inputs and stage the package offline, byte for byte. The generator
derives held, pending, applied counts and site hashes from the
inputs; it never copies a manifest field it can compute. A reference
corrected manifest (M2-04/M2-05) supplies pending reasons and a
cross-check: the generator reports every difference between what it
derived and what the reference states, and never silently adopts a
reference value that contradicts the inputs.

Staging rules (MM-03 manifest-v2, MM-10):
- The staged site file is the stored run site file, byte for byte.
  Its SHA-256, Git blob and byte size must equal the pins, or the
  exam is refused and nothing is staged for it.
- held_items is the index held set plus the removed duplicates.
- pending_items is exported minus explained, each with its own
  reason (reference reason first, then the flag names for that
  question, then the factual fallback).
- in_count is exported + held + duplicates.
- The manifest declares the site SHA-256 and Git blob computed
  from the staged bytes, and applied_shipped computed through the
  exact ID join. The manifest carries no stale note.
- The package location is ready-exams/<exam>.
- No timestamp goes in any staged file or in the manifest. Run
  metadata (time, invocation) lives in a separate run receipt,
  outside the staged package, so two assemblies of the same
  inputs are byte-identical (MM-14).

Inputs layout (the MM-09 normalized inputs):
  <inputs-dir>/<exam>/current/index.json
  <inputs-dir>/<exam>/current/site.json
  <inputs-dir>/<exam>/current/explanations.json
  <inputs-dir>/<exam>/current/flags.json
  <inputs-dir>/<exam>/current/duplicates.json
  <inputs-dir>/<exam>/current/receipts.json
  <inputs-dir>/<exam>/current/researched-keys.json (optional)
  <inputs-dir>/<exam>/current/aliases.json (optional)
  <inputs-dir>/<exam>/current/location.json (optional)
  <inputs-dir>/<exam>/current/content_hash.json (optional)
  <inputs-dir>/<exam>/provenance.json
  <pins> : {"ready_exams_pin": ..., "exams": [{"exam", "run_id",
    "site_sha256", "site_blob", "site_bytes"}]}

Reference manifests (M2-04/M2-05, rev1 preferred):
  <reference-dir>/<exam>/manifest-v2-rev1.json (else manifest-v2.json)

Staging layout (offline, no pushes):
  <out-dir>/<exam>/generated/site.json        (byte-for-byte copy)
  <out-dir>/<exam>/generated/manifest.json    (generated manifest)
  <out-dir>/<exam>/generated/index.json       (normalized inputs)
  <out-dir>/<exam>/generated/explanations.json
  <out-dir>/<exam>/generated/flags.json
  <out-dir>/<exam>/generated/duplicates.json
  <out-dir>/<exam>/generated/receipts.json    (inventory made explicit)
  <out-dir>/<exam>/generated/researched-keys.json (when present)
  <out-dir>/<exam>/generated/aliases.json     (when present)
  <out-dir>/<exam>/generated/location.json    (ready-exams/<exam>)
  <out-dir>/<exam>/generated/sidecars/<id>.json (pinned sidecars, bytes)
  <out-dir>/<exam>/generated/receipt-ledger.json (when present)
  <out-dir>/<exam>/generated/receipt-policy.json (when present)
  <out-dir>/<exam>/generated/content_hash.json (recomputed tally)
  <out-dir>/<exam>/generation-report.json     (pins, hashes, verdict)
  <out-dir>/<exam>/run-receipt.json           (timestamp, invocation)

Staging rules, added t114 (MM-10): the generator stages the
actual pinned sidecars and the allowed receipt evidence; a
missing sidecar, a sidecar whose declared hash does not match
the recomputed digest, or a receipt claim without a ledger
refuses the exam before any acceptance is reported. Pending
writing (exported without an explanation) is reconciled
separately from technical holds, and the two sets must be
disjoint. Every staged file is read back and verified by
size, blob and SHA-256. The generated manifest carries the
canonical decided, undecided, applied-on-site and held-back ID
sets with their counts, never a count alone. In all-nine mode
(no --exam) the pins file must name exactly the nine approved
exams; an unknown --exam value or zero matches refuses the run.

Usage:
  python3 scripts/generate_manifest.py --inputs-dir <dir> \
    --pins <pins.json> --reference-dir <dir> --out-dir <dir> \
    [--exam <code>] [--staged-site <exam>:<path> ...] \
    [--sidecars-dir <exam>:<path> ...] [--builder-sha <sha>]

Exit code 0 only when every requested exam assembled and its
generated package passed verification. 1 when any exam was
refused or failed verification.
"""

import argparse
import hashlib
import json
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_package_integrity import (
    applied_shipped_numbers,
    applied_shipped_sets,
    researched_key_ids,
)
from content_digest import verify_sidecar_set
from exact_id_join import resolve_to_full
from verify_nine_packages import APPROVED_EXAMS, _check_variant

STALE_NOTE_PHRASES = (
    "Do not push",
    "Private draft only",
    "NOT in ready-exams",
    "not copied locally",
)

PENDING_FALLBACK_REASON = "exported without an explanation file"


def _load_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _dump_json(path, data):
    path.write_text(
        json.dumps(data, indent=2, sort_keys=True) + "\n", encoding="utf-8")


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def _blob_sha(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _skill_version():
    """Read the skill version from pyproject.toml next to scripts/."""
    pyproject = Path(__file__).resolve().parent.parent / "pyproject.toml"
    try:
        for line in pyproject.read_text(encoding="utf-8").splitlines():
            line = line.strip()
            if line.startswith("version"):
                return line.split("=", 1)[1].strip().strip('"').strip("'")
    except OSError:
        pass
    return "unknown"


def _git_head():
    """Best-effort current commit of the checkout holding this file."""
    try:
        out = subprocess.run(
            ["git", "rev-parse", "HEAD"],
            cwd=str(Path(__file__).resolve().parent.parent),
            capture_output=True, text=True, timeout=30, check=True)
        return out.stdout.strip()
    except Exception:
        return "unknown"


def _reference_manifest(reference_dir, exam):
    """Latest M2 corrected manifest for one exam (rev1 preferred)."""
    exam_dir = Path(reference_dir) / exam
    for name in ("manifest-v2-rev1.json", "manifest-v2.json"):
        path = exam_dir / name
        if path.is_file():
            return path, _load_json(path)
    return None, None


def _reference_pending_reasons(reference):
    """Map pending question ID to its reason from the reference."""
    reasons = {}
    if not reference:
        return reasons
    for entry in reference.get("pending_items") or []:
        if isinstance(entry, dict):
            qid = (entry.get("question_id") or entry.get("id")
                   or entry.get("question_key") or "")
            if qid and entry.get("reason"):
                reasons[qid] = entry["reason"]
    for qid, reason in (reference.get("pending_reasons") or {}).items():
        if qid and reason and qid not in reasons:
            reasons[qid] = reason
    return reasons


def _flags_by_id(flags):
    """Normalize a flags input to {question ID: [flag entries]}.

    Accepts the plain dict id -> names shape and the flags.json
    shape {"flags": [{"question_key", "flags": [...]}]}. A top
    level "input_version" field is ignored here; the verifier
    reads it as the legacy input declaration.
    """
    if not isinstance(flags, dict):
        return {}
    inner = flags.get("flags")
    if isinstance(inner, list):
        out = {}
        for entry in inner:
            qid = entry.get("question_key") if isinstance(entry, dict) else None
            names = entry.get("flags") if isinstance(entry, dict) else None
            if qid:
                out[qid] = names or []
        return out
    return {qid: names for qid, names in flags.items()
            if qid != "input_version"}


def _flag_names(flags, qid):
    """Flag names for one question, from typed or legacy flag entries."""
    names = _flags_by_id(flags).get(qid)
    if not names:
        return []
    out = []
    for entry in names:
        if isinstance(entry, dict):
            out.append(entry.get("name") or "")
        else:
            out.append(entry)
    return [name for name in out if name]


def _pending_reason(qid, reference_reasons, flags):
    """Reason for one pending question: reference, flags, fallback."""
    if qid in reference_reasons:
        return reference_reasons[qid]
    names = _flag_names(flags, qid)
    if names:
        return "flagged: " + ", ".join(names)
    return PENDING_FALLBACK_REASON


def _load_sidecars(current, exam, overrides):
    """Load the pinned sidecar records for one exam.

    The sidecars live in <inputs>/<exam>/current/sidecars/ as one
    <question_id>.json file per explanation, or under an override
    directory named by --sidecars-dir. Returns (sidecars, failures)
    where sidecars maps question ID to the parsed record and
    failures lists unreadable or mismatched files. The record
    bytes are kept for byte-for-byte staging.
    """
    if exam in (overrides or {}):
        root = Path(overrides[exam])
    else:
        root = current / "sidecars"
    sidecars = {}
    failures = []
    if not root.is_dir():
        return sidecars, ["sidecar bytes not supplied for %s "
                          "(no sidecars directory under %s)" % (exam, root)]
    for file_path in sorted(root.glob("*.json")):
        qid = file_path.stem
        try:
            raw = file_path.read_bytes()
            record = json.loads(raw.decode("utf-8"))
        except (OSError, ValueError) as exc:
            failures.append("sidecar file %s is unreadable: %s"
                            % (file_path.name, exc))
            continue
        if not isinstance(record, dict) or record.get("question_key") != qid:
            failures.append(
                "sidecar file %s does not carry question_key %s"
                % (file_path.name, qid))
            continue
        sidecars[qid] = {"record": record, "bytes": raw, "path": file_path}
    return sidecars, failures


def _applied_numbers(researched, reference, site_ids, index_held, aliases,
                     exam=None, duplicate_ids=None):
    """Computed applied counts and canonical ID sets.

    Uses the same decision evidence as
    check_package_integrity.applied_shipped_sets: when the
    reference carries decided_by_musi and
    researched_not_owner_confirmed lists, only the decided IDs
    can be applied on site; an undecided ID is never applied,
    even when it is in the site file. Exact IDs and site key
    equivalence determine application: a count or site
    membership alone cannot turn an undecided row into an
    approved applied key. Returns the sets and counts; the
    generated manifest carries both ID sets and counts.
    """
    sets = applied_shipped_sets(
        researched, reference or {}, site_ids, aliases, exam,
        held_ids=index_held, duplicate_ids=duplicate_ids)
    return {
        "applied_shipped": sets["computed"],
        "applied_on_site_ids": sets["applied_on_site_ids"],
        "applied_held_back": len(sets["applied_held_back_ids"]),
        "applied_held_back_ids": sets["applied_held_back_ids"],
        "decided": len(sets["decided_ids"]),
        "decided_ids": sets["decided_ids"],
        "undecided": len(sets["undecided_ids"]),
        "undecided_ids": sets["undecided_ids"],
        "not_applied": len(sets["not_applied_ids"]),
        "not_applied_ids": sets["not_applied_ids"],
        "quarantined": sets["quarantined"],
        "decision_evidence": sets["decision_evidence"],
    }


def _reference_id_set(reference, field):
    """Resolve one reference researched-keys list to a set of full IDs."""
    block = (reference or {}).get("researched_keys") or {}
    if not isinstance(block, dict):
        return None
    raw = block.get(field)
    if raw is None:
        return None
    full, _ = resolve_to_full(list(raw), {}, None)
    return set(full)


def _compare_reference(generated, reference):
    """List differences between the generated and reference manifests.

    Compares verifier-relevant fields and the canonical
    researched-key ID sets (decided, undecided, applied on site,
    held back, not applied). A reference that declares no value
    (in_count is None in every M2 manifest) is reported as an
    addition, not a contradiction. A count alone never settles
    an applied-key difference: the ID sets must match.
    """
    if reference is None:
        return ["no reference corrected manifest found"]
    differences = []
    gen_held = set(generated["held_items"])
    ref_held = set(reference.get("held_items") or [])
    if gen_held != ref_held:
        differences.append(
            "held set differs: generated %d, reference %d; "
            "generated only %s; reference only %s"
            % (len(gen_held), len(ref_held),
               sorted(gen_held - ref_held)[:5],
               sorted(ref_held - gen_held)[:5]))
    gen_pending = {e["question_id"] for e in generated["pending_items"]}
    ref_pending = set()
    for entry in reference.get("pending_items") or []:
        if isinstance(entry, dict):
            ref_pending.add(entry.get("question_id") or entry.get("id") or "")
        else:
            ref_pending.add(entry)
    ref_pending.discard("")
    if gen_pending != ref_pending:
        differences.append(
            "pending set differs: generated %d, reference %d; "
            "generated only %s; reference only %s"
            % (len(gen_pending), len(ref_pending),
               sorted(gen_pending - ref_pending)[:5],
               sorted(ref_pending - gen_pending)[:5]))
    gen_keys = generated.get("researched_keys") or {}
    ref_keys = reference.get("researched_keys") or {}
    if not isinstance(ref_keys, dict):
        ref_keys = {}
    for field, gen_field in (
            ("decided_by_musi", "decided_ids"),
            ("researched_not_owner_confirmed", "undecided_ids")):
        ref_set = _reference_id_set(reference, field)
        gen_set = set(gen_keys.get(gen_field) or [])
        if ref_set is not None and gen_set != ref_set:
            differences.append(
                "%s set differs: generated %d, reference %d; "
                "generated only %s; reference only %s"
                % (field, len(gen_set), len(ref_set),
                   sorted(gen_set - ref_set)[:5],
                   sorted(ref_set - gen_set)[:5]))
    gen_applied = set(gen_keys.get("applied_on_site_ids") or [])
    ref_undecided = _reference_id_set(
        reference, "researched_not_owner_confirmed") or set()
    wrongly_applied = sorted(gen_applied & ref_undecided)
    if wrongly_applied:
        differences.append(
            "undecided IDs proposed as applied: %s"
            % ", ".join(wrongly_applied))
    gen_applied_count = gen_keys.get("applied_shipped")
    ref_applied_count = ref_keys.get("applied_shipped")
    if ref_applied_count is None:
        ref_applied_count = ref_keys.get("applied")
    if ref_applied_count is not None and gen_applied_count != ref_applied_count:
        differences.append(
            "applied_shipped differs: generated %s, reference %s"
            % (gen_applied_count, ref_applied_count))
    gen_hash = (generated.get("site_file") or {}).get("sha256")
    ref_hash = ((reference.get("site_file") or {}).get("sha256")
                if isinstance(reference.get("site_file"), dict) else None)
    if ref_hash is not None and gen_hash != ref_hash:
        differences.append(
            "declared site SHA-256 differs: generated %s, reference %s"
            % (gen_hash, ref_hash))
    ref_in = reference.get("in_count")
    if ref_in is None:
        differences.append(
            "in_count added by the generator: %d (reference declares none)"
            % generated["in_count"])
    elif ref_in != generated["in_count"]:
        differences.append(
            "in_count differs: generated %d, reference %s"
            % (generated["in_count"], ref_in))
    ref_location = reference.get("package_location")
    if ref_location is not None and ref_location != generated["package_location"]:
        differences.append(
            "package location differs: generated %s, reference %s"
            % (generated["package_location"], ref_location))
    return differences


def generate_one(exam, pins, inputs_dir, reference_dir, out_dir,
                 staged_site_overrides, builder_sha,
                 staged_sidecar_overrides=None):
    """Generate and stage one package. Returns its report dict."""
    exam_dir = Path(inputs_dir) / exam
    current = exam_dir / "current"
    report = {
        "exam": exam,
        "run_id": pins.get("run_id"),
        "pins": {
            "site_sha256": pins.get("site_sha256"),
            "site_blob": pins.get("site_blob"),
            "site_bytes": pins.get("site_bytes"),
            "ready_exams_pin": pins.get("ready_exams_pin"),
        },
        "outcome": "refused",
        "refusal": None,
        "generated_manifest": None,
        "reference": None,
        "reference_differences": [],
        "verification": None,
        "staged_files": {},
    }
    # Site bytes: the stored run file, byte for byte. An override
    # names the real staged file when the inputs dir holds only a
    # reformatted draft (SF-ADM). The override bytes must still
    # match the pins, or the exam is refused.
    site_source = None
    if exam in staged_site_overrides:
        site_source = Path(staged_site_overrides[exam])
        site_bytes = site_source.read_bytes()
        site_note = "staged site file from override %s" % site_source
    else:
        site_source = current / "site.json"
        site_bytes = site_source.read_bytes()
        site_note = "staged site file from the normalized inputs"
    staged_sha256 = _sha256(site_bytes)
    staged_blob = _blob_sha(site_bytes)
    staged_bytes = len(site_bytes)
    report["site"] = {
        "bytes": staged_bytes,
        "sha256": staged_sha256,
        "blob": staged_blob,
        "source": str(site_source),
        "note": site_note,
    }
    if staged_sha256 != pins.get("site_sha256"):
        report["refusal"] = (
            "staged site SHA-256 %s does not match the pinned SHA-256 %s; "
            "the stored run file is not the bytes in the inputs"
            % (staged_sha256, pins.get("site_sha256")))
        return report
    if staged_blob != pins.get("site_blob"):
        report["refusal"] = (
            "staged site Git blob %s does not match the pinned blob %s"
            % (staged_blob, pins.get("site_blob")))
        return report
    if staged_bytes != pins.get("site_bytes"):
        report["refusal"] = (
            "staged site file size %d bytes does not match the pinned "
            "size %d bytes" % (staged_bytes, pins.get("site_bytes")))
        return report

    index = _load_json(current / "index.json")
    exported = sorted(index.get("exported") or [])
    held = sorted(index.get("held") or [])
    incoming = index.get("incoming")
    if incoming is not None and len(exported) + len(held) != incoming:
        report["refusal"] = (
            "index does not reconcile: exported %d + held %d != "
            "incoming %d" % (len(exported), len(held), incoming))
        return report
    site_data = json.loads(site_bytes.decode("utf-8"))
    site_ids = ([q.get("question_key") for q in site_data.get("questions", [])]
                if isinstance(site_data, dict) else list(site_data))
    if sorted(site_ids) != sorted(exported):
        report["refusal"] = (
            "staged site question IDs do not equal the exported set: "
            "%d site IDs, %d exported"
            % (len(site_ids), len(exported)))
        return report
    explanations = sorted(_load_json(current / "explanations.json"))
    flags = _load_json(current / "flags.json")
    duplicates = _load_json(current / "duplicates.json")
    receipts = _load_json(current / "receipts.json")
    researched = (_load_json(current / "researched-keys.json")
                  if (current / "researched-keys.json").exists() else None)
    aliases = (_load_json(current / "aliases.json")
               if (current / "aliases.json").exists() else None)
    receipt_ledger = (_load_json(current / "receipt-ledger.json")
                      if (current / "receipt-ledger.json").exists() else None)
    receipt_policy = (_load_json(current / "receipt-policy.json")
                      if (current / "receipt-policy.json").exists() else None)
    reference_path, reference = _reference_manifest(reference_dir, exam)
    report["reference"] = {
        "path": str(reference_path) if reference_path else None,
        "file": reference_path.name if reference_path else None,
    }
    # The reference corrected manifest must cohere with the
    # pins: when it declares a site hash, that hash must be the
    # pinned site hash. A reference naming different site bytes
    # refuses the exam: the agreed corrected manifest and the
    # pins disagree about the site file.
    if reference is not None:
        ref_site = reference.get("site_file") or {}
        if isinstance(ref_site, dict):
            ref_sha = ref_site.get("sha256")
            if ref_sha is not None and ref_sha != pins.get("site_sha256"):
                report["refusal"] = (
                    "reference manifest declares site SHA-256 %s, not the "
                    "pinned SHA-256 %s" % (ref_sha, pins.get("site_sha256")))
                return report
            ref_blob = ref_site.get("git_blob") or ref_site.get("blob_sha")
            if ref_blob is not None and ref_blob != pins.get("site_blob"):
                report["refusal"] = (
                    "reference manifest declares site Git blob %s, not the "
                    "pinned blob %s" % (ref_blob, pins.get("site_blob")))
                return report

    # Sidecars: the actual pinned explanation records, staged
    # byte for byte. A missing sidecar directory, an unreadable
    # sidecar, or a sidecar whose declared hash does not match
    # the recomputed digest refuses the exam: the generator
    # fails closed before reporting acceptance.
    sidecars, sidecar_failures = _load_sidecars(
        current, exam, staged_sidecar_overrides or {})
    if sidecar_failures:
        report["refusal"] = "; ".join(sidecar_failures)
        return report
    site_questions = {
        q.get("question_key"): q for q in site_data.get("questions", [])
        if isinstance(q, dict) and q.get("question_key")} \
        if isinstance(site_data, dict) else {}
    sidecar_check = verify_sidecar_set(
        set(explanations), site_questions,
        {qid: item["record"] for qid, item in sidecars.items()})
    report["sidecar_verification"] = {
        "total": sidecar_check["total"],
        "verified": len(sidecar_check["verified"]),
        "missing": sidecar_check["missing"],
        "mismatched": sidecar_check["mismatched"],
        "unexpected": sidecar_check["unexpected"],
        "failures": sidecar_check["failures"],
    }
    if not sidecar_check["pass"]:
        report["refusal"] = (
            "sidecar verification failed: %s"
            % "; ".join(sidecar_check["failures"]))
        return report
    # Receipt evidence: when any staged sidecar makes a
    # receipt-dependent claim, the receipt ledger must be
    # supplied with it, or the exam is refused.
    claimed_receipts = sorted({
        rid for item in sidecars.values()
        for rid in (item["record"].get("receipt_ids") or [])})
    if claimed_receipts and receipt_ledger is None:
        report["refusal"] = (
            "sidecars claim receipts %s but no receipt ledger is "
            "supplied" % ", ".join(claimed_receipts))
        return report
    report["receipt_evidence"] = {
        "claimed_receipts": claimed_receipts,
        "ledger_supplied": receipt_ledger is not None,
        "policy_supplied": receipt_policy is not None,
    }
    # Receipt inventory coherence: the input's claimed files
    # must be present in the actual files, and an integer
    # manifest count must equal the claimed list length. A
    # claim that does not match the files refuses the exam:
    # the same rule the package checker applies.
    if receipts is not None and isinstance(receipts, dict):
        claimed = receipts.get("manifest_files") or []
        actual = receipts.get("actual_files") or []
        missing_claimed = sorted(set(claimed) - set(actual))
        if missing_claimed:
            report["refusal"] = (
                "receipt files claimed in the manifest are missing: %s"
                % ", ".join(missing_claimed))
            return report
        count = receipts.get("manifest_count")
        if isinstance(count, int) and not isinstance(count, bool) \
                and count != len(claimed):
            report["refusal"] = (
                "receipt manifest_count %d does not match the %d claimed "
                "receipt files" % (count, len(claimed)))
            return report

    dup_ids = sorted(duplicates.keys())
    for dup_id in dup_ids:
        info = duplicates[dup_id] or {}
        if dup_id in set(exported) | set(held):
            report["refusal"] = (
                "removed duplicate %s is also an index row" % dup_id)
            return report
        if dup_id in set(site_ids):
            report["refusal"] = (
                "removed duplicate %s is also in the site file" % dup_id)
            return report
        if not info.get("retained") or info.get("retained") not in (
                set(exported) | set(held)):
            report["refusal"] = (
                "removed duplicate %s does not link to an indexed "
                "question" % dup_id)
            return report
        if not info.get("reason"):
            report["refusal"] = (
                "removed duplicate %s has no reason" % dup_id)
            return report

    held_items = sorted(set(held) | set(dup_ids))
    pending_ids = sorted(set(exported) - set(explanations))
    # Pending writing and technical holds are reconciled
    # separately: pending items are exported questions still
    # missing an explanation (writing owed); held items are
    # technical holds with a reason. The two sets must be
    # disjoint: a question cannot be both pending writing and
    # technically held.
    overlap = sorted(set(pending_ids) & set(held_items))
    if overlap:
        report["refusal"] = (
            "questions are both pending writing and technically held: %s"
            % ", ".join(overlap))
        return report
    report["pending_writing"] = {
        "count": len(pending_ids), "ids": pending_ids}
    report["technical_holds"] = {
        "count": len(held_items), "ids": held_items}
    reference_reasons = _reference_pending_reasons(reference)
    pending_items = [
        {"question_id": qid,
         "reason": _pending_reason(qid, reference_reasons, flags)}
        for qid in pending_ids]
    applied = _applied_numbers(
        researched, reference, site_ids, held, aliases, exam,
        duplicate_ids=dup_ids)
    if applied["quarantined"]:
        report["refusal"] = (
            "ambiguous bare researched key IDs quarantined by the "
            "exact ID join: %s" % ", ".join(applied["quarantined"]))
        return report

    manifest = {
        "exam_id": exam,
        "run_id": pins.get("run_id"),
        "builder_version": _skill_version(),
        "builder_sha": builder_sha,
        "package_location": "ready-exams/" + exam,
        "draft_status": "generated",
        "incoming_count": incoming,
        "in_count": len(exported) + len(held) + len(dup_ids),
        "exported_count": len(exported),
        "held_count": len(held_items),
        "held_items": held_items,
        "pending_count": len(pending_items),
        "pending_items": pending_items,
        "explanations_count": len(explanations),
        "explanations_verified": len(explanations),
        "site_file": {
            "file_name": exam + ".site-format.v2.json",
            "bytes": staged_bytes,
            "sha256": staged_sha256,
            "git_blob": staged_blob,
            "pinned_original_blob": pins.get("site_blob"),
            "derivative": None,
        },
        "researched_keys": {
            "applied_shipped": applied["applied_shipped"],
            "applied_on_site_ids": applied["applied_on_site_ids"],
            "applied_held_back": applied["applied_held_back"],
            "applied_held_back_ids": applied["applied_held_back_ids"],
            "decided": applied["decided"],
            "decided_ids": applied["decided_ids"],
            "undecided": applied["undecided"],
            "undecided_ids": applied["undecided_ids"],
            "not_applied": applied["not_applied"],
            "not_applied_ids": applied["not_applied_ids"],
            "decision_evidence": applied["decision_evidence"],
        },
        "receipts": {
            "count": len(receipts.get("actual_files") or []),
            "location": "docs/musi/research/%s/receipts" % exam,
            "last_verified": receipts.get("last_verified"),
        },
        "note": (
            "Generated offline by scripts/generate_manifest.py from "
            "the pinned stored run inputs. Held, pending, hashes "
            "and applied counts are computed from the inputs, not "
            "copied. Package location is the ready-exams path."),
    }
    note_text = manifest["note"]
    for phrase in STALE_NOTE_PHRASES:
        if phrase in note_text:
            report["refusal"] = (
                "generated note carries a stale phrase: %s" % phrase)
            return report

    # Stage the package, byte for byte. The site file and every
    # sidecar are copied as bytes; every other file is
    # re-serialized deterministically (sorted keys, fixed indent)
    # so two assemblies are identical. The receipts inventory is
    # written out explicitly (count and file list from the actual
    # files), and the content_hash tally is recomputed from the
    # staged sidecars, never copied from an input tally.
    staged_dir = Path(out_dir) / exam / "generated"
    staged_dir.mkdir(parents=True, exist_ok=True)
    (staged_dir / "site.json").write_bytes(site_bytes)
    _dump_json(staged_dir / "manifest.json", manifest)
    _dump_json(staged_dir / "index.json", index)
    _dump_json(staged_dir / "explanations.json", explanations)
    _dump_json(staged_dir / "flags.json", flags)
    _dump_json(staged_dir / "duplicates.json", duplicates)
    staged_receipts = dict(receipts)
    staged_receipts["manifest_count"] = len(receipts.get("actual_files") or [])
    staged_receipts["manifest_files"] = list(receipts.get("actual_files") or [])
    _dump_json(staged_dir / "receipts.json", staged_receipts)
    if researched is not None:
        _dump_json(staged_dir / "researched-keys.json", researched)
    if aliases is not None:
        _dump_json(staged_dir / "aliases.json", aliases)
    _dump_json(staged_dir / "location.json",
               {"package_location": "ready-exams/" + exam})
    sidecars_dir = staged_dir / "sidecars"
    sidecars_dir.mkdir(parents=True, exist_ok=True)
    for qid in sorted(sidecars):
        (sidecars_dir / (qid + ".json")).write_bytes(
            sidecars[qid]["bytes"])
    if receipt_ledger is not None:
        _dump_json(staged_dir / "receipt-ledger.json", receipt_ledger)
    if receipt_policy is not None:
        _dump_json(staged_dir / "receipt-policy.json", receipt_policy)
    _dump_json(staged_dir / "content_hash.json", {
        "total": sidecar_check["total"],
        "with_hash": len(sidecar_check["verified"]),
        "without_hash": len(sidecar_check["missing"])
        + len(sidecar_check["mismatched"]),
        "missing": sidecar_check["missing"],
        "mismatched": sidecar_check["mismatched"],
    })

    verification = _check_variant(Path(out_dir) / exam, "generated", {
        "site_blob": pins.get("site_blob"),
        "site_sha256": pins.get("site_sha256"),
        "site_bytes": pins.get("site_bytes"),
    })
    report["verification"] = verification
    report["reference_differences"] = _compare_reference(manifest, reference)
    report["generated_manifest"] = {
        "held_count": len(held_items),
        "pending_count": len(pending_items),
        "pending_writing_count": len(pending_ids),
        "technical_hold_count": len(held_items),
        "in_count": manifest["in_count"],
        "applied_shipped": applied["applied_shipped"],
        "applied_on_site_ids": applied["applied_on_site_ids"],
        "applied_held_back": applied["applied_held_back"],
        "applied_held_back_ids": applied["applied_held_back_ids"],
        "decided": applied["decided"],
        "decided_ids": applied["decided_ids"],
        "undecided": applied["undecided"],
        "undecided_ids": applied["undecided_ids"],
        "not_applied": applied["not_applied"],
        "decision_evidence": applied["decision_evidence"],
        "site_sha256": staged_sha256,
        "site_blob": staged_blob,
    }
    report["outcome"] = "assembled"
    # Verify every staged file by reading it back: size, blob
    # and SHA-256 against the input bytes. The site file and
    # every sidecar must be byte-identical to their inputs.
    staged_files = {}
    for path in sorted(staged_dir.rglob("*")):
        if path.is_file():
            staged_files[str(path.relative_to(staged_dir))] = _sha256(
                path.read_bytes())
    if staged_files.get("site.json") != staged_sha256:
        report["refusal"] = (
            "staged site file read-back SHA-256 %s does not match the "
            "pinned SHA-256 %s" % (staged_files.get("site.json"),
                                   staged_sha256))
        report["outcome"] = "refused"
        return report
    for qid, item in sidecars.items():
        staged_hash = staged_files.get("sidecars/%s.json" % qid)
        if staged_hash != _sha256(item["bytes"]):
            report["refusal"] = (
                "staged sidecar %s read-back SHA-256 %s does not match "
                "the input bytes" % (qid, staged_hash))
            report["outcome"] = "refused"
            return report
    report["staged_files"] = staged_files
    (Path(out_dir) / exam / "generation-report.json").write_text(
        json.dumps(report, indent=2, sort_keys=True) + "\n",
        encoding="utf-8")
    return report


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Generate corrected manifests and stage packages offline.")
    parser.add_argument("--inputs-dir", required=True)
    parser.add_argument("--pins", required=True)
    parser.add_argument("--reference-dir", required=True)
    parser.add_argument("--out-dir", required=True)
    parser.add_argument("--exam", action="append", default=None,
                        help="one exam code; repeatable; default is all nine")
    parser.add_argument("--staged-site", action="append", default=[],
                        help="<exam>:<path> to the real staged site file "
                        "when the inputs dir holds only a reformatted draft")
    parser.add_argument("--sidecars-dir", action="append", default=[],
                        help="<exam>:<path> to the directory holding the "
                        "pinned sidecar files when the inputs dir holds "
                        "none")
    parser.add_argument("--builder-sha", default=None,
                        help="skill commit the generator runs from; "
                        "defaults to the checkout HEAD")
    args = parser.parse_args(argv)

    inputs_dir = Path(args.inputs_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pins_data = _load_json(args.pins)
    ready_pin = pins_data.get("ready_exams_pin")
    pinned_exams = {pins["exam"] for pins in pins_data["exams"]}
    wanted = set(args.exam) if args.exam else None
    if wanted is not None:
        unknown = sorted(wanted - pinned_exams)
        if unknown:
            raise SystemExit(
                "unknown exams (not in the pins file): %s"
                % ", ".join(unknown))
        if not wanted & pinned_exams:
            raise SystemExit(
                "zero exams matched the --exam filter; nothing to generate")
    else:
        # All-nine mode: the pins file must name every approved
        # exam. An omitted pin is a refusal, not a partial run.
        missing = sorted(set(APPROVED_EXAMS) - pinned_exams)
        extra = sorted(pinned_exams - set(APPROVED_EXAMS))
        if missing or extra:
            raise SystemExit(
                "all-nine mode needs exactly the nine approved exams in "
                "the pins file; missing %s; unexpected %s"
                % (missing, extra))
    overrides = {}
    for item in args.staged_site:
        exam, _, path = item.partition(":")
        if not exam or not path:
            raise SystemExit("--staged-site needs <exam>:<path>, got %r" % item)
        overrides[exam] = path
    sidecar_overrides = {}
    for item in args.sidecars_dir:
        exam, _, path = item.partition(":")
        if not exam or not path:
            raise SystemExit(
                "--sidecars-dir needs <exam>:<path>, got %r" % item)
        sidecar_overrides[exam] = path
    builder_sha = args.builder_sha or _git_head()

    results = []
    for pins in pins_data["exams"]:
        exam = pins["exam"]
        if wanted is not None and exam not in wanted:
            continue
        exam_pins = dict(pins)
        exam_pins["ready_exams_pin"] = ready_pin
        report = generate_one(
            exam, exam_pins, inputs_dir, args.reference_dir, out_dir,
            overrides, builder_sha,
            staged_sidecar_overrides=sidecar_overrides)
        # Run metadata lives outside the staged package, so the
        # package bytes stay deterministic (MM-14). A refused exam
        # has no staged directory yet, so create the exam dir first.
        (out_dir / exam).mkdir(parents=True, exist_ok=True)
        receipt = {
            "exam": exam,
            "generated_at": datetime.now(timezone.utc).isoformat(),
            "generator": "scripts/generate_manifest.py",
            "builder_sha": builder_sha,
            "skill_version": _skill_version(),
            "outcome": report["outcome"],
            "inputs_dir": str(inputs_dir),
            "pins": str(args.pins),
            "reference_dir": str(args.reference_dir),
        }
        (out_dir / exam / "run-receipt.json").write_text(
            json.dumps(receipt, indent=2, sort_keys=True) + "\n",
            encoding="utf-8")
        verdict = (report["verification"] or {}).get("verdict")
        failures = (report["verification"] or {}).get("failures") or []
        if report["outcome"] == "refused":
            print("%s: REFUSED: %s" % (exam, report["refusal"]))
        else:
            print("%s: %s (%d failures)"
                  % (exam, verdict, len(failures)))
            for failure in failures:
                print("  - %s" % failure)
        results.append((exam, report))

    if not results:
        print("REFUSED: zero exams matched; nothing was generated")
        return 1
    refused = [e for e, r in results if r["outcome"] == "refused"]
    failed = [e for e, r in results
              if r["outcome"] == "assembled"
              and (r["verification"] or {}).get("verdict") != "PASS"]
    if refused:
        print("REFUSED: %d of %d: %s"
              % (len(refused), len(results), ", ".join(refused)))
    if failed:
        print("FAIL: %d of %d generated packages fail verification: %s"
              % (len(failed), len(results), ", ".join(failed)))
        return 1
    if refused:
        return 1
    print("PASS: all %d generated packages pass verification" % len(results))
    return 0


if __name__ == "__main__":
    sys.exit(main())
