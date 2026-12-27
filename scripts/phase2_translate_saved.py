"""Translate byte-verified private writer readback into a simulator research handoff."""
import json

from canonical_package import canonical_site
from phase2_admit import (SHA40, SHA64, TOKEN, decode, fields, matches, require,
                          sha)


def canonical(value):
    return (json.dumps(value, ensure_ascii=True, sort_keys=True, separators=(",", ":"),
                       allow_nan=False) + "\n").encode("ascii")


def translate(captured, expected, accepted_receipt_sha):
    """Pure adapter for the trusted post-save reader, no filesystem writes.

    The already-authenticated writer independently supplies expected scope and the
    exact digest from successful private ref readback. The producer must not be
    allowed to set either. A synthesis of historical counts is not input proof.
    """
    fields(expected, "vendor exam version run_id builder_sha runner_sha source_sha256", "invalid_saved_scope")
    for k in ("vendor", "exam", "version", "run_id"):
        require(matches(TOKEN, expected[k]), "invalid_saved_identity")
    for k, pattern in (("builder_sha", SHA40), ("runner_sha", SHA40), ("source_sha256", SHA64)):
        require(matches(pattern, expected[k]), "invalid_saved_pin")
    raw = captured.get("receipt.json")
    require(isinstance(raw, bytes) and matches(SHA64, accepted_receipt_sha)
            and sha(raw) == accepted_receipt_sha, "saved_receipt_hash_mismatch")
    receipt = decode(raw)
    require(isinstance(receipt, dict) and receipt.get("promote") is False
            and receipt.get("technical_pass") is True, "saved_run_not_verified")
    for k in ("run_id", "builder_sha", "source_sha256"):
        require(receipt.get(k) == expected[k], "saved_run_scope_mismatch")
    require(receipt.get("exam_code") == expected["exam"], "saved_run_scope_mismatch")
    for name in ("native_package_safety", "exact_handoff_safety"):
        proof = receipt.get(name)
        require(isinstance(proof, dict) and proof.get("status") == "pass", "saved_package_not_verified")
    # The signed writer binds the runner in the native package attestation.
    native_runner = receipt["native_package_safety"].get("runner_sha")
    require(native_runner == expected["runner_sha"]
            and receipt.get("runner_sha", native_runner) == native_runner,
            "saved_runner_scope_mismatch")
    members = receipt.get("files")
    require(isinstance(members, dict) and set(members) == set(captured) - {"receipt.json"},
            "saved_member_set_mismatch")
    for path, digest in members.items():
        require(matches(SHA64, digest) and isinstance(captured[path], bytes)
                and digest == sha(captured[path]), "saved_member_digest_mismatch")
    recon_name = "phase-reports/reconciliation.json"
    site_name = expected["exam"] + ".site-format.v2.json"
    require(recon_name in members and site_name in members, "missing_saved_research_inputs")
    recon, site = decode(captured[recon_name]), decode(captured[site_name])
    require(isinstance(recon, dict) and recon.get("exam_code") == expected["exam"]
            and recon.get("status") == "pass" and recon.get("failures") == [],
            "saved_reconciliation_not_verified")
    for name in ("incoming", "exported", "site_question_ids", "held"):
        rows = recon.get(name)
        require(isinstance(rows, list) and all(matches(TOKEN, item) for item in rows)
                and len(set(rows)) == len(rows), "invalid_saved_occurrences")
    prior = receipt.get("incoming")
    require(isinstance(prior, list) and all(matches(TOKEN, item) for item in prior)
            and len(prior) == len(recon["incoming"]) and set(prior) == set(recon["incoming"]),
            "saved_occurrence_proof_mismatch")
    require(isinstance(site, dict) and isinstance(site.get("questions"), list), "invalid_saved_site_rows")
    qids = [r.get("question_key") for r in site["questions"] if isinstance(r, dict)]
    require(len(qids) == len(site["questions"]) and qids == recon["site_question_ids"]
            and set(qids) == set(recon["exported"]), "saved_site_ids_not_exact")
    require(canonical_site(site, expected["exam"]), "invalid_canonical_metadata")
    reasons, duplicates = recon.get("held_reasons"), recon.get("duplicates")
    require(isinstance(reasons, dict) and isinstance(duplicates, list), "missing_saved_dispositions")
    media = {path: digest for path, digest in members.items() if path.startswith("media/src/")}
    dispositions = [{"id": q["question_key"], "state": "draft", "domain": q["domain"], "version": q["version"],
                     "revision": sha(canonical({"question": q, "media": media}))} for q in site["questions"]]
    for item in recon["held"]:
        record = reasons.get(item)
        require(isinstance(record, dict) and matches(TOKEN, record.get("reason"))
                and matches(TOKEN, record.get("stage")), "missing_saved_hold_reason")
        require(record["reason"] not in ("unknown", "other", "unverified"), "missing_saved_hold_reason")
        dispositions.append({"id": item, "state": "hold", "reason": record["reason"]})
    for dup in duplicates:
        require(isinstance(dup, dict) and matches(TOKEN, dup.get("removed_id"))
                and matches(TOKEN, dup.get("kept_id")), "missing_saved_duplicate")
        dispositions.append({"id": dup["removed_id"], "state": "duplicate", "retained_id": dup["kept_id"]})
    ids = [row["id"] for row in dispositions]
    kept = set(recon["exported"])
    require(len(ids) == len(set(ids)) and set(ids) == set(recon["incoming"])
            and all(row["retained_id"] in kept for row in dispositions
                    if row["state"] == "duplicate"), "saved_disposition_mismatch")
    require(bool(kept), "no_eligible_drafts")
    blobs = {"inventory.json": canonical(recon["incoming"]), "dispositions.json": canonical(dispositions)}
    manifest = {**expected, "exam_metadata": {k: site["exam"][k] for k in ("vendor", "name", "certification", "exam_code")}, "schema": 1, "namespace": "private",
                "saved_receipt_sha256": accepted_receipt_sha,
                "technical_status": "verified", "package_status": "verified", "promote": False,
                "artifacts": {role: {"path": role + ".json", "sha256": sha(blobs[role + ".json"])}
                              for role in ("inventory", "dispositions")}}
    blobs["handoff.json"] = canonical(manifest)
    return blobs, sha(blobs["handoff.json"])
