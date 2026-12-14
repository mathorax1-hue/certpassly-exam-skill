"""Nine-package driver (t84u MM-09, hardened t114).

Run the fail-closed package verifier against all nine Track B
packages from pinned stored files and write one JSON report per
package. The driver reads exam codes, run ids and pinned site
hashes from a pins file; nothing about a package is hardcoded
here except the approved nine exam codes. Each package is
checked twice: once with its current manifest and once with its
corrected manifest, using the same normalized inputs for
everything else.

Inputs layout (built by the assembler, not by this driver):

  <inputs-dir>/<exam>/current/index.json
  <inputs-dir>/<exam>/current/site.json
  <inputs-dir>/<exam>/current/manifest.json
  <inputs-dir>/<exam>/current/explanations.json
  <inputs-dir>/<exam>/current/flags.json
  <inputs-dir>/<exam>/current/duplicates.json
  <inputs-dir>/<exam>/current/receipts.json
  <inputs-dir>/<exam>/current/researched-keys.json (optional)
  <inputs-dir>/<exam>/current/aliases.json (optional)
  <inputs-dir>/<exam>/current/location.json (optional)
  <inputs-dir>/<exam>/current/content_hash.json (optional tally)
  <inputs-dir>/<exam>/current/sidecars/<question_id>.json
  <inputs-dir>/<exam>/current/receipt-ledger.json (optional)
  <inputs-dir>/<exam>/current/receipt-policy.json (optional)
  <inputs-dir>/<exam>/current/import-evidence.json (optional)
  <inputs-dir>/<exam>/corrected/ (same shapes)

The driver checks each variant with run_cli from
check_package_integrity (the same code path as the command line
probe) and adds driver-level checks the CLI does not own:
package location, stale manifest notes, the content_hash proof,
the receipt freshness and provenance gate, and the machine
computed checklist gates (MM-11 driver part).

Content hash (t114, ChatGPT section 10, Codex section 8, Dot
section 5): the driver NEVER trusts content_hash.json counts.
It reads the sidecar bytes from the pinned inputs by exact
question ID and recomputes the versioned per-type digest with
scripts/content_digest.py (v1 stem plus choices, v2 stem plus
canonical interaction JSON for non-choice questions, explicit
legacy recipes for the six repaired CISM items and NSE4), then
compares each recomputed digest with the hash the sidecar
declares. A tally file that disagrees with the recomputed
per-ID results is a forged tally and fails. Missing sidecar
bytes fail: no sidecar directory means the content_hash check
fails, it is never skipped or passed by default.

Receipt evidence (t114, Codex section 9, Dot section 10): the
gate requires, for every receipt-dependent claim (a sidecar
listing receipt_ids), a ledger row with a resolved claim
binding (the row names the claiming question), a verified
official source (official_url on an approved host from the
receipt policy), a recorded check time within the approved
freshness window (default 90 days), and a passage hash that
matches the recomputed SHA-256 of the normalized quoted
passage. A row with supports_claim false, verbatim_present
false, or disposition other than verified fails. Missing or
stale records fail readiness. A zero receipt inventory is
accepted only when the approved policy explicitly permits zero
AND there are no receipt-dependent claims.

Empty pins (t114, Dot section 5): an exam with no questions,
no index rows and no explanations fails; a pins file naming
zero exams fails. A pins file must name exactly the nine
approved exams, each once.

Exit code: 0 only when all nine CURRENT and all nine CORRECTED
variants pass; 1 otherwise. The per-variant verdicts stay
separate in the report; the corrected variants are no longer
informational only.

Usage:
  python3 scripts/verify_nine_packages.py \
    --inputs-dir <dir> --pins <pins.json> --out-dir <dir>
"""

import argparse
import hashlib
import json
import sys
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_package_integrity import run_cli
from content_digest import read_sidecar_dir, verify_sidecar_set

STALE_NOTE_PHRASES = (
    "Do not push",
    "Private draft only",
    "NOT in ready-exams",
    "not copied locally",
)

