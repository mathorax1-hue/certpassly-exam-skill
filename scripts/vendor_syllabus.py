#!/usr/bin/env python3
"""Deterministic vendor syllabus, metadata and retirement extraction.

This module is offline. Live capture remains in content_pack.py. Missing values
stay null; no exam duration, question count, score or status is invented.
"""
from __future__ import annotations

import argparse
from datetime import date, datetime, timezone
from decimal import Decimal, InvalidOperation
from html.parser import HTMLParser
import json
import os
from pathlib import Path
from urllib.parse import urlsplit
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from automation_common import load, policy_reason, sha, write

_VENDOR_DATA = json.loads((Path(__file__).resolve().parents[1] / "config/vendor_display_names.json").read_text(encoding="utf-8"))["syllabus_parsing"]
PROFILES = _VENDOR_DATA["syllabus_profiles"]

COMMON_SECTIONS = [
    "exam outline", "exam domains", "skills measured", "content outline", "domains",
    "syllabus", "exam content", "content domains", "exam topics", "exam objectives",
]
END = re.compile(
    r"^(?:recommended training.*|recommended resources.*|__ADDITIONAL_BOUNDARY__.*|"
    r"maintaining your.*|preparation resources.*|study resources.*|additional resources.*|"
    r"exam details|exam information|frequently asked questions|faq|related certifications|"
    r"related exams|other certifications|renewal.*|prerequisites|about the exam|"
    r"exam policies|register for.*|schedule.*exam)$", re.I)
END = re.compile(END.pattern.replace('__ADDITIONAL_BOUNDARY__', re.escape(_VENDOR_DATA['additional_syllabus_end'])), END.flags)
NUM = r"\d{1,3}(?:\.\d+)?"
WEIGHT = rf"(?P<lo>{NUM})\s*%?\s*(?:(?:-|–|—|to)\s*(?P<hi>{NUM})\s*)?%"
MONTH = (r"(?:January|February|March|April|May|June|July|August|September|October|November|December|"
         r"Jan|Feb|Mar|Apr|Jun|Jul|Aug|Sep|Sept|Oct|Nov|Dec)")
DATE = rf"(?:\d{{4}}-\d{{2}}-\d{{2}}|{MONTH}\.?\s+\d{{1,2}},?\s+\d{{4}}|\d{{1,2}}\s+{MONTH}\.?\s+\d{{4}})"


def clean(s):
    return " ".join(str(s or "").split())


def bare(s):
    s = clean(s)
    s = re.sub(r"^#{1,6}\s*", "", s)
    s = re.sub(r"^[-*•]\s+", "", s)
    s = s.replace("**", "")
    return s.strip()


def profile_name(vendor):
    v = str(vendor or "").strip().casefold()
    return v if v in PROFILES else "generic"


class Document(HTMLParser):
    BLOCK = {"p", "div", "br", "li", "h1", "h2", "h3", "h4", "h5", "h6", "tr",
             "section", "article", "ul", "ol", "table", "dl", "dt", "dd", "main", "header", "footer"}

    def __init__(self):
        super().__init__(convert_charrefs=True)
        self.parts = []
        self.hidden = 0
        self.ld = None
        self.ld_blocks = []
        self.h1 = []
        self.in_h1 = False
        self.row = None
        self.cell = None

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "script" and (attrs.get("type") or "").split(";")[0].strip().lower() == "application/ld+json":
            self.ld = []
        if tag in ("script", "style", "head", "template", "svg", "noscript"):
            self.hidden += 1
            return
        if self.hidden:
            return
        if tag == "tr":
            self.row = []
        elif tag in ("td", "th") and self.row is not None:
            self.cell = []
        elif tag in self.BLOCK:
            self.parts.append("\n")
        if tag == "h1":
            self.in_h1 = True

    def handle_endtag(self, tag):
        if tag == "script" and self.ld is not None:
            self.ld_blocks.append("".join(self.ld))
            self.ld = None
        if tag in ("script", "style", "head", "template", "svg", "noscript"):
            self.hidden = max(0, self.hidden - 1)
            return
        if self.hidden:
            return
        if tag in ("td", "th") and self.row is not None and self.cell is not None:
            self.row.append(clean("".join(self.cell)))
            self.cell = None
        elif tag == "tr" and self.row is not None:
            cells = [c for c in self.row if c]
            self.row = None
            self.cell = None
            if len(cells) == 2:
                self.parts.append("\n" + cells[0].rstrip(":") + ": " + cells[1] + "\n")
            elif cells:
                self.parts.append("\n" + " | ".join(cells) + "\n")
        elif tag in self.BLOCK:
            self.parts.append("\n")
        if tag == "h1":
            self.in_h1 = False

    def handle_data(self, data):
        if self.ld is not None:
            self.ld.append(data)
        if self.hidden:
            return
        if self.cell is not None:
            self.cell.append(data)
        else:
            self.parts.append(data)
        if self.in_h1:
            self.h1.append(data)


def jsonld_nodes(blocks):
    nodes = []

    def visit(x, depth=0):
        if depth > 20:
            raise ValueError("JSON-LD nesting limit exceeded")
        if isinstance(x, list):
            for item in x:
                visit(item, depth + 1)
        elif isinstance(x, dict):
            nodes.append(x)
            for k in ("@graph", "mainEntity", "hasPart", "about"):
                if k in x:
                    visit(x[k], depth + 1)

    for block in blocks:
        try:
            visit(json.loads(block))
        except json.JSONDecodeError:
            continue
    return nodes


def document(blob, mime):
    if mime == "application/pdf":
        from capture_official_source import extract_pdf_text
        if not blob.startswith(b"%PDF-"):
            raise ValueError("invalid PDF snapshot")
        text = extract_pdf_text(blob)
        return {"lines": [clean(x) for x in text.splitlines() if clean(x)], "jsonld": [], "h1": None}
    if mime not in ("text/html", "text/plain"):
        raise ValueError("unsupported snapshot content type")
    try:
        text = blob.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise ValueError("snapshot is not UTF-8") from e
    if mime == "text/html":
        p = Document()
        p.feed(text)
        p.close()
        return {"lines": [clean(x) for x in "".join(p.parts).splitlines() if clean(x)],
                "jsonld": jsonld_nodes(p.ld_blocks), "h1": clean(" ".join(p.h1)) or None}
    lines = [clean(x) for x in text.splitlines() if clean(x)]
    h1 = next((re.sub(r"^#\s+", "", x) for x in lines if re.match(r"^#\s+", x)), None)
    return {"lines": lines, "jsonld": [], "h1": h1}


def number(value):
    try:
        d = Decimal(str(value).strip().rstrip("%").strip())
    except (InvalidOperation, ValueError) as e:
        raise ValueError("invalid domain weight") from e
    if not d.is_finite():
        raise ValueError("invalid domain weight")
    return int(d) if d == d.to_integral_value() else float(d)


