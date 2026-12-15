from pathlib import Path
import sys

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from phase2_admit import Blocked, sha  # noqa: E402
from phase2_check_proposal import check_proposal  # noqa: E402


@pytest.fixture()
def record(tmp_path):
    text = b"<html><body><p>Synthetic example permits two retries.</p></body></html>"
    (tmp_path / "synthetic.html").write_bytes(text)
    job = dict(job_id="job1", exam="FIXTURE", version="v1", item="row1", revision="b" * 64)
    proposal = dict(job, finding="The example permits two retries.", status="proposed", evidence=[
        dict(receipt_id="proof1", passage="Synthetic example permits two retries.", locator="Paragraph 1")])
    receipt = dict(exam="FIXTURE", version="v1", evidence_state="current_verified",
                   source_url="https://vendor.example/synthetic", content_type="text/html",
                   sha256=sha(text), size=len(text), private_path="synthetic.html")
    return job, proposal, receipt


def verify(tmp_path, record):
    job, proposal, receipt = record
    return check_proposal(proposal, job, {"proof1": receipt}, tmp_path, ["vendor.example"])


def test_valid_stays_pending_for_independent_review(tmp_path, record):
    assert verify(tmp_path, record) == {"status": "awaiting_independent_review", "evidence_references": 1}


@pytest.mark.parametrize(("field", "value", "reason"), [
    ("version", "v2", "receipt_stale_or_wrong_scope"),
    ("evidence_state", "historical", "receipt_stale_or_wrong_scope"),
    ("source_url", "https://part.vendor.example/synthetic", "source_host_or_url_not_allowed"),
    ("source_url", "https://vendor.example/synthetic?opaque=data", "source_host_or_url_not_allowed"),
    ("sha256", "z" * 64, "malformed_receipt_hash"),
    ("sha256", "1" * 64, "receipt_bytes_mismatch"),
    ("content_type", "application/pdf", "receipt_media_requires_review_path"),
    ("private_path", "../test.html", "invalid_private_path"),
])
def test_bad_receipts_block(tmp_path, record, field, value, reason):
    record[2][field] = value
    with pytest.raises(Blocked, match=reason):
        verify(tmp_path, record)


@pytest.mark.parametrize(("field", "value", "reason"), [
    ("revision", "c" * 64, "proposal_scope_mismatch"),
    ("status", "approved", "proposal_not_pending"),
    ("evidence", [], "missing_proposal_evidence"),
])
def test_bad_proposal_blocks(tmp_path, record, field, value, reason):
    record[1][field] = value
    with pytest.raises(Blocked, match=reason):
        verify(tmp_path, record)


def test_valid_url_is_not_proof_that_passage_exists(tmp_path, record):
    record[1]["evidence"][0]["passage"] = "A fabricated passage."
    with pytest.raises(Blocked, match="passage_not_in_snapshot"):
        verify(tmp_path, record)


def test_even_semantically_wrong_claim_needs_review(tmp_path, record):
    record[1]["finding"] = "The example forbids all retries."
    assert verify(tmp_path, record)["status"] == "awaiting_independent_review"


@pytest.mark.parametrize("article_id", ["005298845", "005298837"])
def test_salesforce_official_article_selectors_on_bound_packet(tmp_path, record, article_id):
    from phase2_answer_binding import bind_question
    _, _, receipt = record
    receipt["source_url"] = f"https://help.salesforce.com/s/articleView?id={article_id}&language=en_US&type=1"
    q = {"type": "single_choice", "learner": {"choices": [[{"text": "a"}], [{"text": "b"}]]}}
    contract = bind_question(("test", "FIXTURE", "v1", "1", "answer_and_explanation", "row1"),
                             "b" * 64, "c" * 64, "d" * 64, q)
    job = dict(job_id="job1", **contract["identity"], binding_sha256=contract["binding_sha256"])
    proof = dict(receipt_id="proof1", passage="Synthetic example permits two retries.",
                 locator="Paragraph 1", relation="context")
    proposal = dict(job, status="proposed", question_evidence={"references": [proof], "gaps": []},
                    option_evidence=[
                        {"option_id": row["option_id"], "option_sha256": row["option_sha256"],
                         "references": [], "gaps": ["version_unclear"]}
                        for row in contract["choices"]
                    ])
    assert check_proposal(proposal, job, {"proof1": receipt}, tmp_path, ["help.salesforce.com"],
                          contract=contract)["evidence_references"] == 1
    with pytest.raises(Blocked, match="source_host_or_url_not_allowed"):
        check_proposal(proposal, job, {"proof1": receipt}, tmp_path, ["salesforce.com"],
                       contract=contract)


@pytest.mark.parametrize("url", [
    "https://help.salesforce.com/s/articleView?id=005298845&language=en_US&type=1&token=fake",
    "https://help.salesforce.com/s/articleView?id=005298845&language=en_US&type=1&X-Amz-Signature=fake",
    "https://help.salesforce.com/s/articleView?id=005298845&language=en_US&type=1&id=005298837",
    "https://help.salesforce.com/s/articleView?%69d=005298845&language=en_US&type=1",
    "https://help.salesforce.com/s/articleView?id=005298845&language=en_US&type=1%26token%3Dfake",
    "https://help.salesforce.com/s/articleView?id=005298845&language=en_US",
    "https://help.salesforce.com/s/articleView?id=005298845&language=en_US&type=2",
    "https://help.salesforce.com/s/articleView?id=005298845&language=en_US&type=1#token=fake",
    "https://help.salesforce.com/s/other?id=005298845&language=en_US&type=1",
    "https://vendor.example/s/articleView?id=005298845&language=en_US&type=1",
    "https://user@help.salesforce.com/s/articleView?id=005298845&language=en_US&type=1",
    "https://@help.salesforce.com/s/articleView",
])
def test_salesforce_exception_rejects_noncanonical_selectors(tmp_path, record, url):
    job, proposal, receipt = record
    receipt["source_url"] = url
    with pytest.raises(Blocked, match="source_host_or_url_not_allowed"):
        check_proposal(proposal, job, {"proof1": receipt}, tmp_path,
                       ["help.salesforce.com", "vendor.example"])