APPROVED_EXAMS = (
    "2V0-21.23",
    "CISM",
    "CISSP",
    "NSE4_FGT_AD-7.6",
    "SAA-C03",
    "SC-900",
    "SF-SALESFORCE-ADM-211-AHRH-GG",
    "SF-SALESFORCE-ADV-ADMIN-1PFPQXA",
    "SF-SALESFORCE-SALES-CLOUD-QGIYYNC",
)

DEFAULT_FRESHNESS_DAYS = 90


def _load_json(path):
    with open(path, "r", encoding="utf-8") as fh:
        return json.load(fh)


def _sha256_file(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def _input_digests(variant_dir):
    """SHA-256 of every file under the variant dir, by relative path."""
    out = {}
    for path in sorted(Path(variant_dir).rglob("*")):
        if path.is_file():
            out[str(path.relative_to(variant_dir))] = _sha256_file(path)
    return out


def _variant_argv(variant_dir, exam=None):
    """Build the CLI argv for one variant input directory."""
    argv = []
    if exam is not None:
        argv += ["--exam", exam]
    for name in ("index", "site", "manifest", "explanations"):
        argv += ["--" + name, str(variant_dir / (name + ".json"))]
    for name, flag in (("flags", "--flags"),
                       ("duplicates", "--duplicates"),
                       ("receipts", "--receipts"),
                       ("researched-keys", "--researched-keys"),
                       ("aliases", "--aliases")):
        path = variant_dir / (name + ".json")
        if path.exists():
            argv += [flag, str(path)]
    return argv


def _normalize_passage(text):
    """Collapse runs of whitespace to one space and strip."""
    return " ".join(str(text).split())


def _parse_time(value):
    """Parse an ISO datetime; return an aware datetime or None."""
    if not isinstance(value, str) or not value:
        return None
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError:
        return None
    if parsed.tzinfo is None:
        parsed = parsed.replace(tzinfo=timezone.utc)
    return parsed


def check_receipt_evidence(variant_dir, sidecars, expected_ids, now=None):
    """Receipt freshness and provenance gate for one variant.

    variant_dir: the variant input directory (receipts.json,
      receipt-ledger.json and receipt-policy.json live here).
    sidecars: {question ID: sidecar record}; a sidecar listing
      receipt_ids makes a receipt-dependent claim.
    expected_ids: the explained question IDs.
    now: the check time (aware datetime); defaults to now UTC.
    Returns a dict with pass (bool), failures (list), claims
    (receipt ID -> question IDs), verified_rows and a note.
    A zero receipt inventory is accepted only when the approved
    policy explicitly permits zero AND there are no
    receipt-dependent claims.
    """
    now = now or datetime.now(timezone.utc)
    failures = []
    policy = {}
    policy_path = Path(variant_dir) / "receipt-policy.json"
    if policy_path.exists():
        try:
            policy = _load_json(policy_path)
        except (OSError, ValueError) as exc:
            failures.append("receipt policy file is unreadable: %s" % exc)
    freshness_days = policy.get("freshness_days", DEFAULT_FRESHNESS_DAYS)
    if not isinstance(freshness_days, int) or freshness_days < 0:
        failures.append(
            "receipt policy freshness_days %r is not a nonnegative integer"
            % (freshness_days,))
        freshness_days = DEFAULT_FRESHNESS_DAYS
    official_hosts = policy.get("official_hosts")
    allow_zero = policy.get("allow_zero_inventory") is True

    receipts = {}
    receipts_path = Path(variant_dir) / "receipts.json"
    if receipts_path.exists():
        try:
            receipts = _load_json(receipts_path)
        except (OSError, ValueError) as exc:
            failures.append("receipts file is unreadable: %s" % exc)
    actual = receipts.get("actual_files") or []
    zero_inventory = (receipts.get("manifest_count") in (0, None)
                      and not actual)

    claims = {}
    for qid in sorted(expected_ids):
        record = sidecars.get(qid) or {}
        for rid in record.get("receipt_ids") or []:
            claims.setdefault(rid, set()).add(qid)

    if not claims:
        if zero_inventory and not allow_zero:
            failures.append(
                "receipt inventory is zero and the approved policy does "
                "not explicitly permit zero inventory")
        return {
            "pass": not failures,
            "failures": failures,
            "claims": {},
            "verified_rows": 0,
            "note": ("no receipt-dependent claims; ledger not required"
                     if not failures else None),
        }

    ledger_path = Path(variant_dir) / "receipt-ledger.json"
    if not ledger_path.exists():
        failures.append(
            "receipt ledger missing; %d receipt-dependent claims have "
            "no provenance" % len(claims))
        return {"pass": False, "failures": failures, "claims": {
            rid: sorted(qids) for rid, qids in claims.items()},
            "verified_rows": 0, "note": None}
    try:
        ledger = _load_json(ledger_path)
    except (OSError, ValueError) as exc:
        failures.append("receipt ledger is unreadable: %s" % exc)
        return {"pass": False, "failures": failures, "claims": {
            rid: sorted(qids) for rid, qids in claims.items()},
            "verified_rows": 0, "note": None}
    rows = ledger.get("receipts") if isinstance(ledger, dict) else ledger
    if not isinstance(rows, list):
        failures.append("receipt ledger carries no receipts list")
        return {"pass": False, "failures": failures, "claims": {
            rid: sorted(qids) for rid, qids in claims.items()},
            "verified_rows": 0, "note": None}
    by_id = {}
    for row in rows:
        if isinstance(row, dict) and row.get("receipt_id"):
            by_id.setdefault(row["receipt_id"], row)
    if not isinstance(official_hosts, list) or not official_hosts:
        failures.append(
            "no approved official host allowlist in the receipt policy; "
            "the official source cannot be verified")

    verified = 0
    expected_set = set(expected_ids)
    for rid in sorted(claims):
        row = by_id.get(rid)
        if row is None:
            failures.append(
                "receipt %s is claimed but has no ledger row" % rid)
            continue
        if row.get("disposition") != "verified":
            failures.append(
                "receipt %s disposition is %r, not verified"
                % (rid, row.get("disposition")))
            continue
        if row.get("supports_claim") is not True:
            failures.append(
                "receipt %s does not support its claim (supports_claim "
                "is not true)" % rid)
            continue
        if row.get("verbatim_present") is not True:
            failures.append(
                "receipt %s passage is not verbatim present" % rid)
            continue
        passage = row.get("quoted_passage")
        digest = row.get("passage_sha256")
        if not isinstance(passage, str) or not passage:
            failures.append("receipt %s carries no quoted passage" % rid)
            continue
        recomputed = hashlib.sha256(
            _normalize_passage(passage).encode("utf-8")).hexdigest()
        if digest != recomputed:
            failures.append(
                "receipt %s passage hash mismatch: declared %s, "
                "recomputed %s" % (rid, digest, recomputed))
            continue
        url = row.get("official_url") or ""
        host = ""
        if isinstance(url, str) and "://" in url:
            host = url.split("://", 1)[1].split("/", 1)[0].split(":", 1)[0]
        if not url.startswith(("http://", "https://")) or not host:
            failures.append(
                "receipt %s has no usable official URL" % rid)
            continue
        if isinstance(official_hosts, list) and official_hosts \
                and host not in official_hosts:
            failures.append(
                "receipt %s official host %s is not in the approved "
                "allowlist" % (rid, host))
            continue
        checked = _parse_time(row.get("retrieval_time"))
        if checked is None:
            failures.append(
                "receipt %s records no check time" % rid)
            continue
        age_days = (now - checked).days
        if age_days < 0:
            failures.append(
                "receipt %s check time is in the future" % rid)
            continue
        if age_days > freshness_days:
            failures.append(
                "receipt %s is stale: checked %d days ago, the approved "
                "freshness window is %d days" % (rid, age_days, freshness_days))
            continue
        bound = set(row.get("question_ids") or [])
        if not claims[rid] <= bound:
            failures.append(
                "receipt %s does not bind its claiming questions %s"
                % (rid, sorted(claims[rid] - bound)))
            continue
        if not bound <= expected_set:
            failures.append(
                "receipt %s binds questions that are not explained: %s"
                % (rid, sorted(bound - expected_set)))
            continue
        verified += 1
    return {
        "pass": not failures,
        "failures": failures,
        "claims": {rid: sorted(qids) for rid, qids in claims.items()},
        "verified_rows": verified,
        "note": None,
    }


def _content_hash_check(variant_dir, site_questions, expected_ids):
    """Recompute every sidecar digest from the pinned site file.

    Never trusts content_hash.json counts: the tally is only a
    cross-check against the recomputed per-ID results. Missing
    sidecar bytes fail.
    """
    sidecars_dir = Path(variant_dir) / "sidecars"
    if not sidecars_dir.is_dir():
        return {
            "pass": False,
            "total": len(expected_ids),
            "with_hash": 0,
            "without_hash": len(expected_ids),
            "failures": ["sidecar bytes not supplied; the content_hash "
                         "proof cannot be recomputed"],
            "note": "no sidecars directory in the variant inputs",
        }
    sidecars, load_failures = read_sidecar_dir(sidecars_dir)
    result = verify_sidecar_set(expected_ids, site_questions, sidecars)
    failures = list(load_failures) + list(result["failures"])
    tally = None
    tally_path = Path(variant_dir) / "content_hash.json"
    if tally_path.exists():
        try:
            tally = _load_json(tally_path)
        except (OSError, ValueError) as exc:
            failures.append("content_hash.json is unreadable: %s" % exc)
    with_hash = len(result["verified"])
    without_hash = len(result["missing"]) + len(result["mismatched"])
    if isinstance(tally, dict):
        claimed_with = tally.get("with_hash")
        claimed_without = tally.get("without_hash")
        claimed_total = tally.get("total")
        if (claimed_with is not None and claimed_with != with_hash) \
                or (claimed_without is not None
                    and claimed_without != without_hash) \
                or (claimed_total is not None
                    and claimed_total != len(expected_ids)):
            failures.append(
                "content_hash.json tally disagrees with the recomputed "
                "digests: tally claims total %s with %s without %s, "
                "recomputed total %d with %d without %d"
                % (claimed_total, claimed_with, claimed_without,
                   len(expected_ids), with_hash, without_hash))
    return {
        "pass": not failures,
        "total": len(expected_ids),
        "with_hash": with_hash,
        "without_hash": without_hash,
        "failures": failures,
        "missing": result["missing"],
        "mismatched": result["mismatched"],
        "unexpected": result["unexpected"],
        "note": None,
    }


def _import_evidence_check(variant_dir, exported_count, pinned_sha256):
    """Private import evidence gate (MM-11): missing stays not passed.

    The evidence file is import-evidence.json, filed by the site
    maintainer: {"imported_by", "site_sha", "imported_at",
    "rows_imported", "verdict"}. The gate passes only when the
    evidence names the pinned site SHA, the imported row count
    equals the exported count, and the verdict is pass.
    """
    path = Path(variant_dir) / "import-evidence.json"
    if not path.exists():
        return {"pass": False,
                "note": "private import evidence not supplied"}
    try:
        evidence = _load_json(path)
    except (OSError, ValueError) as exc:
        return {"pass": False,
                "note": "import evidence is unreadable: %s" % exc}
    if evidence.get("verdict") != "pass":
        return {"pass": False,
                "note": "import evidence verdict is %r, not pass"
                        % (evidence.get("verdict"),)}
    if evidence.get("site_sha") != pinned_sha256:
        return {"pass": False,
                "note": "import evidence names a different site SHA"}
    if evidence.get("rows_imported") != exported_count:
        return {"pass": False,
                "note": "import evidence rows_imported %r does not match "
                        "the exported count %d"
                        % (evidence.get("rows_imported"), exported_count)}
    if not evidence.get("imported_by") or not evidence.get("imported_at"):
        return {"pass": False,
                "note": "import evidence names no maintainer or time"}
    if _parse_time(evidence.get("imported_at")) is None:
        return {"pass": False,
                "note": "import evidence time does not parse"}
    return {"pass": True, "note": None}


# CLI failure-string prefixes per checklist gate (MM-11 driver
# part). A gate passes when no CLI failure starts with any of
# its prefixes. The strings are the stable failure texts from
# scripts/check_package_integrity.py.
_GATE_PREFIXES = {
    "site_identity": (
        "declared site SHA-256", "declared site Git blob",
        "site file blob differs", "site file size differs",
        "staged site SHA-256", "manifest declares no site"),
    "site_content": (
        "exported questions missing from the site file",
        "site file has held questions",
        "site file has questions that are not in the index",
        "site file has duplicate questions"),
    "manifest_held_complete": (
        "manifest omits held questions",
        "manifest holds exported questions"),
    "explanations_complete": (
        "exported questions missing an explanation",
        "explanations staged for held questions",
        "explanations staged for questions that are not in the index",
        "explanations staged for questions that are neither"),
    "pending_reasons_present": (
        "manifest pending lists held questions",
        "manifest pending lists questions that are not in the index",
        "pending questions without a reason",
        "manifest pending list has duplicate ids"),
    "duplicates_linked": ("removed duplicate",),
    "flags_consistent": (
        "shipped flags refer to", "hold-evidence flags refer to"),
    "receipt_inventory_match": (
        "receipt inventory count differs",
        "receipt files claimed", "receipt files present"),
    "applied_keys_reconcile": (
        "declared applied_shipped",
        "ambiguous bare researched key IDs"),
    "incoming_reconciles": ("index does not reconcile",),
}

REQUIRED_CHECKLIST_GATES = (
    "site_identity",
    "site_content",
    "manifest_held_complete",
    "explanations_complete",
    "pending_reasons_present",
    "duplicates_linked",
    "flags_consistent",
    "receipt_inventory_match",
    "applied_keys_reconcile",
    "incoming_reconciles",
    "content_hash_complete",
    "receipt_evidence_current",
    "package_location_correct",
    "stale_note_absent",
    "in_count_reconciles",
    "import_evidence_present",
)


def _checklist_gates(cli_failures, driver_checks):
    """Compute each required checklist gate from the pinned inputs.

    cli_failures: the CLI failure strings for the variant.
    driver_checks: the driver check dicts (package_location,
      stale_note, content_hash, receipt_evidence, in_count,
      import_evidence). Returns {gate: {"pass": bool, "note": str}}.
    A gate passes only on positive evidence from the pinned
    input set: a missing input is a failed gate, never a pass.
    """
    gates = {}
    for gate, prefixes in _GATE_PREFIXES.items():
        hit = [f for f in cli_failures
               if any(f.startswith(p) for p in prefixes)]
        gates[gate] = {"pass": not hit,
                       "note": hit[0] if hit else None}
    gates["content_hash_complete"] = {
        "pass": driver_checks["content_hash"]["pass"],
        "note": (driver_checks["content_hash"]["failures"][0]
                 if driver_checks["content_hash"]["failures"] else None)}
    gates["receipt_evidence_current"] = {
        "pass": driver_checks["receipt_evidence"]["pass"],
        "note": (driver_checks["receipt_evidence"]["failures"][0]
                 if driver_checks["receipt_evidence"]["failures"] else None)}
    gates["package_location_correct"] = {
        "pass": driver_checks["package_location"]["pass"] is True,
        "note": driver_checks["package_location"].get("note")}
    gates["stale_note_absent"] = {
        "pass": driver_checks["stale_note"]["pass"],
        "note": (", ".join(driver_checks["stale_note"]["phrases"])
                 if driver_checks["stale_note"]["phrases"] else None)}
    gates["in_count_reconciles"] = {
        "pass": driver_checks["in_count"]["pass"] is True,
        "note": driver_checks["in_count"].get("note")}
    gates["import_evidence_present"] = {
        "pass": driver_checks["import_evidence"]["pass"],
        "note": driver_checks["import_evidence"].get("note")}
    return gates


def _driver_checks(variant_dir, manifest, exam, index, site_questions,
                   expected_ids, pinned_sha256, now=None):
    """Driver-level checks the CLI does not own. Returns a dict."""
    checks = {}
    checks["input_digests"] = _input_digests(variant_dir)

    location = _load_json(variant_dir / "location.json") \
        if (variant_dir / "location.json").exists() else {}
    actual = location.get("package_location")
    if actual is None:
        actual = (manifest.get("package_location")
                  or (manifest.get("package") or {}).get("location"))
    expected = "ready-exams/" + exam
    checks["package_location"] = {
        "actual": actual, "expected": expected,
        "pass": actual == expected,
    }
    if actual is None:
        checks["package_location"]["note"] = "package location not stated"

    note = manifest.get("note") or ""
    notes = manifest.get("notes") or []
    text = note if isinstance(note, str) else ""
    if isinstance(notes, list):
        text += "\n" + "\n".join(str(n) for n in notes)
    stale = sorted({p for p in STALE_NOTE_PHRASES if p in text})
    checks["stale_note"] = {"phrases": stale, "pass": not stale}

    checks["content_hash"] = _content_hash_check(
        variant_dir, site_questions, expected_ids)

    sidecars, _ = read_sidecar_dir(Path(variant_dir) / "sidecars")
    checks["receipt_evidence"] = check_receipt_evidence(
        variant_dir, sidecars, expected_ids, now=now)

    receipts = _load_json(variant_dir / "receipts.json") \
        if (variant_dir / "receipts.json").exists() else {}
    checks["receipts_last_verified"] = {
        "last_verified": receipts.get("last_verified"),
        "note": "no last verified time recorded"
        if receipts.get("last_verified") is None else None,
    }

    exported_count = len(index.get("exported") or [])
    checks["import_evidence"] = _import_evidence_check(
        variant_dir, exported_count, pinned_sha256)
    return checks


def _check_variant(exam_dir, variant, pins, now=None):
    """Run one variant; return its report dict."""
    variant_dir = exam_dir / variant
    try:
        manifest = _load_json(variant_dir / "manifest.json")
        index = _load_json(variant_dir / "index.json")
        site_data = _load_json(variant_dir / "site.json")
    except (OSError, ValueError) as exc:
        # A missing or unreadable core input is a FAIL, not a
        # traceback: the variant cannot be verified, so it is
        # not passed.
        failure = "variant inputs missing or unreadable: %s" % exc
        gates = {gate: {"pass": False, "note": failure}
                 for gate in REQUIRED_CHECKLIST_GATES}
        return {
            "verdict": "FAIL",
            "failures": [failure],
            "cli_failures": [],
            "driver_failures": [failure],
            "counts": {"exported": 0, "held": 0, "site": 0,
                       "explanations": 0, "shipped_flags": 0,
                       "hold_evidence_flags": 0, "duplicates": 0},
            "hashes": {"declared_sha256": None, "staged_sha256": None,
                       "pinned_sha256": pins.get("site_sha256"),
                       "declared_blob": None, "staged_blob": None,
                       "pinned_blob": pins.get("site_blob")},
            "applied": {"declared_applied_shipped": None,
                        "computed_applied_shipped": None,
                        "quarantined_applied_ids": []},
            "driver_checks": {
                "input_digests": (
                    _input_digests(variant_dir)
                    if variant_dir.is_dir() else {}),
                "checklist_gates": gates,
                "checklist_pass": False,
            },
        }
    site_questions = {}
    if isinstance(site_data, dict):
        for question in site_data.get("questions", []):
            if isinstance(question, dict) and question.get("question_key"):
                site_questions[question["question_key"]] = question
    site_ids = list(site_questions)
    pending_ids = set()
    for entry in manifest.get("pending_items", []) or []:
        if isinstance(entry, dict):
            qid = (entry.get("question_id") or entry.get("id")
                   or entry.get("question_key") or "")
        else:
            qid = entry
        if qid:
            pending_ids.add(qid)
    expected_ids = sorted(set(index.get("exported") or []) - pending_ids)
    argv = _variant_argv(variant_dir, exam_dir.name)
    if pins.get("site_blob"):
        argv += ["--pinned-site-blob", pins["site_blob"]]
    if pins.get("site_sha256"):
        argv += ["--pinned-site-sha256", pins["site_sha256"]]
    if pins.get("site_bytes") is not None:
        argv += ["--pinned-site-bytes", str(pins["site_bytes"])]
    result = run_cli(argv)
    checks = _driver_checks(
        variant_dir, manifest, exam_dir.name, index, site_questions,
        expected_ids, pins.get("site_sha256"), now=now)
    driver_failures = []
    if checks["package_location"]["pass"] is False:
        driver_failures.append(
            "package location is %s, expected %s"
            % (checks["package_location"]["actual"],
               checks["package_location"]["expected"]))
    if not checks["stale_note"]["pass"]:
        driver_failures.append(
            "manifest carries a stale note: %s"
            % ", ".join(checks["stale_note"]["phrases"]))
    if not checks["content_hash"]["pass"]:
        driver_failures.extend(
            "content_hash: %s" % f for f in checks["content_hash"]["failures"])
    if not checks["receipt_evidence"]["pass"]:
        driver_failures.extend(
            "receipt evidence: %s"
            % f for f in checks["receipt_evidence"]["failures"])
    # The import evidence gate is a readiness gate, reported in
    # the checklist: missing private import evidence stays not
    # passed, but it does not fail the technical variant verdict
    # by itself. The checklist status records it.
    # Empty pins must not yield PASS 0/0.
    if (result["exported_count"] == 0 and result["held_count"] == 0
            and result["site_count"] == 0
            and result["explanation_count"] == 0):
        driver_failures.append(
            "empty pins: no questions, no index rows, no explanations")
    failures = result["failures"] + driver_failures
    # Manifest in_count is rows plus removed duplicates, not the
    # index row count: exported + held + duplicates.
    in_count = manifest.get("in_count")
    if in_count is not None:
        expected_in = (result["exported_count"] + result["held_count"]
                       + result["duplicate_count"])
        checks["in_count"] = {
            "declared": in_count, "expected": expected_in,
            "pass": in_count == expected_in,
        }
        if in_count != expected_in:
            failures.append(
                "manifest in_count %s does not match exported %d + held %d + duplicates %d = %d"
                % (in_count, result["exported_count"],
                   result["held_count"], result["duplicate_count"],
                   expected_in))
            driver_failures.append(
                "manifest in_count %s does not match rows plus duplicates %d"
                % (in_count, expected_in))
    else:
        checks["in_count"] = {"pass": None, "note": "manifest declares no in_count"}
    gates = _checklist_gates(result["failures"], checks)
    checks["checklist_gates"] = gates
    checks["checklist_pass"] = all(
        gates[gate]["pass"] for gate in REQUIRED_CHECKLIST_GATES)
    # The checklist is a separate readiness status, reported
    # with its gate statuses and input digests: a failed gate
    # does not add a variant failure beyond the evidence gates
    # already in driver_failures (content_hash and receipt
    # evidence fail the variant; the import gate stays not
    # passed until the maintainer files the evidence).
    return {
        "verdict": "FAIL" if failures else "PASS",
        "failures": failures,
        "cli_failures": result["failures"],
        "driver_failures": driver_failures,
        "counts": {
            "exported": result["exported_count"],
            "held": result["held_count"],
            "site": result["site_count"],
            "explanations": result["explanation_count"],
            "shipped_flags": result["shipped_flag_count"],
            "hold_evidence_flags": result["hold_evidence_flag_count"],
            "duplicates": result["duplicate_count"],
        },
        "hashes": {
            "declared_sha256": result["declared_sha256"],
            "staged_sha256": result["staged_sha256"],
            "pinned_sha256": result["pinned_sha256"],
            "declared_blob": result["declared_blob"],
            "staged_blob": result["staged_blob"],
            "pinned_blob": result["pinned_blob"],
        },
        "applied": {
            "declared_applied_shipped": result["declared_applied_shipped"],
            "computed_applied_shipped": result["computed_applied_shipped"],
            "quarantined_applied_ids": result["quarantined_applied_ids"],
        },
        "driver_checks": checks,
    }


def main(argv=None, now=None):
    parser = argparse.ArgumentParser(
        description="Run the package verifier against all nine packages.")
    parser.add_argument("--inputs-dir", required=True)
    parser.add_argument("--pins", required=True)
    parser.add_argument("--out-dir", required=True)
    args = parser.parse_args(argv)

    inputs_dir = Path(args.inputs_dir)
    out_dir = Path(args.out_dir)
    out_dir.mkdir(parents=True, exist_ok=True)
    pins_data = _load_json(args.pins)
    exams = pins_data["exams"]
    if not exams:
        raise SystemExit("pins file names zero exams; empty pins fail")
    codes = [pins["exam"] for pins in exams]
    if len(codes) != len(set(codes)):
        raise SystemExit("pins file names a duplicate exam: %s"
                         % ", ".join(sorted(set(
                             c for c in codes if codes.count(c) > 1))))
    missing = sorted(set(APPROVED_EXAMS) - set(codes))
    extra = sorted(set(codes) - set(APPROVED_EXAMS))
    if missing or extra:
        raise SystemExit(
            "pins file must name exactly the nine approved exams; "
            "missing %s; unexpected %s" % (missing, extra))
    results = []
    for pins in exams:
        exam = pins["exam"]
        exam_dir = inputs_dir / exam
        if not exam_dir.is_dir():
            raise SystemExit("missing inputs for %s under %s" % (exam, inputs_dir))
        report = {
            "exam": exam,
            "run_id": pins.get("run_id"),
            "pins": {
                "site_sha256": pins.get("site_sha256"),
                "site_blob": pins.get("site_blob"),
                "site_bytes": pins.get("site_bytes"),
                "ready_exams_pin": pins_data.get("ready_exams_pin"),
            },
            "current": _check_variant(exam_dir, "current", pins, now=now),
            "corrected": _check_variant(exam_dir, "corrected", pins, now=now),
        }
        (out_dir / ("%s.json" % exam)).write_text(
            json.dumps(report, indent=2, sort_keys=True), encoding="utf-8")
        results.append((exam, report["current"]["verdict"],
                        report["corrected"]["verdict"]))
    print("exam: current / corrected")
    for exam, current, corrected in results:
        print("%s: %s / %s" % (exam, current, corrected))
    current_failures = [e for e, c, _ in results if c == "FAIL"]
    corrected_failures = [e for e, _, c in results if c == "FAIL"]
    if current_failures or corrected_failures:
        print("FAIL: %d of %d current packages fail: %s; "
              "%d of %d corrected packages fail: %s"
              % (len(current_failures), len(results),
                 ", ".join(current_failures),
                 len(corrected_failures), len(results),
                 ", ".join(corrected_failures)))
        return 1
    print("PASS: all %d current and corrected packages pass" % len(results))
    return 0


if __name__ == "__main__":
    sys.exit(main())