def domain_line(line):
    s = bare(line)
    if s.startswith("|") and s.endswith("|"):
        cells = [clean(c) for c in s.strip("|").split("|")]
        if len(cells) == 2:
            s = cells[0] + ": " + cells[1]
    patterns = [
        rf"^(?P<name>.+?)\s*(?::|\||–|—|-)\s*\(?\s*(?:~|approximately\s+)?{WEIGHT}\s*\)?$",
        rf"^(?P<name>.+?)\s*\(\s*(?:~|approximately\s+)?{WEIGHT}\s*\)$",
        rf"^(?P<name>.+?)\s+{WEIGHT}$",
    ]
    for pattern in patterns:
        m = re.fullmatch(pattern, s, re.I)
        if m:
            name = m.group("name").strip().rstrip(":").strip()
            if re.search(r"(?i)passing|pass score|registration|\bfee\b|discount|discounted", name):
                return None
            name = re.sub(r"^(?:Domain|Section|Content Domain)\s+\d+(?:\.\d+)*\s*[:.)-]\s*", "", name, flags=re.I)
            name = re.sub(r"^\d+(?:\.\d+)*[.)]?\s+", "", name).strip()
            if not 2 <= len(name) <= 140:
                return None
            lo = number(m.group("lo"))
            hi = number(m.group("hi")) if m.group("hi") is not None else lo
            if not 0 <= lo <= hi <= 100:
                raise ValueError("invalid domain weight")
            return name, lo, hi, m.group("hi") is not None
    m = re.fullmatch(rf"(?:~|approximately\s+)?{WEIGHT}\s*(?::|–|—|-|\|)?\s+(?P<name>.+)", s, re.I)
    if m:
        name = m.group("name").strip()
        lo = number(m.group("lo"))
        hi = number(m.group("hi")) if m.group("hi") is not None else lo
        if not 0 <= lo <= hi <= 100:
            raise ValueError("invalid domain weight")
        if 2 <= len(name) <= 140:
            return name, lo, hi, m.group("hi") is not None
    return None


class ObjectiveLimitError(ValueError):
    """A generic layout exceeded its existing safety bound; never truncate."""


def make_domain(index, name, lo, hi, ranged, quote, objectives=None):
    if not 0 <= lo <= hi <= 100:
        raise ValueError("invalid domain weight")
    objectives = list(objectives or [])
    if len(objectives) > 40:
        raise ObjectiveLimitError("syllabus objective limit exceeded")
    return {"id": f"domain-{index}", "name": name, "weight": None if ranged else lo,
            "weight_min": lo, "weight_max": hi, "quote": quote,
            "objectives": objectives}


def validate_domains(rows):
    import content_pack
    if not rows:
        raise ValueError("no syllabus domains found")
    names = [" ".join(re.findall(r"[a-z0-9]+", d["name"].casefold())) for d in rows]
    if len(names) != len(set(names)):
        raise ValueError("duplicate syllabus domains")
    content_pack.domains({"domains": rows})
    return rows


def primary_nodes(doc, title=None):
    allowed = {"course", "educationaloccupationalcredential", "educationaloccupationalprogram",
               "assessment", "quiz", "certification", "credential", "learningresource"}
    nodes = []
    for n in doc["jsonld"]:
        types = n.get("@type", [])
        if isinstance(types, str):
            types = [types]
        types = {str(t).rsplit("/", 1)[-1].casefold() for t in types} if isinstance(types, list) else set()
        if types & allowed:
            nodes.append(n)
    if title:
        matched = [n for n in nodes if clean(n.get("name")).casefold() == clean(title).casefold()]
        if matched:
            return matched[:1]
        # Do not take metadata from an unrelated structured item.
        return []
    return nodes if len(nodes) == 1 else []


def ld_properties(node):
    props = {}
    for p in node.get("additionalProperty", []) or []:
        if isinstance(p, dict) and isinstance(p.get("name"), str) and "value" in p:
            props[clean(p["name"]).casefold()] = p["value"]
    return props


def structured_domains(doc, title=None):
    for node in primary_nodes(doc, title):
        rows = node.get("domains") or node.get("hasCourseInstanceDomains")
        if not isinstance(rows, list):
            continue
        result = []
        for i, row in enumerate(rows, 1):
            if not isinstance(row, dict) or not isinstance(row.get("name"), str):
                raise ValueError("invalid structured syllabus domain")
            name = clean(row["name"])
            if "weight_min" in row or "weight_max" in row:
                lo, hi = number(row.get("weight_min")), number(row.get("weight_max"))
                ranged = True
            elif "weight" in row:
                lo = hi = number(row["weight"])
                ranged = False
            else:
                raise ValueError("structured syllabus domain has no published weight")
            objectives = row.get("objectives") or []
            if not isinstance(objectives, list) or any(not isinstance(o, str) for o in objectives):
                raise ValueError("invalid structured syllabus objectives")
            result.append(make_domain(i, name, lo, hi, ranged, name, [clean(o) for o in objectives if clean(o)]))
        return validate_domains(result)
    return []


def extract_domains(doc, vendor="generic", title=None):
    profile = PROFILES[profile_name(vendor)]
    sections = set(COMMON_SECTIONS + profile["sections"])
    lines = doc["lines"]
    starts = []
    for i, line in enumerate(lines):
        b = bare(line).rstrip(":").casefold()
        if b in sections:
            starts.append(i)
    candidates = []
    if starts:
        for start in starts:
            candidates.append((lines[start + 1:], True))
    else:
        candidates.append((lines, False))

    errors = []
    parsed = []
    for body, bounded in candidates:
        rows = []
        current = None
        i = 0
        try:
            while i < len(body):
                raw = body[i]
                b = bare(raw)
                if END.fullmatch(b.rstrip(":")) and (rows or bounded):
                    break
                found = domain_line(raw)
                quote = b
                # Some pages render a domain name and its percentage on separate lines.
                if found is None and i + 1 < len(body):
                    nxt = bare(body[i + 1])
                    if re.fullmatch(rf"\(?\s*(?:~|approximately\s+)?{WEIGHT}\s*\)?", nxt, re.I):
                        if 2 <= len(b) <= 140 and not re.search(r"(?i)passing|score|fee", b):
                            found = domain_line(b.rstrip(":") + ": " + nxt.strip("() "))
                            # The quote must be a contiguous source fragment. Use the name itself.
                            quote = b
                            if found:
                                i += 1
                if found:
                    name, lo, hi, ranged = found
                    current = make_domain(len(rows) + 1, name, lo, hi, ranged, quote)
                    rows.append(current)
                elif current is not None:
                    if re.match(r"^#{1,2}\s", raw):
                        break
                    objective = re.sub(r"^(?:[-*•]|\d+(?:\.\d+)*[.)]?)\s+", "", b).strip()
                    if objective:
                        if len(current["objectives"]) >= 40:
                            raise ObjectiveLimitError("syllabus objective limit exceeded")
                        current["objectives"].append(objective)
                i += 1
            if rows:
                parsed.append(validate_domains(rows))
        except ObjectiveLimitError:
            raise
        except ValueError as e:
            errors.append(e)
    if parsed:
        return parsed[-1]
    structured = structured_domains(doc, title)
    if structured:
        return structured
    if errors:
        raise errors[-1]
    raise ValueError("no syllabus domains found")


def _special_pdf_profile(vendor, mime):
    return PROFILES[profile_name(vendor)].get("pdf_layout") if mime == "application/pdf" else None


def _strict_exact(rows):
    # These layouts publish exact percentages, never inferred ranges.
    if not rows or sum(Decimal(str(d["weight"])) for d in rows) != 100:
        raise ValueError("exact layout domain total")
    return validate_domains(rows)


