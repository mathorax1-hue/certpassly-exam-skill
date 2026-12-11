#!/usr/bin/env python3
"""Lane A exporter: build a Template v1 JSON from a v2 site file.

ORDER-022 Z1. The shape below is the shape the site importer reads
(app/Services/ExamPublication/TemplateExamImportService.php and the
kit packages/kits/publication/CertPassly_Publication_Template_v1:
TEMPLATE.blank.json, EXAMPLE.complete.json, exam.schema.json).
Neither the kit files nor the importer are in this repo, so the
authority for the shape is the ORDER-022 addendum A1 field list,
as reconstructed in the Z1 design (order022/z1/z1-design.md).
The old field list (FULL-PLAN section 19, quoted in the 0.2.68
docstring) is superseded for Template v1 purposes.

Output shape (exact key sets; see tests/test_template_v1_site_shape.py
for the Python copy of the importer rules):

- Top level: template_version "certpassly.exam.v1", vendor,
  certification, exam, version, sections, questions.
- vendor: {"slug", "name"} (website_url, description optional,
  omitted here: no official source was gathered for them).
- certification: {"name", "code", "level"} (level one of
  foundational, associate, professional, specialty; description
  optional, omitted). The code is the exam code when the official
  certification has no code; that fallback is recorded, never
  hidden (see build_header_from_facts).
- exam: {"code", "name", "slug", "facts"} with facts
  {"duration_minutes", "official_question_count", "passing_score",
  "source_url", "verified_at"}. official_question_count is the
  official count from the facts, never the bank size.
- version: {"version_code", "effective_date", "source_url"}.
- sections: [{"number", "name", "weight_percentage",
  "topics": [{"key", "name"}]}]. Section number is the official
  guide section number when known (from the domains file), else
  sequential in first-seen order (synthetic runs only). Section
  names equal the v2 domain names character for character. A
  topic key is the domain name string (reading, Z1 design section
  7 item 1; Exam to confirm against the hand-built file).
- questions: a TOP-LEVEL list, site file order. Each question:
  {"key", "topic", "type", "difficulty", "prompt", "options",
  "explanation", "references"} (takeaway optional, omitted: no
  source). topic is the mapped domain by definition (Z5): it
  comes from the v2 question "domain" field, falling back to the
  reviewed domain map. The explanation record topic and the
  sidecar topic are NO LONGER topic sources; a disagreement is
  cross-checked and reported in the left-out/report file under
  "topic_disagreements", never silently overwritten and never
  used to hold the question.
- Each option: {"letter", "text", "is_correct", "rationale"}.
  letter is A, B, C in order. is_correct comes from the v2 site
  file answer_key (0-based positions). rationale is at least 20
  characters. Answer shape is checked: single_choice needs at
  least 2 options and exactly 1 correct; true_false needs
  exactly 2 options and 1 correct; multiple_select needs at
  least 3 options, at least 2 correct, and fewer correct than
  options.
- Each reference: {"title", "url", "verified_at"} with
  verified_at truncated to YYYY-MM-DD. title comes from the
  reference entry itself when it carries one, else from the
  <title> of the saved official receipt HTML for that URL
  (--receipts-dir, matched by URL and checked by sha256). No
  receipt and no entry title means the question is left out
  with "missing reference title". A title is never invented and
  never taken from the explanation record title (that is a
  CertPassly question page title, not the cited document title).

Weights and blocked status (ORDER-022 Z1 acceptance f, P21
ORDER-023 addendum A2): weight_percentage is required by the
importer. Weights arrive ONLY from a weights input (--weights,
or the domains file when it carries a non-null weight). No CLI
default, no computed value, no 0 is ever put in by this builder
on its own: derived weights are computed by
scripts/derive_domain_weights.py from the official objective
counts and passed in through --weights, with weight_source
derived_objective_count and the counts, the note and the receipt
kept. The report always carries a "weights" block with the
weight_percentage and provenance (weight_source, objective_count,
note, source_url, receipt_id) of every domain that has a weight.
The Template v1 file keeps the exact importer shape: sections
carry weight_percentage only, and the derivation label lives in
the weights file metadata and in the report, never as an extra
key in the template file. When any section that would be emitted
has no weight, the builder writes NO Template v1 output file,
writes the left-out/report file with {"status": "blocked",
"reason": "missing_official_domain_weights", "included_count":
<the count that WOULD be included>, "left_out_count": ...,
"left_out": ..., "blocked_sections": [...]}, and exits 0.
Blocked is a held status, not a script fault. A stale output
file at the output path is removed so it cannot look like a
fresh valid result. When --no-official-guide is given, no
official guide was found (P11): Template v1 is held with
{"status": "held", "reason": "no_official_exam_guide"} and no
domain or weight is invented.

Schema-only limits (G41, FULL-PLAN section 23): the kit's
exam.schema.json limits what the importer accepts, and the builder
enforces them: option letters A to H, 2 to 8 options, prompt at
least 10 characters, seo_title at most 70 characters,
seo_description at most 160 characters, passing_score at most
1000, no extra question keys, no duplicate question keys (G40).
--kit-schema gives the real exam.schema.json from the site kit
(read only, never copied into the skill repo); without it the
builder reads the limits from config/site_gates.json, which copies
them from the gates file, and records kit_schema_source as
gates_file in the report. A question that breaks a per-question
limit is left out with reason "template_schema"; a header that
breaks a header limit holds the whole file with the same reason.
A stale output file is removed in both cases.

Input:

- --site-file: a v2 site file (top level exam and questions). The
  prompt comes from learner.stem and the options from
  learner.choices, both rich text flattened to plain text.
- --explanations-dir: one JSON file per question key, named
  <question_key>.json, with the authored explanation text and one
  rationale per option:

      {"question_key": "q001",
       "explanation": "<at least 50 characters>",
       "rationales": {"A": "<at least 20 characters>",
                      "B": "<at least 20 characters>"},
       "topic": "<cross-checked only, never used as the topic>"}

  The explanation may also be {"text": "..."}.
- --references: one JSON file mapping a question key to a list of
  references, each {"url": "https://...", "verified_at": "...",
  "title": "<optional cited document title>"}. Only the
  references file supplies references. The v2 answer.references
  list is not used: its entries have no verified_at, and a
  verified_at value is never invented.
- --topics: an optional topics sidecar JSON (ORDER-019 V5,
  ORDER-020 W4). The sidecar supplies DIFFICULTY only now (and
  is cross-checked for topic); it never supplies a topic, an
  explanation, rationales, references or a key. When --topics
  is omitted, the builder looks for topics-<EXAM>.json next to
  the --references file and uses it when present.
- --domain-map: an optional reviewed domain map JSON. Accepted
  shapes: {"mapped": [{"question_key": ..., "domain": ...}]},
  a list of {"question_key", "domain"} rows, or a flat mapping
  of question key to domain string. It is the fallback topic
  source when the v2 question carries no domain.
- --domains: an optional domains file ({"domains":
  [{"domain_key": "D1", "domain_name": ..., "weight": null,
  "objectives": [...]}]}), giving guide section numbers (D1 is
  1) and, when non-null, official weights. The objectives list
  is the input scripts/derive_domain_weights.py counts when the
  guide states no percentages.
- --weights: an optional weights file mapping each domain name
  to its official weight_percentage, either {"Domain": 25} or
  {"weights": {"Domain": {"weight_percentage": 25,
  "weight_source": ..., "objective_count": ..., "note": ...,
  "source_url": ..., "receipt_id": ...}}}. Weights from this
  file win over weights in the domains file. The weight_source
  of each entry is recorded in the report weights block.
- --receipts-dir: a directory of saved official receipts
  (*.source.json plus the saved content files) used to resolve
  reference titles by URL, with the sha256 checked.
- Header: either --header (a JSON file with vendor,
  certification, exam and version objects in the shape above)
  or --facts (research/facts.json) plus --vendor-slug and
  --vendor-map (config/vendor_display_names.json, Z2).
  --version-code is optional: it wins when given, else the
  version code comes from a fact-version_code fact, else from
  the version-date fact as YYYY-MM-DD (ORDER-023 Exam ruling).
  The certification code comes from a fact-certification_code
  fact when one exists (ORDER-023 A3), else the exam code is
  the fallback. The old --vendor / --certification / --exam /
  --version plain-string flags are removed: strings cannot
  carry the new header shape. The header never falls back to
  the site file exam block.
- --lane-b: an optional repeatable TYPE=REASON mapping (ORDER-021
  Lane A ruling). A question whose type is not in Lane A and is
  listed in the mapping is left out with the mapped reason
  instead of "type not in Lane A". The mapping never admits a
  type to Lane A: it only renames the hold reason for a type
  that stays out. The pipeline passes
  image_based_choice=lane_b_image_based_choice, so the 8 image
  exhibit items are held with that reason in the left-out file.
  Without --lane-b the builder behaves exactly as before.

Output: one Template v1 JSON (--output) and one left-out/report
file (--left-out, default <output stem>.left-out.json next to
the output). When the status is blocked or held, no Template v1
file is written (a stale one at the output path is removed).

A question with any required field missing is left out of the
Template v1 file and listed with the reason. It is never filled
by guessing. Questions of other types are left out with reason
"type not in Lane A". The first failing check decides the
reason, in this order: type, prompt, options, answer key,
answer shape, topic, difficulty, explanation, rationale,
references (including missing reference title). Left-out reason
vocabulary (ORDER-022 A1): "explanation_too_short" and
"rationale_too_short" (renamed from "short explanation" and
"short option rationale").

Standard library only. No network. No AI. Never edits the site
file. Exit codes: 0 the output was written, or the status is
blocked or held (the left-out/report file is the record);
1 an input file is missing or invalid; 2 usage error.
"""
from __future__ import annotations

