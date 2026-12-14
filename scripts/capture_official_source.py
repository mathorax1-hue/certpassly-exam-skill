#!/usr/bin/env python3
"""Capture a bounded official page or PDF with exact-byte SHA-256 evidence.

No answer inference, automatic key correction, human approval or publication.
A saved receipt is not an answer approval: it only proves that a URL was
fetched, that the saved bytes hash to the recorded sha256, and that the
verbatim quote occurs in the saved content. It never says a selected option
is correct. Use ONLY within a private workspace for real vendor pages.
Standard library only, except PDF text extraction, which uses PyMuPDF
(fitz) when it is installed and a small stdlib fallback otherwise.

Dates are recorded in Asia/Karachi (zoneinfo, stdlib), never UTC. The
receipt field is "captured_at" with a +05:00 offset and
"captured_timezone": "Asia/Karachi".

Official PDF sources are accepted, including an archived official PDF.
Host rule: the fetched URL must be on an official vendor host, or on the
recognized archive host web.archive.org carrying the official URL, for
example https://web.archive.org/web/20230414111259if_/https://www.vendor.example/guide.pdf
where the archived URL host is an official vendor host. Community blogs,
dump sites and third-party practice sites are never sources.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from zoneinfo import ZoneInfo
import hashlib
from html.parser import HTMLParser
import ipaddress
import json
from pathlib import Path
import re
import sys
from urllib.error import HTTPError, URLError
from urllib.parse import urlsplit
from urllib.request import Request, build_opener, HTTPRedirectHandler
import zlib

MAX_BYTES = 8 * 1024 * 1024
# A captured receipt is fresh for 90 days. After that it is stale and
# needs re-verification before it supports a new shipping decision
# (MM-03 receipt-record spec: a date from an old session does not
# count for a new shipping decision). Expiry is a note, not an
# integrity failure: the verifier reports it and the refresh tool
# re-checks the source.
VALIDITY_DAYS = 90
SAFE_ID = re.compile(r"^[a-zA-Z0-9][a-zA-Z0-9_-]{0,100}$")
KARACHI_TZ = ZoneInfo("Asia/Karachi")
ARCHIVE_HOSTS = ("web.archive.org",)
CONTENT_TYPES = ("text/html", "text/plain", "application/pdf")


def _host_allowed(host: str, allowed_hosts: list[str]) -> bool:
    allowed = [(h or "").strip().lower().rstrip(".") for h in allowed_hosts]
    return any(host == h or host.endswith("." + h) for h in allowed if "." in h)


def archived_official_url(url: str, allowed_hosts: list[str]) -> str | None:
    """Return the official URL carried inside an archive URL, else None.

    Only web.archive.org is a recognized archive host. The archived URL
    must itself be an HTTPS URL on an official vendor host. Anything else
    (a blog, a dump site, a practice site) returns None.
    """
    p = urlsplit(url)
    host = (p.hostname or "").lower().rstrip(".")
    if host not in ARCHIVE_HOSTS:
        return None
    rest = url.split("://", 1)[1] if "://" in url else ""
    match = re.search(r"https?://[^\s\"'<>]+", rest)
    if not match:
        return None
    inner = match.group(0).rstrip("/")
    inner_p = urlsplit(inner)
    inner_host = (inner_p.hostname or "").lower().rstrip(".")
    if inner_p.scheme != "https" or not inner_host:
        return None
    try:
        ipaddress.ip_address(inner_host)
    except ValueError:
        pass
    else:
        return None
    if inner_p.username or inner_p.password or inner_p.port not in (None, 443):
        return None
    if not _host_allowed(inner_host, allowed_hosts):
        return None
    return inner


def validate_url(url: str, allowed_hosts: list[str]) -> str:
    """Exact hostname/subdomain match, no credentials, URL IPs, non-HTTPS or ports.

    An archive URL on web.archive.org passes only when the official URL it
    carries is on an allowlisted vendor host (see archived_official_url).
    """
    if not isinstance(url, str) or any(ord(c) < 32 for c in url):
        raise ValueError("invalid URL")
    p = urlsplit(url)
    host = (p.hostname or "").lower().rstrip(".")
    allowed = [(h or "").strip().lower().rstrip(".") for h in allowed_hosts]
    if (p.scheme != "https" or not host or p.username or p.password
            or p.port not in (None, 443) or not allowed):
        raise ValueError("HTTPS URL, allowlisted host and no credentials required")
    try:
        ipaddress.ip_address(host)
    except ValueError:
        pass
    else:
        raise ValueError("IP-literal URL forbidden")
    if host in ARCHIVE_HOSTS:
        if archived_official_url(url, allowed_hosts) is None:
            raise ValueError("archive URL does not carry an allowlisted official URL")
        return url
    if not _host_allowed(host, allowed_hosts):
        raise ValueError("URL host is not on the official-vendor allowlist")
    return url


class SafeRedirects(HTTPRedirectHandler):
    def __init__(self, allowed_hosts: list[str]):
        self.allowed_hosts = allowed_hosts
        super().__init__()

    def redirect_request(self, req, fp, code, msg, headers, newurl):
        validate_url(newurl, self.allowed_hosts)
        return super().redirect_request(req, fp, code, msg, headers, newurl)


class VisibleText(HTMLParser):
    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.hidden = 0
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        if tag in ("script", "style", "head", "template", "svg", "noscript"):
            self.hidden += 1

    def handle_endtag(self, tag):
        if tag in ("script", "style", "head", "template", "svg", "noscript"):
            self.hidden = max(0, self.hidden - 1)

    def handle_data(self, data):
        if not self.hidden:
            self.parts.append(data)


def _pdf_fallback_text(blob: bytes) -> str:
    """Best-effort stdlib text extraction from a PDF, used only without fitz.

    Decompresses FlateDecode streams and reads literal and hex strings.
    It is not a full PDF parser; PyMuPDF is the real extractor.
    """
    parts: list[str] = []
    for match in re.finditer(rb"stream\r?\n(.*?)endstream", blob, re.S):
        raw = match.group(1)
        try:
            raw = zlib.decompress(raw)
        except zlib.error:
            pass
        for lit in re.finditer(rb"\((?:[^()\\]|\\.)*\)", raw):
            text = lit.group(0)[1:-1]
            text = re.sub(rb"\\([nrtbf()\\])", lambda m: {b"n": b"\n", b"r": b"\r", b"t": b"\t", b"b": b"\b", b"f": b"\f"}.get(m.group(1), m.group(1)), text)
            parts.append(text.decode("utf-8", errors="replace"))
        for hx in re.finditer(rb"<([0-9A-Fa-f\s]+)>", raw):
            cleaned = re.sub(rb"\s+", b"", hx.group(1))
            if len(cleaned) % 2 == 0 and cleaned:
                try:
                    parts.append(bytes.fromhex(cleaned.decode("ascii")).decode("utf-8", errors="replace"))
                except ValueError:
                    pass
    return "\n".join(parts)


def extract_pdf_text(blob: bytes) -> str:
    """Extract text from PDF bytes with PyMuPDF, else the stdlib fallback."""
    try:
        import fitz  # PyMuPDF; present in the skill venv
        doc = fitz.open(stream=blob, filetype="pdf")
        return "\n".join(page.get_text() for page in doc)
    except Exception:
        return _pdf_fallback_text(blob)


def normalized_text(blob: bytes, content_type: str) -> str:
    if content_type == "application/pdf":
        text = extract_pdf_text(blob)
    else:
        text = blob.decode("utf-8-sig", errors="replace")
        if content_type == "text/html":
            parser = VisibleText()
            parser.feed(text)
            text = " ".join(parser.parts)
    return " ".join(text.split())


def normalize_quote(quote: str) -> str:
    """The single quote normal form shared by both receipt paths.

    ORDER-012 item 3 (p039): a quote is compared whitespace-collapsed
    and lowercased, so a quote differing only in case or spacing
    still matches the saved text it came from. The comparison is a
    matching rule, not a guess: the normalized quote must still occur
    in the saved content; only the case/spacing tolerance is shared.
    answer_research._receipt_supports and verify_saved_receipts both
    use quote_in_text below (built on this form), so the two paths
    cannot drift apart again.
    """
    return " ".join(str(quote or "").split()).lower()


def quote_in_text(quote: str, text: str) -> bool:
    """True when the quote occurs in the text, under normalize_quote.

    ORDER-012 item 3 (p039): the single shared quote-matching rule
    for both receipt paths. An empty quote never matches.
    """
    want = normalize_quote(quote)
    if not want:
        return False
    return want in normalize_quote(text)


def find_quote_span(text: str, quote: str) -> dict | None:
    """Exact character span of the quote in the normalized text.

    The span is in normalize_quote(text) coordinates: the text is
    whitespace-collapsed and lowercased first, then the normalized
    quote is located in it. The verifier checks the same span in the
    same coordinates, so a quote that was moved, reworded or cut
    fails even when some words of it still occur elsewhere. Returns
    None when the quote does not occur in the text.
    """
    want = normalize_quote(quote)
    if not want:
        return None
    lowered = normalize_quote(text)
    start = lowered.find(want)
    if start < 0:
        return None
    return {"start": start, "end": start + len(want)}


def receipt_from_bytes(url: str, blob: bytes, quote: str, allowed_hosts: list[str],
                       *, content_type: str = "text/html", mode: str = "downloaded",
                       source_section: str | None = None,
                       claim: str | None = None) -> dict:
    validate_url(url, allowed_hosts)
    if content_type not in CONTENT_TYPES:
        raise ValueError("not an HTML, plain-text or PDF source")
    if not blob or len(blob) > MAX_BYTES:
        raise ValueError("source must be nonempty and within size limit")
    if not quote or not quote.strip() or len(quote) > 250:
        raise ValueError("a short verbatim proof quote is required")
    # ORDER-012 item 3 (p039): the capture-time quote check uses the
    # same shared rule the verifier and answer_research use, so a
    # receipt captured here is judged the same way later.
    text = normalized_text(blob, content_type)
    found = quote_in_text(quote, text)
    if not found:
        raise ValueError("provided quote does not appear in source visible text")
    span = find_quote_span(text, quote)
    captured = datetime.now(KARACHI_TZ)
    if mode not in ("downloaded", "local_file_unverified_origin"):
        raise ValueError("invalid capture mode")
    archived = archived_official_url(url, allowed_hosts)
    receipt = {
        "source_url": url,
        "archived_official_url": archived,
        "sha256": hashlib.sha256(blob).hexdigest(),
        "bytes": len(blob),
        "captured_at": captured.isoformat(timespec="seconds"),
        "captured_timezone": "Asia/Karachi",
        "content_type": content_type,
        "capture_mode": mode,
        "quote": quote,
        "quote_present_in_saved_content": found,
        "quote_span": span,
        "quote_span_basis": "normalize_quote(normalized_text)",
        "validity_days": VALIDITY_DAYS,
        "expires_at": (captured + timedelta(days=VALIDITY_DAYS)).isoformat(timespec="seconds"),
        "official_domain_allowlist": allowed_hosts,
        "note": "A saved receipt is not an answer approval. It only proves the URL was fetched, the saved bytes hash to the recorded sha256, and the quote occurs in the saved content.",
    }
    if source_section:
        receipt["source_section"] = source_section
    if claim:
        receipt["claim"] = claim
    return receipt


def download(url: str, allowed_hosts: list[str], timeout: int = 20) -> tuple[bytes, str, str]:
    validate_url(url, allowed_hosts)
    opener = build_opener(SafeRedirects(allowed_hosts))
    req = Request(url, headers={"User-Agent": "CertPasslyEvidenceCapture/1.0", "Accept-Encoding": "identity"})
    with opener.open(req, timeout=timeout) as response:
        final_url = response.geturl()
        validate_url(final_url, allowed_hosts)
        content_type = response.headers.get_content_type().lower()
        if content_type not in CONTENT_TYPES:
            raise ValueError("source is not HTML, plain text or PDF")
        blob = response.read(MAX_BYTES + 1)
        if len(blob) > MAX_BYTES:
            raise ValueError("source exceeded size limit")
        return blob, content_type, final_url


def save_private_capture(output_dir: Path, identifier: str, blob: bytes, receipt: dict) -> Path:
    if not SAFE_ID.fullmatch(identifier):
        raise ValueError("unsafe evidence identifier")
    output_dir.mkdir(parents=True, exist_ok=True)
    extension = {".html": ".html", "text/html": ".html", "text/plain": ".txt",
                 "application/pdf": ".pdf"}.get(receipt["content_type"], ".txt")
    page = output_dir / (identifier + extension)
    manifest = output_dir / (identifier + ".source.json")
    if page.exists() or manifest.exists():
        raise ValueError("evidence record already exists; do not overwrite a snapshot")
    page.write_bytes(blob)
    receipt = {**receipt, "saved_content_path": page.name}
    manifest.write_text(json.dumps(receipt, indent=2, ensure_ascii=False) + "\n", encoding="utf-8")
    return manifest


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--url", required=True, help="Current official vendor HTTPS page or PDF; an archived official PDF is accepted as a web.archive.org URL carrying the official URL")
    parser.add_argument("--allow-host", action="append", required=True, help="Exact official hostname, repeatable")
    parser.add_argument("--id", required=True, help="Safe unique evidence ID")
    parser.add_argument("--quote", required=True, help="Short exact passage found in saved page visible text")
    parser.add_argument("--private-output-dir", type=Path, required=True)
    parser.add_argument("--offline-file", type=Path, help="Locally supplied bytes; does NOT assert download provenance")
    args = parser.parse_args(argv)
    try:
        validate_url(args.url, args.allow_host)
        if args.offline_file:
            blob = args.offline_file.read_bytes()
            suffix = args.offline_file.suffix.lower()
            if suffix == ".pdf":
                content_type = "application/pdf"
            elif suffix in (".html", ".htm"):
                content_type = "text/html"
            else:
                content_type = "text/plain"
            mode = "local_file_unverified_origin"
            final_url = args.url
        else:
            blob, content_type, final_url = download(args.url, args.allow_host)
            mode = "downloaded"
        receipt = receipt_from_bytes(final_url, blob, args.quote, args.allow_host,
                                     content_type=content_type, mode=mode)
        result = save_private_capture(args.private_output_dir, args.id, blob, receipt)
        print(json.dumps({"status": "captured_not_answer_approved", "receipt_path": str(result)}))
        return 0
    except (ValueError, OSError, HTTPError, URLError) as exc:
        print("BLOCKED: " + str(exc), file=sys.stderr)
        return 2


if __name__ == "__main__":
    sys.exit(main())