def _weighted_table_pdf(blob, profile):
    """Read named rows by PDF geometry, not by a previous or next text line.

    Only single-page tables with the observed header/terminator grammar are
    supported. A row containing only indented bullet objectives has no
    independently named domain; it is not safe to turn a bullet into a title.
    """
    try:
        import fitz
    except ImportError as exc:
        raise ValueError("weighted table requires PDF layout extraction") from exc
    header = profile["table_header"]
    end_sections = set(profile["end_sections"])
    candidates = []
    with fitz.open(stream=blob, filetype="pdf") as pdf:
        for page in pdf:
            blocks = []
            for block in page.get_text("dict")["blocks"]:
                lines = []
                for line in block.get("lines", []):
                    s = clean("".join(span["text"] for span in line["spans"]))
                    if s:
                        lines.append((s, *line["bbox"]))
                if lines:
                    blocks.append(lines)
            flat = [(i, line) for i, block in enumerate(blocks) for line in block]
            hits = [j for j in range(len(flat) - 2)
                    if [x[1][0] for x in flat[j:j + 3]] == header]
            if not hits:
                continue
            if len(hits) != 1:
                raise ValueError("ambiguous weighted table header")
            j = hits[0]
            left = flat[j][1]
            right = flat[j + 2][1]
            if right[1] <= left[1] + 10 or abs(right[2] - left[2]) > 2:
                raise ValueError("ambiguous weighted table columns")
            start = flat[j + 2][0] + 1
            rows = []
            ended = False
            last_top = right[2]
            drawings = [drawing["rect"] for drawing in page.get_drawings()
                        if drawing.get("fill") is not None]
            for block in blocks[start:]:
                first = block[0]
                if first[0] in end_sections:
                    ended = True
                    break
                if first[2] <= last_top:
                    raise ValueError("weighted table row order")
                last_top = first[2]
                weight = re.fullmatch(rf"({NUM})%", first[0])
                if weight:
                    if abs(first[1] - left[1]) > 2 or len(block) < 2:
                        raise ValueError("weighted table percent column")
                    name_lines = block[1:]
                    if (abs(name_lines[0][2] - first[2]) > 2
                            or any(abs(line[1] - right[1]) > 2 for line in name_lines)):
                        raise ValueError("weighted table row has no explicit domain heading")
                    name = " ".join(line[0] for line in name_lines)
                    if not 2 <= len(name) <= 140 or "%" in name:
                        raise ValueError("invalid weighted table domain heading")
                    value = number(weight.group(1))
                    rows.append(make_domain(len(rows) + 1, name, value, value, False,
                                            first[0] + " " + name))
                else:
                    if not rows:
                        raise ValueError("unexpected text before weighted table row")
                    for line in block:
                        s, x0, y0, _, y1 = line
                        if x0 <= right[1] + 5 or "%" in s:
                            raise ValueError("ambiguous weighted table objective")
                        bullets = [r for r in drawings if 1 <= r.width <= 6 and 1 <= r.height <= 6
                                   and right[1] <= r.x0 < r.x1 < x0
                                   and y0 <= (r.y0 + r.y1) / 2 <= y1]
                        if len(bullets) == 1:
                            rows[-1]["objectives"].append(s)
                        elif not bullets and rows[-1]["objectives"]:
                            rows[-1]["objectives"][-1] += " " + s
                        else:
                            raise ValueError("ambiguous weighted table bullet")
            if not ended or any(not d["objectives"] or len(d["objectives"]) > 40 for d in rows):
                raise ValueError("incomplete weighted table")
            candidates.append(_strict_exact(rows))
    if len(candidates) != 1:
        raise ValueError("expected exactly one bounded weighted table")
    return candidates[0]


def _numbered_blueprint(doc, profile):
    """Treat boundary U+200B as formatting only, retaining the raw quote."""
    lines = doc["lines"]
    def visible(raw):
        return raw.strip("\u200b").strip()

    starts = [i for i, line in enumerate(lines) if visible(line) == profile["start_section"]]
    if len(starts) != 1:
        raise ValueError("expected exactly one numbered blueprint")
    rows = []
    ended = False
    seen = set()
    for raw in lines[starts[0] + 1:]:
        s = visible(raw)
        if s in profile["end_sections"]:
            ended = True
            break
        if re.fullmatch(profile["page_footer"], s):
            continue
        # Do not normalize embedded format controls or silently hide them.
        row = re.fullmatch(rf"(\d+)\. (.+?) ({NUM})%", s)
        obj = re.fullmatch(r"(\d+(?:\.\d+)+) (.+)", s)
        if row:
            if "\u200b" in s or int(row[1]) != len(rows) + 1 or not 2 <= len(row[2]) <= 140:
                raise ValueError("ambiguous numbered blueprint domain")
            w = number(row[3])
            rows.append(make_domain(len(rows) + 1, row[2], w, w, False, raw))
            seen = set()
        elif not rows:
            if re.match(r"\d", s) or re.fullmatch(rf"{NUM}%", s):
                raise ValueError("unrecognized numbered blueprint row")
        elif obj:
            parts = obj[1].split(".")
            if ("\u200b" in s or parts[0] != str(len(rows)) or obj[1] in seen
                    or (len(parts) > 2 and ".".join(parts[:-1]) not in seen)):
                raise ValueError("invalid numbered blueprint objective")
            seen.add(obj[1])
            rows[-1]["objectives"].append(s)
        else:
            if ("\u200b" in s or not s or re.match(r"\d", s) or "%" in s
                    or not rows[-1]["objectives"]):
                raise ValueError("unrecognized numbered blueprint continuation")
            previous = rows[-1]["objectives"][-1]
            # The observed wrap is an unfinished parenthetical list. Do not
            # append unnumbered headings or unknown footer text as objectives.
            if not (previous.endswith(",") and previous.count("(") > previous.count(")")
                    and s.endswith(")")):
                raise ValueError("unrecognized numbered blueprint continuation")
            rows[-1]["objectives"][-1] += " " + s
    if not ended or any(not d["objectives"] or len(d["objectives"]) > 40 for d in rows):
        raise ValueError("incomplete numbered blueprint")
    return _strict_exact(rows)


def qualified_html_domains(doc, vendor):
    """Exact issuer-declared scored-content list, separate from navigation."""
    profile = PROFILES[profile_name(vendor)].get("qualified_html")
    if not profile:
        return None
    lines = doc["lines"]
    marker = profile["start"]
    anchors = [i for i, line in enumerate(lines) if line == marker]
    qualifier = profile["qualifier"]
    candidates = [i for i, line in enumerate(lines)
                  if line.startswith("Content Domain ") and qualifier in line]
    if not anchors and not candidates:
        return None
    if len(anchors) != 1:
        raise ValueError("expected exactly one scored-content list")
    start = anchors[0]
    if profile["section"] not in lines[max(0, start-2):start]:
        raise ValueError("scored-content section missing")
    pattern = rf"Content Domain (\d+): (.+?) \(({NUM})% {re.escape(qualifier)}\)"
    rows = []
    consumed = []
    ended = False
    for i in range(start+1, len(lines)):
        raw = lines[i]
        if raw in profile["end_sections"]:
            ended = True
            break
        row = re.fullmatch(pattern, raw)
        if not row or int(row[1]) != len(rows)+1 or not 2 <= len(row[2]) <= 140:
            raise ValueError("unrecognized scored-content row")
        w = number(row[3])
        rows.append(make_domain(len(rows)+1, row[2], w, w, False, raw))
        consumed.append(i)
    if not ended or consumed != candidates:
        raise ValueError("ambiguous or incomplete scored-content list")
    return _strict_exact(rows)


