#!/usr/bin/env python3
"""Research domains, domain mapping and exam facts for a new exam.

Given an exam code and a vendor, this script fetches the official
vendor exam guide and objectives, extracts the domains, builds
domains.json, builds the domain mapping (question to domain) and
builds the exam facts (facts.json), all from official vendor
sources only, with a receipt per source. It works for any vendor:
the vendor slug and the exam code are inputs, and the official
hosts for that vendor come from config/official_vendor_hosts.json.

Official sources only. A source URL must be HTTPS and its host
must be exactly one of the exam vendor's official hosts from the
config. Forums, blogs, dump sites and practice sites are never
sources: a URL on any other host is rejected and the run fails
closed. The hosts config is loaded the same way as
scripts/researched_keys.py: a missing or unreadable config fails
closed to no official hosts, so no URL is official.

No guessing. A domain is recorded only when the guide states it.
An objective is recorded only when the guide lists it. A fact is
recorded only when the guide states it. A mapping row is recorded
only when a question carries an explicit guide section
("guide_section" or "domain_key") that names an extracted domain;
no keyword matching and no token overlap is ever used. Anything
the official source does not settle is recorded in the report
(and in the mapping file) as needs owner, and is never invented.

Inputs:
- --exam: exam code, for example ACM-100.
- --vendor: vendor slug, lowercased, for example acme.
- --guide-url: official guide URL, HTTPS on an official vendor
  host. Repeatable; one guide per URL.
- --guide-file: local file holding the guide bytes for the
  matching --guide-url, in order. Use this for a local fixture
  guide (tests) or a locally supplied official file. When a
  guide file is given, the bytes are read locally and the
  receipt capture_mode is local_file_unverified_origin, the
  same mode scripts/capture_official_source.py uses: the file
  does not prove a download happened. Without --guide-file the
  URL is fetched live over HTTPS.
- --questions: optional site-format v2 file (or bare list) of
  questions to map. Only questions with an explicit
  guide_section are mapped.
- --out-dir: output directory. Writes domains.json, facts.json,
  research-report.json, receipts/<receipt-id>.source.json, and
  domain-mapping.json when --questions is given.
- --hosts-config: optional path to the official vendor hosts
  config. Default is config/official_vendor_hosts.json next to
  the skill root.

Exit codes: 0 the research files were written; 1 no domain could
be settled from an official source; 2 usage error, a missing or
unreadable hosts config, an unofficial guide URL, or a fetch or
read failure. Standard library only.

Output formats:
- domains.json matches the shape scripts/derive_domain_weights.py
  reads: {"exam", "vendor", "guide": {"source_url", "receipt_id"},
  "domains": [{"domain_key", "domain_name", "weight",
  "objectives": [{"number", "text", "testable"}], "source_url",
  "receipt_id"}], "receipts": [...], "needs_owner": [...]}.
- facts.json matches the shape scripts/add_exam_facts.py reads:
  {"exam", "vendor", "facts": [{"id", "text", "status",
  "receipt": {...}}], "needs_owner": [...]}.
- domain-mapping.json matches the shape
  scripts/map_exam_domains.py reads: {"exam", "vendor",
  "mappings": [{"question_key", "domain", "domain_key",
  "source", "citation"}], "unmapped": [{"question_key",
  "reason", "detail", "needs_owner"}], "needs_owner": [...]}.
"""
from __future__ import annotations

import argparse
import hashlib
import html as html_lib
import json
import re
import sys
from datetime import datetime, timedelta
from pathlib import Path
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, build_opener
from zoneinfo import ZoneInfo

sys.path.insert(0, str(Path(__file__).resolve().parent))

from capture_official_source import (
    VALIDITY_DAYS, find_quote_span, normalized_text, quote_in_text)

KARACHI_TZ = ZoneInfo("Asia/Karachi")
MAX_BYTES = 8 * 1024 * 1024
CONTENT_TYPES = ("text/html", "text/plain", "application/pdf")

DOMAIN_HEADING_RE = re.compile(
    r"^(?:Domain|Section|Module)\s+(\d+)\s*[:\-]\s*(.+?)\s*"
    r"(?:\((\d{1,3})%\))?\s*$", re.IGNORECASE)
DOMAIN_NUMBERED_RE = re.compile(
    r"^(\d+)\.\s+([^0-9].+?)\s*(?:\((\d{1,3})%\))?\s*$")
