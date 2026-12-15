"""Offline structural check for simulator research proposals; never approves an answer."""
from pathlib import Path
from urllib.parse import urlsplit

from capture_official_source import normalized_text, quote_in_text, validate_url
from phase2_admit import Blocked, SHA64, TOKEN, fields, matches, read_under, require, sha


def check_proposal(proposal, trusted_job, trusted_receipts, private_root: Path, exact_hosts):
    """Validate private worker output against authenticated job and receipt inputs.

    trusted_job, trusted_receipts, and exact_hosts MUST come from the coordinator,
    not from the same worker submitting a proposal. Returned status always requires
    independent review. The renderer/scorer and original answer data are not modified.
    """
    base = "job_id exam version item revision finding evidence status"
    bound_keys = ("vendor", "run_id", "kind", "handoff_sha256", "saved_receipt_sha256", "binding_sha256")
    bound = "binding_sha256" in trusted_job
    answer = bound and trusted_job.get("kind") == "answer_and_explanation"
    fields(proposal, base + (" " + " ".join(bound_keys) if bound else "")
           + (" answer" if answer else ""), "invalid_proposal_fields")
    if bound:
        require(all(proposal[key] == trusted_job.get(key) for key in bound_keys),
                "proposal_binding_mismatch")
    for key in ("job_id", "exam", "version", "item", "revision"):
        require(proposal[key] == trusted_job.get(key), "proposal_scope_mismatch")
    require(matches(SHA64, proposal["revision"]) and proposal["status"] == "proposed",
            "proposal_not_pending")
    require(isinstance(proposal["finding"], str) and 0 < len(proposal["finding"].strip()) <= 4000,
            "invalid_proposal_finding")
    refs = proposal["evidence"]
    require(isinstance(refs, list) and 0 < len(refs) <= 20, "missing_proposal_evidence")
    seen = set()
    for ref in refs:
        fields(ref, "receipt_id passage locator", "invalid_evidence_reference")
        rid, passage, locator = ref["receipt_id"], ref["passage"], ref["locator"]
        require(matches(TOKEN, rid) and isinstance(passage, str)
                and 0 < len(passage.strip()) <= 250 and isinstance(locator, str)
                and 0 < len(locator.strip()) <= 250, "invalid_evidence_reference")
        require((rid, passage, locator) not in seen, "duplicate_evidence_reference")
        seen.add((rid, passage, locator))
        receipt = trusted_receipts.get(rid)
        require(isinstance(receipt, dict), "receipt_not_trusted")
        require(receipt.get("exam") == trusted_job.get("exam")
                and receipt.get("version") == trusted_job.get("version")
                and receipt.get("evidence_state") == "current_verified",
                "receipt_stale_or_wrong_scope")
        url = receipt.get("source_url")
        try:
            validate_url(url, exact_hosts)
            parsed = urlsplit(url)
            require(parsed.hostname in exact_hosts and not parsed.query, "source_host_or_url_not_allowed")
        except ValueError:
            raise Blocked("source_host_or_url_not_allowed") from None
        content_type = receipt.get("content_type")
        # No guessing at images, diagrams or PDF page locators in this checker.
        # These need an authorized extraction/review path.
        require(content_type in ("text/html", "text/plain"), "receipt_media_requires_review_path")
        require(matches(SHA64, receipt.get("sha256")), "malformed_receipt_hash")
        data = read_under(private_root, receipt.get("private_path"))
        require(sha(data) == receipt["sha256"] and type(receipt.get("size")) is int
                and len(data) == receipt["size"], "receipt_bytes_mismatch")
        require(quote_in_text(passage, normalized_text(data, content_type)), "passage_not_in_snapshot")
    return {"status": "awaiting_independent_review", "evidence_references": len(refs)}