def validate_snapshot_scope(entry):
    """Constrain issuer-specific snapshots to documented credential identities."""
    profile = PROFILES[profile_name(entry["vendor"])]
    scope = profile.get("snapshot_scope")
    if scope is None:
        return
    # Exact configured local variants only. Do not normalize suffixes, alter
    # official codes or duplicate canonical title scope in the PDF parser.
    code = entry["exam_code"]
    canonical = profile.get("snapshot_scope_aliases", {}).get(code, code)
    item = scope.get(canonical)
    if (not item or entry["official_title"] != item["title"]
            or entry["official_code"] != item["title"]
            or entry["url"] != item["url"] or entry["final_url"] != item["url"]
            or entry["content_type"] != "application/pdf"):
        raise ValueError("unsupported issuer handbook identity or URL")
    pin = profile.get("snapshot_scope_alias_pins", {}).get(code)
    if pin is not None and entry.get("sha256") != pin["sha256"]:
        raise ValueError("unsupported exact version-bound handbook snapshot SHA-256")


def _pecb_competency_pdf(blob, profile, title):
    """Read the PECB handbook's bounded named/count/percentage table.

    Require sequential named domain chapters plus a separate weighted table.
    The raw text must pair names, integer counts, and explicit percent cells
    in order; physical coordinates independently confirm the same pairing.
    A passing score or taxonomy percentage can never be a domain weight.
    """
    try:
        import fitz
    except ImportError as exc:
        raise ValueError("competency table requires PDF layout extraction") from exc
    matches = [item for item in profile["snapshot_scope"].values() if item["title"] == title]
    if len(matches) != 1:
        raise ValueError("unsupported issuer handbook title")
    scope = matches[0]
    # Exact handbook-profile marker only; preserve the default literal used
    # by existing Auditor profiles. Do not accept generic punctuation/spacing.
    choice_marker = re.escape(scope.get("table_anchor_multiple_choice", "multiple-choice"))
    lead = re.compile(r"Based on the above-mentioned domains and their relevance, the exam contains "
                      r"(\d{1,4}) " + choice_marker + r" questions, as summarized in the table below:")

    def blocks(page):
        return [clean(b[4]) for b in page.get_text("blocks") if len(b) >= 5 and clean(b[4])]

    def issuer_header(page_blocks):
        issuer = "PECB Group Pte. Ltd., \u00a9" + str(scope["handbook_year"])
        label = f"{title} {issuer}"
        if scope.get("issuer_header_layout") == "exact_split_first_two":
            # Only the configured Implementer profile uses these literal
            # adjacent first two blocks; a merged or duplicate header fails.
            return (page_blocks[:2] == [title, issuer]
                    and page_blocks.count(title) == page_blocks.count(issuer) == 1
                    and page_blocks.count(label) == 0)
        return page_blocks.count(label) == 1

    with fitz.open(stream=blob, filetype="pdf") as pdf:
        tables = []
        for i, page in enumerate(pdf):
            for t in blocks(page):
                m = lead.fullmatch(t)
                if m:
                    tables.append((i, t, int(m[1])))
        if len(tables) != 1:
            raise ValueError("expected exactly one competency percentage table")
        table_index, anchor, expected_total = tables[0]
        if expected_total < 1:
            raise ValueError("invalid competency question count")
        page = pdf[table_index]
        table_blocks = blocks(page)
        footer = f"Candidate Handbook Version {scope['handbook_version']} Page {table_index + 1} of {len(pdf)}"
        if not issuer_header(table_blocks) or table_blocks.count(footer) != 1:
            raise ValueError("issuer handbook title or version mismatch")

        chapters = []
        for i in range(table_index):
            chapter_blocks = blocks(pdf[i])
            numbered = []
            for t in chapter_blocks:
                m = re.fullmatch(r"(?:Exam Competency Domains The content of the exam is divided as follows: )?"
                                 r"Domain (\d+): (.+)", t)
                if m:
                    numbered.append(m)
            if not numbered:
                continue
            if len(numbered) != 1 or not issuer_header(chapter_blocks):
                raise ValueError("ambiguous competency chapter heading")
            m = numbered[0]
            name = m[2]
            objectives = [t for t in chapter_blocks if t.startswith("Main objective: ")]
            chapter_footer = f"Candidate Handbook Version {scope['handbook_version']} Page {i + 1} of {len(pdf)}"
            if (int(m[1]) != len(chapters) + 1 or not 2 <= len(name) <= 140
                    or len(objectives) != 1 or len(objectives[0]) <= len("Main objective: ")
                    or chapter_blocks.count(chapter_footer) != 1):
                raise ValueError("inconsistent competency chapter heading")
            chapters.append((name, objectives[0]))
        if len(chapters) != scope["domain_count"]:
            raise ValueError("incomplete competency chapters")

        raw = clean(page.get_text("text"))
        full_header = anchor + " " + profile["table_header"] + " "
        if raw.count(full_header) != 1:
            raise ValueError("missing competency count and percentage column headers")
        body = raw.split(full_header, 1)[1]
        parsed = []
        for index, (name, objective) in enumerate(chapters, 1):
            # Exact issuer-declared label pair at a configured ordinal only.
            # Keep the chapter's name for the domain, the literal table label
            # for raw matching, physical geometry, and source quotation.
            binding = scope.get("table_row_label_bindings", {}).get(str(index))
            table_name = name
            if binding is not None:
                if name != binding["chapter"]:
                    raise ValueError("competency chapter differs from configured table label binding")
                table_name = binding["table"]
            m = re.match(re.escape(table_name) + r" (\d{1,4}) (\d{1,3}(?:\.\d{1,2})?) X ", body)
            if not m:
                raise ValueError("competency table row does not match chapter order")
            count, weight = int(m[1]), Decimal(m[2])
            if (not 1 <= count <= expected_total or not 0 < weight <= 100
                    or weight * expected_total != Decimal(100) * count):
                raise ValueError("competency count and percentage mismatch")
            quote = f"{table_name} {m[1]} {m[2]}"
            parsed.append((name, m[1], m[2], quote, objective, table_name))
            body = body[m.end():]
        if not body.startswith(f"Total {expected_total} 100% Number of questions per level of understanding "):
            raise ValueError("missing competency total or taxonomy boundary")
        if (sum(int(r[1]) for r in parsed) != expected_total
                or sum(Decimal(r[2]) for r in parsed) != 100):
            raise ValueError("inconsistent competency totals")

        # Pair the dedicated numeric cells by their column centers and physical
        # rows. Exact text/heading matches alone cannot detect shuffled cells.
        lines = []
        for block in page.get_text("dict")["blocks"]:
            for line in block.get("lines", []):
                t = clean("".join(span["text"] for span in line["spans"]))
                if t:
                    lines.append((t, tuple(line["bbox"])))

        def exactly_one(text):
            found = [b for t, b in lines if t == text]
            if len(found) != 1:
                raise ValueError("ambiguous competency table geometry")
            return found[0]

        def cx(b):
            return (b[0] + b[2]) / 2

        def cy(b):
            return (b[1] + b[3]) / 2

        count_header = exactly_one("Number of")
        percent_header = exactly_one("% of the exam")
        domain_header = exactly_one("Competency domains")
        total_label = exactly_one("Total")
        gap = cx(percent_header) - cx(count_header)
        if gap <= 30 or cy(total_label) <= cy(count_header):
            raise ValueError("invalid competency column geometry")
        tol = max(2.0, gap * 0.1)

        def column(anchor_box):
            return sorted([(t, b) for t, b in lines
                           if abs(cx(b) - cx(anchor_box)) < tol
                           and cy(anchor_box) - 2 <= cy(b) <= cy(total_label) + 2],
                          key=lambda item: cy(item[1]))

        count_column = column(count_header)
        weight_column = column(percent_header)
        count_labels = ["Number of", "questions/points per", "competency domain"]
        percent_labels = ["% of the exam", "devoted/points", "to/for each", "competency domain"]
        expected_counts = [r[1] for r in parsed] + [str(expected_total)]
        expected_weights = [r[2] for r in parsed] + ["100%"]
        if ([t for t, _ in count_column] != count_labels + expected_counts
                or [t for t, _ in weight_column] != percent_labels + expected_weights):
            raise ValueError("competency table cells differ from published columns")
        header_bottom = max(count_column[len(count_labels) - 1][1][3],
                            weight_column[len(percent_labels) - 1][1][3])
        counts = [b for _, b in count_column[len(count_labels):]]
        weights = [b for _, b in weight_column[len(percent_labels):]]
        row_centers = [cy(b) for b in counts]
        if (any(abs(cy(c) - cy(w)) > 2 for c, w in zip(counts, weights))
                or any(b - a <= 4 for a, b in zip(row_centers, row_centers[1:]))
                or abs(cy(total_label) - row_centers[-1]) > 2):
            raise ValueError("misaligned competency table rows")
        name_right = cx(count_header) - gap / 2 + 2
        for i, (_, _, _, _, _, table_name) in enumerate(parsed):
            lo = header_bottom if i == 0 else (row_centers[i - 1] + row_centers[i]) / 2
            hi = (row_centers[i] + row_centers[i + 1]) / 2
            name_lines = sorted([(t, b) for t, b in lines
                                 if b[0] > domain_header[2] + 2 and b[2] < name_right
                                 and lo < cy(b) < hi],
                                key=lambda item: cy(item[1]))
            if clean(" ".join(t for t, _ in name_lines)) != table_name:
                raise ValueError("competency table name does not align with numeric row")
        from capture_official_source import normalized_text
        normalized = normalized_text(blob, "application/pdf")
        rows = []
        for i, (name, _, w, quote, objective, _) in enumerate(parsed, 1):
            if quote not in normalized or objective not in normalized:
                raise ValueError("competency table quote not found in snapshot")
            value = number(w)
            rows.append(make_domain(i, name, value, value, False, quote, [objective]))
        return _strict_exact(rows)