OBJECTIVE_RE = re.compile(r"^(\d+(?:\.\d+)+)\s+(.+?)\s*$")
NOT_INCLUDED_RE = re.compile(r"not included in the exam", re.IGNORECASE)

FACT_PATTERNS = (
    ("fact-code", re.compile(r"exam code:\s*([A-Za-z0-9][A-Za-z0-9._-]{1,40})", re.IGNORECASE)),
    ("fact-official_name", re.compile(r"official name:\s*(.+)", re.IGNORECASE)),
    ("fact-duration", re.compile(r"duration:\s*(\d+)\s*minutes", re.IGNORECASE)),
    ("fact-passing_score", re.compile(r"passing score(?: of|:)?\s*(\d+)", re.IGNORECASE)),
    ("fact-question_count_or_official_range",
     re.compile(r"(?:number of questions|question count):\s*(\d+)", re.IGNORECASE)),
    ("fact-skills_measured_or_version_date",
     re.compile(r"(?:version date|last updated|guide date):\s*(\d{4}-\d{2}-\d{2})", re.IGNORECASE)),
)

FACT_TEXT = {
    "fact-code": "Exam code: %s",
    "fact-official_name": "Official name: %s",
    "fact-duration": "Duration: %s minutes",
    "fact-passing_score": "Passing score of %s",
    "fact-question_count_or_official_range": "Number of questions: %s",
    "fact-skills_measured_or_version_date": "Version date: %s",
}