import argparse
import hashlib
import html as html_lib
import json
import re
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
import check_site_gates

TEMPLATE_VERSION = "certpassly.exam.v1"
LANE_A_TYPES = ("single_choice", "multiple_select", "true_false")
DIFFICULTIES = ("easy", "medium", "hard")
CERTIFICATION_LEVELS = ("foundational", "associate", "professional",
                        "specialty")
MIN_EXPLANATION_CHARS = 50
MIN_RATIONALE_CHARS = 20
MIN_PROMPT_CHARS = 10
MAX_OPTIONS = 8
BLOCKED_REASON = "missing_official_domain_weights"
NO_GUIDE_REASON = "no_official_exam_guide"
VENDOR_DISPLAY_NAME_MISSING = "vendor_display_name_missing"
WEIGHT_SOURCES = ("official", "derived_objective_count", "none")

# Keys in rich text that carry no prompt or option text.
_SKIP_KEYS = {"type", "marks", "link", "kind", "url"}
_DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _load_json(path: Path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _plain_text(value) -> str:
    """Flatten v2 rich text (or a plain string) to plain text."""
    if isinstance(value, str):
        return value
    if isinstance(value, list):
        parts = [_plain_text(item) for item in value]
        return " ".join(part for part in parts if part)
    if isinstance(value, dict):
        parts = []
        for key, item in value.items():
            if key in _SKIP_KEYS:
                continue
            parts.append(_plain_text(item))
        return " ".join(part for part in parts if part)
    return ""


def _norm_ws(text: str) -> str:
    return " ".join(str(text).split())


def _date_part(value) -> str | None:
    """Truncate a verified_at value to YYYY-MM-DD, or None."""
    if not isinstance(value, str):
        return None
    text = value.strip()
    if _DATE_RE.match(text):
        return text
    if len(text) >= 10 and _DATE_RE.match(text[:10]):
        return text[:10]
    return None


def _explanation_text(record) -> str:
    """Read the explanation text from an explanation record."""
    if not isinstance(record, dict):
        return ""
    value = record.get("explanation")
    if isinstance(value, str):
        return _norm_ws(value)
    if isinstance(value, dict):
        return _norm_ws(value.get("text") or "")
    return ""


def _rationales(record) -> dict:
    """Read the per-option rationales as {letter: text}."""
    if not isinstance(record, dict):
        return {}
    value = record.get("rationales")
    if not isinstance(value, dict):
        return {}
    out = {}
    for letter, text in value.items():
        if isinstance(text, str):
            out[str(letter).strip().upper()] = _norm_ws(text)
    return out


def _valid_references(value) -> tuple[list, int]:
    """Keep the valid references; count the dropped ones.

    A reference is valid only when it has an https url and a
    verified_at value that truncates to YYYY-MM-DD. Invalid
    entries are dropped, never repaired. Titles are resolved
    later (see _resolve_title); a missing title is a separate
    left-out reason, not a dropped entry.
    """
    kept = []
    dropped = 0
    if isinstance(value, list):
        for entry in value:
            if not isinstance(entry, dict):
                dropped += 1
                continue
            url = entry.get("url")
            verified_at = _date_part(entry.get("verified_at"))
            if (isinstance(url, str) and url.startswith("https://")
                    and verified_at is not None):
                kept.append({"url": url, "verified_at": verified_at,
                             "title": entry.get("title")
                             if isinstance(entry.get("title"), str)
                             else None})
            else:
                dropped += 1
    return kept, dropped


def _load_receipt_titles(receipts_dir: Path) -> dict:
    """Index saved receipt HTML titles by source URL.

    Each *.source.json names source_url, sha256 and
    saved_content_path. The saved file bytes must hash to the
    recorded sha256; the <title> is read from the saved HTML,
    HTML entities decoded, whitespace normalized. A receipt
    whose bytes do not match, or whose saved content has no
    usable <title>, contributes no title (the question is left
    out with "missing reference title" instead of getting an
    invented one). Returns {url: title}.
    """
    titles: dict[str, str] = {}
    if receipts_dir is None:
        return titles
    receipts_dir = Path(receipts_dir)
    if not receipts_dir.is_dir():
        raise ValueError(f"receipts dir not found: {receipts_dir}")
    for receipt_path in sorted(receipts_dir.glob("*.source.json")):
        try:
            record = _load_json(receipt_path)
        except (OSError, ValueError, json.JSONDecodeError):
            continue
        if not isinstance(record, dict):
            continue
        url = record.get("source_url")
        sha = record.get("sha256")
        saved_name = record.get("saved_content_path")
        if not (isinstance(url, str) and isinstance(sha, str)
                and isinstance(saved_name, str)):
            continue
        saved = receipts_dir / saved_name
        if saved.suffix.lower() not in (".html", ".htm"):
            continue
        try:
            data = saved.read_bytes()
        except OSError:
            continue
        if hashlib.sha256(data).hexdigest() != sha:
            continue
        match = re.search(r"<title[^>]*>(.*?)</title>",
                          data.decode("utf-8", errors="ignore"),
                          re.S | re.I)
        if not match:
            continue
        title = _norm_ws(html_lib.unescape(match.group(1)))
        if title:
            titles[url] = title
    return titles


def _bare_key(key: str) -> str:
    """Bare question key ("q033") for a full key ("2V0-21.23-q033").

    A sidecar entry may be keyed either way; the bare form is the
    last dash-separated segment when it looks like a question
    number. Anything else maps to itself.
    """
    tail = str(key).split("-")[-1]
    # t131 p085: a repeat occurrence key is qNNNo<k> (q005o2). The
    # occurrence suffix is part of the identity, so the bare form
    # keeps it; stripping it would collapse occurrences together.
    body = tail[1:]
    if tail.startswith("q") and "o" in body:
        number, _, occurrence = body.partition("o")
        if number.isdigit() and occurrence.isdigit():
            return tail
    elif len(tail) > 1 and tail[0] == "q" and body.isdigit():
        return tail
    return str(key)


def _normalize_topics(value) -> dict:
    """Normalize a topics sidecar to {key: {"topic": str|None,
    "difficulty": str|None}}.

    Accepts the shipped sidecar shape (a dict with a "topics"
    mapping), a flat mapping of question key to entry, an entry
    that is a plain topic string, or None (no sidecar). Entries
    are indexed under both their exact key and their bare key, so
    a bare-key entry matches a full-key question and vice versa;
    lookup tries the exact key first. Entries with neither a
    usable topic nor a usable difficulty are dropped.
    """
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("topics sidecar is not a JSON object")
    mapping = value.get("topics")
    if not isinstance(mapping, dict):
        mapping = value
    out: dict[str, dict] = {}
    for key, entry in mapping.items():
        if not isinstance(key, str) or not key.strip():
            continue
        topic = None
        difficulty = None
        if isinstance(entry, str):
            topic = entry
        elif isinstance(entry, dict):
            topic = entry.get("topic")
            difficulty = entry.get("difficulty")
        else:
            continue
        if isinstance(topic, str):
            topic = topic.strip() or None
        else:
            topic = None
        if isinstance(difficulty, str):
            difficulty = difficulty.strip() or None
        else:
            difficulty = None
        if topic is None and difficulty is None:
            continue
        record = {"topic": topic, "difficulty": difficulty}
        key = key.strip()
        out[key] = record
        bare = _bare_key(key)
        if bare != key:
            out.setdefault(bare, record)
    return out


def _load_topics(path: Path) -> dict:
    """Load and normalize a topics sidecar JSON file."""
    return _normalize_topics(_load_json(path))


def _topics_entry(topics: dict, key: str) -> dict | None:
    """Sidecar entry for a question key, exact key first, then bare."""
    if not topics:
        return None
    entry = topics.get(key)
    if entry is not None:
        return entry
    return topics.get(_bare_key(key))


def _normalize_domain_map(value) -> dict:
    """Normalize a reviewed domain map to {question key: domain}.

    Accepted shapes: {"mapped": [{"question_key", "domain"}]},
    a list of {"question_key", "domain"} rows, or a flat mapping
    of question key to domain string. Entries are indexed under
    both their exact key and their bare key.
    """
    if value is None:
        return {}
    rows = None
    if isinstance(value, dict):
        mapped = value.get("mapped")
        if isinstance(mapped, list):
            rows = mapped
        else:
            out: dict[str, str] = {}
            for key, domain in value.items():
                if isinstance(key, str) and isinstance(domain, str) \
                        and domain.strip():
                    out[key.strip()] = domain.strip()
                    bare = _bare_key(key.strip())
                    out.setdefault(bare, domain.strip())
            return out
    elif isinstance(value, list):
        rows = value
    else:
        raise ValueError("domain map is not a JSON object or list")
    out = {}
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        key = row.get("question_key")
        domain = row.get("domain")
        if isinstance(key, str) and isinstance(domain, str) \
                and key.strip() and domain.strip():
            out[key.strip()] = domain.strip()
            bare = _bare_key(key.strip())
            out.setdefault(bare, domain.strip())
    return out


def _domain_for(domain_map: dict, key: str) -> str | None:
    if not domain_map:
        return None
    value = domain_map.get(key) or domain_map.get(_bare_key(key))
    return value if isinstance(value, str) and value.strip() else None


def _normalize_weights(value) -> dict:
    """Normalize a weights input to {domain name: weight number}.

    Accepted shapes: {"Domain": 25}, {"weights": {"Domain": 25}},
    or {"weights": {"Domain": {"weight_percentage": 25,
    "source_url": ..., "receipt_id": ...}}}. A weight must be a
    number (int or float, not a bool, not a string); anything
    else is ignored, so a missing or malformed weight blocks
    rather than inventing one.
    """
    if value is None:
        return {}
    if not isinstance(value, dict):
        raise ValueError("weights input is not a JSON object")
    mapping = value.get("weights")
    if not isinstance(mapping, dict):
        mapping = value
    out: dict[str, float] = {}
    for domain, entry in mapping.items():
        if not isinstance(domain, str) or not domain.strip():
            continue
        weight = None
        if isinstance(entry, (int, float)) and not isinstance(entry, bool):
            weight = entry
        elif isinstance(entry, dict):
            raw = entry.get("weight_percentage")
            if isinstance(raw, (int, float)) and not isinstance(raw, bool):
                weight = raw
        if weight is not None:
            out[domain.strip()] = weight
    return out


def _weight_provenance(value) -> dict:
    """Weight provenance from a weights input, by domain name.

    The same shapes as _normalize_weights, plus the per-domain
    metadata scripts/derive_domain_weights.py writes:
    {"weights": {"Domain": {"weight_percentage": 25,
    "weight_source": "derived_objective_count", "objective_count":
    35, "note": "...", "source_url": ..., "receipt_id": ...}}}.
    A plain number carries no metadata: it is an official weight
    by the --weights contract (the file maps domain names to
    official weight_percentage values), so it records
    weight_source "official" with no counts and no note. A dict
    entry without a known weight_source records "official" the
    same way. A research domains file is also accepted: its
    "domains" list carries domain_name and a weight that is null
    or a plain number, and a non-null weight there is official
    by the same contract. Only the three weight_sources in
    WEIGHT_SOURCES are ever recorded; anything else is ignored,
    never invented.
    Returns {domain name: {weight_source, objective_count, note,
    source_url, receipt_id}} with None for absent fields.
    """
    out: dict[str, dict] = {}
    if not isinstance(value, dict):
        return out
    rows = value.get("domains")
    if isinstance(rows, list):
        for row in rows:
            if not isinstance(row, dict):
                continue
            name = row.get("domain_name")
            if not isinstance(name, str) or not name.strip():
                continue
            weight = row.get("weight")
            if isinstance(weight, (int, float)) \
                    and not isinstance(weight, bool):
                out[name.strip()] = {
                    "weight_source": "official",
                    "objective_count": None,
                    "note": None, "source_url": None,
                    "receipt_id": None,
                }
        return out
    mapping = value.get("weights")
    if not isinstance(mapping, dict):
        mapping = value
    for domain, entry in mapping.items():
        if not isinstance(domain, str) or not domain.strip():
            continue
        record: dict = {"weight_source": "official",
                        "objective_count": None,
                        "note": None, "source_url": None,
                        "receipt_id": None}
        if isinstance(entry, dict):
            source = entry.get("weight_source")
            if isinstance(source, str) and source.strip() in WEIGHT_SOURCES:
                record["weight_source"] = source.strip()
            count = entry.get("objective_count")
            if isinstance(count, int) and not isinstance(count, bool):
                record["objective_count"] = count
            note = entry.get("note")
            if isinstance(note, str) and note.strip():
                record["note"] = note.strip()
            url = entry.get("source_url")
            if isinstance(url, str) and url.strip():
                record["source_url"] = url.strip()
            receipt = entry.get("receipt_id")
            if isinstance(receipt, str) and receipt.strip():
                record["receipt_id"] = receipt.strip()
        out[domain.strip()] = record
    return out


def _domain_numbers_from_domains_file(value) -> dict:
    """Guide section numbers from a domains file.

    {"domains": [{"domain_key": "D1", "domain_name": ...}]} gives
    {"Architecture and Technologies": 1}. Returns {} when the
    file has no usable domain keys.
    """
    out: dict[str, int] = {}
    if not isinstance(value, dict):
        return out
    for row in value.get("domains") or []:
        if not isinstance(row, dict):
            continue
        name = row.get("domain_name") or row.get("name")
        key = row.get("domain_key")
        if isinstance(name, str) and isinstance(key, str):
            match = re.match(r"^D(\d+)$", key.strip())
            if match:
                out[name.strip()] = int(match.group(1))
    return out


def _weights_from_domains_file(value) -> dict:
    """Non-null weights from a domains file, if any."""
    out: dict[str, float] = {}
    if not isinstance(value, dict):
        return out
    for row in value.get("domains") or []:
        if not isinstance(row, dict):
            continue
        name = row.get("domain_name") or row.get("name")
        weight = row.get("weight")
        if isinstance(name, str) and isinstance(weight, (int, float)) \
                and not isinstance(weight, bool):
            out[name.strip()] = weight
    return out


def _slugify_exam_code(code: str) -> str:
    """Lowercase an exam code, turning each non-alphanumeric run
    into one hyphen: 2V0-21.23 becomes 2v0-21-23."""
    return re.sub(r"[^a-z0-9]+", "-", str(code).strip().lower()).strip("-")


def _fact_record(facts: dict, fact_id: str) -> dict | None:
    """Fact record by id from a facts.json document, or None."""
    if not isinstance(facts, dict):
        return None
    for fact in facts.get("facts") or []:
        if isinstance(fact, dict) and fact.get("id") == fact_id:
            return fact
    return None


def _fact_text(facts: dict, fact_id: str) -> str | None:
    """Text of one fact by id from a facts.json document."""
    record = _fact_record(facts, fact_id)
    if record is None:
        return None
    text = record.get("text")
    return text.strip() if isinstance(text, str) and text.strip() else None


def _fact_receipt(facts: dict, fact_id: str) -> dict | None:
    """Receipt object of one fact by id, or None."""
    record = _fact_record(facts, fact_id)
    if record is None:
        return None
    receipt = record.get("receipt")
    return receipt if isinstance(receipt, dict) else None


def _fact_quote(facts: dict, fact_id: str) -> str | None:
    """Receipt quote of one fact, else its text, else None.

    The quote is the verbatim cited text; the text is used only
    when the receipt carries no quote.
    """
    record = _fact_record(facts, fact_id)
    if record is None:
        return None
    receipt = record.get("receipt")
    if isinstance(receipt, dict):
        quote = receipt.get("quote")
        if isinstance(quote, str) and quote.strip():
            return quote.strip()
    text = record.get("text")
    return text.strip() if isinstance(text, str) and text.strip() else None


def _fact_receipt_id(facts: dict, fact_id: str) -> str | None:
    """Receipt id of one fact, or None when it carries none."""
    receipt = _fact_receipt(facts, fact_id)
    if receipt is None:
        return None
    value = receipt.get("receipt_id")
    return value.strip() if isinstance(value, str) and value.strip() else None


def _version_code_from_text(text: str | None) -> str | None:
    """Version code from a fact-version_code text, or None.

    YYYY-MM-DD is used as-is; MM/DD/YYYY becomes YYYY-MM-DD;
    any other non-empty text is used as written (the same rule
    as the --version-code flag).
    """
    if not isinstance(text, str) or not text.strip():
        return None
    text = text.strip()
    if _DATE_RE.match(text):
        return text
    parsed = _date_from_text(text)
    return parsed if parsed is not None else text


def _int_from_text(text: str | None, pattern: str) -> int | None:
    if not isinstance(text, str):
        return None
    match = re.search(pattern, text)
    return int(match.group(1)) if match else None


def _date_from_text(text: str | None) -> str | None:
    """MM/DD/YYYY in a fact text becomes YYYY-MM-DD, or None."""
    if not isinstance(text, str):
        return None
    match = re.search(r"(\d{1,2})/(\d{1,2})/(\d{4})", text)
    if not match:
        return None
    month, day, year = (int(match.group(1)), int(match.group(2)),
                        int(match.group(3)))
    return f"{year:04d}-{month:02d}-{day:02d}"


def load_vendor_map(path: Path) -> dict:
    """Load config/vendor_display_names.json (Z2).

    Returns the vendors mapping. A missing file or bad JSON is a
    script fault and raises: the map is part of the skill, never
    guessed and never title-cased from the slug.
    """
    data = _load_json(Path(path))
    if not isinstance(data, dict) or not isinstance(
            data.get("vendors"), dict):
        raise ValueError(
            f"vendor display name map has no vendors object: {path}")
    return data["vendors"]


def display_name_for(slug: str, mapping: dict) -> str | None:
    """Display name for an exact slug match, or None.

    No fuzzy match, no title-casing, no default.
    """
    if not isinstance(slug, str) or not mapping:
        return None
    entry = mapping.get(slug.strip().lower())
    if isinstance(entry, dict):
        name = entry.get("display_name")
        return name if isinstance(name, str) and name.strip() else None
    if isinstance(entry, str) and entry.strip():
        return entry.strip()
    return None


def build_header_from_facts(facts: dict, vendor_slug: str,
                            vendor_map: dict, version_code: str | None
                            ) -> tuple[dict, list[str]]:
    """Build the Template v1 header objects from official facts.

    facts is a facts.json document, vendor_slug the catalog
    vendor_slug, vendor_map the Z2 config map, version_code the
    --version-code flag value, which wins when given. Without
    the flag, the version code comes from a fact-version_code
    fact first, then from the version-date fact
    (fact-skills_measured_or_version_date) as YYYY-MM-DD
    (ORDER-023 Exam ruling: the official exam date is used;
    the guide document revision stamp "REV. 12/2023" is not).
    The certification code comes from a fact-certification_code
    fact when one exists (ORDER-023 A3), else the exam code is
    the fallback. Returns (header, notes). Raises ValueError
    when a required value has no official source: a missing
    vendor map entry raises with reason
    vendor_display_name_missing, a missing version code with
    missing_official_version_code, and missing facts with
    missing_official_exam_facts. Nothing is invented: a
    fallback is recorded in the notes, never hidden; the exam
    slug is a mechanical transform of the exam code. Each fact
    used for the version code or the certification code is
    recorded in the notes with its fact id and cited quote (and
    the receipt id and URL for the certification code).
    """
    notes: list[str] = []
    exam_code = _fact_text(facts, "fact-code")
    exam_name = _fact_text(facts, "fact-official_name")
    cert_name = _fact_text(facts, "fact-related_certification")
    if not exam_code or not exam_name or not cert_name:
        raise ValueError(
            "missing_official_exam_facts: facts.json lacks "
            "fact-code, fact-official_name or "
            "fact-related_certification")
    vendor_name = display_name_for(vendor_slug, vendor_map)
    if vendor_name is None:
        raise ValueError(
            f"{VENDOR_DISPLAY_NAME_MISSING}: no entry for slug "
            f"'{vendor_slug}' in the vendor display name map")
    # Certification code (ORDER-023 A3): an official code fact
    # wins. The exam code is only the fallback when no official
    # code exists, and that fallback is recorded, never hidden.
    cert_code = _fact_text(facts, "fact-certification_code")
    if cert_code:
        cert_receipt = _fact_receipt(facts, "fact-certification_code")
        cert_receipt_id = _fact_receipt_id(
            facts, "fact-certification_code")
        cert_url = cert_receipt.get("url") if cert_receipt else None
        citation = "from fact-certification_code"
        if cert_receipt_id and isinstance(cert_url, str) and cert_url:
            citation += " (receipt %s, %s)" % (cert_receipt_id, cert_url)
        elif isinstance(cert_url, str) and cert_url:
            citation += " (%s)" % cert_url
        notes.append('certification code "%s" %s' % (cert_code, citation))
    else:
        cert_code = exam_code
        notes.append(
            "certification code is the exam code: no official "
            "certification code exists (the guide prints a stale "
            "certification code under Certification Requirements; that "
            "string is not used as the code)")
    # Version code (ORDER-023 Exam ruling): the flag wins, then
    # a fact-version_code fact, then the version-date fact.
    version_source: str | None = None
    if version_code and str(version_code).strip():
        version_code = str(version_code).strip()
    else:
        parsed = _version_code_from_text(
            _fact_text(facts, "fact-version_code"))
        if parsed is not None:
            version_code = parsed
            version_source = "fact-version_code"
        else:
            parsed = _date_from_text(_fact_text(
                facts, "fact-skills_measured_or_version_date"))
            if parsed is not None:
                version_code = parsed
                version_source = \
                    "fact-skills_measured_or_version_date"
    if not version_code or not str(version_code).strip():
        raise ValueError(
            "missing_official_version_code: no version code "
            "source (use --version-code or a fact-version_code "
            "fact)")
    version_code = str(version_code).strip()
    if version_source is not None:
        quote = _fact_quote(facts, version_source)
        if quote:
            notes.append('version_code "%s" from %s: "%s"'
                         % (version_code, version_source, quote))
        else:
            notes.append('version_code "%s" from %s'
                         % (version_code, version_source))
    effective_date = _date_from_text(_fact_text(
        facts, "fact-skills_measured_or_version_date"))
    if effective_date is None:
        raise ValueError(
            "missing_official_exam_facts: no usable date in "
            "fact-skills_measured_or_version_date")
    duration = _int_from_text(
        _fact_text(facts, "fact-duration"), r"(\d+)\s*minutes")
    official_count = _int_from_text(
        _fact_text(facts, "fact-question_count_or_official_range"),
        r"(\d+)-item")
    passing = _int_from_text(
        _fact_text(facts, "fact-passing_score"),
        r"passing score of (\d+)")
    guide_receipt = _fact_receipt(facts, "fact-official_name")
    source_url = None
    verified_at = None
    if guide_receipt:
        source_url = guide_receipt.get("url")
        verified_at = _date_part(guide_receipt.get("date_karachi"))
    if not isinstance(source_url, str) or not source_url.startswith(
            "https://"):
        raise ValueError(
            "missing_official_exam_facts: no guide source_url in "
            "the fact-official_name receipt")
    if verified_at is None:
        raise ValueError(
            "missing_official_exam_facts: no verified date in "
            "the fact-official_name receipt")
    header = {
        "vendor": {"slug": vendor_slug.strip().lower(),
                   "name": vendor_name},
        "certification": {"name": cert_name, "code": cert_code,
                          "level": "professional"},
        "exam": {
            "code": exam_code,
            "name": exam_name,
            "slug": _slugify_exam_code(exam_code),
            "facts": {
                "duration_minutes": duration,
                "official_question_count": official_count,
                "passing_score": passing,
                "source_url": source_url,
                "verified_at": verified_at,
            },
        },
        "version": {"version_code": version_code,
                    "effective_date": effective_date,
                    "source_url": source_url},
    }
    # A fact without a receipt is omitted, never invented: drop
    # any facts value that could not be read from the receipts.
    facts_out = header["exam"]["facts"]
    for key in ("duration_minutes", "official_question_count",
                "passing_score"):
        if facts_out[key] is None:
            del facts_out[key]
    if not facts_out:
        del header["exam"]["facts"]
    return header, notes


def _check_answer_key(question: dict, option_count: int
                      ) -> tuple[list | None, str | None]:
    """Read and validate the v2 answer_key (0-based positions).

    Returns (key list, None) or (None, reason). A missing key,
    a non-list key, or a position outside the option range is
    "missing answer key". The key is never invented.
    """
    answer = question.get("answer")
    key = answer.get("answer_key") if isinstance(answer, dict) else None
    if not isinstance(key, list) or not key:
        return None, "missing answer key"
    if any(not isinstance(pos, int) or isinstance(pos, bool)
           or pos < 0 or pos >= option_count for pos in key):
        return None, "missing answer key"
    return sorted(set(key)), None


def _answer_shape_ok(qtype: str, option_count: int,
                     correct_count: int) -> bool:
    if qtype == "single_choice":
        return option_count >= 2 and correct_count == 1
    if qtype == "true_false":
        return option_count == 2 and correct_count == 1
    if qtype == "multiple_select":
        return (option_count >= 3 and correct_count >= 2
                and correct_count < option_count)
    return False


def _check_question(question: dict, index: int, explanations: dict,
                    references: dict, topics: dict | None = None,
                    lane_b_reasons: dict | None = None,
                    domain_map: dict | None = None,
                    receipt_titles: dict | None = None,
                    disagreements: list | None = None
                    ) -> tuple[dict | None, dict | None, int]:
    """Build one Template v1 question, or return its left-out reason.

    Returns (built question, None, dropped refs) on success, or
    (None, left-out entry, dropped refs) when the question cannot
    be built. Dropped refs counts the invalid reference entries
    seen for this question, whether it is built or left out.
    Topic is the mapped domain by definition: the v2 question
    "domain" field, falling back to the reviewed domain map.
    The explanation record topic and the sidecar topic are
    cross-checked only; a disagreement is appended to
    disagreements as {"key", "domain", "source", "topic"}.
    """
    key = question.get("question_key")
    if not isinstance(key, str) or not key.strip():
        key = f"questions[{index}]"
        return None, {"key": key, "reason": "missing question_key"}, 0
    key = key.strip()

    def left_out(reason: str) -> tuple[None, dict, int]:
        return None, {"key": key, "reason": reason}, dropped

    refs, dropped = _valid_references(references.get(key))

    qtype = question.get("type")
    if qtype not in LANE_A_TYPES:
        # ORDER-021 Lane A ruling: a non-Lane-A type listed in the
        # lane-b mapping is held with its mapped reason (for
        # example image_based_choice is held
        # lane_b_image_based_choice). The mapping never admits a
        # type to Lane A.
        if lane_b_reasons and qtype in lane_b_reasons:
            return left_out(lane_b_reasons[qtype])
        return left_out("type not in Lane A")

    learner = question.get("learner") or {}
    if not isinstance(learner, dict):
        learner = {}
    prompt = _norm_ws(_plain_text(learner.get("stem")))
    if not prompt:
        return left_out("missing prompt")
    if len(prompt) < MIN_PROMPT_CHARS:
        return left_out("template_schema: prompt under "
                        f"{MIN_PROMPT_CHARS} characters")

    raw_choices = learner.get("choices") or []
    if not isinstance(raw_choices, list):
        raw_choices = []
    options_text = [_norm_ws(_plain_text(choice))
                    for choice in raw_choices]
    if len(options_text) < 2:
        return left_out("fewer than 2 options")
    if len(options_text) > MAX_OPTIONS:
        return left_out("template_schema: more than "
                        f"{MAX_OPTIONS} options")
    if any(not text for text in options_text):
        return left_out("missing option text")

    answer_key, key_reason = _check_answer_key(question,
                                               len(options_text))
    if key_reason is not None:
        return left_out(key_reason)
    if not _answer_shape_ok(qtype, len(options_text), len(answer_key)):
        return left_out("invalid answer shape")

    # Topic is the mapped domain. The v2 domain field first, the
    # reviewed domain map second. Nothing else is a topic source.
    domain = question.get("domain")
    domain = domain.strip() if isinstance(domain, str) else None
    if not domain:
        domain = _domain_for(domain_map, key)
    if not domain:
        return left_out("missing topic")
    topic = domain

    record = explanations.get(key)
    sidecar = _topics_entry(topics, key)
    if disagreements is not None:
        record_topic = record.get("topic") \
            if isinstance(record, dict) else None
        if isinstance(record_topic, str) and record_topic.strip() \
                and record_topic.strip() != domain:
            disagreements.append(
                {"key": key, "domain": domain,
                 "source": "explanation_record",
                 "topic": record_topic.strip()})
        sidecar_topic = sidecar.get("topic") if sidecar else None
        if isinstance(sidecar_topic, str) and sidecar_topic.strip() \
                and sidecar_topic.strip() != domain:
            disagreements.append(
                {"key": key, "domain": domain,
                 "source": "topics_sidecar",
                 "topic": sidecar_topic.strip()})

    difficulty = question.get("difficulty")
    if not (isinstance(difficulty, str)
            and difficulty.strip() in DIFFICULTIES):
        # ORDER-017 T6: difficulty is not in the 04ff schema, so
        # it lives in the explanation record, the same place the
        # difficulty fallback already read from. Read it from
        # there when the question carries no valid difficulty.
        difficulty = record.get("difficulty") \
            if isinstance(record, dict) else None
    if not (isinstance(difficulty, str)
            and difficulty.strip() in DIFFICULTIES):
        # Topics sidecar is the last fallback only, for
        # difficulty. It never supplies a topic.
        difficulty = sidecar.get("difficulty") if sidecar else None
    if not (isinstance(difficulty, str)
            and difficulty.strip() in DIFFICULTIES):
        return left_out("missing or invalid difficulty")
    difficulty = difficulty.strip()

    if record is None:
        return left_out("missing explanation")
    explanation = _explanation_text(record)
    if not explanation:
        return left_out("missing explanation")
    if len(explanation) < MIN_EXPLANATION_CHARS:
        return left_out("explanation_too_short")

    rationales = _rationales(record)
    options = []
    for pos, text in enumerate(options_text):
        letter = chr(ord("A") + pos)
        rationale = rationales.get(letter)
        if rationale is None:
            return left_out("missing option rationale")
        if len(rationale) < MIN_RATIONALE_CHARS:
            return left_out("rationale_too_short")
        options.append({"letter": letter, "text": text,
                        "is_correct": pos in answer_key,
                        "rationale": rationale})

    if not refs:
        return left_out("no valid reference")
    resolved_refs = []
    for ref in refs:
        title = ref.get("title")
        if not (isinstance(title, str) and title.strip()):
            title = (receipt_titles or {}).get(ref["url"])
        if not (isinstance(title, str) and title.strip()):
            return left_out("missing reference title")
        resolved_refs.append({"title": _norm_ws(title),
                              "url": ref["url"],
                              "verified_at": ref["verified_at"]})

    return {
        "key": key,
        "type": qtype,
        "topic": topic,
        "prompt": prompt,
        "options": options,
        "explanation": explanation,
        "references": resolved_refs,
        "difficulty": difficulty,
    }, None, dropped


def _validate_metadata(metadata: dict) -> dict:
    """Check the header objects; return the cleaned header.

    vendor, certification, exam and version must be objects with
    their required fields filled. A string header (the 0.2.68
    shape) is rejected, never silently wrapped.
    """
    if not isinstance(metadata, dict):
        raise ValueError("header metadata is not a JSON object")
    vendor = metadata.get("vendor")
    certification = metadata.get("certification")
    exam = metadata.get("exam")
    version = metadata.get("version")
    if not isinstance(vendor, dict) or not isinstance(
            vendor.get("slug"), str) or not vendor["slug"].strip() \
            or not isinstance(vendor.get("name"), str) \
            or not vendor["name"].strip():
        raise ValueError("header vendor must be an object with "
                         "slug and name")
    if not isinstance(certification, dict) \
            or not isinstance(certification.get("name"), str) \
            or not certification["name"].strip() \
            or not isinstance(certification.get("code"), str) \
            or not certification["code"].strip():
        raise ValueError("header certification must be an object "
                         "with name and code")
    level = certification.get("level")
    if level is not None and level not in CERTIFICATION_LEVELS:
        raise ValueError("header certification level must be one of "
                         + ", ".join(CERTIFICATION_LEVELS))
    if not isinstance(exam, dict) \
            or not isinstance(exam.get("code"), str) \
            or not exam["code"].strip() \
            or not isinstance(exam.get("name"), str) \
            or not exam["name"].strip() \
            or not isinstance(exam.get("slug"), str) \
            or not exam["slug"].strip():
        raise ValueError("header exam must be an object with code, "
                         "name and slug")
    if not isinstance(version, dict) \
            or not isinstance(version.get("version_code"), str) \
            or not version["version_code"].strip() \
            or not isinstance(version.get("effective_date"), str) \
            or not _DATE_RE.match(version["effective_date"].strip()):
        raise ValueError("header version must be an object with "
                         "version_code and effective_date (YYYY-MM-DD)")
    return {"vendor": vendor, "certification": certification,
            "exam": exam, "version": version}


def build_template_v1(site_data: dict, explanations: dict,
                      references: dict, metadata: dict,
                      topics: dict | None = None,
                      lane_b_reasons: dict | None = None,
                      weights: dict | None = None,
                      receipt_titles: dict | None = None,
                      domain_map: dict | None = None,
                      domain_numbers: dict | None = None,
                      header_notes: list | None = None,
                      weight_provenance: dict | None = None,
                      kit_schema: dict | None = None
                      ) -> tuple[dict | None, dict]:
    """Build the Template v1 file and the left-out/report file.

    site_data is the parsed v2 site file. explanations maps a
    question key to its explanation record. references maps a
    question key to its reference list. metadata holds the header
    objects (vendor, certification, exam, version). topics is an
    optional topics sidecar (raw sidecar dict or the normalized
    mapping from _load_topics); it supplies difficulty only, never
    a topic. lane_b_reasons is an optional mapping of non-Lane-A
    type to hold reason (see --lane-b); it never admits a type
    to Lane A. weights maps domain name to official
    weight_percentage (see _normalize_weights), and
    weight_provenance is the per-domain provenance from
    _weight_provenance (weight_source, objective_count, note,
    source_url, receipt_id). receipt_titles maps reference URL to
    its saved-receipt title. domain_map is the reviewed domain map
    (see _normalize_domain_map). domain_numbers maps domain name
    to guide section number. header_notes is the list of header
    notes from build_header_from_facts (fact ids, quotes and
    receipt citations); it is copied into the report so the
    citation survives in the stored left-out file, not only in
    stdout. The report always carries a "weights" block with the
    weight_percentage and provenance of every domain that has a
    weight, so the run report proves where each weight came from.
    The Template v1 file itself keeps the exact importer shape:
    sections carry weight_percentage only, and the derivation
    label lives in the weights file metadata and in this report,
    never as an extra key in the template file.

    Returns (template, report). template is None when the status
    is blocked: no file that looks valid is ever written then.
    report always carries status ("built" or "blocked"), the
    exam code string, included_count (the count that WOULD be
    included when blocked), left_out_count, the full left_out
    list, topic_disagreements, and blocked_sections when
    blocked. Nothing is invented: a question with any required
    field missing is left out.
    kit_schema is the real exam.schema.json from the site kit
    when the caller has it; without it the schema-only limits
    come from config/site_gates.json and kit_schema_source in
    the report says gates_file. A header that breaks a
    schema-only limit holds the whole file (status held, reason
    template_schema); a question that breaks one is left out.
    """
    header = _validate_metadata(metadata)
    limits = check_site_gates.schema_only_limits(
        kit_schema, check_site_gates.load_config())
    header_violations: list[str] = []
    exam_block = header["exam"]
    seo_title = exam_block.get("seo_title")
    if isinstance(seo_title, str) \
            and len(seo_title) > limits["seo_title_max"]:
        header_violations.append(
            f"seo_title over {limits['seo_title_max']} characters")
    seo_description = exam_block.get("seo_description")
    if isinstance(seo_description, str) \
            and len(seo_description) > limits["seo_description_max"]:
        header_violations.append(
            "seo_description over "
            f"{limits['seo_description_max']} characters")
    facts = exam_block.get("facts")
    if isinstance(facts, dict):
        passing_score = facts.get("passing_score")
        if isinstance(passing_score, (int, float)) \
                and passing_score > limits["passing_score_max"]:
            header_violations.append(
                "passing_score over "
                f"{limits['passing_score_max']}")
    if header_violations:
        return None, {
            "status": "held",
            "reason": "template_schema",
            "exam_code": exam_block["code"],
            "included_count": 0,
            "left_out_count": 0,
            "left_out": [],
            "topic_disagreements": [],
            "blocked_sections": [],
            "schema_violations": header_violations,
            "kit_schema_source": "kit" if kit_schema else "gates_file",
        }
    questions = site_data.get("questions")
    if not isinstance(questions, list):
        raise ValueError("site file has no questions list")
    topics = _normalize_topics(topics)
    domain_map = _normalize_domain_map(domain_map)
    weights = _normalize_weights(weights)
    weight_provenance = dict(weight_provenance or {})
    domain_numbers = dict(domain_numbers or {})
    receipt_titles = dict(receipt_titles or {})
    lane_b_reasons = {str(k): str(v) for k, v in
                      dict(lane_b_reasons or {}).items()
                      if str(k).strip() and str(v).strip()}
    # The report weights block: weight_percentage plus provenance
    # for every domain that has a weight, in weights-file order.
    report_weights: dict[str, dict] = {}
    for domain, weight in weights.items():
        record = dict(weight_provenance.get(domain) or {})
        record.setdefault("weight_source", "official")
        record.setdefault("objective_count", None)
        record.setdefault("note", None)
        record.setdefault("source_url", None)
        record.setdefault("receipt_id", None)
        report_weights[domain] = {
            "weight_percentage": weight,
            "weight_source": record["weight_source"],
            "objective_count": record["objective_count"],
            "note": record["note"],
            "source_url": record["source_url"],
            "receipt_id": record["receipt_id"],
        }

    built_questions: list[dict] = []
    left_out: list[dict] = []
    disagreements: list[dict] = []
    dropped_refs = 0
    domains_in_order: list[str] = []
    seen_keys: set[str] = set()
    for index, question in enumerate(questions):
        if not isinstance(question, dict):
            left_out.append({"key": f"questions[{index}]",
                             "reason": "question is not an object"})
            continue
        key = question.get("question_key")
        if isinstance(key, str) and key.strip() in seen_keys:
            left_out.append({"key": key.strip(),
                             "reason": "question_key_duplicate"})
            continue
        if isinstance(key, str) and key.strip():
            seen_keys.add(key.strip())
        built, entry, dropped = _check_question(
            question, index, explanations, references, topics,
            lane_b_reasons, domain_map, receipt_titles,
            disagreements)
        dropped_refs += dropped
        if entry is not None:
            left_out.append(entry)
            continue
        built_questions.append(built)
        if built["topic"] not in domains_in_order:
            domains_in_order.append(built["topic"])

    exam_code = header["exam"]["code"]
    included_count = len(built_questions)
    blocked_sections = []
    for domain in domains_in_order:
        if domain not in weights:
            number = domain_numbers.get(domain)
            if not isinstance(number, int):
                number = domains_in_order.index(domain) + 1
            blocked_sections.append({"number": number, "name": domain,
                                     "weight": None})
    if blocked_sections:
        blocked_sections.sort(key=lambda s: (s["number"] is None,
                                             s["number"] or 0,
                                             s["name"]))
        report = {
            "exam": exam_code,
            "status": "blocked",
            "reason": BLOCKED_REASON,
            "included_count": included_count,
            "left_out_count": len(left_out),
            "dropped_invalid_references": dropped_refs,
            "left_out": left_out,
            "topic_disagreements": disagreements,
            "blocked_sections": blocked_sections,
            "weights": report_weights,
            "header_notes": list(header_notes or []),
        }
        return None, report

    # Sections in ascending guide section number when numbers are
    # known, else first-seen domain order.
    def section_sort_key(domain: str):
        number = domain_numbers.get(domain)
        if isinstance(number, int):
            return (0, number, domain)
        return (1, domains_in_order.index(domain), domain)

    sections = []
    for domain in sorted(domains_in_order, key=section_sort_key):
        number = domain_numbers.get(domain)
        if not isinstance(number, int):
            number = domains_in_order.index(domain) + 1
        sections.append({
            "number": number,
            "name": domain,
            "weight_percentage": weights[domain],
            "topics": [{"key": domain, "name": domain}],
        })

    template = {
        "template_version": TEMPLATE_VERSION,
        "vendor": header["vendor"],
        "certification": header["certification"],
        "exam": header["exam"],
        "version": header["version"],
        "sections": sections,
        "questions": built_questions,
    }
    report = {
        "exam": exam_code,
        "status": "built",
        "reason": None,
        "included_count": included_count,
        "left_out_count": len(left_out),
        "dropped_invalid_references": dropped_refs,
        "left_out": left_out,
        "topic_disagreements": disagreements,
        "blocked_sections": [],
        "weights": report_weights,
        "header_notes": list(header_notes or []),
        "kit_schema_source": "kit" if kit_schema else "gates_file",
    }
    return template, report


def _load_explanations(directory: Path) -> dict:
    """Load one explanation JSON per question key from a directory."""
    records = {}
    if not directory.is_dir():
        raise ValueError(f"explanations dir not found: {directory}")
    for path in sorted(directory.glob("*.json")):
        record = _load_json(path)
        if not isinstance(record, dict):
            raise ValueError(
                f"explanation file is not a JSON object: {path}")
        key = record.get("question_key") or path.stem
        records[str(key)] = record
    return records


def _held_report(exam_code: str, reason: str) -> dict:
    """Report for a held header step: no counts are known yet."""
    return {
        "exam": exam_code,
        "status": "held",
        "reason": reason,
        "included_count": 0,
        "left_out_count": 0,
        "dropped_invalid_references": 0,
        "left_out": [],
        "topic_disagreements": [],
        "blocked_sections": [],
        "weights": {},
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--site-file", required=True, type=Path,
                    help="v2 site file (JSON)")
    ap.add_argument("--explanations-dir", required=True, type=Path,
                    help="dir with one <question_key>.json per question")
    ap.add_argument("--references", required=True, type=Path,
                    help="JSON mapping question key to reference list")
    ap.add_argument("--topics", type=Path, default=None,
                    help="topics sidecar JSON (default: "
                    "topics-<exam>.json next to the --references file "
                    "when present; no file there means no sidecar)")
    ap.add_argument("--domain-map", type=Path, default=None,
                    help="reviewed domain map JSON (default: none; "
                    "the v2 question domain field is the topic source)")
    ap.add_argument("--domains", type=Path, default=None,
                    help="domains file JSON with domain_key, "
                    "domain_name and weight per domain")
    ap.add_argument("--weights", type=Path, default=None,
                    help="weights file JSON mapping domain name to "
                    "official weight_percentage (wins over the "
                    "domains file). A weights entry may also carry "
                    "weight_source, objective_count, note, "
                    "source_url and receipt_id, as written by "
                    "scripts/derive_domain_weights.py; the "
                    "provenance is recorded in the report.")
    ap.add_argument("--no-official-guide", action="store_true",
                    help="no official vendor exam guide could be "
                    "found for this exam (P11). Template v1 is held "
                    "with reason no_official_exam_guide and no "
                    "weight or domain is invented. The v2 exam file "
                    "is unaffected: this flag only holds Template v1.")
    ap.add_argument("--receipts-dir", type=Path, default=None,
                    help="dir of saved official receipts "
                    "(*.source.json plus saved content) used to "
                    "resolve reference titles by URL")
    ap.add_argument("--header", type=Path, default=None,
                    help="header JSON file with vendor, certification, "
                    "exam and version objects")
    ap.add_argument("--facts", type=Path, default=None,
                    help="research facts.json; builds the header "
                    "with --vendor-slug, --vendor-map and "
                    "--version-code")
    ap.add_argument("--vendor-slug", default=None,
                    help="catalog vendor_slug (with --facts)")
    ap.add_argument("--vendor-map", type=Path, default=None,
                    help="vendor display name map JSON (Z2, default: "
                    "config/vendor_display_names.json next to the "
                    "skill root)")
    ap.add_argument("--version-code", default=None,
                    help="explicit version code (with --facts); "
                    "wins over the facts file when given")
    ap.add_argument("--lane-b", action="append", default=[],
                    help="TYPE=REASON hold reason for a non-Lane-A "
                    "type (repeatable). A listed type stays out of "
                    "Lane A and is left out with the mapped reason "
                    "instead of 'type not in Lane A'. The pipeline "
                    "passes image_based_choice="
                    "lane_b_image_based_choice (ORDER-021).")
    ap.add_argument("--output", required=True, type=Path,
                    help="Template v1 JSON to write (not written "
                    "when the status is blocked or held)")
    ap.add_argument("--kit-schema", type=Path, default=None,
                    help="real exam.schema.json from the site kit "
                    "(read only, never copied into the skill repo). "
                    "Without it the schema-only limits come from "
                    "config/site_gates.json and the report records "
                    "kit_schema_source as gates_file (G41).")
    ap.add_argument("--left-out", type=Path, default=None,
                    help="left-out/report list JSON (default: "
                    "<output stem>.left-out.json next to the output)")
    args = ap.parse_args(argv)

    lane_b_reasons: dict[str, str] = {}
    for item in args.lane_b:
        if "=" not in item:
            print(f"ERROR: --lane-b needs TYPE=REASON, got: {item}",
                  file=sys.stderr)
            return 2
        qtype, reason = item.split("=", 1)
        qtype = qtype.strip()
        reason = reason.strip()
        if not qtype or not reason:
            print(f"ERROR: --lane-b needs TYPE=REASON, got: {item}",
                  file=sys.stderr)
            return 2
        lane_b_reasons[qtype] = reason

    if not args.site_file.is_file():
        print(f"ERROR: site file not found: {args.site_file}",
              file=sys.stderr)
        return 1
    if not args.references.is_file():
        print(f"ERROR: references file not found: {args.references}",
              file=sys.stderr)
        return 1
    if args.topics is not None and not args.topics.is_file():
        print(f"ERROR: topics sidecar not found: {args.topics}",
              file=sys.stderr)
        return 1
    if args.domain_map is not None and not args.domain_map.is_file():
        print(f"ERROR: domain map not found: {args.domain_map}",
              file=sys.stderr)
        return 1
    if args.domains is not None and not args.domains.is_file():
        print(f"ERROR: domains file not found: {args.domains}",
              file=sys.stderr)
        return 1
    if args.weights is not None and not args.weights.is_file():
        print(f"ERROR: weights file not found: {args.weights}",
              file=sys.stderr)
        return 1
    if args.receipts_dir is not None and not args.receipts_dir.is_dir():
        print(f"ERROR: receipts dir not found: {args.receipts_dir}",
              file=sys.stderr)
        return 1
    if args.header is not None and not args.header.is_file():
        print(f"ERROR: header file not found: {args.header}",
              file=sys.stderr)
        return 1
    if args.facts is not None and not args.facts.is_file():
        print(f"ERROR: facts file not found: {args.facts}",
              file=sys.stderr)
        return 1
    if (args.header is None) == (args.facts is None):
        print("ERROR: exactly one of --header and --facts is required",
              file=sys.stderr)
        return 2

    left_out_path = args.left_out or args.output.with_name(
        args.output.stem + ".left-out.json")

    try:
        site_data = _load_json(args.site_file)
        references = _load_json(args.references)
        explanations = _load_explanations(args.explanations_dir)
        topics_path = args.topics
        exam_code_hint = None
        if topics_path is None:
            # Default discovery: the pushed layout keeps the topics
            # sidecar next to the references file under
            # exams/<CODE>/research/topics-<CODE>.json. The exam
            # code comes from the site file exam block.
            block = site_data.get("exam") if isinstance(
                site_data, dict) else {}
            if isinstance(block, dict):
                exam_code_hint = block.get("exam_code")
            if isinstance(exam_code_hint, str) and exam_code_hint:
                candidate = args.references.parent / (
                    f"topics-{exam_code_hint.strip()}.json")
                if candidate.is_file():
                    topics_path = candidate
        topics = (_load_topics(topics_path)
                  if topics_path is not None else {})
        domain_map = (_normalize_domain_map(_load_json(args.domain_map))
                      if args.domain_map is not None else {})
        domains_data = (_load_json(args.domains)
                        if args.domains is not None else None)
        domain_numbers = _domain_numbers_from_domains_file(domains_data)
        weights = _weights_from_domains_file(domains_data)
        weight_provenance = _weight_provenance(domains_data)
        if args.weights is not None:
            weights_data = _load_json(args.weights)
            weights.update(_normalize_weights(weights_data))
            weight_provenance.update(_weight_provenance(weights_data))
        receipt_titles = (_load_receipt_titles(args.receipts_dir)
                          if args.receipts_dir is not None else {})
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    if not isinstance(site_data, dict):
        print("ERROR: site file is not a JSON object", file=sys.stderr)
        return 1
    if not isinstance(references, dict):
        print("ERROR: references file is not a JSON object",
              file=sys.stderr)
        return 1

    # Header: either a ready-made header file, or facts plus the
    # vendor slug, the Z2 vendor map and the version code. A
    # header failure is a held status (exit 0, report only, no
    # Template v1 file), not a script fault: the value has no
    # official source yet.
    header_notes: list[str] = []
    exam_code_for_held = exam_code_hint or ""
    try:
        if args.header is not None:
            header = _load_json(args.header)
            header = _validate_metadata(header)
            exam_code_for_held = header["exam"]["code"]
        else:
            if not args.vendor_slug:
                print("ERROR: --vendor-slug is required with --facts",
                      file=sys.stderr)
                return 2
            facts = _load_json(args.facts)
            map_path = args.vendor_map
            if map_path is None:
                map_path = Path(__file__).resolve().parents[1] \
                    / "config" / "vendor_display_names.json"
            vendor_map = load_vendor_map(map_path)
            header, header_notes = build_header_from_facts(
                facts, args.vendor_slug, vendor_map, args.version_code)
            exam_code_for_held = header["exam"]["code"]
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        reason = str(exc)
        print(f"template_v1 held: {reason}", file=sys.stderr)
        report = _held_report(exam_code_for_held, reason)
        try:
            left_out_path.parent.mkdir(parents=True, exist_ok=True)
            left_out_path.write_text(
                json.dumps(report, indent=2) + "\n", encoding="utf-8")
            if args.output.is_file():
                args.output.unlink()
        except OSError as write_exc:
            print(f"ERROR: {write_exc}", file=sys.stderr)
            return 1
        print(json.dumps({
            "output": None,
            "left_out": str(left_out_path),
            "status": "held",
            "reason": reason,
        }))
        return 0

    if args.no_official_guide:
        # P11: no official guide was found, so no domain or weight
        # may be derived. Hold Template v1 and invent nothing.
        report = _held_report(exam_code_for_held, NO_GUIDE_REASON)
        try:
            left_out_path.parent.mkdir(parents=True, exist_ok=True)
            left_out_path.write_text(
                json.dumps(report, indent=2) + "\n", encoding="utf-8")
            if args.output.is_file():
                args.output.unlink()
        except OSError as write_exc:
            print(f"ERROR: {write_exc}", file=sys.stderr)
            return 1
        print(json.dumps({
            "output": None,
            "left_out": str(left_out_path),
            "status": "held",
            "reason": NO_GUIDE_REASON,
        }))
        return 0

    try:
        template, report = build_template_v1(
            site_data, explanations, references, header, topics,
            lane_b_reasons, weights, receipt_titles, domain_map,
            domain_numbers, header_notes=header_notes,
            weight_provenance=weight_provenance,
            kit_schema=(_load_json(args.kit_schema)
                        if args.kit_schema is not None else None))
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    try:
        left_out_path.parent.mkdir(parents=True, exist_ok=True)
        if template is None:
            # Blocked: no file that looks valid. Remove a stale
            # output at the output path so it cannot be mistaken
            # for a fresh valid result.
            if args.output.is_file():
                args.output.unlink()
                print("template_v1 blocked: removed stale output "
                      f"{args.output}")
        else:
            args.output.parent.mkdir(parents=True, exist_ok=True)
            args.output.write_text(
                json.dumps(template, indent=2) + "\n", encoding="utf-8")
        left_out_path.write_text(json.dumps(report, indent=2) + "\n",
                                 encoding="utf-8")
    except OSError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1

    print(json.dumps({
        "output": str(args.output) if template is not None else None,
        "left_out": str(left_out_path),
        "status": report["status"],
        "reason": report["reason"],
        "included_count": report["included_count"],
        "left_out_count": report["left_out_count"],
        "dropped_invalid_references":
            report["dropped_invalid_references"],
        "header_notes": header_notes,
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