def qualified_html_domains(doc, vendor):
    """Exact issuer-declared scored-content list, separate from navigation."""
    profile = PROFILES[profile_name(vendor)].get("qualified_html")
    if not profile:
        return None
    lines = doc["lines"]
    marker = profile["start"]
    anchors = [i for i, line in enumerate(lines) if line == marker]
    qualifier = profile["qualifier"]
    candidates = [i for i, line in enumerate(lines)
                  if line.startswith("Content Domain ") and qualifier in line]
    if not anchors and not candidates:
        return None
    if len(anchors) != 1:
        raise ValueError("expected exactly one scored-content list")
    start = anchors[0]
    if profile["section"] not in lines[max(0, start-2):start]:
        raise ValueError("scored-content section missing")
    pattern = rf"Content Domain (\d+): (.+?) \(({NUM})% {re.escape(qualifier)}\)"
    rows = []
    consumed = []
    ended = False
    for i in range(start+1, len(lines)):
        raw = lines[i]
        if raw in profile["end_sections"]:
            ended = True
            break
        row = re.fullmatch(pattern, raw)
        if not row or int(row[1]) != len(rows)+1 or not 2 <= len(row[2]) <= 140:
            raise ValueError("unrecognized scored-content row")
        w = number(row[3])
        rows.append(make_domain(len(rows)+1, row[2], w, w, False, raw))
        consumed.append(i)
    if not ended or consumed != candidates:
        raise ValueError("ambiguous or incomplete scored-content list")
    return _strict_exact(rows)


def bound_html_profile(vendor):
    return PROFILES[profile_name(vendor)].get("bound_html")


def bound_html_scope(doc, vendor, title, code, current=None, url=None, final_url=None):
    """Strict, version-scoped issuer layout with exact approved identity tuples."""
    profile = bound_html_profile(vendor)
    binding = profile["bindings"].get(code) if profile else None
    if not binding or binding["title"] != title:
        raise ValueError("unapproved bound syllabus identity")
    if url is not None or final_url is not None:
        expected = "https://" + profile["host"] + profile["page_path"] + binding["page"]
        if url != expected or final_url != expected:
            raise ValueError("unapproved bound syllabus URL")
    lines = doc["lines"]
    hits = [i for i, line in enumerate(lines) if line == title]
    if len(hits) != 1:
        raise ValueError("expected one exact versioned syllabus heading")
    start = hits[0]
    ends = [i for i in range(start + 1, len(lines))
            if re.fullmatch(profile["chapter_pattern"], lines[i])]
    chapter = lines[start:ends[0] if ends else len(lines)]
    if len(chapter) < 2:
        raise ValueError("missing bound syllabus availability")
    status_line = chapter[1]
    if sum(line.startswith("Status:") for line in chapter) != 1:
        raise ValueError("ambiguous bound syllabus availability")
    status = {"status": "active", "retirement_date": None,
              "retirement_kind": None, "evidence": [status_line]}
    if status_line != "Status: Available":
        match = re.fullmatch(r"Status: Available until (" + DATE + r")", status_line)
        if not match:
            raise ValueError("unverified bound syllabus availability")
        day = parse_date(match.group(1))
        now = current or datetime.now(timezone.utc)
        today = now.date() if isinstance(now, datetime) else now
        status.update(status="retired" if today > day else "scheduled_retirement",
                      retirement_date=day.isoformat(), retirement_kind="last_day",
                      evidence=[status_line])
    for marker in ("Exam Details", "Exam Topics", "Training Resources"):
        if chapter.count(marker) != 1:
            raise ValueError("ambiguous bound syllabus section")
    detail, topics, stop = (chapter.index(x) for x in
                            ("Exam Details", "Exam Topics", "Training Resources"))
    if not 1 < detail < topics < stop:
        raise ValueError("bound syllabus section order")
    range_row = re.compile(rf"(?P<name>[^()]+?)\s*\(\s*(?P<lo>{NUM})\s*[–-]\s*(?P<hi>{NUM})\s*%\s*\)")
    rows = []
    for line in chapter[topics+1:stop]:
        match = range_row.fullmatch(line)
        if match:
            name = match.group("name").strip()
            lo, hi = number(match.group("lo")), number(match.group("hi"))
            rows.append(make_domain(len(rows)+1, name, lo, hi, True, line))
        elif domain_line(line):
            raise ValueError("bound syllabus expected issuer range")
        elif rows:
            if len(rows[-1]["objectives"]) >= 40:
                raise ObjectiveLimitError("syllabus objective limit exceeded")
            rows[-1]["objectives"].append(line)
    if len(rows) != binding["domain_count"]:
        raise ValueError("bound syllabus domain count mismatch")
    if any(range_row.fullmatch(line) or domain_line(line) for line in chapter[stop+1:]):
        raise ValueError("bound syllabus range outside topics")
    scoped = dict(doc, lines=chapter, jsonld=[], h1=title,
                  bound_domains=validate_domains(rows), bound_status=status)
    return scoped


