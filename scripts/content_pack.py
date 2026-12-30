"""Private official-source capture and offline draft Content Pack v1 validation."""
import argparse
from datetime import datetime, timezone
from decimal import Decimal
import hashlib
import http.client
import ipaddress
import json
import math
import os
from pathlib import Path
import re
import signal
import socket
import ssl
import sys
import unicodedata
from urllib.parse import urljoin, urlsplit

from jsonschema import Draft202012Validator
from canonical_package import strict_loads
from capture_official_source import normalized_text

ROOT = Path(__file__).resolve().parents[1]
HOSTS = json.loads((ROOT / "config/official_vendor_hosts.json").read_text())["hosts"]
for _vendor, _hosts in json.loads((ROOT / "config/official_vendor_hosts.json").read_text()).get("syllabus_hosts", {}).items():
    HOSTS[_vendor] = list(dict.fromkeys(HOSTS.get(_vendor, []) + _hosts))
LIMIT = 8 * 1024 * 1024
TYPES = ("text/plain", "text/html", "application/pdf")
FILES = {"vendor": "vendor", "certifications": "certification",
         "exam-pages": "exam-page", "study-guides": "study-guide"}


def check(ok, reason):
    if not ok:
        raise ValueError(reason)


def official(url, vendor):
    check(isinstance(url, str) and url.isascii() and not re.search(r"[\x00-\x20\x7f\\#]", url), "unsafe URL")
    parts = urlsplit(url)
    check(parts.scheme == "https" and parts.hostname in HOSTS.get(vendor, [])
          and parts.netloc.lower() in (parts.hostname, parts.hostname + ":443"), "unapproved official URL")
    return parts


def connect(host):
    addresses = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    for *_, address in addresses:
        ip = ipaddress.ip_address(address[0])
        check(ip.is_global and not ip.is_multicast and not ip.is_reserved
              and not getattr(ip, "ipv4_mapped", None), "non-public address")
    check(addresses, "no address")
    family, kind, proto, _, address = addresses[0]
    # Connect to the checked sockaddr without another lookup. TLS still checks the DNS name.
    context = ssl.create_default_context()
    conn = http.client.HTTPSConnection(host, timeout=10, context=context)
    with socket.socket(family, kind, proto) as raw:
        raw.settimeout(10)
        raw.connect(address)
        conn.sock = context.wrap_socket(raw, server_hostname=host)
    return conn


def download(url, vendor):
    for _ in range(5):
        parts = official(url, vendor)
        conn = connect(parts.hostname)
        try:
            conn.request("GET", (parts.path or "/") + ("?" + parts.query if parts.query else ""),
                         headers={"Accept-Encoding": "identity"})
            with conn.getresponse() as response:
                if response.status in (301, 302, 303, 307, 308):
                    location = response.getheader("Location")
                    check(location and not re.search(r"[\s\\]", location), "unsafe redirect")
                    url = urljoin(url, location)
                    official(url, vendor)
                    continue
                mime = response.headers.get_content_type()
                check(response.status == 200 and response.getheader("Content-Type") and mime in TYPES
                      and response.getheader("Content-Encoding", "identity") == "identity", "unsupported response")
                size = response.getheader("Content-Length")
                check(size is None or 0 < int(size) <= LIMIT, "invalid response size")
                blob = response.read(LIMIT + 1)
                check(0 < len(blob) <= LIMIT and (size is None or int(size) == len(blob)), "invalid snapshot size")
                return url, mime, blob
        finally:
            conn.close()
    raise ValueError("redirect limit")


def capture(root, vendor, url, source_id):
    check(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_.-]{0,119}", source_id), "invalid source ID")
    folder = root / "snapshots"
    check(root.is_dir() and not root.is_symlink() and not folder.is_symlink(), "unsafe snapshot directory")
    final, mime, blob = download(url, vendor)
    digest = hashlib.sha256(blob).hexdigest()
    folder.mkdir(mode=0o700, exist_ok=True)
    path = folder / (digest + ".bin")
    with os.fdopen(os.open(path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o400), "wb") as out:
        out.write(blob)
    return dict(id=source_id, url=final, sha256=digest, content_type=mime,
                captured_at=datetime.now(timezone.utc).isoformat())


def read(path):
    check(not path.is_symlink() and path.is_file() and 0 < path.stat().st_size <= LIMIT, "invalid input file")
    return path.read_bytes()


def unique(values):
    values = list(values)
    check(len(values) == len(set(values)), "duplicate identifier or SEO field")
    return set(values)


def index(rows):
    unique(row["id"] for row in rows)
    return {row["id"]: row for row in rows}


def walk(obj):
    yield obj
    if isinstance(obj, (list, dict)):
        for value in obj.values() if isinstance(obj, dict) else obj:
            yield from walk(value)