def load_official_vendor_hosts(config_path: Path) -> dict[str, tuple[str, ...]]:
    """Official hosts by vendor slug, or {} when unreadable.

    Same fail-closed rule as scripts/researched_keys.py: a
    missing or unreadable config means no vendor is official.
    """
    try:
        data = json.loads(config_path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    hosts = data.get("hosts") if isinstance(data, dict) else None
    if not isinstance(hosts, dict):
        return {}
    out: dict[str, tuple[str, ...]] = {}
    for vendor, names in hosts.items():
        if not isinstance(vendor, str) or not vendor.strip():
            continue
        if isinstance(names, list):
            out[vendor.strip().lower()] = tuple(
                str(n).strip().lower() for n in names if isinstance(n, str) and n.strip())
    return out


def _host(url: str) -> str:
    try:
        return (urlparse(str(url or "")).hostname or "").lower()
    except ValueError:
        return ""


def is_official_url(url: str, vendor: str, hosts: dict[str, tuple[str, ...]]) -> bool:
    """True only for HTTPS on an exact official host of the vendor."""
    try:
        parsed = urlparse(str(url or ""))
    except ValueError:
        return False
    if (parsed.scheme or "").lower() != "https":
        return False
    if parsed.username or parsed.password or parsed.port not in (None, 443):
        return False
    allowed = hosts.get(str(vendor or "").strip().lower())
    if not allowed:
        return False
    host = _host(url)
    return bool(host) and host in allowed


def fetch_guide(url: str) -> tuple[bytes, str, str]:
    """Fetch one official guide over HTTPS. Stdlib only."""
    req = Request(url, headers={
        "User-Agent": "CertPasslyResearch/1.0",
        "Accept-Encoding": "identity",
    })
    opener = build_opener()
    with opener.open(req, timeout=20) as response:
        final_url = response.geturl()
        content_type = response.headers.get_content_type().lower()
        if content_type not in CONTENT_TYPES:
            raise ValueError("guide is not HTML, plain text or PDF")
        blob = response.read(MAX_BYTES + 1)
        if len(blob) > MAX_BYTES:
            raise ValueError("guide exceeded size limit")
        return blob, content_type, final_url


def guide_text(blob: bytes, content_type: str) -> str:
    """Visible text of guide bytes, one line per source line."""
    if content_type == "application/pdf":
        try:
            import fitz  # PyMuPDF; present in the skill venv
        except ImportError as exc:
            raise ValueError(
                "PDF guide needs PyMuPDF and it is not installed; "
                "no text was extracted and no domain was invented") from exc
        doc = fitz.open(stream=blob, filetype="pdf")
        return "\n".join(page.get_text() for page in doc)
    text = blob.decode("utf-8-sig", errors="replace")
    if content_type == "text/html":
        text = re.sub(r"<(script|style)[^>]*>.*?</\1>", " ",
                      text, flags=re.IGNORECASE | re.DOTALL)
        text = re.sub(r"<[^>]+>", "\n", text)
        text = html_lib.unescape(text)
    return text


def _clean_heading_name(name: str) -> str:
    name = " ".join(name.split())
    return name


def parse_guide(text: str) -> tuple[list[dict], dict[str, str], list[str]]:
    """Domains, facts and needs-owner notes from guide text.

    Returns (domains, facts, needs_owner). Domains are in guide
    order. A heading without a weight gets weight None. A heading
    with no objectives is kept with an empty objectives list and
    a needs-owner note. Objectives marked not included in the
    exam are testable False.
    """
    domains: list[dict] = []
    current: dict | None = None
    needs_owner: list[str] = []
    lines = [line.strip() for line in text.splitlines()]
    for line in lines:
        if not line:
            continue
        heading = DOMAIN_HEADING_RE.match(line) or DOMAIN_NUMBERED_RE.match(line)
        if heading:
            number = heading.group(1)
            name = _clean_heading_name(heading.group(2))
            weight = heading.group(3)
            if any(d["domain_key"] == "D" + number for d in domains):
                needs_owner.append(
                    "duplicate domain number %s in the guide; "
                    "the second heading was not used" % number)
                current = None
                continue
            current = {
                "domain_key": "D" + number,
                "domain_name": name,
                "weight": int(weight) if weight is not None else None,
                "objectives": [],
            }
            domains.append(current)
            continue
        obj = OBJECTIVE_RE.match(line)
        if obj and current is not None:
            number, text_value = obj.group(1), " ".join(obj.group(2).split())
            testable = NOT_INCLUDED_RE.search(text_value) is None
            current["objectives"].append({
                "number": number,
                "text": text_value,
                "testable": testable,
            })
            continue
    facts: dict[str, str] = {}
    flat = "\n".join(lines)
    for fact_id, pattern in FACT_PATTERNS:
        match = pattern.search(flat)
        if match:
            facts[fact_id] = FACT_TEXT[fact_id] % match.group(1).strip()
    for domain in domains:
        if not domain["objectives"]:
            needs_owner.append(
                "domain %s (%s) lists no objectives in the guide"
                % (domain["domain_key"], domain["domain_name"]))
    weights = [d["weight"] for d in domains if d["weight"] is not None]
    if domains and weights and len(weights) != len(domains):
        needs_owner.append(
            "the guide states weights for %d of %d domains; "
            "the missing weights were left null, not derived"
            % (len(weights), len(domains)))
    if weights and len(weights) == len(domains) and sum(weights) != 100:
        needs_owner.append(
            "official domain weights sum to %d, not 100; "
            "the stated weights were kept, not adjusted" % sum(weights))
    return domains, facts, needs_owner


def make_receipt(url: str, blob: bytes, content_type: str,
                 mode: str, receipt_id: str, quote: str,
                 *, source_section: str | None = None,
                 claim: str | None = None,
                 saved_content_path: str | None = None) -> dict:
    """One receipt per source, in the single capture format.

    t84u MM-16: this producer used to write a different shape from
    scripts/capture_official_source.py (fetched_at, no
    saved_content_path, no capture-time quote check), so its
    receipts could never pass scripts/verify_saved_receipts.py.
    It now emits the same fields the verifier reads: captured_at,
    saved_content_path, the exact quote span in
    normalize_quote(normalized_text) coordinates, and an expiry
    (captured_at plus 90 days). fetched_at is kept as an alias for
    older readers. The quote is checked against the source bytes
    here, at production time, with the shared quote_in_text rule,
    so a fabricated quote is rejected before any receipt is
    written, instead of failing only at verification. The caller
    must save the bytes and set saved_content_path; a receipt
    without saved bytes is not verifiable.
    """
    if not blob or len(blob) > MAX_BYTES:
        raise ValueError("source must be nonempty and within size limit")
    if not quote or not quote.strip() or len(quote) > 250:
        raise ValueError("a short verbatim proof quote is required")
    text = normalized_text(blob, content_type)
    if not quote_in_text(quote, text):
        raise ValueError("provided quote does not appear in source visible text")
    captured = datetime.now(KARACHI_TZ)
    receipt = {
        "receipt_id": receipt_id,
        "source_url": url,
        "fetched_at": captured.isoformat(timespec="seconds"),
        "fetched_timezone": "Asia/Karachi",
        "captured_at": captured.isoformat(timespec="seconds"),
        "captured_timezone": "Asia/Karachi",
        "sha256": hashlib.sha256(blob).hexdigest(),
        "bytes": len(blob),
        "content_type": content_type,
        "capture_mode": mode,
        "quote": quote,
        "quote_present_in_saved_content": True,
        "quote_span": find_quote_span(text, quote),
        "quote_span_basis": "normalize_quote(normalized_text)",
        "validity_days": VALIDITY_DAYS,
        "expires_at": (captured + timedelta(days=VALIDITY_DAYS)).isoformat(timespec="seconds"),
        "saved_content_path": saved_content_path,
        "note": "A saved receipt is not an answer approval. It only proves "
                "the URL was fetched, the saved bytes hash to the recorded "
                "sha256, and the quote occurs in the saved content.",
    }
    if source_section:
        receipt["source_section"] = source_section
    if claim:
        receipt["claim"] = claim
    return receipt


def load_questions(path: Path) -> list[dict]:
    """Questions from a site v2 file or a bare JSON list."""
    data = json.loads(path.read_text(encoding="utf-8"))
    if isinstance(data, list):
        return [q for q in data if isinstance(q, dict)]
    if isinstance(data, dict) and isinstance(data.get("questions"), list):
        return [q for q in data["questions"] if isinstance(q, dict)]
    raise ValueError("questions file must be a site v2 file or a list of questions")


def build_mapping(questions: list[dict], domains: list[dict],
                  guide_url: str) -> tuple[list[dict], list[dict], list[str]]:
    """Mapping rows from explicit guide sections only, never guessed.

    A question is mapped only when its guide_section (or
    domain_key) names an extracted domain by key (D1), number
    (1) or exact domain name. Anything else is unmapped with a
    needs-owner note. Returns (mappings, unmapped, needs_owner).
    """
    by_key: dict[str, str] = {}
    by_number: dict[str, str] = {}
    by_name: dict[str, str] = {}
    for domain in domains:
        key = domain["domain_key"]
        by_key[key] = domain["domain_name"]
        by_number[key.lstrip("D")] = domain["domain_name"]
        by_name[domain["domain_name"].strip().lower()] = domain["domain_name"]
    mappings: list[dict] = []
    unmapped: list[dict] = []
    needs_owner: list[str] = []
    for question in questions:
        qid = str(question.get("question_key") or question.get("id") or "").strip()
        if not qid:
            needs_owner.append("a question entry names no question_key; it was not mapped")
            continue
        section = str(question.get("guide_section")
                      or question.get("domain_key")
                      or question.get("section") or "").strip()
        domain_name = None
        domain_key = None
        if section:
            if section in by_key:
                domain_key, domain_name = section, by_key[section]
            elif section in by_number:
                domain_name = by_number[section]
                domain_key = "D" + section
            elif section.lower() in by_name:
                domain_name = by_name[section.lower()]
                domain_key = next(
                    d["domain_key"] for d in domains
                    if d["domain_name"] == domain_name)
        if domain_name is None:
            if section:
                detail = ("guide section %s names no official domain" % section)
            else:
                detail = ("no guide section is recorded for this question")
            unmapped.append({"question_key": qid, "reason": "domain_unmapped",
                             "detail": detail, "needs_owner": True})
            needs_owner.append("%s: %s; needs owner" % (qid, detail))
            continue
        mappings.append({
            "question_key": qid,
            "domain": domain_name,
            "domain_key": domain_key,
            "source": "guide_section",
            "citation": guide_url,
        })
    return mappings, unmapped, needs_owner


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--exam", required=True, help="Exam code, for example ACM-100")
    ap.add_argument("--vendor", required=True, help="Vendor slug, for example acme")
    ap.add_argument("--guide-url", required=True, action="append",
                    help="Official guide URL, HTTPS on an official vendor host; repeatable")
    ap.add_argument("--guide-file", action="append", type=Path, default=[],
                    help="Local file holding the guide bytes for the matching "
                    "--guide-url, in order; local fixture or supplied file")
    ap.add_argument("--questions", type=Path,
                    help="Optional site v2 file or list of questions to map")
    ap.add_argument("--out-dir", required=True, type=Path)
    ap.add_argument("--hosts-config", type=Path, default=None,
                    help="Official vendor hosts config "
                    "(default: config/official_vendor_hosts.json next to the skill root)")
    args = ap.parse_args(argv)
    exam = str(args.exam).strip()
    vendor = str(args.vendor).strip().lower()
    if not exam or not vendor:
        print("ERROR: exam code and vendor are required", file=sys.stderr)
        return 2
    if args.guide_file and len(args.guide_file) != len(args.guide_url):
        print("ERROR: --guide-file count must match --guide-url count",
              file=sys.stderr)
        return 2
    config_path = args.hosts_config
    if config_path is None:
        config_path = Path(__file__).resolve().parents[1] / "config" / "official_vendor_hosts.json"
    if not config_path.is_file():
        print("ERROR: official vendor hosts config not found: %s; "
              "failing closed, no URL is official" % config_path, file=sys.stderr)
        return 2
    hosts = load_official_vendor_hosts(config_path)
    if vendor not in hosts or not hosts[vendor]:
        print("ERROR: vendor %s has no official hosts in %s; "
              "failing closed, no URL is official" % (vendor, config_path),
              file=sys.stderr)
        return 2
    for url in args.guide_url:
        if not is_official_url(url, vendor, hosts):
            print("ERROR: guide URL is not an official %s source: %s; "
                  "only HTTPS on an exact official host counts"
                  % (vendor, url), file=sys.stderr)
            return 2
    args.out_dir.mkdir(parents=True, exist_ok=True)
    receipts: list[dict] = []
    saved_blobs: list[tuple[str, bytes, str]] = []
    all_domains: list[dict] = []
    all_facts: dict[str, str] = {}
    needs_owner: list[str] = []
    try:
        for index, url in enumerate(args.guide_url):
            receipt_id = "%s-guide-%d" % (exam, index + 1)
            if args.guide_file:
                blob = args.guide_file[index].read_bytes()
                suffix = args.guide_file[index].suffix.lower()
                if suffix == ".pdf":
                    content_type = "application/pdf"
                elif suffix in (".html", ".htm"):
                    content_type = "text/html"
                else:
                    content_type = "text/plain"
                mode = "local_file_unverified_origin"
                final_url = url
            else:
                blob, content_type, final_url = fetch_guide(url)
                if not is_official_url(final_url, vendor, hosts):
                    print("ERROR: guide redirected to a non-official URL: %s"
                          % final_url, file=sys.stderr)
                    return 2
                mode = "downloaded"
            if not blob or len(blob) > MAX_BYTES:
                print("ERROR: guide source is empty or over the size limit: %s"
                      % url, file=sys.stderr)
                return 2
            text = guide_text(blob, content_type)
            domains, facts, notes = parse_guide(text)
            needs_owner.extend(notes)
            if not domains:
                needs_owner.append(
                    "no domain could be settled from %s; needs owner" % url)
                continue
            quote = next(
                ("Domain %s: %s" % (d["domain_key"].lstrip("D"), d["domain_name"])
                 for d in domains), "")
            receipt = make_receipt(final_url, blob, content_type, mode,
                                   receipt_id, quote[:250])
            receipts.append(receipt)
            saved_blobs.append((receipt_id, blob, content_type))
            for domain in domains:
                domain["source_url"] = final_url
                domain["receipt_id"] = receipt_id
            all_domains.extend(domains)
            for fact_id, fact_text_value in facts.items():
                if fact_id not in all_facts:
                    all_facts[fact_id] = fact_text_value
    except (OSError, ValueError, HTTPError, URLError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    if not all_domains:
        report = {
            "schema_version": 1, "exam": exam, "vendor": vendor,
            "status": "needs_owner",
            "reason": "no domain could be settled from an official source",
            "guide_urls": list(args.guide_url),
            "domain_count": 0, "fact_count": 0,
            "mapped_count": 0, "unmapped_count": 0,
            "receipts": receipts, "needs_owner": needs_owner,
        }
        (args.out_dir / "research-report.json").write_text(
            json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps({"status": "needs_owner", "domain_count": 0,
                          "needs_owner": needs_owner}))
        return 1
    first_receipt = receipts[0] if receipts else {}
    domains_doc = {
        "exam": exam,
        "vendor": vendor,
        "guide": {
            "source_url": args.guide_url[0],
            "receipt_id": first_receipt.get("receipt_id", ""),
        },
        "domains": all_domains,
        "receipts": receipts,
        "needs_owner": needs_owner,
    }
    facts_doc = {
        "exam": exam,
        "vendor": vendor,
        "facts": [
            {"id": fact_id, "text": text_value, "status": "verified",
             "receipt": {
                 "source_url": first_receipt.get("source_url", ""),
                 "sha256": first_receipt.get("sha256", ""),
                 "receipt_id": first_receipt.get("receipt_id", ""),
                 "fetched_at": first_receipt.get("fetched_at", ""),
             }}
            for fact_id, text_value in sorted(all_facts.items())
        ],
        "needs_owner": [
            "fact %s: not stated in the guide; needs owner" % fact_id
            for fact_id in ("fact-code", "fact-official_name", "fact-duration",
                            "fact-passing_score",
                            "fact-question_count_or_official_range",
                            "fact-skills_measured_or_version_date")
            if fact_id not in all_facts
        ],
    }
    (args.out_dir / "domains.json").write_text(
        json.dumps(domains_doc, indent=2) + "\n", encoding="utf-8")
    (args.out_dir / "facts.json").write_text(
        json.dumps(facts_doc, indent=2) + "\n", encoding="utf-8")
    receipts_dir = args.out_dir / "receipts"
    receipts_dir.mkdir(parents=True, exist_ok=True)
    # t84u MM-16: the guide bytes are saved next to the receipt
    # manifest, so the receipt is verifiable by
    # scripts/verify_saved_receipts.py. A manifest without saved
    # bytes could never be verified. An existing bytes file is
    # never overwritten; the run fails closed instead.
    extensions = {"text/html": ".html", "text/plain": ".txt",
                  "application/pdf": ".pdf"}
    for receipt_id, blob, content_type in saved_blobs:
        content_name = receipt_id + extensions.get(content_type, ".txt")
        content_path = receipts_dir / content_name
        if content_path.exists():
            print("ERROR: evidence record already exists; do not overwrite "
                  "a snapshot: %s" % content_path, file=sys.stderr)
            return 2
        content_path.write_bytes(blob)
    by_id = {receipt["receipt_id"]: receipt for receipt in receipts}
    for receipt_id, _blob, _content_type in saved_blobs:
        receipt = by_id[receipt_id]
        receipt["saved_content_path"] = (
            receipt_id + extensions.get(_content_type, ".txt"))
    for receipt in receipts:
        (receipts_dir / (receipt["receipt_id"] + ".source.json")).write_text(
            json.dumps(receipt, indent=2) + "\n", encoding="utf-8")
    mapped_count = 0
    unmapped_count = 0
    mapping_needs_owner: list[str] = []
    if args.questions is not None:
        try:
            questions = load_questions(args.questions)
        except (OSError, ValueError, json.JSONDecodeError) as exc:
            print("ERROR: %s" % exc, file=sys.stderr)
            return 2
        mappings, unmapped, mapping_needs_owner = build_mapping(
            questions, all_domains, args.guide_url[0])
        mapped_count = len(mappings)
        unmapped_count = len(unmapped)
        mapping_doc = {
            "exam": exam,
            "vendor": vendor,
            "mappings": mappings,
            "unmapped": unmapped,
            "needs_owner": mapping_needs_owner,
        }
        (args.out_dir / "domain-mapping.json").write_text(
            json.dumps(mapping_doc, indent=2) + "\n", encoding="utf-8")
    report = {
        "schema_version": 1, "exam": exam, "vendor": vendor,
        "status": "ok",
        "reason": "domains, facts and mapping built from official vendor sources only",
        "guide_urls": list(args.guide_url),
        "domain_count": len(all_domains),
        "fact_count": len(all_facts),
        "mapped_count": mapped_count,
        "unmapped_count": unmapped_count,
        "receipts": receipts,
        "needs_owner": needs_owner + mapping_needs_owner,
    }
    (args.out_dir / "research-report.json").write_text(
        json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps({
        "status": "ok", "exam": exam, "vendor": vendor,
        "domain_count": len(all_domains),
        "fact_count": len(all_facts),
        "mapped_count": mapped_count,
        "unmapped_count": unmapped_count,
        "needs_owner_count": len(report["needs_owner"]),
        "out_dir": str(args.out_dir),
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