def qualified_numbered_html_profile(doc, vendor, title=None, code=None):
    """Select only the issuer's identified current numbered outline; never fall back on a partial match."""
    profile = PROFILES[profile_name(vendor)].get("qualified_numbered_html")
    if not profile:
        return None
    recognized = (clean(title).casefold() == profile["official_title"].casefold()
                  or clean(code).casefold() == profile["official_code"].casefold()
                  or doc.get("h1") == profile["h1"]
                  or profile["weights_heading"] in doc["lines"])
    if not recognized:
        return None
    if (title is not None and clean(title) != profile["official_title"]
            or code is not None and clean(code) != profile["official_code"]):
        raise ValueError("qualified numbered outline identity mismatch")
    return profile


def qualified_numbered_html_domains(doc, profile, current=None):
    """Strict current issuer summary-table and numbered-objective sections, not later commentary."""
    lines = doc["lines"]
    current = current or datetime.now(timezone.utc)
    today = current.date() if isinstance(current, datetime) else current
    if not date.fromisoformat(profile["effective_date"]) <= today < date.fromisoformat(profile["expires_before"]):
        raise ValueError("qualified numbered outline is outside its effective period")
    if doc.get("h1") != profile["h1"]:
        raise ValueError("qualified numbered outline heading mismatch")

    def unique(marker):
        matches = [i for i, line in enumerate(lines) if line == marker]
        if len(matches) != 1:
            raise ValueError("qualified numbered outline marker missing or duplicated: " + marker)
        return matches[0]

    effective = unique(profile["effective_marker"])
    future = unique(profile["future_marker"])
    start = unique(profile["weights_heading"])
    details = unique(profile["details_heading"])
    end = unique(profile["end_heading"])
    if not effective < future < start < details < end:
        raise ValueError("qualified numbered outline sections out of order")
    if [i for i, line in enumerate(lines) if re.match(r"(?i)^Effective Date:", line)] != [effective]:
        raise ValueError("qualified numbered outline competing effective date")
    expected = profile["domains"]
    if details - start != len(expected) + 3 or lines[start+1] not in profile["table_headers"]:
        raise ValueError("qualified numbered outline malformed weight table")
    rows = []
    for i, (name, weight, count) in enumerate(expected, 1):
        raw = lines[start+1+i]
        match = re.fullmatch(r"(\d+)\. (.+): (\d{1,3})%", raw)
        if not match or (int(match[1]), match[2], int(match[3])) != (i, name, weight):
            raise ValueError("qualified numbered outline weight row mismatch")
        # The HTML table parser inserts a colon; it is not in the visible quote.
        rows.append(make_domain(i, name, weight, weight, False, f"{i}. {name} {weight}%"))
    if lines[details-1] != "Total: 100%":
        raise ValueError("qualified numbered outline published total mismatch")
    index = 0
    for line in lines[details+1:end]:
        if re.match(r"(?i)^Domain\b", line):
            if index and len(rows[index-1]["objectives"]) != expected[index-1][2]:
                raise ValueError("qualified numbered outline incomplete objectives")
            index += 1
            if index > len(expected) or line != f"Domain {index}: {expected[index-1][0]}":
                raise ValueError("qualified numbered outline detail heading mismatch")
            continue
        if not index:
            raise ValueError("qualified numbered outline text before first domain")
        obj = re.fullmatch(r"(\d+)\.(\d+) - (.+)", line)
        if obj:
            objectives = rows[index-1]["objectives"]
            if (int(obj[1]), int(obj[2])) != (index, len(objectives)+1) or len(objectives) >= expected[index-1][2]:
                raise ValueError("qualified numbered outline objective sequence mismatch")
            objectives.append(line)
        elif (not rows[index-1]["objectives"] or re.match(r"\d+\.", line)
              or re.match(r"(?i)^(?:Effective Date|Notice: Effective|Total:|CISSP Examination Weights)", line)):
            raise ValueError("qualified numbered outline unexpected objective boundary")
        # Unnumbered subtask examples remain in the authentic source; only the
        # issuer's numbered objective headings are admitted into the domain list.
    if index != len(expected) or any(len(r["objectives"]) != e[2] for r,e in zip(rows,expected)):
        raise ValueError("qualified numbered outline incomplete objectives")
    return _strict_exact(rows)


def snapshot_domains(blob, mime, vendor, title=None, doc=None, code=None, current=None):
    """Shared entry point for ingestion, replay and metadata extraction."""
    import official_snapshots
    if mime == "text/html" and vendor == "microsoft":
        from microsoft_study_guide import parse
        microsoft = parse(blob, vendor, title, code, current)
        if microsoft is not None:
            return microsoft
    profile = PROFILES[profile_name(vendor)]
    if doc is not None and "bound_domains" in doc:
        return doc["bound_domains"]
    if mime == "text/html" and profile.get("qualified_numbered_html"):
        doc = doc if doc is not None else document(blob, mime)
        qualified_profile = qualified_numbered_html_profile(doc, vendor, title, code)
        if qualified_profile is not None:
            return qualified_numbered_html_domains(doc, qualified_profile, current)
    if mime == "text/html" and profile.get("qualified_html"):
        doc = doc if doc is not None else document(blob, mime)
        qualified = qualified_html_domains(doc, vendor)
        if qualified is not None:
            return qualified
    layout = _special_pdf_profile(vendor, mime)
    if layout == "weighted_table":
        return _weighted_table_pdf(blob, profile)
    if layout == "numbered_blueprint":
        return _numbered_blueprint(doc if doc is not None else document(blob, mime), profile)
    if layout == "pecb_competency_table":
        return _pecb_competency_pdf(blob, profile, title)
    try:
        return official_snapshots.parse_domains(official_snapshots.text_of(blob, mime))
    except ValueError as e:
        if str(e) != "no syllabus domains found" and not (
                str(e) == "domain total" and mime == "text/html"):
            raise
        return extract_domains(doc if doc is not None else document(blob, mime), vendor, title)


def parse_date(value):
    s = clean(value).replace(".", "")
    for fmt in ("%Y-%m-%d", "%B %d, %Y", "%B %d %Y", "%b %d, %Y", "%b %d %Y",
                "%d %B %Y", "%d %b %Y"):
        try:
            return datetime.strptime(s, fmt).date()
        except ValueError:
            continue
    if s.startswith("Sept "):
        return parse_date("Sep " + s[5:])
    raise ValueError("unreadable official retirement date: " + s)


