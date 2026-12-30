"""Exact review-only WLCOR v1.0 scored PDF scope.

The one captured issuer PDF is explicitly pinned; its linked HTML gives 95%
instead of 100%, so this code does not clear the issuer conflict or adopt a pin.
No generic hostname approval is granted.
"""
from __future__ import annotations
import hashlib
import re

URL = "https://learningcontent.cisco.com/documents/marketing/exam-topics/350-101-WLCOR-v1.0.pdf"
SHA256 = "ad407dc3bdc648ffcdf4a83f196d760ede4b5187d26cf393e2c598bdc77b6594"
VENDOR = "cisco"
EXAM = "350-101-ORIGINAL-20261230"
CODE = "350-101"
TITLE = "Implementing and Operating Cisco Wireless Core Technologies v1.0"
MIME = "application/pdf"
SOURCE_ID = "official-" + SHA256[:16]
DOMAINS = (
    ("RF Fundamentals", 15, ("1.1", "1.2", "1.2.a", "1.2.b", "1.2.c", "1.2.d", "1.3", "1.4")),
    ("802.11 Technology Fundamentals", 10, ("2.1", "2.1.a", "2.1.b", "2.1.c", "2.2", "2.2.a", "2.2.b", "2.2.c", "2.3", "2.3.a", "2.3.b", "2.3.c", "2.3.d", "2.3.e")),
    ("Wireless Network Implementation", 10, ("3.1", "3.1.a", "3.1.b", "3.1.c", "3.1.d", "3.2", "3.3")),
    ("Wireless Network Operation", 20, ("4.1", "4.2", "4.3", "4.4", "4.5")),
    ("Client Connectivity Configuration", 20, ("5.1", "5.2", "5.3", "5.4", "5.5")),
    ("Wireless Monitoring and Management", 15, ("6.1", "6.2", "6.3", "6.4")),
    ("Automation and AI", 10, ("7.1", "7.2", "7.3", "7.4", "7.5", "7.6")),
)
FOOTER = "2025 Cisco Systems, Inc. This document is Cisco Public."
BOUNDARY = "of the exam and for clarity purposes, the guidelines below may change at any time without notice."

def require(ok, reason):
    if not ok:
        raise ValueError("WLCOR exact PDF: " + reason)

def is_entry(entry):
    relevant = entry.get("exam_code") == EXAM or URL in (entry.get("url"), entry.get("final_url"))
    if not relevant:
        return False
    require(all(entry.get(k) == v for k, v in {
        "exam_code": EXAM, "vendor": VENDOR, "official_code": CODE,
        "official_title": TITLE, "url": URL, "final_url": URL,
        "sha256": SHA256, "content_type": MIME,
    }.items()), "scope, URL, identity, version or hash mismatch")
    return True

def is_blob(blob, mime, vendor, title):
    if hashlib.sha256(blob).hexdigest() != SHA256:
        return False
    require((mime, vendor, title) == (MIME, VENDOR, TITLE), "blob identity mismatch")
    return True

def _geometry(blob):
    import fitz
    require(blob.startswith(b"%PDF-"), "not a PDF")
    out = []
    with fitz.open(stream=blob, filetype="pdf") as doc:
        require(len(doc) == 2, "page count")
        for page_no, page in enumerate(doc, 1):
            lines = []
            for block in page.get_text("dict")["blocks"]:
                for line in block.get("lines", []):
                    value = " ".join("".join(s["text"] for s in line["spans"]).split())
                    if value:
                        x, y, _, _ = line["bbox"]
                        lines.append((y, x, value))
            footer = [v for y, x, v in lines if y > 720]
            require(sorted(footer) == sorted([FOOTER, f"Page {page_no}"]), "page footer/year or unexpected footer")
            groups = []
            for y, x, value in sorted((y, x, v) for y, x, v in lines if y <= 720):
                if not groups or abs(y - groups[-1][0]) > 0.7:
                    groups.append([y, []])
                groups[-1][1].append((x, value))
            out.append([sorted(group[1]) for group in groups])
    return out

def _rows(pages):
    # Accept only this document's three-column domain headings, numbered
    # subordinate rows and the two actually observed wrapped objective lines.
    require(len(pages) == 2, "page count")
    preamble = [" ".join(t for _, t in row) for row in pages[0]]
    require(preamble.count(TITLE + " (" + CODE + ")") == 1, "title, code or version")
    require(preamble.count(BOUNDARY) == 1, "scored section boundary")
    start = preamble.index(BOUNDARY) + 1
    require(not any(re.match(r"^\d+%", t) for t in preamble[:start]), "unscheduled domain before boundary")
    require("120-minute exam" in " ".join(preamble[:start]), "duration description")
    rows = []
    found = []
    continuation = set()
    last = None
    for row in pages[0][start:] + pages[1]:
        values = [t for _, t in row]
        cols = [round(x / 36) * 36 for x, _ in row]
        require(all(abs(x-c) <= 0.5 for (x, _), c in zip(row, cols)), "off-grid scoring or objective column")
        if cols == [72, 108, 144]:
            n = len(rows)
            require(n < len(DOMAINS), "extra scored domain")
            name, weight, ids = DOMAINS[n]
            require(values == [f"{weight}%", f"{n+1}.0", name], "wrong domain, number or exact weight")
            if rows:
                require(tuple(found) == DOMAINS[n-1][2], "missing, duplicate or out-of-order objectives")
            rows.append({"id": f"domain-{n+1}", "name": values[2], "weight": int(values[0][:-1]),
                         "weight_min": int(values[0][:-1]), "weight_max": int(values[0][:-1]),
                         "quote": " ".join(values), "objectives": []})
            found = []
            last = None
        elif cols in ([108, 144], [144, 180]):
            require(bool(rows), "objective before domain")
            ident, objective = values
            expected = DOMAINS[len(rows)-1][2]
            require(len(found) < len(expected) and ident == expected[len(found)], "wrong objective number or missing row")
            nested = bool(re.fullmatch(r"\d+\.\d+\.[a-z]", ident))
            require(cols == ([144, 180] if nested else [108, 144]), "wrong objective indentation")
            require(bool(objective.strip()) and "%" not in objective, "invalid objective")
            require(not nested or ident.rsplit(".", 1)[0] in found, "orphan objective")
            found.append(ident)
            rows[-1]["objectives"].append(ident + " " + objective)
            last = ident
        elif cols == [144]:
            # Exactly one continuation on each of the two objective rows.
            require(last in {"3.2", "4.5"} and last not in continuation, "ambiguous continuation")
            require(bool(values[0]) and "%" not in values[0] and not re.match(r"^\d+\.", values[0]), "invalid continuation")
            rows[-1]["objectives"][-1] += " " + values[0]
            continuation.add(last)
            last = None
        else:
            raise ValueError("WLCOR exact PDF: unrecognized scoring/objective row")
    require(len(rows) == len(DOMAINS) and tuple(found) == DOMAINS[-1][2], "incomplete scored list")
    require(continuation == {"3.2", "4.5"}, "missing continuation")
    require(sum(r["weight"] for r in rows) == 100, "invalid domain total")
    return rows

def parse(blob):
    require(hashlib.sha256(blob).hexdigest() == SHA256, "source hash mismatch")
    return _rows(_geometry(blob))

def content_source(source, slug, exam_codes):
    if source.get("url") != URL:
        return False
    require(slug == VENDOR and list(exam_codes) == [EXAM], "content pack exam identity mismatch")
    require(source.get("sha256") == SHA256 and source.get("content_type") == MIME
            and source.get("id") == SOURCE_ID, "content pack source identity mismatch")
    return True
