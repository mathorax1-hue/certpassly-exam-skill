"""Fail-closed source identity with separately approved issuer rename evidence.

The existing exact-code/title admission remains unchanged. A registry entry is
a release-controlled, owner-reviewed policy decision, not input supplied by a
job or an evidence store. No actual aliases are enabled in this candidate.
The external snapshot establishes integrity/provenance, not a cryptographically
signed issuer page. The package contains the same pinned source bytes.
"""
from __future__ import annotations

from datetime import date, datetime, timezone
import re
from urllib.parse import parse_qs, urlsplit

from automation_common import ROOT, ident, objhash, policy_reason, sha
import content_pack
import official_snapshots
import vendor_syllabus

REGISTRY = ROOT / "config/approved_issuer_renames.json"
SCHEMA = "approved-issuer-renames-v1"
FIELDS = {"decision_id", "approved_by", "approval_scope", "vendor", "exam_code",
          "old_title", "new_title", "source_code", "official_code", "manifest_sha256",
          "pdf_sha256", "guide_url", "guide_sha256", "guide_captured_at",
          "release_line", "lifecycle_status", "availability_line", "guide_article_id", "faq_url", "faq_sha256", "faq_captured_at",
          "faq_link",
          "faq_content_type", "faq_collector", "effective_date"}
ERR = "official evidence does not match source PDF identity"


def require(ok, detail):
    if not ok:
        raise ValueError(ERR + ": " + detail)


def entry(code):
    from canonical_package import strict_loads
    require(REGISTRY.is_file() and not REGISTRY.is_symlink(), "unsafe owner approval registry")
    registry = strict_loads(REGISTRY.read_bytes())
    require(isinstance(registry, dict) and set(registry) == {"schema", "approvals"}
            and registry["schema"] == SCHEMA and isinstance(registry["approvals"], dict),
            "invalid owner registry")
    value = registry["approvals"].get(code)
    if value is not None:
        require(isinstance(value, dict) and set(value) == FIELDS, "invalid owner approval fields")
    return value


def legacy_match(source, code, evidence):
    headers = source["headers"]
    names, codes = headers.get("exam name", []), headers.get("exam code", [])
    return (len(names) == 1 and official_snapshots.words(names[0]) == official_snapshots.words(evidence["official_title"])) or (
        len(codes) == 1 and ident(codes[0]) in {ident(evidence["official_code"]), ident(code)})


def issuer_article(url, article):
    parts = content_pack.official(url, "salesforce")
    query = parse_qs(parts.query, keep_blank_values=True, strict_parsing=True)
    require(parts.hostname == "help.salesforce.com" and parts.path == "/s/articleView"
            and set(query) <= {"id", "language", "type"}
            and query.get("id") == [article] and query.get("type") == ["1"]
            and query.get("language", ["en_US"]) == ["en_US"], "wrong approved issuer article")


def proof_file(store, digest, optional=False):
    require(isinstance(digest, str) and re.fullmatch(r"[a-f0-9]{64}", digest), "invalid proof hash")
    path = official_snapshots.relative_file(store, "issuer-renames/" + digest + ".bin")
    if optional and not path.exists():
        return None
    require(path.is_file(), "missing issuer rename proof")
    return path