def retirement(doc, title=None, code=None, current=None):
    if "bound_status" in doc:
        return doc["bound_status"]
    current = current or datetime.now(timezone.utc)
    today = current.date() if isinstance(current, datetime) else current
    subjects = [r"(?:this|the)\s+(?:certification|credential|exam|examination|test)"]
    for value in (title, code):
        if value and clean(value):
            subjects.append(re.escape(clean(value)))
    subject = "(?:" + "|".join(subjects) + ")"
    events = []
    active = []
    text_lines = list(doc["lines"])

    def add(kind, day, quote):
        events.append({"kind": kind, "date": day.isoformat() if day else None, "quote": clean(quote)})

    for line in text_lines:
        b = bare(line)
        label = re.match(
            r"^(?:retirement date|exam retirement date|certification retirement date|retires on|"
            r"retired on|end of life|end-of-life date|end of availability|last day to take the exam|"
            r"last day to test|last date to take the exam)\s*:\s*(.+)$", b, re.I)
        if label:
            m = re.search(DATE, label.group(1), re.I)
            if not m:
                raise ValueError("unreadable official retirement date")
            kind = "last_day" if b.casefold().startswith("last") else "retirement"
            add(kind, parse_date(m.group(0)), b)
            continue
        status = re.fullmatch(r"(?:exam\s+|certification\s+|credential\s+)?status\s*:\s*(.+)", b, re.I)
        if status:
            value = status.group(1).strip().rstrip(".").casefold()
            if value in {"retired", "deprecated", "discontinued", "archived", "end of life", "inactive"}:
                add("retired", None, b)
            elif value in {"active", "available", "current"}:
                active.append(b)
            continue
        if re.fullmatch(r"[\[(]?(?:retired|deprecated|discontinued)[\])]?", b, re.I):
            add("retired", None, b)
            continue
        for sentence in re.split(r"(?<=[.!?])\s+(?=[A-Z])", b):
            # Ignore explicit negations such as "This exam is not retired."
            m = re.search(
                rf"(?<![A-Za-z0-9]){subject}\s+"
                r"(?:has been|was|is|will be|will|is scheduled to be|is scheduled to)\s+"
                r"(?:retired|retire|deprecated|discontinued|no longer available)\b",
                sentence, re.I)
            if m:
                rest = sentence[m.end():]
                dm = re.search(DATE, rest, re.I)
                add("retirement" if dm else "retired", parse_date(dm.group(0)) if dm else None, sentence)
                continue
            m = re.search(
                rf"(?<![A-Za-z0-9]){subject}\s+(?:retires|expires)\s+(?:on\s+)?({DATE})",
                sentence, re.I)
            if m:
                add("retirement", parse_date(m.group(1)), sentence)
                continue
            m = re.search(
                rf"(?:after|beginning|starting)\s+({DATE})\s*,?\s+{subject}\s+"
                r"(?:will no longer be available|will be retired|will retire)",
                sentence, re.I)
            if m:
                kind = "last_day" if sentence[m.start():].casefold().startswith("after") else "retirement"
                add(kind, parse_date(m.group(1)), sentence)
                continue
            if re.search(rf"(?<![A-Za-z0-9]){subject}\s+(?:is|remains)\s+(?:currently\s+)?(?:active|available)\b",
                         sentence, re.I):
                active.append(sentence)

    for node in primary_nodes(doc, title):
        props = ld_properties(node)
        status = node.get("status", props.get("status"))
        if isinstance(status, str):
            if status.casefold() in {"retired", "deprecated", "discontinued", "archived"}:
                add("retired", None, status)
            elif status.casefold() in {"active", "available"}:
                active.append(status)
        rd = node.get("retirementDate", props.get("retirement date"))
        if rd is not None:
            add("retirement", parse_date(str(rd)), str(rd))

    ended = []
    future = []
    for e in events:
        if e["date"] is None:
            ended.append(e)
            continue
        day = date.fromisoformat(e["date"])
        done = today > day if e["kind"] == "last_day" else today >= day
        (ended if done else future).append(e)
    chosen = ended or future
    dates = sorted({e["date"] for e in chosen if e["date"]})
    if ended:
        status = "retired"
    elif future:
        status = "scheduled_retirement"
    elif active:
        status = "active"
    else:
        status = "unknown"
    return {"status": status, "retirement_date": dates[0] if dates else None,
            "retirement_kind": next((e["kind"] for e in chosen if e["date"]), None),
            "evidence": [e["quote"] for e in events] if events else active}


def iso_duration(value):
    if not isinstance(value, str):
        return None
    m = re.fullmatch(r"P(?:T(?:(\d+(?:\.\d+)?)H)?(?:(\d+(?:\.\d+)?)M)?)", value)
    if not m or not any(m.groups()):
        return None
    minutes = Decimal(m.group(1) or 0) * 60 + Decimal(m.group(2) or 0)
    if minutes <= 0:
        return None
    return int(minutes) if minutes == minutes.to_integral_value() else float(minutes)


def duration_minutes(value):
    s = clean(value)
    m = re.search(r"(?<![\d.])(\d+(?:\.\d+)?)\s*(?:hours?|hrs?|h)\b"
                  r"(?:\s*(?:and\s*)?(\d+)\s*(?:minutes?|mins?)\b)?", s, re.I)
    if m:
        n = Decimal(m.group(1)) * 60 + Decimal(m.group(2) or 0)
    else:
        m = re.search(r"(?<![\d.])(\d+)\s*(?:minutes?|mins?)\b", s, re.I)
        if not m:
            return None
        n = Decimal(m.group(1))
    if n <= 0:
        return None
    return int(n) if n == n.to_integral_value() else float(n)


