"""Offline structural check for simulator research proposals; never approves an answer."""
from pathlib import Path
import re
from urllib.parse import urlsplit

from capture_official_source import normalized_text, quote_in_text, validate_url
from phase2_admit import Blocked, SHA64, TOKEN, fields, matches, read_under, require, sha


GAPS = frozenset(("no_official_source", "version_unclear", "conflicting_sources",
                  "scope_unclear", "media_requires_review", "source_unavailable",
                  "no_new_official_evidence"))
RELATIONS = frozenset(("supports", "contradicts", "context"))


def check_evidence_packet(proposal, trusted_job, contract):
    """Require a question record and exactly one record per bound option.

    No open-ended findings, selected choices, correctness verdicts, or explanations
    are accepted. Relation labels describe a passage, not whether an option is correct.
    """
    fields(proposal, "job_id vendor exam version run_id kind item revision handoff_sha256 "
           "saved_receipt_sha256 binding_sha256 status question_evidence option_evidence",
           "invalid_evidence_packet_fields")
    for key in ("job_id", *contract["identity"], "binding_sha256"):
        require(proposal[key] == trusted_job.get(key), "proposal_binding_mismatch")
    require(proposal["status"] == "proposed" and matches(SHA64, proposal["revision"]),
            "proposal_not_pending")

    def record(row, shape):
        fields(row, shape, "invalid_evidence_record_fields")
        refs, gaps = row["references"], row["gaps"]
        require(type(refs) is list and len(refs) <= 20 and type(gaps) is list
                and len(gaps) <= len(GAPS) and (refs or gaps), "missing_subject_evidence")
        require(all(type(gap) is str and gap in GAPS for gap in gaps)
                and len(set(gaps)) == len(gaps), "invalid_evidence_gap")
        for ref in refs:
            fields(ref, "receipt_id passage locator relation", "invalid_evidence_reference")
            require(type(ref["relation"]) is str and ref["relation"] in RELATIONS,
                    "invalid_evidence_relation")
        return refs

    groups = [record(proposal["question_evidence"], "references gaps")]
    expected = {row["option_id"]: row["option_sha256"] for row in contract["choices"]}
    rows = proposal["option_evidence"]
    require(type(rows) is list and len(rows) == len(expected), "incomplete_option_evidence")
    seen = set()
    for row in rows:
        groups.append(record(row, "option_id option_sha256 references gaps"))
        ident = row["option_id"]
        require(type(ident) is str and ident in expected and ident not in seen
                and row["option_sha256"] == expected[ident], "evidence_option_binding_mismatch")
        seen.add(ident)
    require(sum(map(len, groups)) <= 2048, "too_many_evidence_references")
    return groups


def check_proposal(proposal, trusted_job, trusted_receipts, private_root: Path, exact_hosts,
                   *, contract=None):
    """Validate private worker output against authenticated job and receipt inputs.

    trusted_job, trusted_receipts, and exact_hosts MUST come from the coordinator,
    not from the same worker submitting a proposal. Returned status always requires
    independent review. The renderer/scorer and original answer data are not modified.
    """
    if contract is not None:
        groups = check_evidence_packet(proposal, trusted_job, contract)
    else:
        base = "job_id exam version item revision finding evidence status"
        require("binding_sha256" not in trusted_job, "bound_worker_requires_evidence_packet")
        fields(proposal, base, "invalid_proposal_fields")
        for key in ("job_id", "exam", "version", "item", "revision"):
            require(proposal[key] == trusted_job.get(key), "proposal_scope_mismatch")
        require(matches(SHA64, proposal["revision"]) and proposal["status"] == "proposed",
                "proposal_not_pending")
        require(isinstance(proposal["finding"], str) and 0 < len(proposal["finding"].strip()) <= 4000,
                "invalid_proposal_finding")
        refs = proposal["evidence"]
        require(isinstance(refs, list) and 0 < len(refs) <= 20, "missing_proposal_evidence")
        groups = [refs]
    for refs in groups:
        _check_references(refs, trusted_job, trusted_receipts, private_root, exact_hosts,
                          bound=contract is not None)
    return {"status": "awaiting_independent_review", "evidence_references": sum(map(len, groups))}


def _public_source_query(parsed):
    """Allow only public Salesforce article selectors, not opaque query data."""
    if not parsed.query:
        return True
    if (parsed.netloc != "help.salesforce.com" or parsed.path != "/s/articleView"
            or parsed.fragment):
        return False
    patterns = {"id": r"[0-9]{9}", "language": r"en_US", "type": r"1"}
    seen = set()
    for pair in parsed.query.split("&"):
        key, sep, value = pair.partition("=")
        if not sep or key not in patterns or key in seen or not re.fullmatch(patterns[key], value):
            return False
        seen.add(key)
    return seen == patterns.keys()


def _check_references(refs, trusted_job, trusted_receipts, private_root, exact_hosts, *, bound):
    seen = set()
    for ref in refs:
        fields(ref, "receipt_id passage locator" + (" relation" if bound else ""),
               "invalid_evidence_reference")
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
            require(parsed.hostname in exact_hosts and parsed.username is None
                    and parsed.password is None and _public_source_query(parsed),
                    "source_host_or_url_not_allowed")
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