CLAIM = re.compile(
    r"(?<![a-z])cka(?![a-z])|certified\s+kubernetes\s+administrator|guarantee[ds]?\s+(?:you\s+)?(?:will\s+)?(?:a\s+)?(?:exam\s+)?(?:pass|success)"
    r"|(?:pass|success)\s+guaranteed|100\s*%\s*(?:pass|success)|(?:real|actual)\s+(?:exam\s+)?dumps?"
    r"|leaked\s+(?:exam\s+)?questions?|official(?:ly)?\s+(?:affiliat|endors|partner)"
    r"|(?:affiliated\s+with|endorsed\s+by|vendor\s+endorsed)\b", re.I)


def structured(page):
    nodes = page["structured_data"]
    check(not nodes or not page["seo"]["robots"].startswith("noindex"), "noindex JSON-LD")
    for node in nodes:
        kind = node["@type"]
        nested = []
        if kind == "Article":
            check(page["type"] == "study_guide" and all(node.get(k) == {"@id": "/#organization"}
                  for k in ("author", "publisher")), "invalid Article")
        elif kind == "Product":
            offer = node.get("offers")
            check(isinstance(offer, dict) and offer.get("@type") == "Offer"
                  and re.fullmatch(r"[A-Z]{3}", str(offer.get("priceCurrency", "")))
                  and re.fullmatch(r"\d+(?:\.\d+)?", str(offer.get("price", "")))
                  and Decimal(str(offer["price"])) > 0
                  and re.fullmatch(r"https://[A-Za-z0-9.-]+(?:/[^\s\\]*)?", str(offer.get("url", ""))), "invalid Offer")
            nested.append(offer)
        elif kind == "BreadcrumbList":
            items = node.get("itemListElement", [])
            check(isinstance(items, list) and all(isinstance(i, dict) and i.get("@type") == "ListItem"
                  for i in items), "invalid breadcrumbs")
            nested.extend(items)
        else:
            raise ValueError("invalid JSON-LD type")
        for obj in walk(node):
            if isinstance(obj, dict):
                check(not {"aggregateRating", "review", "brand", "@graph"} & obj.keys()
                      and ("@type" not in obj or obj is node or any(obj is n for n in nested))
                      and obj.get("@context", "https://schema.org") == "https://schema.org", "unsafe JSON-LD")


def domains(exam):
    rows = exam["domains"]
    weights = [d["weight"] for d in rows]
    for d in rows:
        lo, hi, w = d["weight_min"], d["weight_max"], d["weight"]
        check(lo <= hi and (w is None or lo <= w <= hi), "domain range")
    if None in weights:
        check(all(w is None for w in weights)
              and sum(Decimal(str(d["weight_min"])) for d in rows) <= 100
              <= sum(Decimal(str(d["weight_max"])) for d in rows), "inconsistent ranges")
    else:
        check(abs(sum(Decimal(str(w)) for w in weights) - 100) <= Decimal("0.01"), "domain total")
    return unique(d["id"] for d in rows)