def extract(blob, mime, vendor="generic", title=None, code=None, current=None):
    doc = document(blob, mime)
    profile = PROFILES[profile_name(vendor)]
    if mime == "text/html" and code in (profile.get("bound_html") or {}).get("bindings", {}):
        doc = bound_html_scope(doc, vendor, title, code, current)
    lines = doc["lines"]
    labels = {
        "title": ["exam title", "exam name", "certification name", "certification title"],
        "code": ["exam code", "exam number", "exam id", "test code", "certification code"],
        "duration": list(dict.fromkeys(profile["duration"] + [
            "duration", "exam duration", "time limit", "time allowed", "time allotted", "time allotted to complete the exam", "time allowed to complete the exam",
            "exam length", "length of exam", "exam time", "time to complete"])),
        "question_count": list(dict.fromkeys(profile["questions"] + [
            "number of questions", "number of items", "questions", "exam questions",
            "maximum number of questions", "question count"])),
        "passing_score": ["passing score", "pass score", "passing grade", "score to pass",
                          "minimum passing score", "passing percentage"],
    }
    found = {k: [] for k in labels}
    conflicts = []

    def record(field, value, quote):
        if value is None or value == "":
            return
        item = {"value": value, "quote": clean(quote)}
        if item not in found[field]:
            found[field].append(item)

    def convert(field, value):
        value = clean(value)
        if not value or re.fullmatch(r"(?i)(?:n/?a|not published|not disclosed|unknown|tbd|varies)\.?", value):
            return None
        if field == "duration":
            return duration_minutes(value)
        if field == "question_count":
            m = re.match(r"(?:up to\s+|maximum of\s+)?(\d{1,4})(?:\s*(?:-|–|—|to)\s*(\d{1,4}))?\b", value, re.I)
            if not m:
                return None
            lo = int(m.group(1))
            hi = int(m.group(2)) if m.group(2) else lo
            if lo <= 0 or hi < lo:
                return None
            if m.group(2):
                return {"min": lo, "max": hi}
            if re.match(r"(?i)up to|maximum", value):
                return {"min": None, "max": lo}
            return lo
        if field == "passing_score":
            if re.search(r"\d", value):
                return value
            return None
        return value

    lookup = {}
    for field, names in labels.items():
        for name in names:
            lookup[name.casefold()] = field

    for i, line in enumerate(lines):
        b = bare(line)
        m = re.match(r"^([^:]{2,60}?)\s*:\s*(.*)$", b)
        if m and clean(m.group(1)).casefold() in lookup:
            field = lookup[clean(m.group(1)).casefold()]
            value = m.group(2)
            quote = b
            if not value and i + 1 < len(lines):
                value = bare(lines[i + 1])
                quote = b + " " + value
            record(field, convert(field, value), quote)
            continue
        if b.casefold() in lookup and i + 1 < len(lines):
            field = lookup[b.casefold()]
            value = bare(lines[i + 1])
            converted = convert(field, value)
            # Unlabelled next-line values are accepted only for numeric metadata.
            if field not in ("title", "code") and converted is not None:
                record(field, converted, b + " " + value)

    for line in lines:
        b = bare(line)
        m = re.match(r"^(?:exam\s+)?content\s*:\s*(\d{1,4}(?:\s*(?:-|–|to)\s*\d{1,4})?)\s+"
                     r"(?:[\w/+-]+\s+){0,4}(?:questions|items)\b", b, re.I)
        if m:
            record("question_count", convert("question_count", m.group(1)), b)

    # Common explicit sentences, limited to the current examination.
    for line in lines:
        b = bare(line)
        for m in re.finditer(
                r"\b(?:this|the)\s+(?:exam|examination|test)\s+(?:consists of|contains|includes|has)\s+"
                r"(\d{1,4}(?:\s*(?:-|–|to)\s*\d{1,4})?)\s+(?:scored\s+)?questions\b", b, re.I):
            record("question_count", convert("question_count", m.group(1)), m.group(0))
        for m in re.finditer(
                r"\b(?:this|the)\s+(?:exam|examination|test)\s+(?:lasts|takes|is)\s+"
                r"(\d+(?:\.\d+)?\s*(?:minutes?|hours?))\b", b, re.I):
            record("duration", duration_minutes(m.group(1)), m.group(0))
        for m in re.finditer(
                r"\b(?:you|candidates)\s+(?:have|are given|will have)\s+"
                r"(\d+(?:\.\d+)?\s*(?:minutes?|hours?))\s+to complete\s+(?:this|the)\s+exam\b", b, re.I):
            record("duration", duration_minutes(m.group(1)), m.group(0))

    for node in primary_nodes(doc, title):
        if isinstance(node.get("name"), str):
            record("title", clean(node["name"]), node["name"])
        c = node.get("courseCode") or node.get("identifier")
        if isinstance(c, str) and c.strip():
            record("code", clean(c), c)
        td = node.get("timeRequired")
        if iso_duration(td) is not None:
            record("duration", iso_duration(td), td)
        props = ld_properties(node)
        for name, value in props.items():
            field = lookup.get(name)
            if field and isinstance(value, (str, int, float)) and not isinstance(value, bool):
                record(field, convert(field, str(value)), str(value))

    if not found["title"] and doc["h1"]:
        record("title", doc["h1"], doc["h1"])

    result = {"schema": "vendor-syllabus-v1", "vendor": vendor, "parser": profile_name(vendor),
              "source_sha256": sha(blob)}
    evidence = {}
    for field, items in found.items():
        values = []
        for item in items:
            if item["value"] not in values:
                values.append(item["value"])
        if field == "title" and title:
            matching = [x for x in items if clean(x["value"]).casefold() == clean(title).casefold()]
            if matching:
                values = [matching[0]["value"]]
                items = matching[:1]
        if len(values) > 1:
            conflicts.append({"field": field, "values": values})
            result[field] = None
        else:
            result[field] = values[0] if values else None
        if items and result[field] is not None:
            evidence[field] = items[0]["quote"]
    if "bound_domains" in doc:
        result["title"] = title
        evidence["title"] = title
    result["duration_minutes"] = result.pop("duration")
    if "duration" in evidence:
        evidence["duration_minutes"] = evidence.pop("duration")
    result.update(retirement(doc, title=title or result.get("title"), code=code or result.get("code"),
                             current=current))
    result["metadata_evidence"] = evidence
    result["conflicts"] = conflicts
    try:
        rows = snapshot_domains(blob, mime, vendor, title, doc, code, current)
        result["domains"] = rows
        result["domain_error"] = None
    except ValueError as e:
        result["domains"] = []
        result["domain_error"] = str(e)
    return result


def structured_quotes(blob, mime):
    """Individual JSON-LD scalar values that can support structured syllabus facts."""
    if mime != "text/html":
        return []
    doc = document(blob, mime)
    values = []

    def visit(x):
        if isinstance(x, dict):
            for v in x.values():
                visit(v)
        elif isinstance(x, list):
            for v in x:
                visit(v)
        elif isinstance(x, str):
            values.append(clean(x))
        elif isinstance(x, (int, float)) and not isinstance(x, bool):
            values.append(str(x))
    visit(doc["jsonld"])
    return values


def quote_supported(blob, mime, quote, normalized=None):
    from capture_official_source import normalized_text
    q = clean(quote)
    if not q:
        return False
    normalized = normalized_text(blob, mime) if normalized is None else normalized
    if q in normalized:
        return True
    return q in structured_quotes(blob, mime)


def from_store(store, exam, current=None):
    import official_snapshots
    e = official_snapshots.verify_store(store, exam)
    s = e["source"]
    blob = (Path(store) / "snapshots" / (s["sha256"] + ".bin")).read_bytes()
    if sha(blob) != s["sha256"]:
        raise ValueError("official snapshot changed")
    result = extract(blob, s["content_type"], e["vendor"], e["official_title"], e["official_code"], current)
    result["domains"] = e["domains"]
    result["domain_error"] = None
    result["exam_code"] = exam
    result["official_url"] = s["url"]
    return result


def enforce_available(store, evidence, current=None):
    s = evidence["source"]
    blob = (Path(store) / "snapshots" / (s["sha256"] + ".bin")).read_bytes()
    if sha(blob) != s["sha256"]:
        raise ValueError("official snapshot changed")
    doc = document(blob, s["content_type"])
    profile = bound_html_profile(evidence["vendor"])
    if profile and urlsplit(s["url"]).hostname == profile["host"]:
        doc = bound_html_scope(doc, evidence["vendor"], evidence["official_title"], evidence["official_code"], current, evidence["requested_url"], s["url"])
    r = retirement(doc, evidence["official_title"], evidence["official_code"], current)
    if r["status"] == "retired":
        raise ValueError("official source states that the exam is retired"
                         + (": " + r["retirement_date"] if r["retirement_date"] else ""))
    return r


def main(argv=None):
    os.umask(0o077)
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--store", required=True)
    ap.add_argument("--exam", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--content-pack", help="Also generate a five-schema Content Pack in this new directory")
    args = ap.parse_args(argv)
    try:
        reason = policy_reason(args.exam)
        if reason:
            raise ValueError(reason)
        result = from_store(args.store, args.exam)
        write(args.output, result)
        if args.content_pack:
            import generate_content_pack
            generate_content_pack.generate(args.store, args.exam, args.content_pack)
        print(json.dumps({"status": result["status"], "exam_code": args.exam,
                          "domains": len(result["domains"])}))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(json.dumps({"status": "held", "error": str(e)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