def binding(code, receipt, manifest, evidence, store=None, manifest_sha256=None, current=None):
    """Return the exact approval/proof binding if rename admission is necessary."""
    if all(legacy_match(source, code, evidence) for source in receipt["sources"]):
        return None
    approval = entry(code)
    require(approval is not None, "no owner-reviewed rename approval")
    a = approval
    require(all(isinstance(a[k], str) and a[k].strip() for k in FIELDS - {"pdf_sha256"}),
            "empty owner approval field")
    require(a["approved_by"] == "owner" and a["approval_scope"] == "private-review-only"
            and a["vendor"] == "salesforce" and a["exam_code"] == code
            and a["old_title"] != a["new_title"], "wrong owner approval scope")
    require(not policy_reason(code, a["old_title"], a["new_title"], a["source_code"], a["official_code"]),
            "protected or policy-held identity")
    require(receipt["exam_code"] == manifest.get("exam_code") == evidence["exam_code"] == code
            and receipt["phases"]["phase1"]["status"] == "pass"
            and manifest.get("vendor_slug") == evidence["vendor"] == a["vendor"],
            "wrong source identity")
    require(re.fullmatch(r"[a-f0-9]{64}", a["manifest_sha256"]) and
            a["manifest_sha256"] == manifest_sha256 == receipt["manifest_sha256"],
            "source manifest hash differs from approval")
    expected = a["pdf_sha256"]
    require(isinstance(expected, list) and bool(expected) and
            all(isinstance(x, str) and re.fullmatch(r"[a-f0-9]{64}", x) for x in expected)
            and len(expected) == len(set(expected))
            and sorted(expected) == sorted(f["sha256"] for f in manifest["pdf_files"])
            == sorted(s["sha256"] for s in receipt["sources"]), "source PDF hash differs from approval")
    for source in receipt["sources"]:
        require(source["headers"].get("exam name") == [a["old_title"]]
                and source["headers"].get("exam code") == [a["source_code"]],
                "source header differs from exact approved old title/code")
    require(evidence["official_title"] == a["new_title"] and evidence["official_code"] == a["official_code"],
            "current credential differs from approval")
    require(store is not None and official_snapshots.verify_store(store, code) == evidence,
            "unverified guide store")
    s = evidence["source"]
    require(s["url"] == a["guide_url"] and s["sha256"] == a["guide_sha256"]
            and s["captured_at"] == a["guide_captured_at"], "guide content or capture changed")
    require(re.fullmatch(r"[0-9]{9}", a["guide_article_id"]), "invalid approved guide article ID")
    issuer_article(a["guide_url"], a["guide_article_id"])
    issuer_article(a["faq_url"], "005298915")
    require(a["effective_date"] == "2026-07-24" and
            re.search(r"(?i)\b(?:version|release|exam questions align)\b", a["release_line"]),
            "unexpected rename date or exam release")
    current = current or datetime.now(timezone.utc)
    require(current.date() >= date.fromisoformat(a["effective_date"]), "rename not effective")
    captured = official_snapshots.timestamp(a["faq_captured_at"], 90, current)
    require(captured.date() >= date.fromisoformat(a["effective_date"]), "rename proof predates effective date")
    guide = official_snapshots.relative_file(store, "snapshots/" + a["guide_sha256"] + ".bin")
    blob = guide.read_bytes()
    require(sha(blob) == a["guide_sha256"], "guide bytes changed")
    doc = vendor_syllabus.document(blob, s["content_type"])
    lines = {line.lstrip("# ").strip() for line in doc["lines"]}
    require(a["release_line"] in lines, "specific guide release not verified")
    status = vendor_syllabus.retirement(doc, a["new_title"], a["official_code"], current)
    require(a["lifecycle_status"] in {"active", "unknown"}
            and status["status"] == a["lifecycle_status"]
            and a["availability_line"] in lines
            and (a["availability_line"] == "Status: Active"
                 or a["availability_line"].startswith(("Registration fee:", "Delivery options:"))),
            "issuer exam lifecycle not verified as available")
    vendor_syllabus.enforce_available(store, evidence, current)
    proof = content_pack.read(proof_file(store, a["faq_sha256"]))
    require(sha(proof) == a["faq_sha256"], "issuer rename proof bytes changed")
    # Browser-rendered extraction retains the visible title, effective-date
    # heading, exact ordered old/new row and linked official credential.
    # Its raw capture bytes are independently pinned in the approval registry.
    require(a["faq_content_type"] == "application/json", "wrong FAQ evidence media type")
    from canonical_package import strict_loads
    faq = strict_loads(proof)
    require(isinstance(faq, dict) and set(faq) == {"title", "heading", "rows", "unchanged_statement"},
            "invalid render capture shape")
    require(faq["title"] == "Salesforce Certification Name Changes FAQ"
            and faq["heading"] == "Name Changes as of July 24, 2026"
            and isinstance(faq["rows"], list), "missing issuer FAQ title/effective date")
    require(all(isinstance(row, dict) and set(row) == {"number", "old", "new", "link"}
                and all(isinstance(x, str) and x.strip() for x in row.values())
                and row["number"].isdigit() for row in faq["rows"]),
            "invalid rename row")
    require(len({row["number"] for row in faq["rows"]}) == len(faq["rows"]),
            "duplicate rename row number")
    rows = [row for row in faq["rows"] if row["old"] == a["old_title"] or row["new"] == a["new_title"]]
    require(len(rows) == 1 and rows[0]["old"] == a["old_title"]
            and rows[0]["new"] == a["new_title"] and rows[0]["link"] == a["faq_link"],
            "exact issuer rename table row missing/ambiguous")
    require(sum(row["link"] == a["faq_link"] for row in faq["rows"]) == 1,
            "issuer link shared by another credential")
    # The linked Trailhead Academy host is used ONLY to check the visible
    # FAQ pointer (no network access or general vendor allowlist expansion).
    link = urlsplit(a["faq_link"])
    require(a["faq_link"].isascii() and not re.search(r"[\x00-\x20\x7f\\#]", a["faq_link"])
            and link.scheme == "https" and link.netloc == "trailheadacademy.salesforce.com"
            and re.fullmatch(r"/certificate/[A-Za-z0-9-]+", link.path)
            and not link.query and not link.fragment
            and link.path.endswith("---" + a["official_code"]),
            "issuer link does not establish exact official credential code")
    statement = faq["unchanged_statement"]
    require(isinstance(statement, str) and
            "The name change does not affect the underlying exam content or the annual maintenance requirements for these certifications." in statement
            and "Only the name of the certification is being updated" in statement,
            "issuer has not confirmed a name-only change")
    return objhash(a)