def validate(root):
    check(not root.is_symlink() and not (root / "snapshots").is_symlink(), "unsafe directory")
    def load(name):
        return strict_loads(read(root / (name + ".json")).decode("utf-8"))

    groups = {}
    for name, schema_name in FILES.items():
        schema = json.loads((ROOT / "schemas/content-pack" / (schema_name + ".schema.json")).read_text())
        if name == "vendor":
            common = schema["properties"]
        validator = Draft202012Validator(schema)
        rows = [load(name)] if name == "vendor" else load(name)
        check(isinstance(rows, list), "expected page array")
        for page in rows:
            error = next(validator.iter_errors(page), None)
            check(error is None, name + " schema " + (error.json_path if error else ""))
        groups[name] = rows
    vendor = groups["vendor"][0]
    slug = vendor["slug"]
    pages = sum(groups.values(), [])
    index(pages)
    for field in ("canonical_path", "title", "primary_keyword"):
        unique((p["locale"], " ".join(p["seo"][field].casefold().split())) for p in pages)
    sheet = load("facts")
    check(isinstance(sheet, dict) and set(sheet) == {"facts", "sources"}, "invalid fact sheet")
    for key in ("facts", "sources"):
        check(Draft202012Validator(common[key]).is_valid(sheet[key]), "invalid " + key)
    sources, facts = index(sheet["sources"]), index(sheet["facts"])
    import cisco_wlcor_scope
    exam_codes = [e["exam_code"] for e in groups["exam-pages"]]
    exact_cisco = False
    cisco_rows = None
    texts = {}
    for sid, source in sources.items():
        if cisco_wlcor_scope.content_source(source, slug, exam_codes):
            exact_cisco = True
        else:
            official(source["url"], slug)
        digest = source["sha256"]
        blob = read(root / "snapshots" / (digest + ".bin"))
        check(hashlib.sha256(blob).hexdigest() == digest, "snapshot hash mismatch")
        if source["url"] == cisco_wlcor_scope.URL:
            cisco_rows = cisco_wlcor_scope.parse(blob)
        texts[sid] = normalized_text(blob, source["content_type"])
    if cisco_wlcor_scope.EXAM in exam_codes:
        check(exact_cisco and len(sources) == 1, "exact WLCOR source must be sole source")
    for fact in facts.values():
        sid = fact["source_id"]
        quote = " ".join(fact["quote"].split())
        supported = bool(sid in sources and quote and quote in texts[sid])
        if not supported and sid in sources and quote and sources[sid]["content_type"] == "text/html":
            from vendor_syllabus import structured_quotes
            source = sources[sid]
            supported = quote in structured_quotes(read(root / "snapshots" / (source["sha256"] + ".bin")),
                                                   source["content_type"])
        check(sid in sources and fact["source_url"] == sources[sid]["url"]
              and supported, "unverified quote or source")
    for link in vendor["official_links"]:
        if not (exact_cisco and link["url"] == cisco_wlcor_scope.URL):
            official(link["url"], slug)
    certs, exams = index(groups["certifications"]), index(groups["exam-pages"])
    check(unique(vendor["certification_ids"]) == certs.keys(), "vendor certifications")
    for cert in certs.values():
        check(unique(cert["exam_ids"]) <= exams.keys(), "unknown exam")
    domain_ids = {}
    for eid, exam in exams.items():
        check(unique(exam["certification_ids"]) == {cid for cid, c in certs.items() if eid in c["exam_ids"]},
              "exam certification mismatch")
        domain_ids[eid] = domains(exam)
        if exam["exam_code"] == cisco_wlcor_scope.EXAM:
            expected = [{"id": d["id"], "title": d["name"], "weight": d["weight"],
                         "weight_min": d["weight_min"], "weight_max": d["weight_max"],
                         "objectives": [{"id": f"{d['id']}-objective-{j}", "text": t}
                                        for j, t in enumerate(d["objectives"], 1)], "fact_ids": ["fact-" + d["id"]]}
                        for d in cisco_rows]
            check(exam["domains"] == expected, "exact WLCOR domain/objective mismatch")
    for guide in groups["study-guides"]:
        eid = guide["exam_id"]
        check(eid in exams and guide["exam_code"] == exams[eid]["exam_code"], "guide exam mismatch")
        check(unique(s["domain_id"] for s in guide["domain_sections"]) <= domain_ids[eid]
              and all(unique(s["domain_ids"]) <= domain_ids[eid] for s in guide["study_plan"]), "guide domains")
    used = {"sources": set(), "facts": set()}
    for page in pages:
        check(page is vendor or page["vendor_id"] == vendor["id"], "vendor mismatch")
        for key, canonical in (("sources", sources), ("facts", facts)):
            for ident, row in index(page[key]).items():
                check(ident in canonical and json.dumps(row, sort_keys=True, allow_nan=False)
                      == json.dumps(canonical[ident], sort_keys=True, allow_nan=False), "fact sheet mismatch")
                used[key].add(ident)
        local = index(page["facts"])
        local_sources = index(page["sources"])
        check(all(f["source_id"] in local_sources for f in local.values()), "missing page source")
        check(all(v is None or v in local for v in page.get("details", {}).values()), "unresolved detail")
        for obj in walk(page):
            if isinstance(obj, dict) and "fact_ids" in obj:
                check(isinstance(obj["fact_ids"], list) and unique(obj["fact_ids"]) <= local.keys(), "unresolved fact")
            if isinstance(obj, list) and obj and all(isinstance(i, dict) and "id" in i for i in obj):
                index(obj)
            if isinstance(obj, str):
                check(obj.strip() and (obj == page["disclaimer"] or not CLAIM.search(re.sub(r"[-_]+", " ", unicodedata.normalize("NFKC", obj)))),
                      "held content or forbidden claim")
            if isinstance(obj, float):
                check(math.isfinite(obj), "invalid number")
        path = page.get("logo", {}).get("local_path")
        check(path is None or not {"", ".", ".."} & set(path[1:].split("/")), "unsafe logo")
        structured(page)
    check(used["sources"] == sources.keys() and used["facts"] == facts.keys(), "unused fact sheet rows")
    return dict(status="valid_draft", pages=len(pages), facts=len(facts), sources=len(sources))


def timeout(*_):
    raise TimeoutError("capture deadline")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="action", required=True)
    fetch = commands.add_parser("fetch")
    fetch.add_argument("root", type=Path)
    fetch.add_argument("vendor", choices=sorted(HOSTS))
    fetch.add_argument("source_id")
    fetch.add_argument("url")
    commands.add_parser("validate").add_argument("root", type=Path)
    args = parser.parse_args()
    try:
        if args.action == "fetch":
            signal.signal(signal.SIGALRM, timeout)
            signal.alarm(30)
            result = capture(args.root, args.vendor, args.url, args.source_id)
        else:
            result = validate(args.root)
        print(json.dumps(result, sort_keys=True))
        return 0
    except (OSError, ValueError, TypeError, KeyError, RuntimeError, http.client.HTTPException) as exc:
        print(json.dumps(dict(status="held", error=type(exc).__name__)), file=sys.stderr)
        return 1


if __name__ == "__main__":
    sys.exit(main())
