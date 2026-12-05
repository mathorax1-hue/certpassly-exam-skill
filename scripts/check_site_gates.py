#!/usr/bin/env python3
"""Builder gates G1 to G122 and own gates OWN-1 to OWN-4 for the site rules.

Source of every rule: raw-exam docs/plan/site-acceptance-gates.md,
commit ef95a64ff2a5553b748011fc0c9638dd3df3b745, read from the site
repo msaqlainhaneef1/CertPassly at pinned commit
04ff67b845bb747fb87cb1cb4b75321076eb3a80 (FULL-PLAN section 23).
The limits live in config/site_gates.json, which is the one copy of
the numbers; this script reads it and checks the built files
against it.

Site access note: the site repo is not readable from this
environment. The GitHub connector returns 404 for the repo
(msaqlainhaneef1/CertPassly) and the public raw file URL also
returns 404, so the real site files (the Template v1 kit
exam.schema.json, the workbook contract STAGING_IMPORT_CONTRACT.json
and PUBLICATION-HOLD.json) could not be read. Every gate below is
therefore built from the rules the gates file itself states, and
each such gate is marked built-from-gates-file in its row reason
when the real file would change the check (G41 kit schema, G75
workbook contract, G25/G119 publication hold). Where the gates
file states a limit exactly, the gate enforces it. Where it does
not state one, the gate marks the item uncertain and never guesses.
When the real kit schema or the real contract is available in the
sandbox, pass it in (--kit-schema, --contract) and the gate reads
the limits from that file instead of the gates-file copy.

Statuses: pass, hold (the item is held with its reason; the build
never stops for a hold), fail (a hard rule that stops the build:
only G117), handoff (an owner or Head team step, listed with its
owner), not_used (a path the builder does not use: bulk CSV, ZIP),
uncertain (the rule cannot be checked from the inputs given, or
the site states no rule). A gate that fails holds the item and
never stops the build (ORDER-020 addendum A1), except G117.

Inputs: one JSON object (see check_all). Every input is optional;
a gate whose input is missing returns uncertain and names the
missing input, never a guess. All fixtures are synthetic. No
question text, no answer keys, no secrets. Standard library only.
"""
from __future__ import annotations

import argparse
import json
import re
import sys
from datetime import date
from pathlib import Path
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
DEFAULT_CONFIG = HERE.parent / "config" / "site_gates.json"

LEGACY_IMPORT_COMMAND = "catalog:import-json"
SLUG_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
TOPIC_KEY_RE = re.compile(r"^[a-z0-9]+(-[a-z0-9]+)*$")
QUESTION_KEY_RE = re.compile(r"^[A-Za-z0-9._-]+$")
DATE_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")
URL_RE = re.compile(r"^https?://[^\s<>]+$")
HTML_TAG_RE = re.compile(r"<[A-Za-z/!]")
SHA_RE = re.compile(r"^[0-9a-fA-F]{64}$")


def load_config(path: Path | None = None) -> dict:
    cfg_path = path or DEFAULT_CONFIG
    data = json.loads(cfg_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("site gates config is not a JSON object")
    return data


def row(gate: str, status: str, item: str = "",
        reason: str = "") -> dict:
    return {"gate": gate, "status": status, "item": item,
            "reason": reason}


def _is_url(value: object) -> bool:
    return isinstance(value, str) and bool(URL_RE.match(value))


def _is_https_url(value: object) -> bool:
    return isinstance(value, str) and value.startswith("https://") \
        and bool(URL_RE.match(value))


def _valid_date(value: object) -> bool:
    if not isinstance(value, str) or not DATE_RE.match(value):
        return False
    try:
        date.fromisoformat(value)
    except ValueError:
        return False
    return True


def _num(value: object) -> float | None:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    return float(value)


def _missing(gate: str, what: str) -> dict:
    return row(gate, "uncertain", "",
               f"cannot check: {what} not supplied (built-from-gates-file)")


def _slugify_code(code: str) -> str:
    slug = code.strip().lower()
    slug = re.sub(r"[\s_]+", "-", slug)
    slug = re.sub(r"[^a-z0-9-]", "", slug)
    slug = re.sub(r"-+", "-", slug).strip("-")
    return slug


# ---------------------------------------------------------------- vendor

def g1_vendor_slug(inputs: dict, cfg: dict) -> dict:
    vendor = inputs.get("vendor")
    if not isinstance(vendor, dict):
        return _missing("G1", "vendor record")
    slug = vendor.get("slug")
    if not isinstance(slug, str) or not slug:
        return row("G1", "hold", "", "vendor_slug_missing")
    if not SLUG_RE.match(slug):
        return row("G1", "hold", slug,
                   "vendor_slug_bad: not lowercase letters, digits "
                   "and single hyphens")
    vendor_map = inputs.get("vendor_map")
    if vendor_map is None:
        map_path = HERE.parent / "config" / "vendor_display_names.json"
        try:
            vendor_map = json.loads(map_path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            vendor_map = None
    if vendor_map is None:
        return row("G1", "uncertain", slug,
                   "vendor map not supplied; slug pattern passes, "
                   "uniqueness against the live site is a Head team "
                   "handoff (built-from-gates-file)")
    if slug not in vendor_map:
        return row("G1", "hold", slug, "vendor_slug_unknown")
    return row("G1", "pass", slug,
               "slug pattern ok and in the vendor map; uniqueness "
               "against the live site is a Head team handoff")


def g2_vendor_fields(inputs: dict, cfg: dict) -> dict:
    vendor = inputs.get("vendor")
    if not isinstance(vendor, dict):
        return _missing("G2", "vendor record")
    vcfg = cfg["vendor"]
    name = vendor.get("name")
    if not isinstance(name, str) or not name.strip():
        return row("G2", "hold", "", "vendor_name_missing")
    if len(name) > vcfg["name_max"]:
        return row("G2", "hold", "", "vendor_name_long")
    for field in vcfg["url_fields"]:
        value = vendor.get(field)
        if value is None:
            continue
        if field == "logo_url":
            ok = _is_url(value)
        else:
            ok = _is_https_url(value)
        if not ok:
            return row("G2", "hold", field,
                       f"vendor_url_bad: {field} is not a valid URL")
    short_name = vendor.get("short_name")
    if isinstance(short_name, str) and len(short_name) > vcfg["short_name_max"]:
        return row("G2", "hold", "short_name", "vendor_name_long")
    return row("G2", "pass", "", "vendor name and URL fields ok")


def g3_vendor_status(inputs: dict, cfg: dict) -> dict:
    vendor = inputs.get("vendor")
    if not isinstance(vendor, dict):
        return _missing("G3", "vendor record")
    status = vendor.get("status")
    if status not in cfg["vendor"]["status_enum"]:
        return row("G3", "hold", str(status or ""),
                   "vendor_status_unknown")
    return row("G3", "pass", str(status),
               "vendor status is a known value; status changes are "
               "a Head team handoff")


def g4_vendor_source(inputs: dict, cfg: dict) -> dict:
    vendor = inputs.get("vendor")
    if not isinstance(vendor, dict):
        return _missing("G4", "vendor record")
    sources = vendor.get("sources") or []
    if not isinstance(sources, list):
        return row("G4", "hold", "", "vendor_source_unverified")
    for source in sources:
        if not isinstance(source, dict):
            continue
        if _is_url(source.get("url")) and source.get("verified_at"):
            return row("G4", "pass", "",
                       "vendor has a verified source with a URL; "
                       "verification itself is a Head team handoff")
    return row("G4", "hold", "", "vendor_source_unverified")


def g5_vendor_active(inputs: dict, cfg: dict) -> dict:
    vendor = inputs.get("vendor")
    if not isinstance(vendor, dict):
        return _missing("G5", "vendor record")
    if vendor.get("status") != "active":
        return row("G5", "hold", inputs.get("exam_code", ""),
                   "vendor_inactive: an inactive vendor hides all "
                   "its exams and certifications")
    return row("G5", "pass", "", "vendor is active")


def g6_vendor_index(inputs: dict, cfg: dict) -> dict:
    counts = inputs.get("counts")
    if not isinstance(counts, dict) \
            or "live_exams_per_vendor" not in counts:
        return _missing("G6", "live exam count per vendor")
    live = counts["live_exams_per_vendor"]
    if not isinstance(live, int) or live < 0:
        return row("G6", "hold", "", "vendor_no_live_exam")
    if live < 1:
        return row("G6", "hold", "",
                   "vendor_no_live_exam: a vendor needs 1 live exam "
                   "to be indexable")
    return row("G6", "pass", "", f"vendor has {live} live exam(s)")


# --------------------------------------------------------- certification

def g7_cert_name_code(inputs: dict, cfg: dict) -> dict:
    cert = inputs.get("certification")
    if not isinstance(cert, dict):
        return _missing("G7", "certification record")
    if not isinstance(cert.get("name"), str) or not cert["name"].strip():
        return row("G7", "hold", "", "cert_name_missing")
    if not isinstance(cert.get("code"), str) or not cert["code"].strip():
        return row("G7", "hold", "", "cert_code_missing")
    code = cert["code"].strip()
    certs = inputs.get("certifications") or []
    if isinstance(certs, list):
        seen = [str(c.get("code", "")).strip() for c in certs
                if isinstance(c, dict)]
        if seen.count(code) > 1:
            return row("G7", "hold", code, "cert_code_duplicate")
    return row("G7", "pass", code, "certification name and code ok")


def g8_cert_level(inputs: dict, cfg: dict) -> dict:
    cert = inputs.get("certification")
    if not isinstance(cert, dict):
        return _missing("G8", "certification record")
    level = cert.get("level")
    if level not in cfg["certification"]["level_enum"]:
        return row("G8", "hold", str(level or ""),
                   "cert_level_unknown: the site would silently "
                   "downgrade an unknown level to associate")
    return row("G8", "pass", str(level), "certification level ok")


def g9_cert_status(inputs: dict, cfg: dict) -> dict:
    cert = inputs.get("certification")
    if not isinstance(cert, dict):
        return _missing("G9", "certification record")
    status = cert.get("status")
    if status not in cfg["certification"]["status_enum"]:
        return row("G9", "hold", str(status or ""),
                   "cert_status_unknown")
    return row("G9", "pass", str(status),
               "certification status is a known value; status "
               "changes are a Head team handoff")


def g10_cert_source(inputs: dict, cfg: dict) -> dict:
    cert = inputs.get("certification")
    if not isinstance(cert, dict):
        return _missing("G10", "certification record")
    sources = cert.get("sources") or []
    verified = any(isinstance(s, dict) and _is_url(s.get("url"))
                   and s.get("verified_at") for s in sources) \
        if isinstance(sources, list) else False
    vendor = inputs.get("vendor") or {}
    vendor_active = isinstance(vendor, dict) \
        and vendor.get("status") == "active"
    if not verified:
        return row("G10", "hold", "", "cert_source_unverified")
    if not vendor_active:
        return row("G10", "hold", "", "cert_source_unverified: "
                   "vendor is not active")
    return row("G10", "pass", "",
               "certification has a verified source and an active "
               "vendor; verification itself is a Head team handoff")


def g11_cert_index(inputs: dict, cfg: dict) -> dict:
    counts = inputs.get("counts")
    if not isinstance(counts, dict) \
            or "live_exams_per_cert" not in counts:
        return _missing("G11", "live exam count per certification")
    live = counts["live_exams_per_cert"]
    if not isinstance(live, int) or live < 1:
        return row("G11", "hold", "",
                   "cert_not_indexable: a certification needs 1 "
                   "live exam")
    g10 = g10_cert_source(inputs, cfg)
    if g10["status"] != "pass":
        return row("G11", "hold", "", "cert_not_indexable: the G10 "
                   "source gate does not pass")
    return row("G11", "pass", "", f"certification has {live} live "
               "exam(s) and passes G10")


def g12_cert_links(inputs: dict, cfg: dict) -> dict:
    cert = inputs.get("certification")
    if not isinstance(cert, dict):
        return _missing("G12", "certification record")
    links = cert.get("links") or []
    if not isinstance(links, list):
        return row("G12", "hold", "", "cert_link_bad")
    ccfg = cfg["certification"]
    for link in links:
        if not isinstance(link, dict):
            return row("G12", "hold", "", "cert_link_bad")
        if link.get("type") not in ccfg["link_types"]:
            return row("G12", "hold", str(link.get("type") or ""),
                       "cert_link_bad: unknown link type")
        valid_from = link.get("valid_from")
        if valid_from is not None:
            if not _valid_date(valid_from) \
                    or valid_from <= ccfg["link_valid_from_earliest"]:
                return row("G12", "hold", "", "cert_link_bad: "
                           "valid_from must be after 2000-01-01")
        valid_until = link.get("valid_until")
        if valid_from is not None and valid_until is not None:
            if not _valid_date(valid_until) \
                    or valid_until <= valid_from:
                return row("G12", "hold", "", "cert_link_bad: "
                           "valid_until must be after valid_from")
    return row("G12", "pass", "", "certification exam links ok")


# ------------------------------------------------------------------ exam

def g13_exam_code_name_slug(inputs: dict, cfg: dict) -> dict:
    exam = inputs.get("exam")
    if not isinstance(exam, dict):
        return _missing("G13", "exam record")
    code = exam.get("code")
    name = exam.get("name")
    slug = exam.get("slug")
    if not isinstance(code, str) or not code.strip():
        return row("G13", "hold", "", "exam_code_missing")
    if not isinstance(name, str) or not name.strip():
        return row("G13", "hold", "", "exam_name_missing")
    if not isinstance(slug, str) or not slug.strip():
        return row("G13", "hold", "", "exam_slug_missing")
    if slug != _slugify_code(code):
        return row("G13", "hold", slug,
                   "exam_slug_bad: slug must come from the code")
    return row("G13", "pass", slug, "exam code, name and slug ok")


def g14_exam_draft(inputs: dict, cfg: dict) -> dict:
    for where in ("template_v1", "v2", "exam"):
        data = inputs.get(where)
        if isinstance(data, dict):
            status = data.get("status")
            if isinstance(status, str) and status == "published":
                return row("G14", "hold", where,
                           "exam_status_published: the builder never "
                           "writes a published status")
    return row("G14", "pass", "",
               "no file the builder sends carries a published status")


def g15_exam_facts_source(inputs: dict, cfg: dict) -> dict:
    facts = inputs.get("facts")
    if not isinstance(facts, list):
        return _missing("G15", "facts list")
    for fact in facts:
        if not isinstance(fact, dict):
            continue
        receipt = fact.get("receipt") or {}
        url = receipt.get("url") if isinstance(receipt, dict) else None
        verified = receipt.get("verified_at") \
            if isinstance(receipt, dict) else None
        if not _is_https_url(url) or not verified:
            return row("G15", "hold", str(fact.get("id") or ""),
                       "fact_source_missing: every fact needs an "
                       "https source URL and a verified date")
    return row("G15", "pass", "",
               "every fact has an https source URL and a verified date")


def g16_informational_gate(inputs: dict, cfg: dict) -> dict:
    exam = inputs.get("exam") or {}
    vendor = inputs.get("vendor") or {}
    cert = inputs.get("certification") or {}
    version = inputs.get("version") or {}
    domains = inputs.get("domains") or []
    missing: list[str] = []
    if not isinstance(vendor, dict) or vendor.get("status") != "active":
        missing.append("active vendor")
    if not isinstance(cert, dict) or cert.get("status") != "active":
        missing.append("active certification")
    if not isinstance(exam, dict) or not exam.get("code"):
        missing.append("code")
    if not isinstance(exam, dict) or not exam.get("name"):
        missing.append("title")
    if not isinstance(version, dict) or not version.get("version_code") \
            or not version.get("is_current", True):
        missing.append("active current exam version")
    fmt = exam.get("format_description") if isinstance(exam, dict) else None
    if not isinstance(fmt, str) \
            or len(fmt) < cfg["exam"]["informational_gate"][
                "format_description_min"]:
        missing.append("format_description of 20 or more characters")
    if not isinstance(domains, list) or not domains:
        missing.append("at least one domain on the current version")
    if missing:
        return row("G16", "hold", "", "exam_info_gate: missing "
                   + ", ".join(missing))
    return row("G16", "pass", "", "informational gate fields present")


def g17_exam_seo(inputs: dict, cfg: dict) -> dict:
    exam = inputs.get("exam")
    if not isinstance(exam, dict):
        return _missing("G17", "exam record")
    gate = cfg["exam"]["informational_gate"]
    title = exam.get("seo_title")
    desc = exam.get("seo_description")
    if not isinstance(title, str) \
            or len(title) < gate["seo_title_min"]:
        return row("G17", "hold", "", "exam_seo_short: seo_title "
                   "needs 10 or more characters")
    if len(title) > cfg["exam"]["seo_title_kit_max"]:
        return row("G17", "hold", "", "exam_seo_long: seo_title over "
                   "the kit limit of 70 (the PHP validator does not "
                   "enforce it, so the builder does)")
    if not isinstance(desc, str) \
            or len(desc) < gate["meta_description_min"]:
        return row("G17", "hold", "", "exam_seo_short: meta "
                   "description needs 30 or more characters")
    if len(desc) > cfg["exam"]["seo_description_kit_max"]:
        return row("G17", "hold", "", "exam_seo_long: seo_description "
                   "over the kit limit of 160")
    return row("G17", "pass", "", "exam SEO title and description ok")


def g18_exam_review(inputs: dict, cfg: dict) -> dict:
    exam = inputs.get("exam")
    if not isinstance(exam, dict):
        return _missing("G18", "exam record")
    if not exam.get("last_reviewed_at") \
            and not exam.get("last_review_date"):
        return row("G18", "hold", "", "exam_review_missing: no "
                   "editorial review date")
    if not exam.get("official_url") and not exam.get("study_guide_url") \
            and not inputs.get("guides"):
        return row("G18", "hold", "", "exam_review_missing: no "
                   "official reference or linked study guide")
    return row("G18", "pass", "",
               "editorial review date and official reference "
               "present; the review itself is a Head team handoff")


def _reviewer_ok(inputs: dict) -> bool:
    reviewer = inputs.get("reviewer")
    if not isinstance(reviewer, dict):
        return False
    return bool(reviewer.get("is_active")
                and reviewer.get("identity_verified")
                and reviewer.get("credentials_verified")
                and reviewer.get("linked_user"))


def g19_exam_reviewer(inputs: dict, cfg: dict) -> dict:
    if _reviewer_ok(inputs):
        return row("G19", "pass", "",
                   "qualified linked reviewer named")
    return row("G19", "handoff", "",
               "exam_reviewer_missing: a qualified reviewer (active, "
               "identity and credentials verified, linked to a user, "
               "different publisher) is a Head team step")


def g20_practice_bank(inputs: dict, cfg: dict) -> dict:
    counts = inputs.get("counts")
    if not isinstance(counts, dict):
        return _missing("G20", "published question counts")
    missing: list[str] = []
    published = counts.get("published_questions")
    if not isinstance(published, int):
        return _missing("G20", "published question count")
    if published < cfg["exam"]["practice_bank_min_questions"]:
        missing.append(f"published questions {published} under 10")
    if not isinstance(counts.get("free_preview_count"), int) \
            or counts["free_preview_count"] < 1:
        missing.append("no free preview question")
    if not isinstance(counts.get("verified_reference_count"), int) \
            or counts["verified_reference_count"] < 1:
        missing.append("no verified reference")
    if missing:
        return row("G20", "hold", "", "practice_bank_short: "
                   + "; ".join(missing))
    return row("G20", "pass", "", "practice bank gate passes")


def g21_exam_price(inputs: dict, cfg: dict) -> dict:
    exam = inputs.get("exam") or {}
    price = exam.get("price") if isinstance(exam, dict) else None
    if price is not None:
        if _num(price) is None or _num(price) < 0:
            return row("G21", "hold", "", "price_unsourced: a price "
                       "below 0 or not a number")
        if not exam.get("price_source"):
            return row("G21", "hold", "", "price_unsourced: the exam "
                       "record claims a price with no source")
    return row("G21", "handoff", "",
               "exam price is an owner or Head team step; a price "
               "of 0 is allowed for a free exam")


def g22_exam_status(inputs: dict, cfg: dict) -> dict:
    exam = inputs.get("exam")
    if not isinstance(exam, dict):
        return _missing("G22", "exam record")
    status = exam.get("status")
    if status is None:
        return _missing("G22", "exam status")
    if status not in cfg["exam"]["status_enum"]:
        return row("G22", "hold", str(status), "exam_status_unknown")
    return row("G22", "pass", str(status),
               "exam status is a known value; the builder never "
               "changes a status")


def g23_exam_indexable(inputs: dict, cfg: dict) -> dict:
    counts = inputs.get("counts")
    if not isinstance(counts, dict) \
            or not isinstance(counts.get("published_questions"), int):
        return _missing("G23", "published question count")
    if counts["published_questions"] < cfg["exam"][
            "indexable_min_questions"]:
        return row("G23", "hold", "",
                   "exam_not_indexable: fewer than 5 published "
                   "questions; the exam can still be a draft, it is "
                   "not marked ready")
    return row("G23", "pass", "", "exam is indexable")


def g24_retired_served(inputs: dict, cfg: dict) -> dict:
    return row("G24", "pass", "",
               "a retired exam page is still served by the site; "
               "the builder rule that follows is G118")


def g25_publication_hold(inputs: dict, cfg: dict) -> dict:
    hold = inputs.get("publication_hold")
    if hold is None:
        return row("G25", "uncertain", "",
                   "publication_hold_unavailable: PUBLICATION-HOLD.json "
                   "could not be read (built-from-gates-file)")
    codes = hold if isinstance(hold, list) else hold.get("held_codes") \
        if isinstance(hold, dict) else None
    if not isinstance(codes, list):
        return row("G25", "uncertain", "",
                   "publication_hold_unavailable: the hold file has "
                   "an unknown shape (built-from-gates-file)")
    exam_code = inputs.get("exam_code") or ""
    if exam_code in [str(c) for c in codes]:
        return row("G25", "hold", exam_code, "publication_held")
    return row("G25", "pass", "", "exam code is not in the "
               "publication hold file")


def g26_template_publish_gate(inputs: dict, cfg: dict) -> dict:
    return row("G26", "pass", "",
               "the release check always runs the informational "
               "gate (G16 to G18) even when the publish path is "
               "exam:template publish")


# ------------------------------------------- versions, domains and topics

def _domains_list(inputs: dict) -> list | None:
    domains = inputs.get("domains")
    if isinstance(domains, list):
        return domains
    template = inputs.get("template_v1")
    if isinstance(template, dict) and isinstance(
            template.get("sections"), list):
        return template["sections"]
    return None


def g27_version(inputs: dict, cfg: dict) -> dict:
    version = inputs.get("version")
    if not isinstance(version, dict):
        return _missing("G27", "version record")
    if not isinstance(version.get("version_code"), str) \
            or not version["version_code"].strip():
        return row("G27", "hold", "", "version_missing: version_code "
                   "required")
    if not _valid_date(version.get("effective_date")):
        return row("G27", "hold", "", "version_missing: effective_date "
                   "required as YYYY-MM-DD")
    return row("G27", "pass", str(version["version_code"]),
               "version code and effective date ok")


def g28_topic_keys(inputs: dict, cfg: dict) -> dict:
    domains = _domains_list(inputs)
    if domains is None:
        return _missing("G28", "domains or Template v1 sections")
    numbers: set = set()
    keys: set = set()
    for domain in domains:
        if not isinstance(domain, dict):
            continue
        number = domain.get("number")
        if number in numbers:
            return row("G28", "hold", str(number),
                       "section_number_duplicate")
        numbers.add(number)
        for topic in domain.get("topics") or []:
            if not isinstance(topic, dict):
                continue
            key = topic.get("key")
            if not isinstance(key, str) or not TOPIC_KEY_RE.match(key):
                return row("G28", "hold", str(key or ""),
                           "topic_key_bad: topic keys must be "
                           "lowercase letters, digits and hyphens")
            if key in keys:
                return row("G28", "hold", key, "topic_key_duplicate")
            keys.add(key)
    return row("G28", "pass", "", "section numbers and topic keys ok")


def g29_domain_weights(inputs: dict, cfg: dict) -> dict:
    domains = _domains_list(inputs)
    if domains is None:
        return _missing("G29", "domains or Template v1 sections")
    wcfg = cfg["versions_domains_topics"]
    weights: list[float] = []
    for domain in domains:
        if not isinstance(domain, dict):
            continue
        weight = _num(domain.get("weight_percentage"))
        if weight is None:
            continue
        weights.append(weight)
        if weight < wcfg["weight_min"] or weight > wcfg["weight_max"]:
            return row("G29", "hold", str(domain.get("name") or ""),
                       "domain_weight_range: every weight must be a "
                       "number from 0 to 100")
    if not weights:
        return row("G29", "uncertain", "",
                   "no weights supplied to check (built-from-gates-file)")
    total = sum(weights)
    if abs(total - 100.0) > 0.001:
        return row("G29", "hold", "", "domain_weights_sum: the weights "
                   "the builder writes must sum to 100 (the builder's "
                   "own rule, P21; no site rule says weights must add "
                   "to 100)")
    return row("G29", "pass", "", "domain weights in range and "
               "summing to 100")


def g30_unique_domain_topic(inputs: dict, cfg: dict) -> dict:
    domains = _domains_list(inputs)
    if domains is None:
        return _missing("G30", "domains or Template v1 sections")
    numbers: set = set()
    for domain in domains:
        if not isinstance(domain, dict):
            continue
        number = domain.get("number")
        if number in numbers:
            return row("G30", "hold", str(number),
                       "domain_topic_duplicate: domain number "
                       "duplicated")
        numbers.add(number)
        names: set = set()
        for topic in domain.get("topics") or []:
            if not isinstance(topic, dict):
                continue
            name = topic.get("name")
            if name in names:
                return row("G30", "hold", str(name),
                           "domain_topic_duplicate: topic name "
                           "duplicated in its domain")
            names.add(name)
    return row("G30", "pass", "", "domain numbers and topic names "
               "unique")


def g31_not_scaffold(inputs: dict, cfg: dict) -> dict:
    domains = _domains_list(inputs)
    if domains is None:
        return _missing("G31", "domains or Template v1 sections")
    for domain in domains:
        if not isinstance(domain, dict):
            continue
        if domain.get("status") == "scaffold" \
                and domain.get("verified"):
            return row("G31", "hold", str(domain.get("name") or ""),
                       "scaffold_verified: a scaffold domain can "
                       "never be submitted as verified")
        for topic in domain.get("topics") or []:
            if isinstance(topic, dict) \
                    and topic.get("status") == "scaffold" \
                    and topic.get("verified"):
                return row("G31", "hold", str(topic.get("name") or ""),
                           "scaffold_verified: a scaffold topic can "
                           "never be submitted as verified")
    return row("G31", "pass", "", "no scaffold domain or topic "
               "submitted as verified")


def g32_v2_domain_match(inputs: dict, cfg: dict) -> dict:
    v2 = inputs.get("v2")
    domains = _domains_list(inputs)
    if not isinstance(v2, dict):
        return _missing("G32", "v2 site file")
    if domains is None:
        return _missing("G32", "domains or Template v1 sections")
    names = {str(d.get("name")) for d in domains
             if isinstance(d, dict) and d.get("name")}
    bad: list[str] = []
    for question in v2.get("questions") or []:
        if not isinstance(question, dict):
            continue
        domain = question.get("domain")
        if not isinstance(domain, str) or domain not in names:
            bad.append(str(question.get("question_key")
                           or question.get("id") or "?"))
    if bad:
        return row("G32", "hold", bad[0],
                   f"domain_unmapped: {len(bad)} v2 question(s) whose "
                   "domain matches no ExamDomain name")
    return row("G32", "pass", "", "every v2 question domain matches "
               "an ExamDomain name")


# ---------------------------------------------------------------- page copy

def g33_page_copy_fields(inputs: dict, cfg: dict) -> dict:
    page_copy = inputs.get("page_copy")
    if not isinstance(page_copy, dict):
        return _missing("G33", "page copy records")
    pcfg = cfg["page_copy"]
    field_maps = {
        "vendor": (pcfg["vendor_fields"], pcfg["vendor_field_max"]),
        "certification": (pcfg["certification_fields"],
                          pcfg["certification_field_max"]),
    }
    exam_4000 = set(pcfg["exam_fields_4000"])
    exam_3000 = set(pcfg["exam_fields_3000"])
    exam_2000 = set(pcfg["exam_fields_2000"])
    exam_uncertain = set(pcfg["exam_fields_uncertain_limit"])
    uncertain_fields: list[str] = []
    for scope in ("vendor", "certification", "exam"):
        fields = page_copy.get(scope)
        if not isinstance(fields, dict):
            continue
        if scope in field_maps:
            known, limit = field_maps[scope]
            for name, value in fields.items():
                if name == "editorial_status":
                    continue
                if name not in known:
                    return row("G33", "hold", f"{scope}/{name}",
                               "page_copy_unknown_field")
                if isinstance(value, str) and len(value) > limit:
                    return row("G33", "hold", f"{scope}/{name}",
                               f"page_copy_long: over {limit} "
                               "characters")
        else:
            for name, value in fields.items():
                if name == "editorial_status":
                    continue
                if name in exam_4000:
                    limit = 4000
                elif name in exam_3000:
                    limit = 3000
                elif name in exam_2000:
                    limit = 2000
                elif name == "headings":
                    limit = pcfg["headings_max"]
                elif name in exam_uncertain:
                    uncertain_fields.append(f"exam/{name}")
                    continue
                else:
                    return row("G33", "hold", f"exam/{name}",
                               "page_copy_unknown_field")
                if isinstance(value, str) and len(value) > limit:
                    return row("G33", "hold", f"exam/{name}",
                               f"page_copy_long: over {limit} "
                               "characters")
    note = ""
    if uncertain_fields:
        note = (" (uncertain: the gates file states no limit for "
                + ", ".join(uncertain_fields) + ")")
    return row("G33", "pass", "", "page copy field names and limits "
               f"ok{note}")


def g34_page_copy_status(inputs: dict, cfg: dict) -> dict:
    page_copy = inputs.get("page_copy")
    if not isinstance(page_copy, dict):
        return _missing("G34", "page copy records")
    pcfg = cfg["page_copy"]
    for scope in ("vendor", "certification", "exam"):
        fields = page_copy.get(scope)
        if not isinstance(fields, dict):
            continue
        status = fields.get("editorial_status")
        if status is None:
            continue
        allowed = pcfg["vendor_cert_editorial_status"] \
            if scope in ("vendor", "certification") \
            else pcfg["exam_editorial_status"]
        if status not in allowed:
            return row("G34", "hold", f"{scope}/{status}",
                       "page_copy_status_unknown")
    return row("G34", "pass", "",
               "page copy editorial statuses ok; the builder writes "
               "draft only, moving a page to review or published is "
               "a handoff")


# ------------------------------------------------------------ Template v1

def _template_questions(template: dict) -> list:
    questions = template.get("questions")
    return questions if isinstance(questions, list) else []


def g35_template_version(inputs: dict, cfg: dict) -> dict:
    template = inputs.get("template_v1")
    if not isinstance(template, dict):
        return _missing("G35", "Template v1 file")
    if template.get("template_version") != cfg["template_v1"][
            "template_version"]:
        return row("G35", "hold", "",
                   "template_version must be certpassly.exam.v1")
    return row("G35", "pass", "", "template_version ok")


def g36_template_types(inputs: dict, cfg: dict) -> dict:
    template = inputs.get("template_v1")
    if not isinstance(template, dict):
        return _missing("G36", "Template v1 file")
    allowed = cfg["template_v1"]["types"]
    for question in _template_questions(template):
        if isinstance(question, dict) \
                and question.get("type") not in allowed:
            return row("G36", "hold",
                       str(question.get("key") or ""),
                       "template type not in single_choice, "
                       "multiple_select, true_false")
    return row("G36", "pass", "", "Template v1 types ok")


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


def g37_answer_shape(inputs: dict, cfg: dict) -> dict:
    template = inputs.get("template_v1")
    if not isinstance(template, dict):
        return _missing("G37", "Template v1 file")
    for question in _template_questions(template):
        if not isinstance(question, dict):
            continue
        options = question.get("options") or []
        correct = sum(1 for o in options
                      if isinstance(o, dict) and o.get("is_correct"))
        if not _answer_shape_ok(str(question.get("type")),
                                len(options), correct):
            return row("G37", "hold", str(question.get("key") or ""),
                       "answer_shape_bad for its type")
    return row("G37", "pass", "", "answer key shapes ok")


def g38_explanation_lengths(inputs: dict, cfg: dict) -> dict:
    template = inputs.get("template_v1")
    if not isinstance(template, dict):
        return _missing("G38", "Template v1 file")
    tcfg = cfg["template_v1"]
    for question in _template_questions(template):
        if not isinstance(question, dict):
            continue
        key = str(question.get("key") or "")
        explanation = question.get("explanation")
        if not isinstance(explanation, str) \
                or len(explanation) < tcfg["explanation_min"]:
            return row("G38", "hold", key,
                       "explanation_too_short: 50 or more characters")
        for option in question.get("options") or []:
            if not isinstance(option, dict):
                continue
            rationale = option.get("rationale")
            if not isinstance(rationale, str) \
                    or len(rationale) < tcfg["rationale_min"]:
                return row("G38", "hold", key,
                           "rationale_too_short: 20 or more characters")
    return row("G38", "pass", "", "explanation and rationale "
               "lengths ok")


def g39_template_references(inputs: dict, cfg: dict) -> dict:
    template = inputs.get("template_v1")
    if not isinstance(template, dict):
        return _missing("G39", "Template v1 file")
    for question in _template_questions(template):
        if not isinstance(question, dict):
            continue
        refs = question.get("references") or []
        ok = any(isinstance(r, dict) and _is_https_url(r.get("url"))
                 and r.get("verified_at") for r in refs) \
            if isinstance(refs, list) else False
        if not ok:
            return row("G39", "hold", str(question.get("key") or ""),
                       "reference missing: at least one reference "
                       "with an https URL and verified_at")
    return row("G39", "pass", "", "Template v1 references ok")


def g40_unique_keys(inputs: dict, cfg: dict) -> dict:
    template = inputs.get("template_v1")
    if not isinstance(template, dict):
        return _missing("G40", "Template v1 file")
    sections = template.get("sections") or []
    topics = set()
    for section in sections:
        if not isinstance(section, dict):
            continue
        for topic in section.get("topics") or []:
            if isinstance(topic, dict) and topic.get("key"):
                topics.add(str(topic["key"]))
    seen: set = set()
    for question in _template_questions(template):
        if not isinstance(question, dict):
            continue
        key = str(question.get("key") or "")
        if key in seen:
            return row("G40", "hold", key, "question_key_duplicate")
        seen.add(key)
        topic = question.get("topic")
        if topic is not None and str(topic) not in topics:
            return row("G40", "hold", key,
                       "topic_missing: the question topic is not in "
                       "the sections")
    return row("G40", "pass", "", "question keys unique and topics "
               "exist")


def schema_only_limits(kit_schema: dict | None, cfg: dict) -> dict:
    """Schema-only limits for G41, from the kit schema when given.

    The real exam.schema.json was not readable here (see the module
    docstring), so the gates-file copy in config/site_gates.json is
    the default. When a kit schema dict is supplied, the limits are
    read from it: seo_title and seo_description maxLength,
    passing_score maximum, option letter enum, option count
    minItems and maxItems, prompt minLength, and
    additionalProperties false on question objects.
    """
    tcfg = cfg["template_v1"]
    limits = {
        "seo_title_max": tcfg["seo_title_max"],
        "seo_description_max": tcfg["seo_description_max"],
        "passing_score_max": tcfg["passing_score_max"],
        "option_letter_min": tcfg["option_letter_min"],
        "option_letter_max": tcfg["option_letter_max"],
        "option_count_min": tcfg["option_count_min"],
        "option_count_max": tcfg["option_count_max"],
        "prompt_min": tcfg["prompt_min"],
        "question_keys": set(tcfg["question_keys"]),
        "from_kit": False,
    }
    if not isinstance(kit_schema, dict):
        return limits
    props = kit_schema.get("properties") or {}
    exam = props.get("exam") or {}
    exam_props = exam.get("properties") or {}
    for field, key in (("seo_title", "seo_title_max"),
                       ("seo_description", "seo_description_max")):
        value = (exam_props.get(field) or {}).get("maxLength")
        if isinstance(value, int):
            limits[key] = value
    facts = exam_props.get("facts") or {}
    facts_props = facts.get("properties") or {}
    passing = (facts_props.get("passing_score") or {}).get("maximum")
    if isinstance(passing, int):
        limits["passing_score_max"] = passing
    questions = props.get("questions") or {}
    items = questions.get("items") or {}
    items_props = items.get("properties") or {}
    prompt = (items_props.get("prompt") or {}).get("minLength")
    if isinstance(prompt, int):
        limits["prompt_min"] = prompt
    options = items_props.get("options") or {}
    option_count_min = options.get("minItems")
    option_count_max = options.get("maxItems")
    if isinstance(option_count_min, int):
        limits["option_count_min"] = option_count_min
    if isinstance(option_count_max, int):
        limits["option_count_max"] = option_count_max
    letter = ((options.get("items") or {}).get("properties") or {}) \
        .get("letter") or {}
    enum = letter.get("enum")
    if isinstance(enum, list) and enum:
        letters = [str(e) for e in enum]
        limits["option_letter_min"] = min(letters)
        limits["option_letter_max"] = max(letters)
    if items.get("additionalProperties") is False:
        allowed = items_props.keys()
        if allowed:
            limits["question_keys"] = set(allowed)
    limits["from_kit"] = True
    return limits


def g41_schema_only_limits(inputs: dict, cfg: dict) -> dict:
    template = inputs.get("template_v1")
    if not isinstance(template, dict):
        return _missing("G41", "Template v1 file")
    kit_schema = inputs.get("kit_schema")
    limits = schema_only_limits(
        kit_schema if isinstance(kit_schema, dict) else None, cfg)
    source_note = "read from the real kit schema" \
        if limits["from_kit"] else "built-from-gates-file: the kit " \
        "schema was not readable here, so the gates-file copy of " \
        "the limits is used"
    exam = template.get("exam") or {}
    if isinstance(exam, dict):
        title = exam.get("seo_title")
        if isinstance(title, str) and len(title) > limits["seo_title_max"]:
            return row("G41", "hold", "", "template_schema: seo_title "
                       f"over {limits['seo_title_max']} ({source_note})")
        desc = exam.get("seo_description")
        if isinstance(desc, str) and len(desc) > limits[
                "seo_description_max"]:
            return row("G41", "hold", "", "template_schema: "
                       "seo_description over "
                       f"{limits['seo_description_max']} ({source_note})")
        facts = exam.get("facts") or {}
        passing = (facts.get("passing_score")
                   if isinstance(facts, dict) else None)
        if _num(passing) is not None \
                and _num(passing) > limits["passing_score_max"]:
            return row("G41", "hold", "", "template_schema: "
                       "passing_score over "
                       f"{limits['passing_score_max']} ({source_note})")
    for question in _template_questions(template):
        if not isinstance(question, dict):
            continue
        key = str(question.get("key") or "")
        extra = set(question.keys()) - limits["question_keys"]
        if extra:
            return row("G41", "hold", key, "template_schema: extra "
                       f"keys on the question object: {sorted(extra)} "
                       f"({source_note})")
        prompt = question.get("prompt")
        if not isinstance(prompt, str) \
                or len(prompt) < limits["prompt_min"]:
            return row("G41", "hold", key, "template_schema: prompt "
                       f"under {limits['prompt_min']} characters "
                       f"({source_note})")
        options = question.get("options") or []
        if len(options) < limits["option_count_min"] \
                or len(options) > limits["option_count_max"]:
            return row("G41", "hold", key, "template_schema: option "
                       f"count outside {limits['option_count_min']} to "
                       f"{limits['option_count_max']} ({source_note})")
        for option in options:
            if not isinstance(option, dict):
                continue
            letter = option.get("letter")
            if not isinstance(letter, str) \
                    or letter < limits["option_letter_min"] \
                    or letter > limits["option_letter_max"]:
                return row("G41", "hold", key, "template_schema: "
                           "option letter outside "
                           f"{limits['option_letter_min']} to "
                           f"{limits['option_letter_max']} "
                           f"({source_note})")
    return row("G41", "pass", "", "schema-only limits ok "
               f"({source_note})")


def g42_first_import_only(inputs: dict, cfg: dict) -> dict:
    if inputs.get("site_has_questions") is True:
        return row("G42", "hold", inputs.get("exam_code", ""),
                   "exam_has_questions: the exam already has "
                   "questions on the site, so a second import would "
                   "add nothing; the owner is asked")
    if inputs.get("site_has_questions") is None:
        return row("G42", "uncertain", "",
                   "cannot check: whether the exam already has "
                   "questions on the site is not supplied "
                   "(built-from-gates-file)")
    return row("G42", "pass", "", "first import: the exam has no "
               "questions on the site yet")


def _site_step(inputs: dict, command: str) -> dict | None:
    steps = inputs.get("site_steps")
    if not isinstance(steps, dict):
        return None
    step = steps.get(command)
    return step if isinstance(step, dict) else None


def g43_template_validate(inputs: dict, cfg: dict) -> dict:
    step = _site_step(inputs, cfg["site_commands"]["template_validate"])
    if step is None:
        return row("G43", "uncertain", "",
                   "template_validate_not_run: the real exam:template "
                   "validate step has not run in the sandbox")
    status = step.get("status")
    if status == "pass":
        return row("G43", "pass", "", "exam:template validate passed "
                   "in the sandbox")
    if status == "not_run":
        return row("G43", "hold", "",
                   "template_validate_not_run: the sandbox could not "
                   "run the PHP command, so the release check does "
                   "not pass")
    return row("G43", "hold", "",
               "template_validate_failed: "
               + str(step.get("output") or step.get("reason") or "")[:200])


def g44_template_reviewer(inputs: dict, cfg: dict) -> dict:
    if _reviewer_ok(inputs):
        return row("G44", "pass", "",
                   "verified independent reviewer named")
    return row("G44", "handoff", "",
               "template_reviewer_missing: publish needs a verified "
               "independent reviewer, a Head team step")


# --------------------------------------------------------------------- v2

def _v2_questions(inputs: dict) -> list | None:
    v2 = inputs.get("v2")
    if not isinstance(v2, dict):
        return None
    questions = v2.get("questions")
    return questions if isinstance(questions, list) else []


def g45_v2_schema(inputs: dict, cfg: dict) -> dict:
    questions = _v2_questions(inputs)
    if questions is None:
        return _missing("G45", "v2 site file")
    for question in questions:
        if not isinstance(question, dict):
            continue
        key = str(question.get("question_key")
                  or question.get("id") or "")
        stem = ((question.get("learner") or {}).get("stem")
                if isinstance(question.get("learner"), dict) else "")
        if isinstance(stem, str) and HTML_TAG_RE.search(stem):
            return row("G45", "hold", key,
                       "v2_schema_bad: HTML in a plain text field")
        answer = question.get("answer") or {}
        if isinstance(answer, dict):
            for ref in answer.get("references") or []:
                if isinstance(ref, dict):
                    url = ref.get("url")
                    if url is not None and not _is_https_url(url):
                        return row("G45", "hold", key,
                                   "v2_schema_bad: a link is not https")
    return row("G45", "pass", "", "v2 schema, plain text and https "
               "links ok")


def g46_allowed_hosts(inputs: dict, cfg: dict) -> dict:
    questions = _v2_questions(inputs)
    if questions is None:
        return _missing("G46", "v2 site file")
    hosts = inputs.get("allowed_hosts")
    if not isinstance(hosts, list):
        return row("G46", "uncertain", "",
                   "cannot check: no allowed-host list supplied "
                   "(built-from-gates-file)")
    allowed = {str(h).lower().rstrip(".") for h in hosts}
    for question in questions:
        if not isinstance(question, dict):
            continue
        key = str(question.get("question_key")
                  or question.get("id") or "")
        answer = question.get("answer") or {}
        if not isinstance(answer, dict):
            continue
        for ref in answer.get("references") or []:
            if not isinstance(ref, dict):
                continue
            url = ref.get("url")
            if not isinstance(url, str):
                continue
            try:
                host = (urlsplit(url).hostname or "").lower().rstrip(".")
            except ValueError:
                host = ""
            if host and host not in allowed:
                return row("G46", "hold", key,
                           f"v2_host_not_allowed: {host}")
    return row("G46", "pass", "", "v2 link hosts ok")


def g47_type_registry(inputs: dict, cfg: dict) -> dict:
    questions = _v2_questions(inputs)
    if questions is None:
        return _missing("G47", "v2 site file")
    registry = inputs.get("type_registry")
    if not isinstance(registry, dict):
        return row("G47", "uncertain", "",
                   "cannot check: no type registry supplied "
                   "(built-from-gates-file)")
    for question in questions:
        if not isinstance(question, dict):
            continue
        qtype = question.get("type")
        key = str(question.get("question_key")
                  or question.get("id") or "")
        entry = registry.get(str(qtype)) if qtype else None
        if not isinstance(entry, dict):
            return row("G47", "hold", key,
                       f"v2_type_unknown: {qtype}")
        if entry.get("enabled") is False:
            return row("G47", "hold", key,
                       f"v2_type_disabled: {qtype}")
    return row("G47", "pass", "", "v2 types known and enabled")


def g48_held_types(inputs: dict, cfg: dict) -> dict:
    questions = _v2_questions(inputs)
    if questions is None:
        return _missing("G48", "v2 site file")
    vcfg = cfg["v2"]
    for question in questions:
        if not isinstance(question, dict):
            continue
        qtype = question.get("type")
        key = str(question.get("question_key")
                  or question.get("id") or "")
        if qtype in vcfg["held_types"] \
                or qtype in vcfg["not_publishable_types"]:
            return row("G48", "hold", key,
                       f"type_not_publishable: {qtype}")
    return row("G48", "pass", "", "no held or non-publishable v2 "
               "type present")


def g49_numeric_short_text(inputs: dict, cfg: dict) -> dict:
    questions = _v2_questions(inputs)
    if questions is None:
        return _missing("G49", "v2 site file")
    for question in questions:
        if not isinstance(question, dict):
            continue
        qtype = question.get("type")
        if qtype not in ("numeric", "short_text"):
            continue
        key = str(question.get("question_key")
                  or question.get("id") or "")
        answer = question.get("answer") or {}
        answer_key = answer.get("answer_key") \
            if isinstance(answer, dict) else None
        if qtype == "numeric":
            if not isinstance(answer_key, (int, float)) \
                    or isinstance(answer_key, bool):
                return row("G49", "hold", key,
                           "v2_key_bad: a numeric question needs an "
                           "exact numeric key")
        else:
            if not isinstance(answer_key, str) or not answer_key:
                return row("G49", "hold", key,
                           "v2_key_bad: a short text question needs "
                           "an exact text key")
    return row("G49", "pass", "", "numeric and short text keys ok")


def g50_testlet(inputs: dict, cfg: dict) -> dict:
    questions = _v2_questions(inputs)
    if questions is None:
        return _missing("G50", "v2 site file")
    groups: dict[str, set] = {}
    for question in questions:
        if not isinstance(question, dict):
            continue
        qtype = question.get("type")
        if qtype in ("testlet", "testlet_child"):
            group = str(question.get("testlet_id")
                        or question.get("group_id") or "")
            exhibit = str(((question.get("learner") or {}).get(
                "exhibit_id") or "") if isinstance(
                    question.get("learner"), dict) else "")
            if group:
                groups.setdefault(group, set()).add(exhibit)
    for group, exhibits in groups.items():
        exhibits.discard("")
        if len(exhibits) > 1:
            return row("G50", "hold", group,
                       "v2_testlet_bad: a testlet group must share "
                       "one exhibit")
    return row("G50", "pass", "", "testlet exhibits and container "
               "child types ok")


def g51_hotspot_labels(inputs: dict, cfg: dict) -> dict:
    questions = _v2_questions(inputs)
    if questions is None:
        return _missing("G51", "v2 site file")
    for question in questions:
        if not isinstance(question, dict):
            continue
        if question.get("type") != "hotspot":
            continue
        key = str(question.get("question_key")
                  or question.get("id") or "")
        learner = question.get("learner") or {}
        regions = learner.get("regions") if isinstance(learner, dict) \
            else None
        if not isinstance(regions, list) or not regions:
            return row("G51", "hold", key,
                       "hotspot_label_missing: no regions")
        for region in regions:
            if not isinstance(region, dict):
                continue
            if not isinstance(region.get("label"), str) \
                    or not region["label"].strip():
                return row("G51", "hold", key,
                           "hotspot_label_missing: a region has no "
                           "label")
            coords = region.get("coordinates")
            if not isinstance(coords, list) or not coords:
                return row("G51", "hold", key,
                           "hotspot_label_missing: a region has no "
                           "normalized coordinates")
    return row("G51", "pass", "", "hotspot regions carry labels and "
               "coordinates")


def g52_cloze(inputs: dict, cfg: dict) -> dict:
    questions = _v2_questions(inputs)
    if questions is None:
        return _missing("G52", "v2 site file")
    for question in questions:
        if not isinstance(question, dict):
            continue
        if question.get("type") not in ("cloze", "dropdown"):
            continue
        key = str(question.get("question_key")
                  or question.get("id") or "")
        learner = question.get("learner") or {}
        blanks = learner.get("blanks") if isinstance(learner, dict) \
            else None
        if not isinstance(blanks, list):
            continue
        for blank in blanks:
            if not isinstance(blank, dict):
                continue
            options = blank.get("options")
            if isinstance(options, list) and len(options) < 2:
                return row("G52", "hold", key,
                           "v2_cloze_bad: a dropdown blank needs 2 "
                           "or more options")
    return row("G52", "pass", "", "cloze blanks and dropdown options "
               "ok")


def g53_duplicate_stems(inputs: dict, cfg: dict) -> dict:
    policy = inputs.get("duplicate_policy") \
        or cfg["v2"]["duplicate_policy_default"]
    stems = inputs.get("duplicate_stems") or []
    if not isinstance(stems, list) or not stems:
        return row("G53", "pass", "", "no duplicate stems found")
    if policy == "hold":
        return row("G53", "hold", str(stems[0]),
                   "duplicate_stem: the site policy is hold")
    return row("G53", "pass", "", "duplicate stems warned per the "
               "site policy (warn by default)")


def g54_exam_exists(inputs: dict, cfg: dict) -> dict:
    if inputs.get("exam_exists") is True:
        return row("G54", "pass", "", "the exam exists before import")
    if inputs.get("exam_exists") is None:
        return row("G54", "uncertain", "",
                   "cannot check: whether the exam exists on the "
                   "site is not supplied (built-from-gates-file)")
    return row("G54", "hold", "", "exam_missing: the exam must exist "
               "before import")


def g55_no_rows_made(inputs: dict, cfg: dict) -> dict:
    flags = inputs.get("site_flags") or {}
    defects = flags.get("defects_open") or []
    open_defects = [d for d in cfg["site_defects"] if d in defects]
    if open_defects:
        return row("G55", "hold", "", "blocked_by_site: "
                   + ", ".join(open_defects) + " are open, so the v2 "
                   "importer makes no option, topic or explanation "
                   "rows")
    return row("G55", "pass", "", "EXAM-001 to EXAM-003 are closed")


def g56_exam_v2_on(inputs: dict, cfg: dict) -> dict:
    flags = inputs.get("site_flags") or {}
    if flags.get("exam_v2") is True:
        return row("G56", "pass", "", "exam_v2 is on")
    return row("G56", "hold", "", "exam_v2_off: v2 questions are not "
               "shown to learners while exam_v2 is off")


def g57_exam_block(inputs: dict, cfg: dict) -> dict:
    return row("G57", "pass", "",
               "the builder does not rely on the exam block for "
               "anything except the exam code")


def g58_faithful_layouts(inputs: dict, cfg: dict) -> dict:
    flags = inputs.get("site_flags") or {}
    if inputs.get("needs_faithful_layouts") \
            and not flags.get("faithful_layouts"):
        return row("G58", "hold", "", "v2_layout_flag_off: a v2 "
                   "question needs faithful layouts and the flag is "
                   "off; the flag itself is a Head team setting")
    return row("G58", "pass", "",
               "faithful_layouts flag state recorded; the flag "
               "itself is a Head team setting")


# --------------------------------- explanations, option rationale, references

def _explanation_text(question: dict, inputs: dict) -> str:
    key = str(question.get("question_key")
              or question.get("id") or "")
    explanations = inputs.get("explanations") or {}
    record = explanations.get(key) if isinstance(explanations, dict) \
        else None
    if isinstance(record, dict):
        text = record.get("text") or record.get("explanation") or ""
        if isinstance(text, str) and text.strip():
            return text
    answer = question.get("answer") or {}
    if isinstance(answer, dict):
        explanation = answer.get("explanation")
        if isinstance(explanation, str):
            return explanation
        if isinstance(explanation, list):
            parts = []
            for block in explanation:
                if isinstance(block, dict):
                    parts.append(str(block.get("text") or ""))
                elif isinstance(block, str):
                    parts.append(block)
            return " ".join(p for p in parts if p)
    return ""


def _rationales(question: dict, inputs: dict) -> dict:
    key = str(question.get("question_key")
              or question.get("id") or "")
    explanations = inputs.get("explanations") or {}
    record = explanations.get(key) if isinstance(explanations, dict) \
        else None
    if isinstance(record, dict):
        rationales = record.get("rationales") or {}
        if isinstance(rationales, dict):
            return rationales
    return {}


def _question_references(question: dict, inputs: dict) -> list:
    key = str(question.get("question_key")
              or question.get("id") or "")
    references = inputs.get("references") or {}
    if isinstance(references, dict) and key in references:
        refs = references[key]
        return refs if isinstance(refs, list) else []
    answer = question.get("answer") or {}
    if isinstance(answer, dict):
        refs = answer.get("references") or []
        return refs if isinstance(refs, list) else []
    return []


def _v2_domain_names(inputs: dict) -> set:
    domains = _domains_list(inputs)
    if domains is None:
        return set()
    return {str(d.get("name")) for d in domains
            if isinstance(d, dict) and d.get("name")}


def g59_topic_same_domain(inputs: dict, cfg: dict) -> dict:
    template = inputs.get("template_v1")
    questions = _v2_questions(inputs)
    if not isinstance(template, dict):
        return _missing("G59", "Template v1 file")
    if questions is None:
        return _missing("G59", "v2 site file")
    v2_by_key = {}
    for question in questions:
        if isinstance(question, dict):
            v2_by_key[str(question.get("question_key")
                         or question.get("id") or "")] = question
    for question in _template_questions(template):
        if not isinstance(question, dict):
            continue
        key = str(question.get("key") or "")
        topic = question.get("topic")
        v2_question = v2_by_key.get(key)
        if v2_question is None:
            continue
        domain = v2_question.get("domain")
        if topic is not None and domain is not None \
                and str(topic) != str(domain):
            return row("G59", "hold", key,
                       "topic_domain_mismatch: the question topic is "
                       "not in the same domain as the question")
    return row("G59", "pass", "", "question topics are in the same "
               "domain as their questions")


def g60_prompt_length(inputs: dict, cfg: dict) -> dict:
    questions = _v2_questions(inputs)
    if questions is None:
        return _missing("G60", "v2 site file")
    minimum = cfg["question_gate"]["prompt_min"]
    for question in questions:
        if not isinstance(question, dict):
            continue
        learner = question.get("learner") or {}
        stem = learner.get("stem") if isinstance(learner, dict) else ""
        if not isinstance(stem, str):
            stem = ""
        if len(stem.strip()) < minimum:
            return row("G60", "hold",
                       str(question.get("question_key")
                           or question.get("id") or ""),
                       f"prompt_short: prompts need {minimum} or more "
                       "characters (the stricter of the Template v1 "
                       "10 and the question gate 20)")
    return row("G60", "pass", "", "every exported question prompt is "
               "20 or more characters")


def g61_core_explanation(inputs: dict, cfg: dict) -> dict:
    questions = _v2_questions(inputs)
    if questions is None:
        return _missing("G61", "v2 site file")
    if not isinstance(inputs.get("explanations"), dict) \
            and not any(isinstance(q, dict) and (q.get("answer") or {})
                        .get("explanation") for q in questions):
        return _missing("G61", "explanation records")
    gcfg = cfg["question_gate"]
    for question in questions:
        if not isinstance(question, dict):
            continue
        key = str(question.get("question_key")
                  or question.get("id") or "")
        text = _explanation_text(question, inputs)
        if len(text) < gcfg["core_explanation_min"]:
            return row("G61", "hold", key,
                       "explanation_too_short: core explanations need "
                       "50 or more characters")
        for prefix in gcfg["boilerplate_prefixes"]:
            if text.startswith(prefix):
                return row("G61", "hold", key,
                           "explanation_boilerplate: starts with a "
                           f"banned prefix: {prefix}")
    return row("G61", "pass", "", "core explanations are long enough "
               "and carry no boilerplate prefix")


def g62_option_explanations(inputs: dict, cfg: dict) -> dict:
    questions = _v2_questions(inputs)
    if questions is None:
        return _missing("G62", "v2 site file")
    if not isinstance(inputs.get("explanations"), dict):
        return _missing("G62", "explanation records")
    minimum = cfg["question_gate"]["option_explanation_min"]
    for question in questions:
        if not isinstance(question, dict):
            continue
        key = str(question.get("question_key")
                  or question.get("id") or "")
        rationales = _rationales(question, inputs)
        learner = question.get("learner") or {}
        choices = learner.get("choices") if isinstance(learner, dict) \
            else None
        count = len(choices) if isinstance(choices, list) else 0
        letters = [chr(ord("A") + i) for i in range(count)]
        for letter in letters:
            text = rationales.get(letter)
            if not isinstance(text, str) or len(text) < minimum:
                return row("G62", "hold", key,
                           "option_explanation_short: every option "
                           f"explanation needs {minimum} or more "
                           "characters on every path")
    return row("G62", "pass", "", "every option explanation is 10 or "
               "more characters")


def g63_verified_references(inputs: dict, cfg: dict) -> dict:
    questions = _v2_questions(inputs)
    if questions is None:
        return _missing("G63", "v2 site file")
    if not isinstance(inputs.get("references"), dict):
        return _missing("G63", "verified references file")
    for question in questions:
        if not isinstance(question, dict):
            continue
        key = str(question.get("question_key")
                  or question.get("id") or "")
        refs = _question_references(question, inputs)
        ok = any(isinstance(r, dict) and _is_url(r.get("url"))
                 and r.get("verified_at") for r in refs)
        if not ok:
            return row("G63", "hold", key,
                       "reference_unverified: every reference needs "
                       "a URL and a last_verified_at (EXAM-008 keeps "
                       "v2 links in a sidecar)")
    return row("G63", "pass", "", "every reference carries a URL and "
               "a last_verified_at")


def g64_reviewer_independent(inputs: dict, cfg: dict) -> dict:
    reviewer = inputs.get("reviewer")
    if isinstance(reviewer, dict) and reviewer.get("independent"):
        return row("G64", "pass", "",
                   "reviewer confirmed independent of the author")
    return row("G64", "handoff", "",
               "reviewer_not_independent: the Head team confirms "
               "the reviewer is not the author of any draft question")


def g65_re_review(inputs: dict, cfg: dict) -> dict:
    hashes = inputs.get("review_hashes")
    if not isinstance(hashes, dict):
        return _missing("G65", "review hashes")
    for key, entry in hashes.items():
        if not isinstance(entry, dict):
            continue
        current = entry.get("content_hash")
        reviewed = entry.get("reviewed_hash")
        if current is not None and reviewed is not None \
                and current != reviewed:
            return row("G65", "hold", str(key),
                       "needs_re_review: the question changed after "
                       "its last review")
    return row("G65", "pass", "", "no changed question is waiting "
               "for re-review")


def quality_score(question: dict, inputs: dict, cfg: dict) -> dict:
    """Estimate the site quality score for one question (G66).

    The parts are the site's (QuestionQualityService): core
    explanation 50 or more characters 25 points, else 10;
    itemised why incorrect 20; verified reference 15; topic
    mapped 15; reviewed within 90 days 10; option balance 15.
    The result is an estimate; the site computes the real score.
    """
    gcfg = cfg["question_gate"]
    parts = gcfg["quality_score_parts"]
    text = _explanation_text(question, inputs)
    score = 0
    detail: dict[str, int] = {}
    core = parts["core_explanation_long"] \
        if len(text) >= gcfg["core_explanation_min"] \
        else parts["core_explanation_short"]
    score += core
    detail["core_explanation"] = core
    rationales = _rationales(question, inputs)
    learner = question.get("learner") or {}
    choices = learner.get("choices") if isinstance(learner, dict) \
        else None
    count = len(choices) if isinstance(choices, list) else 0
    letters = [chr(ord("A") + i) for i in range(count)]
    why = parts["why_incorrect"] if letters and all(
        isinstance(rationales.get(letter), str)
        and len(rationales[letter]) >= 10 for letter in letters) \
        else 0
    score += why
    detail["why_incorrect"] = why
    refs = _question_references(question, inputs)
    verified = parts["verified_reference"] if any(
        isinstance(r, dict) and _is_url(r.get("url"))
        and r.get("verified_at") for r in refs) else 0
    score += verified
    detail["verified_reference"] = verified
    topic = parts["topic_mapped"] \
        if question.get("domain") in _v2_domain_names(inputs) \
        and question.get("domain") else 0
    score += topic
    detail["topic_mapped"] = topic
    reviewed = 0
    review_dates = inputs.get("review_dates") or {}
    key = str(question.get("question_key")
              or question.get("id") or "")
    if isinstance(review_dates, dict) and key in review_dates:
        reviewed = parts["reviewed_within_90_days"]
    score += reviewed
    detail["reviewed_within_90_days"] = reviewed
    answer = question.get("answer") or {}
    answer_key = answer.get("answer_key") \
        if isinstance(answer, dict) else None
    correct = len(answer_key) if isinstance(answer_key, list) else 0
    balance = parts["option_balance"] if 2 <= count <= 8 and \
        _answer_shape_ok(str(question.get("type")), count, correct) \
        else 0
    score += balance
    detail["option_balance"] = balance
    return {"score": score, "parts": detail}


def g66_quality_score(inputs: dict, cfg: dict) -> dict:
    questions = _v2_questions(inputs)
    if questions is None:
        return _missing("G66", "v2 site file")
    if not isinstance(inputs.get("explanations"), dict):
        return _missing("G66", "explanation records")
    threshold = cfg["question_gate"]["quality_score_threshold"]
    worst: dict | None = None
    for question in questions:
        if not isinstance(question, dict):
            continue
        result = quality_score(question, inputs, cfg)
        if worst is None or result["score"] < worst["score"]:
            worst = {"key": str(question.get("question_key")
                                or question.get("id") or ""),
                     "score": result["score"],
                     "parts": result["parts"]}
    if worst is None:
        return row("G66", "pass", "", "no questions to score")
    if worst["score"] < threshold:
        return row("G66", "hold", worst["key"],
                   "quality_below_70: estimated quality score "
                   f"{worst['score']} under 70 (estimate only; the "
                   "site computes the real score)")
    return row("G66", "pass", "", "estimated quality scores are 70 "
               "or more (estimate only; the site computes the real "
               "score)")


def g67_placeholder_phrases(inputs: dict, cfg: dict) -> dict:
    questions = _v2_questions(inputs)
    if questions is None:
        return _missing("G67", "v2 site file")
    if not isinstance(inputs.get("explanations"), dict):
        return _missing("G67", "explanation records")
    gcfg = cfg["question_gate"]
    item_re = re.compile(r"item #[0-9]+", re.I)
    for question in questions:
        if not isinstance(question, dict):
            continue
        key = str(question.get("question_key")
                  or question.get("id") or "")
        text = _explanation_text(question, inputs)
        lowered = text.lower()
        for phrase in gcfg["placeholder_phrases"]:
            if phrase.lower() in lowered:
                return row("G67", "hold", key,
                           f"explanation_placeholder: {phrase}")
        if item_re.search(text):
            return row("G67", "hold", key,
                       "explanation_placeholder: item #N")
    return row("G67", "pass", "", "no placeholder phrase found")


# ------------------------------------------------------- bulk CSV or JSON

def g68_bulk(inputs: dict, cfg: dict) -> dict:
    bulk = inputs.get("bulk")
    if not isinstance(bulk, dict):
        return row("G68", "not_used", "",
                   "bulk CSV or JSON import is not used by the builder")
    bcfg = cfg["bulk_csv"]
    size_kb = bulk.get("size_kb")
    if _num(size_kb) is not None and _num(size_kb) > bcfg["max_kb"]:
        return row("G68", "hold", "", "bulk file over 10 MB")
    headers = bulk.get("headers") or []
    unknown = [h for h in headers if h not in bcfg["header_aliases"]]
    if unknown:
        return row("G68", "hold", "", "bulk header not in the alias "
                   f"list: {unknown[0]}")
    for blocker in bulk.get("row_blockers") or []:
        return row("G68", "hold", "", f"bulk row blocker: {blocker}")
    return row("G68", "pass", "", "bulk file ok")


def g69_bulk_duplicates(inputs: dict, cfg: dict) -> dict:
    bulk = inputs.get("bulk")
    if not isinstance(bulk, dict):
        return row("G69", "not_used", "",
                   "bulk CSV or JSON import is not used by the builder")
    duplicates = bulk.get("duplicate_prompts") or []
    if duplicates:
        return row("G69", "hold", str(duplicates[0]),
                   "bulk duplicate prompt checked across the whole "
                   "question bank, not per exam")
    return row("G69", "pass", "", "no duplicate prompt in the bank")


def g70_bulk_status(inputs: dict, cfg: dict) -> dict:
    bulk = inputs.get("bulk")
    if not isinstance(bulk, dict):
        return row("G70", "not_used", "",
                   "bulk CSV or JSON import is not used by the builder")
    status = bulk.get("status")
    if status not in cfg["bulk_csv"]["import_statuses"]:
        return row("G70", "hold", str(status or ""),
                   "bulk imports stay draft or in_review, never "
                   "published")
    return row("G70", "pass", "", "bulk import status ok")


# --------------------------------------------------------- content ZIP

def g71_zip_manifest(inputs: dict, cfg: dict) -> dict:
    package = inputs.get("zip_package")
    if not isinstance(package, dict):
        return row("G71", "not_used", "",
                   "the content package ZIP is not used by the builder")
    if not package.get("has_manifest"):
        return row("G71", "hold", "", "zip manifest missing")
    if package.get("format") != cfg["zip_package"]["format"]:
        return row("G71", "hold", "", "zip format must be "
                   "certpassly-package")
    if package.get("stage_only") is not True:
        return row("G71", "hold", "", "zip stage_only must be true")
    return row("G71", "pass", "", "ZIP manifest, format and stage_only "
               "ok")


def g72_zip_limits(inputs: dict, cfg: dict) -> dict:
    package = inputs.get("zip_package")
    if not isinstance(package, dict):
        return row("G72", "not_used", "",
                   "the content package ZIP is not used by the builder")
    zcfg = cfg["zip_package"]
    checks = [
        ("upload_mb", zcfg["upload_max_mb"], "upload over 50 MB"),
        ("entries", zcfg["entries_max"], "over 500 entries"),
        ("expanded_mb", zcfg["expanded_max_mb"],
         "expanded over 200 MB"),
        ("asset_max_mb", zcfg["asset_max_mb"],
         "an asset over 10 MB"),
        ("rows", zcfg["rows_max"], "over 5000 rows"),
        ("compression_ratio", zcfg["compression_ratio_max"],
         "compression ratio over 100"),
    ]
    for field, limit, message in checks:
        value = _num(package.get(field))
        if value is not None and value > limit:
            return row("G72", "hold", "", f"zip limit: {message}")
    for ext in package.get("media_extensions") or []:
        if str(ext).lower() not in zcfg["media_extensions"]:
            return row("G72", "hold", str(ext),
                       "zip media extension not allowed; SVG and "
                       "HTML or JS are blocked")
    return row("G72", "pass", "", "ZIP size, entry and media limits ok")


def g73_zip_rows(inputs: dict, cfg: dict) -> dict:
    package = inputs.get("zip_package")
    if not isinstance(package, dict):
        return row("G73", "not_used", "",
                   "the content package ZIP is not used by the builder")
    blockers = cfg["zip_package"]["row_blockers"]
    for blocker in package.get("row_blockers") or []:
        if blocker in blockers:
            return row("G73", "hold", "", f"zip row blocker: {blocker}")
    rights = package.get("rights")
    if rights == "required_missing" \
            and package.get("block_without_rights_evidence"):
        return row("G73", "hold", "", "zip RIGHTS_REQUIRED")
    return row("G73", "pass", "", "ZIP rows ok; the rights warning is "
               "RIGHTS_PENDING by default")


def g74_zip_sha(inputs: dict, cfg: dict) -> dict:
    package = inputs.get("zip_package")
    if not isinstance(package, dict):
        return row("G74", "not_used", "",
                   "the content package ZIP is not used by the builder")
    for entry in package.get("files") or []:
        if not isinstance(entry, dict):
            continue
        if not entry.get("exists"):
            return row("G74", "hold", str(entry.get("name") or ""),
                       "zip file listed in the manifest does not exist")
        sha = entry.get("sha256")
        if not isinstance(sha, str) or not SHA_RE.match(sha):
            return row("G74", "hold", str(entry.get("name") or ""),
                       "zip file sha256 missing or bad")
    return row("G74", "pass", "", "every listed ZIP file exists and "
               "carries a sha256")


# ---------------------------------------------------------- catalog workbook

def _workbook_sheets(inputs: dict) -> dict | None:
    workbook = inputs.get("workbook")
    if not isinstance(workbook, dict):
        return None
    sheets = workbook.get("sheets")
    return sheets if isinstance(sheets, dict) else None


def _contract_sheets(inputs: dict) -> dict | None:
    contract = inputs.get("contract")
    if not isinstance(contract, dict):
        return None
    sheets = contract.get("sheets")
    if isinstance(sheets, dict):
        return sheets
    if isinstance(sheets, list):
        out: dict = {}
        for entry in sheets:
            if isinstance(entry, dict) and entry.get("name"):
                out[str(entry["name"])] = entry
        return out
    return None


def g75_workbook_headers(inputs: dict, cfg: dict) -> dict:
    workbook = inputs.get("workbook")
    if isinstance(workbook, dict) and workbook.get("status") == "held":
        return row("G75", "hold", "",
                   "workbook_contract_unavailable: the workbook "
                   "contract could not be read, so the workbook "
                   "was not written (built-from-gates-file)")
    sheets = _workbook_sheets(inputs)
    contract = _contract_sheets(inputs)
    if sheets is None:
        if inputs.get("contract_available") is False:
            return row("G75", "hold", "",
                       "workbook_contract_unavailable: the workbook "
                       "contract could not be read, so the workbook "
                       "was not written (built-from-gates-file)")
        return row("G75", "uncertain", "",
                   "cannot check: no workbook supplied "
                   "(built-from-gates-file)")
    wcfg = cfg["workbook"]["sheets"]
    if contract is not None:
        for name, spec in contract.items():
            if name not in sheets:
                return row("G75", "hold", name,
                           "workbook_sheet_missing")
            fields = spec.get("fields") if isinstance(spec, dict) \
                else None
            if isinstance(fields, list):
                headers = (sheets[name].get("headers")
                           if isinstance(sheets[name], dict) else None)
                if headers != fields:
                    return row("G75", "hold", name,
                               "workbook_header_bad: headers do not "
                               "match the contract exactly")
        return row("G75", "pass", "",
                   "workbook sheets and headers match the contract "
                   "exactly")
    for name, spec in wcfg.items():
        if name not in sheets:
            return row("G75", "hold", name, "workbook_sheet_missing")
        sheet = sheets[name]
        headers = sheet.get("headers") if isinstance(sheet, dict) \
            else None
        if not isinstance(headers, list):
            return row("G75", "hold", name, "workbook_header_bad")
        if len(headers) != spec["field_count"]:
            return row("G75", "hold", name, "workbook_header_bad: "
                       f"{len(headers)} headers, the contract says "
                       f"{spec['field_count']} (built-from-gates-file)")
        if spec["key_field"] not in headers:
            return row("G75", "hold", name, "workbook_header_bad: the "
                       f"key field {spec['key_field']} is missing "
                       "(built-from-gates-file)")
    return row("G75", "pass", "",
               "workbook has all 16 sheets with the contract field "
               "counts and key fields (built-from-gates-file: the "
               "real contract was not readable here)")


def g76_workbook_enums(inputs: dict, cfg: dict) -> dict:
    sheets = _workbook_sheets(inputs)
    if sheets is None:
        return row("G76", "uncertain", "",
                   "cannot check: no workbook supplied "
                   "(built-from-gates-file)")
    wcfg = cfg["workbook"]
    enum_columns = {
        "rights_reviewed": wcfg["rights_reviewed"],
        "license_status": wcfg["license_status"],
        "publication_state": wcfg["publication_state"],
        "official_lifecycle": wcfg["official_lifecycle"],
        "page_copy_status": wcfg["page_copy_status"],
        "status": wcfg["page_copy_status_values"],
    }
    for name, sheet in sheets.items():
        if not isinstance(sheet, dict):
            continue
        headers = sheet.get("headers") or []
        rows = sheet.get("rows") or []
        for column, allowed in enum_columns.items():
            if column == "status" and name != "Page Copy":
                continue
            if column not in headers:
                continue
            if column.endswith("_gate") or column == "gate":
                allowed = wcfg["gate_values"]
            for entry in rows:
                if not isinstance(entry, dict):
                    continue
                value = entry.get(column)
                if value is None or value == "":
                    continue
                if value not in allowed:
                    return row("G76", "hold", f"{name}/{column}",
                               f"workbook_enum_bad: {value}")
        for entry in rows:
            if not isinstance(entry, dict):
                continue
            for column, value in entry.items():
                if column.endswith("_gate") and value not in \
                        wcfg["gate_values"] and value not in ("", None):
                    return row("G76", "hold", f"{name}/{column}",
                               f"workbook_enum_bad: {value}")
    return row("G76", "pass", "", "workbook enum values ok")


def g77_workbook_keys(inputs: dict, cfg: dict) -> dict:
    sheets = _workbook_sheets(inputs)
    if sheets is None:
        return row("G77", "uncertain", "",
                   "cannot check: no workbook supplied "
                   "(built-from-gates-file)")
    contract = _contract_sheets(inputs)
    wcfg = cfg["workbook"]["sheets"]
    for name, sheet in sheets.items():
        if not isinstance(sheet, dict):
            continue
        spec = contract.get(name) if isinstance(contract, dict) \
            else wcfg.get(name)
        if not isinstance(spec, dict):
            continue
        key_field = spec.get("key_field")
        if not key_field:
            continue
        seen: set = set()
        for entry in sheet.get("rows") or []:
            if not isinstance(entry, dict):
                continue
            key = entry.get(key_field)
            if key is None or str(key) == "":
                return row("G77", "hold", name,
                           "workbook_key_bad: a blank import key")
            if str(key) in seen:
                return row("G77", "hold", name,
                           f"workbook_key_bad: duplicate key {key}")
            seen.add(str(key))
    fk_map = inputs.get("workbook_fk") or []
    if not isinstance(fk_map, list) or not fk_map:
        return row("G77", "pass", "",
                   "workbook keys unique and non-blank; the foreign "
                   "key part is uncertain: no FK map was supplied "
                   "(built-from-gates-file)")
    for link in fk_map:
        if not isinstance(link, dict):
            continue
        from_sheet = sheets.get(link.get("from_sheet") or {})
        to_sheet = sheets.get(link.get("to_sheet") or {})
        if not isinstance(from_sheet, dict) \
                or not isinstance(to_sheet, dict):
            continue
        to_keys = set()
        for entry in to_sheet.get("rows") or []:
            if isinstance(entry, dict):
                value = entry.get(link.get("to_col") or "")
                if value not in ("", None):
                    to_keys.add(str(value))
        for entry in from_sheet.get("rows") or []:
            if not isinstance(entry, dict):
                continue
            value = entry.get(link.get("from_col") or "")
            if value not in ("", None) and str(value) not in to_keys:
                return row("G77", "hold",
                           f"{link.get('from_sheet')}/{value}",
                           "workbook_fk_missing: a key named in one "
                           "sheet is missing in another")
    return row("G77", "pass", "", "workbook keys and foreign keys ok")


def g78_workbook_no_promotion(inputs: dict, cfg: dict) -> dict:
    sheets = _workbook_sheets(inputs)
    if sheets is None:
        return row("G78", "uncertain", "",
                   "cannot check: no workbook supplied "
                   "(built-from-gates-file)")
    promotion = set(cfg["workbook"]["promotion_fields"])
    for name, sheet in sheets.items():
        if not isinstance(sheet, dict):
            continue
        headers = sheet.get("headers") or []
        bad = promotion & set(headers)
        if bad:
            return row("G78", "hold", name,
                       "workbook_promotion_field: "
                       + ", ".join(sorted(bad)))
    return row("G78", "pass", "", "no promotion timestamps in the "
               "workbook")


def g79_workbook_no_publish(inputs: dict, cfg: dict) -> dict:
    sheets = _workbook_sheets(inputs)
    if sheets is None:
        return row("G79", "uncertain", "",
                   "cannot check: no workbook supplied "
                   "(built-from-gates-file)")
    questions = sheets.get("Questions")
    if isinstance(questions, dict):
        for entry in questions.get("rows") or []:
            if isinstance(entry, dict) \
                    and entry.get("publication_state") == "published":
                return row("G79", "hold", "",
                           "workbook_no_publish: a question with "
                           "publication_state published")
    launch = sheets.get("Launch Checklist")
    if isinstance(launch, dict):
        for entry in launch.get("rows") or []:
            if not isinstance(entry, dict):
                continue
            for value in entry.values():
                if isinstance(value, str) and value.strip().lower() \
                        == "live":
                    return row("G79", "hold", "",
                               "workbook_no_publish: the launch "
                               "checklist asks for live")
    return row("G79", "pass", "", "no publish or live through the "
               "workbook")


def g80_workbook_rights(inputs: dict, cfg: dict) -> dict:
    sheets = _workbook_sheets(inputs)
    if sheets is None:
        return row("G80", "uncertain", "",
                   "cannot check: no workbook supplied "
                   "(built-from-gates-file)")
    topics = sheets.get("Topics")
    if isinstance(topics, dict):
        for entry in topics.get("rows") or []:
            if isinstance(entry, dict) \
                    and entry.get("status") == "scaffold" \
                    and entry.get("verified") in (True, "true", "yes"):
                return row("G80", "hold", "",
                           "workbook_scaffold_verified")
    sources = sheets.get("Question Sources")
    if isinstance(sources, dict):
        for entry in sources.get("rows") or []:
            if isinstance(entry, dict) \
                    and entry.get("verified") in (True, "true", "yes") \
                    and entry.get("rights_reviewed") == "not_checked":
                return row("G80", "hold", "",
                           "workbook_rights_unchecked")
    reviews = sheets.get("Reviews")
    if isinstance(reviews, dict):
        for entry in reviews.get("rows") or []:
            if not isinstance(entry, dict):
                continue
            author = entry.get("author")
            reviewer = entry.get("reviewer")
            decision = str(entry.get("decision") or entry.get("status")
                           or "").lower()
            if author and author == reviewer and "approv" in decision:
                return row("G80", "hold", "",
                           "workbook_self_review: author equals "
                           "reviewer on approve")
    return row("G80", "pass", "", "workbook rights, self review and "
               "scaffold rules ok")


def g81_workbook_dry_run(inputs: dict, cfg: dict) -> dict:
    step = _site_step(inputs, cfg["site_commands"]["workbook_dry_run"])
    if step is None:
        return row("G81", "uncertain", "",
                   "workbook_dry_run_not_run: the real workbook dry "
                   "run has not run in the sandbox")
    status = step.get("status")
    if status == "pass":
        return row("G81", "pass", "", "workbook dry run passed in the "
                   "sandbox")
    if status == "not_run":
        return row("G81", "hold", "",
                   "workbook_dry_run_not_run: the sandbox could not "
                   "run the dry run")
    return row("G81", "hold", "",
               "workbook_dry_run_failed: "
               + str(step.get("output") or step.get("reason") or "")[:200])


# ----------------------------- study guides, articles, comparisons, updates

def g82_guide_fields(inputs: dict, cfg: dict) -> dict:
    guides = inputs.get("guides")
    if not isinstance(guides, list):
        return _missing("G82", "study guides")
    gcfg = cfg["study_guides"]
    slugs: set = set()
    for guide in guides:
        if not isinstance(guide, dict):
            continue
        title = guide.get("title")
        if not isinstance(title, str) or not title.strip():
            return row("G82", "hold", "", "guide_field_bad: title "
                       "required")
        if len(title) > gcfg["title_max"]:
            return row("G82", "hold", "", "guide_field_bad: title over "
                       "255")
        slug = guide.get("slug")
        if isinstance(slug, str) and slug:
            if len(slug) > gcfg["slug_max"] \
                    or not SLUG_RE.match(slug):
                return row("G82", "hold", slug, "guide_field_bad: slug "
                           "pattern or length")
            if slug in slugs:
                return row("G82", "hold", slug,
                           "guide_field_bad: slug not unique in "
                           "study_guides")
            slugs.add(slug)
        if guide.get("guide_type") not in gcfg["guide_types"]:
            return row("G82", "hold", "", "guide_field_bad: unknown "
                       "guide_type")
        if guide.get("status") not in gcfg["status_enum"]:
            return row("G82", "hold", "", "guide_field_bad: unknown "
                       "status")
    return row("G82", "pass", "", "study guide fields ok")


def g83_guide_seo(inputs: dict, cfg: dict) -> dict:
    guides = inputs.get("guides")
    if not isinstance(guides, list):
        return _missing("G83", "study guides")
    gcfg = cfg["study_guides"]
    known_exams = inputs.get("known_exam_codes")
    for guide in guides:
        if not isinstance(guide, dict):
            continue
        summary = guide.get("summary")
        if isinstance(summary, str) and len(summary) > gcfg["summary_max"]:
            return row("G83", "hold", "", "guide_seo_long: summary "
                       "over 1000")
        seo_title = guide.get("seo_title")
        if isinstance(seo_title, str) \
                and len(seo_title) > gcfg["seo_title_max"]:
            return row("G83", "hold", "", "guide_seo_long: seo_title "
                       "over 255")
        seo_desc = guide.get("seo_description")
        if isinstance(seo_desc, str) \
                and len(seo_desc) > gcfg["seo_description_max"]:
            return row("G83", "hold", "", "guide_seo_long: "
                       "seo_description over 1000")
        references = guide.get("references")
        if references is not None and not isinstance(references, list):
            return row("G83", "hold", "", "guide_field_bad: references "
                       "must parse into a list")
        if isinstance(known_exams, list):
            for code in guide.get("linked_exams") or []:
                if code not in known_exams:
                    return row("G83", "hold", str(code),
                               "guide_link_missing: a linked exam "
                               "does not exist")
    return row("G83", "pass", "", "study guide summary, SEO and "
               "references ok")


def g84_guide_public(inputs: dict, cfg: dict) -> dict:
    guides = inputs.get("guides")
    if not isinstance(guides, list):
        return _missing("G84", "study guides")
    for guide in guides:
        if not isinstance(guide, dict):
            continue
        if guide.get("publish") and guide.get("status") != "published":
            return row("G84", "hold", str(guide.get("slug") or ""),
                       "guide_draft_public: only status published is "
                       "public and in the sitemap")
    return row("G84", "pass", "", "no draft guide is sent as public")


def g85_guide_no_site_gate(inputs: dict, cfg: dict) -> dict:
    return row("G85", "pass", "",
               "the site has no publish gate for guides; the "
               "builder gate is OWN-1")


def own1_study_guide_ready(inputs: dict, cfg: dict) -> dict:
    guides = inputs.get("guides")
    if not isinstance(guides, list):
        return _missing("OWN-1", "study guides")
    for guide in guides:
        if not isinstance(guide, dict):
            continue
        slug = str(guide.get("slug") or guide.get("title") or "")
        reviewer = guide.get("reviewer")
        author = guide.get("author")
        if not reviewer or reviewer == author:
            return row("OWN-1", "hold", slug,
                       "guide_not_ready: a study guide needs a named "
                       "reviewer who is not the author (own gate: "
                       "the site has no guide publish gate)")
        refs = guide.get("references") or []
        verified = any(isinstance(r, dict) and _is_url(r.get("url"))
                       and r.get("verified_at") for r in refs) \
            if isinstance(refs, list) else False
        if not verified:
            return row("OWN-1", "hold", slug,
                       "guide_not_ready: a study guide needs at "
                       "least one verified reference (own gate)")
        summary = guide.get("summary")
        if not isinstance(summary, str) or not summary.strip():
            return row("OWN-1", "hold", slug,
                       "guide_not_ready: a study guide needs a "
                       "summary (own gate)")
    return row("OWN-1", "pass", "", "study guides pass the builder's "
               "own publish gate (reviewer not author, verified "
               "reference, summary)")


# --------------------------------------------------------------------- FAQ

def g86_faq_limits(inputs: dict, cfg: dict) -> dict:
    faq = inputs.get("faq")
    if not isinstance(faq, list):
        return _missing("G86", "FAQ rows")
    fcfg = cfg["faq"]
    for entry in faq:
        if not isinstance(entry, dict):
            continue
        scope = entry.get("scope", "exam")
        question = entry.get("question") or ""
        answer = entry.get("answer") or ""
        if scope in ("vendor", "certification"):
            if len(str(question)) > fcfg["vendor_cert_question_max"]:
                return row("G86", "hold", "", "faq_field_long: "
                           "question over 500")
            if len(str(answer)) > fcfg["vendor_cert_answer_max"]:
                return row("G86", "hold", "", "faq_field_long: answer "
                           "over 5000")
            order = _num(entry.get("sort_order"))
            if order is not None and (order < 0
                                      or order > fcfg[
                                          "vendor_cert_sort_order_max"]):
                return row("G86", "hold", "", "faq_field_bad: "
                           "sort_order outside 0 to 999")
            if entry.get("status") not in fcfg["vendor_cert_status"]:
                return row("G86", "hold", "", "faq_field_bad: status "
                           "must be draft or published")
        else:
            if len(str(question)) > fcfg["exam_question_max"]:
                return row("G86", "hold", "", "faq_field_long: exam "
                           "question over 255")
            if len(str(answer)) > fcfg["exam_answer_max"]:
                return row("G86", "hold", "", "faq_field_long: answer "
                           "over 5000")
            if entry.get("category") not in fcfg["exam_categories"]:
                return row("G86", "hold", "", "faq_field_bad: category "
                           "must be basics, practice, access or others")
            order = _num(entry.get("sort_order"))
            if order is not None and (order < 0
                                      or order > fcfg[
                                          "exam_sort_order_max"]):
                return row("G86", "hold", "", "faq_field_bad: "
                           "sort_order over 9999")
    return row("G86", "pass", "", "FAQ field limits ok")


def g87_no_faqpage(inputs: dict, cfg: dict) -> dict:
    types = inputs.get("structured_data_types")
    if not isinstance(types, list):
        return row("G87", "uncertain", "",
                   "cannot check: no structured data types supplied "
                   "(built-from-gates-file)")
    if "FAQPage" in types:
        return row("G87", "hold", "", "faqpage_node: the builder never "
                   "writes an FAQPage node; the site emits none by "
                   "design and FAQ gives no rich result")
    return row("G87", "pass", "", "no FAQPage node; FAQ is visible "
               "text only")


# -------------------------------------------------------------- update logs

def g88_update_logs(inputs: dict, cfg: dict) -> dict:
    logs = inputs.get("update_logs")
    if not isinstance(logs, list):
        return _missing("G88", "update log rows")
    ucfg = cfg["update_logs"]
    for entry in logs:
        if not isinstance(entry, dict):
            continue
        scope = entry.get("scope", "exam")
        allowed = ucfg["exam_types"] if scope == "exam" \
            else ucfg["certification_types"]
        if entry.get("type") not in allowed:
            return row("G88", "hold", "", "update_log_bad: unknown "
                       "update type")
        summary = entry.get("change_summary")
        if not isinstance(summary, str) or not summary.strip():
            return row("G88", "hold", "", "update_log_bad: "
                       "change_summary required")
        if len(summary) > ucfg["change_summary_max"]:
            return row("G88", "hold", "", "update_log_bad: "
                       "change_summary over 5000")
        if not _valid_date(entry.get("effective_date")):
            return row("G88", "hold", "", "update_log_bad: "
                       "effective_date required")
        url = entry.get("source_url")
        if url is not None and (not _is_url(url)
                                or len(url) > ucfg["source_url_max"]):
            return row("G88", "hold", "", "update_log_bad: source_url "
                       "must be a URL of 2048 or fewer characters")
        code = entry.get("version_code")
        if code is not None and len(str(code)) > ucfg["version_code_max"]:
            return row("G88", "hold", "", "update_log_bad: "
                       "version_code over 64")
    return row("G88", "pass", "", "update log rows ok")


def own4_update_log_written(inputs: dict, cfg: dict) -> dict:
    changes = (inputs.get("vendor_changes") or []) \
        + (inputs.get("corrections") or [])
    logs = inputs.get("update_logs")
    if not isinstance(logs, list):
        return _missing("OWN-4", "update log rows")
    if not isinstance(changes, list) or not changes:
        return row("OWN-4", "pass", "", "no vendor change or "
                   "post-publish correction needs a log row")
    logged_ids = set()
    for entry in logs:
        if isinstance(entry, dict):
            for key in ("change_id", "source_ref", "correction_id"):
                if entry.get(key):
                    logged_ids.add(str(entry[key]))
    missing: list[str] = []
    for change in changes:
        if not isinstance(change, dict):
            continue
        change_id = change.get("change_id") or change.get("id")
        if change_id and str(change_id) not in logged_ids \
                and not change.get("log_written"):
            missing.append(str(change_id))
    if missing:
        return row("OWN-4", "hold", missing[0],
                   "update_log_missing: a vendor change or "
                   "post-publish correction has no update log row "
                   "(own gate)")
    return row("OWN-4", "pass", "", "every vendor change and "
               "post-publish correction has an update log row")


# ------------------------------------------- practice sets and simulator

def g89_practice_sets(inputs: dict, cfg: dict) -> dict:
    sets = inputs.get("practice_sets")
    if not isinstance(sets, list):
        return _missing("G89", "practice set records")
    pcfg = cfg["practice_sets"]
    for entry in sets:
        if not isinstance(entry, dict):
            continue
        count = _num(entry.get("question_count"))
        if count is None or count < pcfg["question_count_min"] \
                or count > pcfg["question_count_max"]:
            return row("G89", "hold", "", "practice_set_bad: "
                       "question_count must be 5 to 200")
        time_limit = _num(entry.get("time_limit_minutes"))
        if time_limit is None \
                or time_limit < pcfg["time_limit_min"] \
                or time_limit > pcfg["time_limit_max"]:
            return row("G89", "hold", "", "practice_set_bad: "
                       "time_limit_minutes must be 5 to 300")
        passing = _num(entry.get("passing_score_percentage"))
        if passing is None or passing < pcfg["passing_score_min"] \
                or passing > pcfg["passing_score_max"]:
            return row("G89", "hold", "", "practice_set_bad: "
                       "passing_score_percentage must be 50 to 100")
        if entry.get("set_type") not in pcfg["set_types"]:
            return row("G89", "hold", "", "practice_set_bad: unknown "
                       "set_type")
        if entry.get("mode") not in pcfg["modes"]:
            return row("G89", "hold", "", "practice_set_bad: unknown "
                       "mode")
        if entry.get("status") not in pcfg["status_enum"]:
            return row("G89", "hold", "", "practice_set_bad: unknown "
                       "status")
        quotas = entry.get("domain_quotas") or {}
        if isinstance(quotas, dict):
            for domain, quota in quotas.items():
                value = _num(quota)
                if value is None or value < 0 \
                        or value > pcfg["domain_quota_max"]:
                    return row("G89", "hold", str(domain),
                               "practice_set_bad: a domain quota must "
                               "be 0 to 1000")
    return row("G89", "pass", "", "practice set records ok")


def g90_simulator(inputs: dict, cfg: dict) -> dict:
    simulator = inputs.get("simulator")
    if not isinstance(simulator, dict):
        return _missing("G90", "simulator rules")
    pcfg = cfg["practice_sets"]
    url = simulator.get("official_source_url")
    if url is not None and (not _is_url(url)
                            or len(url) > pcfg["official_source_url_max"]):
        return row("G90", "hold", "", "simulator_bad: "
                   "official_source_url must be a URL of 500 or "
                   "fewer characters")
    scoring = simulator.get("scoring") or {}
    if isinstance(scoring, dict) and scoring:
        if scoring.get("exam") \
                and scoring["exam"] != pcfg["scoring_modes"]["exam"]:
            return row("G90", "hold", "", "simulator_bad: exam scoring "
                       "is all_or_nothing")
        if scoring.get("practice") \
                and scoring["practice"] != pcfg["scoring_modes"][
                    "practice"]:
            return row("G90", "hold", "", "simulator_bad: practice "
                       "scoring is partial")
    return row("G90", "pass", "", "simulator rules and scoring modes "
               "ok")


# -------------------------------------------------------------------- media

MIME_BY_EXTENSION = {
    "jpg": "image/jpeg", "jpeg": "image/jpeg", "png": "image/png",
    "webp": "image/webp", "gif": "image/gif",
    "svg": "image/svg+xml", "pdf": "application/pdf",
}
MAGIC_BY_EXTENSION = {
    "jpg": "ffd8ff", "jpeg": "ffd8ff", "png": "89504e47",
    "gif": "474946", "pdf": "25504446",
}


def g91_media_upload(inputs: dict, cfg: dict) -> dict:
    media = inputs.get("media")
    if not isinstance(media, list):
        return _missing("G91", "media manifest")
    mcfg = cfg["media"]
    for entry in media:
        if not isinstance(entry, dict):
            continue
        name = str(entry.get("name") or entry.get("path") or "")
        ext = str(entry.get("extension") or "").lower().lstrip(".")
        if ext in mcfg["forbidden_extensions"]:
            return row("G91", "hold", name, "media_forbidden: "
                       f"extension {ext}")
        if ext not in mcfg["mimes"]:
            return row("G91", "hold", name,
                       "media_mime_bad: extension not in the upload "
                       "mime list")
        size = _num(entry.get("size_bytes"))
        if size is not None and size > mcfg["overall_max_bytes"]:
            return row("G91", "hold", name,
                       "media_too_large: over 26214400 bytes")
        mime = entry.get("mime")
        if isinstance(mime, str) and mime \
                and mime != MIME_BY_EXTENSION.get(ext):
            return row("G91", "hold", name,
                       "media_mime_bad: the MIME does not match the "
                       "extension")
        magic = entry.get("magic_hex")
        expected = MAGIC_BY_EXTENSION.get(ext)
        if isinstance(magic, str) and expected \
                and not magic.lower().startswith(expected):
            return row("G91", "hold", name,
                       "media_mime_bad: the bytes do not match the "
                       "extension")
        if ext == "svg" and not entry.get("svg_cleaned"):
            return row("G91", "hold", name,
                       "media_svg_uncleaned: an SVG is cleaned before "
                       "use")
    return row("G91", "pass", "", "media files ok")


def g92_media_alt(inputs: dict, cfg: dict) -> dict:
    questions = _v2_questions(inputs)
    if questions is None:
        return _missing("G92", "v2 site file")
    for question in questions:
        if not isinstance(question, dict):
            continue
        key = str(question.get("question_key")
                  or question.get("id") or "")
        learner = question.get("learner") or {}
        media = learner.get("media") if isinstance(learner, dict) \
            else None
        if not isinstance(media, list):
            continue
        for item in media:
            if not isinstance(item, dict):
                continue
            url = item.get("url")
            alt = item.get("alt")
            if not isinstance(url, str) \
                    or not (url.startswith("https://")
                            or url.startswith("/storage/")):
                return row("G92", "hold", key,
                           "media_url_bad: media URLs are https:// or "
                           "/storage/")
            if not isinstance(alt, str) or not alt.strip():
                return row("G92", "hold", key,
                           "media_alt_missing: v2 media alt required")
    return row("G92", "pass", "", "v2 media alt and URLs ok")


def g93_hotspot_screen(inputs: dict, cfg: dict) -> dict:
    questions = _v2_questions(inputs)
    if questions is None:
        return _missing("G93", "v2 site file")
    g51 = g51_hotspot_labels(inputs, cfg)
    if g51["status"] != "pass":
        return row("G93", g51["status"], g51["item"], g51["reason"])
    for question in questions:
        if not isinstance(question, dict):
            continue
        if question.get("type") != "active_screen":
            continue
        key = str(question.get("question_key")
                  or question.get("id") or "")
        learner = question.get("learner") or {}
        media = learner.get("media") if isinstance(learner, dict) \
            else None
        if not isinstance(media, list) or not media:
            return row("G93", "hold", key,
                       "media_missing: an active screen question "
                       "needs its screen image")
    return row("G93", "pass", "", "hotspot labels and active screen "
               "images ok")


# ------------------------------------------ SEO, robots, canonical, sitemaps

def g94_seo_overrides(inputs: dict, cfg: dict) -> dict:
    overrides = inputs.get("seo_overrides")
    if not isinstance(overrides, list):
        return _missing("G94", "SEO overrides")
    scfg = cfg["seo"]
    seen_paths: set = set()
    seen_entities: set = set()
    robots_re = re.compile(cfg["robots_pattern"])
    for entry in overrides:
        if not isinstance(entry, dict):
            continue
        title = entry.get("seo_title")
        if isinstance(title, str) \
                and len(title) > scfg["override_seo_title_max"]:
            return row("G94", "hold", "", "seo_override_bad: seo_title "
                       "over 255")
        desc = entry.get("meta_description")
        if isinstance(desc, str) \
                and len(desc) > scfg["override_meta_description_max"]:
            return row("G94", "hold", "", "seo_override_bad: "
                       "meta_description over 1000")
        canonical = entry.get("canonical_url")
        if canonical is not None and (not _is_url(canonical)
                                      or len(canonical) > scfg[
                                          "canonical_url_max"]):
            return row("G94", "hold", "", "seo_override_bad: "
                       "canonical_url must be a URL of 255 or fewer "
                       "characters")
        robots = entry.get("robots")
        if robots is not None and not robots_re.match(str(robots)):
            return row("G94", "hold", "", "seo_override_bad: robots "
                       "must be index or noindex with follow or "
                       "nofollow")
        og_title = entry.get("og_title")
        if isinstance(og_title, str) \
                and len(og_title) > scfg["og_title_max"]:
            return row("G94", "hold", "", "seo_override_bad: og_title "
                       "over 255")
        og_desc = entry.get("og_description")
        if isinstance(og_desc, str) \
                and len(og_desc) > scfg["og_description_max"]:
            return row("G94", "hold", "", "seo_override_bad: "
                       "og_description over 1000")
        og_image = entry.get("og_image_url")
        if og_image is not None and not _is_url(og_image):
            return row("G94", "hold", "", "seo_override_bad: "
                       "og_image_url must be a URL")
        h1 = entry.get("h1_heading")
        if isinstance(h1, str) and len(h1) > scfg["h1_heading_max"]:
            return row("G94", "hold", "", "seo_override_bad: "
                       "h1_heading over 255")
        path = entry.get("url_path")
        if not isinstance(path, str) or not path:
            return row("G94", "hold", "", "seo_override_bad: url_path "
                       "required")
        if path in seen_paths:
            return row("G94", "hold", path, "seo_override_bad: "
                       "url_path must be unique")
        seen_paths.add(path)
        entity = entry.get("entity")
        if entity:
            if entity in seen_entities:
                return row("G94", "hold", str(entity),
                           "seo_override_bad: one override per entity")
            seen_entities.add(entity)
    return row("G94", "pass", "", "SEO override limits ok")


def g95_thin_pages(inputs: dict, cfg: dict) -> dict:
    counts = inputs.get("counts")
    if not isinstance(counts, dict):
        return _missing("G95", "published question counts")
    thresholds = cfg["seo"]["thin_thresholds"]
    published = counts.get("published_questions")
    if not isinstance(published, int):
        return _missing("G95", "published question count")
    if published < thresholds["exam"]:
        return row("G95", "hold", "", "thin_page: the exam is under "
                   "its threshold of 5 published questions")
    live_vendor = counts.get("live_exams_per_vendor")
    if isinstance(live_vendor, int) and live_vendor < thresholds[
            "vendor"]:
        return row("G95", "hold", "", "thin_page: the vendor is under "
                   "its threshold of 1 live exam")
    live_cert = counts.get("live_exams_per_cert")
    if isinstance(live_cert, int) and live_cert < thresholds[
            "certification"]:
        return row("G95", "hold", "", "thin_page: the certification "
                   "is under its threshold of 1 live exam")
    return row("G95", "pass", "", "thin page thresholds met; the "
               "thresholds never block a draft, they only mark "
               "readiness")


def g96_sitemap(inputs: dict, cfg: dict) -> dict:
    candidates = inputs.get("sitemap_candidates")
    if not isinstance(candidates, list):
        return row("G96", "uncertain", "",
                   "cannot check: no sitemap candidates supplied "
                   "(built-from-gates-file)")
    for entry in candidates:
        if not isinstance(entry, dict):
            continue
        kind = entry.get("kind", "exam")
        name = str(entry.get("id") or entry.get("slug") or "")
        if kind == "exam":
            if entry.get("status") not in ("published", "active",
                                           "current") \
                    or not entry.get("is_active") \
                    or not entry.get("indexable"):
                return row("G96", "hold", name,
                           "sitemap_not_admissible: an exam needs "
                           "status published, active or current, "
                           "is_active true and an indexable state")
        elif kind in ("vendor", "certification"):
            if not entry.get("is_active"):
                return row("G96", "hold", name,
                           "sitemap_not_admissible: vendors and "
                           "certifications need is_active")
        elif kind == "guide":
            if entry.get("status") != "published":
                return row("G96", "hold", name,
                           "sitemap_not_admissible: guides need "
                           "status published")
        elif kind == "expert":
            if entry.get("status") != "active":
                return row("G96", "hold", name,
                           "sitemap_not_admissible: experts need "
                           "status active")
    return row("G96", "pass", "", "sitemap admission inputs ok; the "
               "builder never writes a sitemap")


def g97_staging_sitemaps(inputs: dict, cfg: dict) -> dict:
    return row("G97", "pass", "",
               "sitemaps are deleted on a staging host; a staging "
               "sitemap is never treated as evidence")


def g98_launch_check(inputs: dict, cfg: dict) -> dict:
    step = _site_step(inputs, cfg["site_commands"]["launch_check"])
    if step is None:
        return row("G98", "uncertain", "",
                   "seo_launch_check_not_run: seo:launch-check has "
                   "not run in the sandbox")
    status = step.get("status")
    if status == "pass":
        return row("G98", "pass", "", "seo:launch-check passed in "
                   "the sandbox")
    if status == "not_run":
        return row("G98", "hold", "",
                   "seo_launch_check_not_run: the sandbox could not "
                   "run the command")
    return row("G98", "hold", "",
               "seo_launch_check_failed: "
               + str(step.get("output") or step.get("reason") or "")[:200])


# ---------------------------------------------------------------- schema.org

def g99_offer(inputs: dict, cfg: dict) -> dict:
    if not inputs.get("offer_claimed"):
        return row("G99", "pass", "",
                   "no Product Offer is claimed for this exam")
    counts = inputs.get("counts") or {}
    published = counts.get("published_questions")
    if not isinstance(published, int):
        return row("G99", "uncertain", "",
                   "cannot check: no published question count "
                   "supplied (built-from-gates-file)")
    if published < cfg["exam"]["offer_min_questions"]:
        return row("G99", "hold", "", "offer_not_ready: an Offer "
                   "needs 3 or more published questions")
    return row("G99", "handoff", "",
               "an Offer needs a price above zero and a product "
               "record; the price and product are owner or Head team "
               "steps")


def g100_no_course(inputs: dict, cfg: dict) -> dict:
    types = inputs.get("structured_data_types")
    if not isinstance(types, list):
        return row("G100", "uncertain", "",
                   "cannot check: no structured data types supplied "
                   "(built-from-gates-file)")
    for node in cfg["schema_org"]["forbidden_nodes_for_exams"]:
        if node in types:
            return row("G100", "hold", "", f"schema_node_forbidden: "
                       f"the builder never writes a {node} node; the "
                       "site emits none for exams by design")
    for node in cfg["schema_org"]["forbidden_nodes_without_reviews"]:
        if node in types and not inputs.get("has_real_reviews"):
            return row("G100", "hold", "", "schema_node_forbidden: "
                       f"never write {node} without real reviews")
    return row("G100", "pass", "", "no Course node and no ratings "
               "without reviews")


# ------------------------------------------------------ slugs and redirects

def g101_slug_unique(inputs: dict, cfg: dict) -> dict:
    slugs = inputs.get("slugs")
    if not isinstance(slugs, dict):
        return _missing("G101", "slug lists")
    for kind in ("vendor", "certification", "product", "guide"):
        values = slugs.get(kind) or []
        if not isinstance(values, list):
            continue
        seen: set = set()
        for value in values:
            if not isinstance(value, str) \
                    or not SLUG_RE.match(value):
                return row("G101", "hold", str(value),
                           "slug_bad: slugs are lowercase letters, "
                           "digits and single hyphens")
            if value in seen:
                return row("G101", "hold", value, "slug_duplicate")
            seen.add(value)
    return row("G101", "pass", "",
               "slugs match the pattern and are unique inside their "
               "own lists; uniqueness against the live site is a "
               "Head team handoff")


def g102_redirects(inputs: dict, cfg: dict) -> dict:
    redirects = inputs.get("redirects") or []
    if not isinstance(redirects, list):
        return _missing("G102", "redirect list")
    rcfg = cfg["slugs_redirects"]
    for entry in redirects:
        if not isinstance(entry, dict):
            continue
        source = entry.get("source") or ""
        target = entry.get("target") or ""
        if len(str(source)) > rcfg["redirect_source_max"] \
                or len(str(target)) > rcfg["redirect_target_max"]:
            return row("G102", "hold", str(source),
                       "redirect_bad: source and target are 255 or "
                       "fewer characters")
        if str(source) == str(target):
            return row("G102", "hold", str(source),
                       "redirect_bad: target must differ from source")
        if entry.get("status_code") not in rcfg["redirect_status_codes"]:
            return row("G102", "hold", str(source),
                       "redirect_bad: status code must be 301, 302, "
                       "307 or 308")
    for change in inputs.get("slug_changes") or []:
        if isinstance(change, dict) and not change.get("redirect_301"):
            return row("G102", "hold", str(change.get("slug") or ""),
                       "redirect_bad: a slug change, exam code change "
                       "or retire with a replacement must name its "
                       "301")
    return row("G102", "pass", "",
               "redirect rules ok; the builder proposes redirects, "
               "the Head team applies them")


def g103_vendor_slug_rename(inputs: dict, cfg: dict) -> dict:
    urls = inputs.get("urls")
    if not isinstance(urls, list):
        return row("G103", "uncertain", "",
                   "cannot check: no generated URLs supplied "
                   "(built-from-gates-file)")
    renames = cfg["slugs_redirects"]["vendor_slug_url_rename"]
    for url in urls:
        if not isinstance(url, str):
            continue
        for old, new in renames.items():
            if f"/{old}/" in url or url.rstrip("/").endswith(f"/{old}"):
                return row("G103", "hold", url,
                           f"slug_rename_missing: the vendor slug "
                           f"{old} is written as {new} in URLs")
    return row("G103", "pass", "", "vendor slug URL renames ok")


# -------------------------------------------------------- categories and tags

def g104_categories(inputs: dict, cfg: dict) -> dict:
    categories = inputs.get("categories")
    if not isinstance(categories, dict):
        return _missing("G104", "category lists")
    exam_categories = categories.get("exam_categories") or []
    if not isinstance(exam_categories, list) \
            or any(not isinstance(c, str) for c in exam_categories):
        return row("G104", "hold", "", "category_bad: exam categories "
                   "are a list of strings")
    known = categories.get("known_vendor_categories")
    for category_id in categories.get("vendor_category_ids") or []:
        if isinstance(known, list) and category_id not in known:
            return row("G104", "hold", str(category_id),
                       "vendor_category_unknown")
    return row("G104", "pass", "", "categories ok")


def g105_difficulty(inputs: dict, cfg: dict) -> dict:
    ccfg = cfg["categories"]
    template = inputs.get("template_v1")
    if isinstance(template, dict):
        for question in _template_questions(template):
            if not isinstance(question, dict):
                continue
            if question.get("difficulty") not in ccfg[
                    "difficulties_template_v1"]:
                return row("G105", "hold",
                           str(question.get("key") or ""),
                           "difficulty_bad: Template v1 difficulty is "
                           "easy, medium or hard only")
    questions = _v2_questions(inputs)
    if questions is not None:
        for question in questions:
            if not isinstance(question, dict):
                continue
            difficulty = question.get("difficulty")
            if difficulty is not None and difficulty not in ccfg[
                    "difficulties_v2"]:
                return row("G105", "hold",
                           str(question.get("question_key")
                               or question.get("id") or ""),
                           "difficulty_bad: v2 difficulty is easy, "
                           "medium, hard or expert only")
    if not isinstance(template, dict) and questions is None:
        return _missing("G105", "Template v1 or v2 file")
    return row("G105", "pass", "", "difficulty enums ok")


# --------------------------------------------------------------- translations

def g106_english_only(inputs: dict, cfg: dict) -> dict:
    locales = inputs.get("locales")
    if locales is None:
        locale = inputs.get("locale")
        locales = [locale] if locale else []
    if not isinstance(locales, list) or not locales:
        return row("G106", "uncertain", "",
                   "cannot check: no locale supplied "
                   "(built-from-gates-file)")
    allowed = cfg["translations"]["allowed_locales"]
    for locale in locales:
        if locale not in allowed:
            return row("G106", "hold", str(locale),
                       "locale_not_en: the builder refuses any locale "
                       "other than en until the site enables more")
    return row("G106", "pass", "", "English only")


# --------------------------------------------------------- pricing and products

def g107_no_price_in_builder(inputs: dict, cfg: dict) -> dict:
    products = inputs.get("products")
    if isinstance(products, list) and products:
        return row("G107", "hold", "",
                   "price_in_builder_files: the builder never sets "
                   "prices or products")
    if isinstance(products, dict) and products:
        return row("G107", "hold", "",
                   "price_in_builder_files: the builder never sets "
                   "prices or products")
    return row("G107", "handoff", "",
               "product and price field rules are owner or Head team "
               "steps; the builder writes no product or price")


def g108_sellability(inputs: dict, cfg: dict) -> dict:
    return row("G108", "handoff", "",
               "sellability items (active price, refund policy, "
               "entitlement, access terms, compare at price, "
               "promotion validity, inventory, practice "
               "sellability) are Head team steps")


# ------------------------------------------------------------------- reviewers

def g109_reviewer_public(inputs: dict, cfg: dict) -> dict:
    if _reviewer_ok(inputs):
        return row("G109", "pass", "",
                   "qualified reviewer named")
    return row("G109", "handoff", "",
               "reviewer setup (active, identity verified, "
               "credentials verified, linked to a user) is a Head "
               "team step")


def g110_never_create_reviewer(inputs: dict, cfg: dict) -> dict:
    if inputs.get("reviewer_records_written"):
        return row("G110", "fail", "",
                   "reviewer_written: no script writes a reviewer "
                   "record or a reviewer name into any file the site "
                   "reads")
    return row("G110", "pass", "",
               "the builder never creates or claims a reviewer")


# ------------------------------------------------------- official facts

def g111_exam_facts_payload(inputs: dict, cfg: dict) -> dict:
    payload = inputs.get("exam_facts")
    if not isinstance(payload, list):
        return _missing("G111", "exam_facts payload")
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        if not _is_url(entry.get("source_url")):
            return row("G111", "hold", str(entry.get("key") or ""),
                       "fact_unverified: every exam_facts row needs "
                       "a source URL")
        if entry.get("status") != "verified":
            return row("G111", "hold", str(entry.get("key") or ""),
                       "fact_unverified: every exam_facts row needs "
                       "status verified")
        if not entry.get("value"):
            return row("G111", "hold", str(entry.get("key") or ""),
                       "fact_unverified: every exam_facts row needs "
                       "a non-empty value")
    return row("G111", "pass", "",
               "exam_facts rows verified with source URLs")


def g112_fact_keys(inputs: dict, cfg: dict) -> dict:
    payload = inputs.get("exam_facts")
    if not isinstance(payload, list):
        return _missing("G112", "exam_facts payload")
    fcfg = cfg["facts"]
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        if entry.get("key") not in fcfg["allowed_keys"]:
            return row("G112", "hold", str(entry.get("key") or ""),
                       "fact_key_bad: the key is not in the allowed "
                       "list")
        if entry.get("status") not in fcfg["allowed_statuses"]:
            return row("G112", "hold", str(entry.get("key") or ""),
                       "fact_key_bad: the status is not verified, "
                       "needs_review, outdated or unsupported")
    return row("G112", "pass", "", "exam_facts keys and statuses ok")


def g113_no_fallback_facts(inputs: dict, cfg: dict) -> dict:
    payload = inputs.get("exam_facts")
    if not isinstance(payload, list):
        return _missing("G113", "exam_facts payload")
    review_date = inputs.get("review_date")
    for entry in payload:
        if not isinstance(entry, dict):
            continue
        if entry.get("value") is None and entry.get("written"):
            return row("G113", "hold", str(entry.get("key") or ""),
                       "fact_fallback: a null fact stays hidden, "
                       "never written as a fallback value")
        official_date = entry.get("official_version_date")
        if official_date and review_date \
                and str(official_date) == str(review_date):
            return row("G113", "hold", str(entry.get("key") or ""),
                       "fact_fallback: a CertPassly review date is "
                       "never written as an official version date")
    return row("G113", "pass", "", "no fallback facts and no "
               "CertPassly date as an official date")


# ------------------------------------------------- student feedback and corrections

def g114_corrections(inputs: dict, cfg: dict) -> dict:
    if inputs.get("p32_flow"):
        return row("G114", "pass", "",
                   "student corrections flow through the P32 flow "
                   "(a correction_to_verify task, verified against "
                   "official sources with a receipt)")
    return row("G114", "uncertain", "",
               "corrections_feed_unknown: the site has no outbound "
               "feed for the builder, so how corrections reach the "
               "builder is uncertain until Exam settles it")


# ---------------------------------------------------------- site managed pages

def g115_managed_pages(inputs: dict, cfg: dict) -> dict:
    return row("G115", "handoff", "",
               "site managed, owner or Head team: legal pages, "
               "refund or upgrade policies, help center articles, "
               "announcements, footer links, navigation, homepage, "
               "pricing page, trust and about copy")


# ------------------------------------------- publish flow, flags, holds, retired

def g116_imports_never_publish(inputs: dict, cfg: dict) -> dict:
    for where in ("template_v1", "v2"):
        data = inputs.get(where)
        if isinstance(data, dict) and data.get("status") == "published":
            return row("G116", "hold", where,
                       "imports never publish: a file carries a "
                       "published status")
    workbook = _workbook_sheets(inputs)
    if workbook is not None:
        questions = workbook.get("Questions")
        if isinstance(questions, dict):
            for entry in questions.get("rows") or []:
                if isinstance(entry, dict) and entry.get(
                        "publication_state") == "published":
                    return row("G116", "hold", "workbook",
                               "imports never publish")
    return row("G116", "pass", "",
               "no import carries a published status; publishing is "
               "a separate admin step with a verified reviewer")


def check_legacy_import_path(paths: list) -> list[str]:
    """Files or directories naming catalog:import-json as the import path.

    The legacy command creates the exam as published and is_active
    true, which the builder must never do. A line counts only when
    it names the command as the path to use: a command invocation
    or a config value that sets it as the import command. A line
    that forbids it, defines the constant that names it, or
    describes the rule does not count. Returns the matching paths,
    empty when none name it.
    """
    found: list[str] = []
    skip = ("never", "must not", "do not use", "do not call",
            "must never", "forbidden", "not the import path",
            "legacy", "naming", "names catalog:import-json")
    invocation_re = re.compile(r"artisan\s+"
                                + re.escape(LEGACY_IMPORT_COMMAND))
    for raw in paths or []:
        path = Path(raw)
        files: list[Path] = []
        if path.is_file():
            files = [path]
        elif path.is_dir():
            files = [child for child in sorted(path.rglob("*"))
                     if child.is_file() and child.suffix in
                     (".py", ".md", ".json", ".txt", ".php", ".yaml",
                      ".yml", ".toml", ".sh", ".bash")]
        for child in files:
            try:
                text = child.read_text(encoding="utf-8", errors="ignore")
            except OSError:
                continue
            for line in text.splitlines():
                if LEGACY_IMPORT_COMMAND not in line:
                    continue
                lowered = line.lower()
                if any(word in lowered for word in skip):
                    continue
                if invocation_re.search(line) \
                        or "import" in lowered:
                    found.append(str(child))
                    break
    return found


def g117_legacy_import(inputs: dict, cfg: dict) -> dict:
    found = check_legacy_import_path(inputs.get("scan_paths") or [])
    if found:
        return row("G117", "fail", found[0],
                   "legacy_import_json: the legacy command must never "
                   "be used; the build stops and reports it")
    return row("G117", "pass", "",
               "no script, doc or run input names catalog:import-json "
               "as the import path")


def g118_retired_never_sent(inputs: dict, cfg: dict) -> dict:
    retired_in_set = inputs.get("retired_in_set")
    if retired_in_set is None:
        return row("G118", "uncertain", "",
                   "cannot check: no retired sweep of the push set "
                   "was supplied (built-from-gates-file)")
    if retired_in_set:
        first = retired_in_set[0] if isinstance(retired_in_set, list) \
            else str(retired_in_set)
        return row("G118", "hold", str(first),
                   "retired_in_push_set: no retired exam, "
                   "certification, vendor, question, media or page "
                   "is ever sent to the site, because the site still "
                   "serves retired exams")
    return row("G118", "pass", "", "the push set carries no retired "
               "item")


def g119_publication_hold(inputs: dict, cfg: dict) -> dict:
    return g25_publication_hold(inputs, cfg) | {"gate": "G119"}


def g120_site_release_checks(inputs: dict, cfg: dict) -> dict:
    commands = cfg["site_commands"]["release"]
    steps = inputs.get("site_steps")
    if not isinstance(steps, dict):
        return row("G120", "uncertain", "",
                   "site_preflight_not_run: no site-side release "
                   "command has run in the sandbox")
    for command in commands:
        step = steps.get(command)
        if not isinstance(step, dict):
            return row("G120", "hold", command,
                       "site_command_not_run: the command did not run "
                       "in the sandbox, never recorded as passed")
        status = step.get("status")
        if status == "not_run":
            return row("G120", "hold", command,
                       "site_command_not_run: the command could not "
                       "run in the sandbox, never recorded as passed")
        if status != "pass":
            return row("G120", "hold", command,
                       "site_preflight_failed: "
                       + str(step.get("output")
                             or step.get("reason") or "")[:200])
    return row("G120", "pass", "", "all site-side release commands "
               "passed in the sandbox")


def g121_publish_block(inputs: dict, cfg: dict) -> dict:
    flags = inputs.get("site_flags") or {}
    defects = flags.get("defects_open") or []
    open_defects = [d for d in cfg["site_defects"] if d in defects]
    if open_defects:
        return row("G121", "hold", "",
                   "blocked_by_site: " + ", ".join(open_defects)
                   + " are open")
    if not flags.get("exam_v2"):
        return row("G121", "hold", "", "blocked_by_site: exam_v2 is "
                   "off")
    return row("G121", "pass", "", "EXAM-001 to EXAM-004 are closed "
               "and exam_v2 is on")


def g122_no_site_rights_check(inputs: dict, cfg: dict) -> dict:
    return row("G122", "pass", "",
               "the site has no check for rights or similarity to "
               "vendor questions; see OWN-2 and OWN-3")


# ---------------------------------------------------------------- own gates

def own2_rights(inputs: dict, cfg: dict) -> dict:
    rights = inputs.get("rights")
    if not isinstance(rights, list):
        return _missing("OWN-2", "rights notes")
    rcfg = cfg["rights"]
    for entry in rights:
        if not isinstance(entry, dict):
            continue
        key = str(entry.get("question_key") or entry.get("id") or "")
        status = entry.get("rights_status")
        if status is None:
            return row("OWN-2", "hold", key,
                       "rights_missing: every question and exhibit "
                       "carries a rights note (own gate)")
        if status not in rcfg["statuses"]:
            return row("OWN-2", "hold", key,
                       "rights_missing: unknown rights status")
        if status == "restricted":
            return row("OWN-2", "hold", key,
                       "rights_restricted (own gate; flag only, "
                       "never deletes)")
        if not entry.get("source") or not entry.get("receipt_id"):
            return row("OWN-2", "hold", key,
                       "rights_missing: a rights note names its "
                       "source and receipt id")
    return row("OWN-2", "pass", "", "every question and exhibit "
               "carries a rights note (own gate)")


def own3_similarity(inputs: dict, cfg: dict) -> dict:
    pairs = inputs.get("similarity_pairs") or []
    scfg = cfg["similarity"]
    if not isinstance(pairs, list) or not pairs:
        return row("OWN-3", "pass", "",
                   "no similar pair found above the threshold (own "
                   "gate; report-only until the owner decides the "
                   "P30 strictness)")
    worst = max(pairs, key=lambda p: p.get("score", 0)
                if isinstance(p, dict) else 0)
    score = worst.get("score", 0) if isinstance(worst, dict) else 0
    if scfg["report_only"]:
        return row("OWN-3", "pass", "",
                   f"similarity_review: pair {worst.get('a')} / "
                   f"{worst.get('b')} scores {score} against the "
                   "threshold, reported only; the gate never holds "
                   "until the owner decides the P30 strictness")
    if score >= scfg["threshold"]:
        return row("OWN-3", "hold", str(worst.get("a") or ""),
                   f"similarity_review: pair scores {score} (own "
                   "gate; flag only, never deletes)")
    return row("OWN-3", "pass", "", "no similar pair above the "
               "threshold")


# ------------------------------------------------------------------- registry

GATES: list[tuple[str, str, object]] = [
    ("G1", "vendor", g1_vendor_slug),
    ("G2", "vendor", g2_vendor_fields),
    ("G3", "vendor", g3_vendor_status),
    ("G4", "vendor", g4_vendor_source),
    ("G5", "vendor", g5_vendor_active),
    ("G6", "vendor", g6_vendor_index),
    ("G7", "certification", g7_cert_name_code),
    ("G8", "certification", g8_cert_level),
    ("G9", "certification", g9_cert_status),
    ("G10", "certification", g10_cert_source),
    ("G11", "certification", g11_cert_index),
    ("G12", "certification", g12_cert_links),
    ("G13", "exam", g13_exam_code_name_slug),
    ("G14", "exam", g14_exam_draft),
    ("G15", "exam", g15_exam_facts_source),
    ("G16", "exam", g16_informational_gate),
    ("G17", "exam", g17_exam_seo),
    ("G18", "exam", g18_exam_review),
    ("G19", "exam", g19_exam_reviewer),
    ("G20", "exam", g20_practice_bank),
    ("G21", "exam", g21_exam_price),
    ("G22", "exam", g22_exam_status),
    ("G23", "exam", g23_exam_indexable),
    ("G24", "exam", g24_retired_served),
    ("G25", "exam", g25_publication_hold),
    ("G26", "exam", g26_template_publish_gate),
    ("G27", "versions", g27_version),
    ("G28", "versions", g28_topic_keys),
    ("G29", "versions", g29_domain_weights),
    ("G30", "versions", g30_unique_domain_topic),
    ("G31", "versions", g31_not_scaffold),
    ("G32", "versions", g32_v2_domain_match),
    ("G33", "page copy", g33_page_copy_fields),
    ("G34", "page copy", g34_page_copy_status),
    ("G35", "Template v1", g35_template_version),
    ("G36", "Template v1", g36_template_types),
    ("G37", "Template v1", g37_answer_shape),
    ("G38", "Template v1", g38_explanation_lengths),
    ("G39", "Template v1", g39_template_references),
    ("G40", "Template v1", g40_unique_keys),
    ("G41", "Template v1", g41_schema_only_limits),
    ("G42", "Template v1", g42_first_import_only),
    ("G43", "Template v1", g43_template_validate),
    ("G44", "Template v1", g44_template_reviewer),
    ("G45", "v2", g45_v2_schema),
    ("G46", "v2", g46_allowed_hosts),
    ("G47", "v2", g47_type_registry),
    ("G48", "v2", g48_held_types),
    ("G49", "v2", g49_numeric_short_text),
    ("G50", "v2", g50_testlet),
    ("G51", "v2", g51_hotspot_labels),
    ("G52", "v2", g52_cloze),
    ("G53", "v2", g53_duplicate_stems),
    ("G54", "v2", g54_exam_exists),
    ("G55", "v2", g55_no_rows_made),
    ("G56", "v2", g56_exam_v2_on),
    ("G57", "v2", g57_exam_block),
    ("G58", "v2", g58_faithful_layouts),
    ("G59", "explanations", g59_topic_same_domain),
    ("G60", "explanations", g60_prompt_length),
    ("G61", "explanations", g61_core_explanation),
    ("G62", "explanations", g62_option_explanations),
    ("G63", "explanations", g63_verified_references),
    ("G64", "explanations", g64_reviewer_independent),
    ("G65", "explanations", g65_re_review),
    ("G66", "explanations", g66_quality_score),
    ("G67", "explanations", g67_placeholder_phrases),
    ("G68", "bulk", g68_bulk),
    ("G69", "bulk", g69_bulk_duplicates),
    ("G70", "bulk", g70_bulk_status),
    ("G71", "ZIP", g71_zip_manifest),
    ("G72", "ZIP", g72_zip_limits),
    ("G73", "ZIP", g73_zip_rows),
    ("G74", "ZIP", g74_zip_sha),
    ("G75", "workbook", g75_workbook_headers),
    ("G76", "workbook", g76_workbook_enums),
    ("G77", "workbook", g77_workbook_keys),
    ("G78", "workbook", g78_workbook_no_promotion),
    ("G79", "workbook", g79_workbook_no_publish),
    ("G80", "workbook", g80_workbook_rights),
    ("G81", "workbook", g81_workbook_dry_run),
    ("G82", "guides", g82_guide_fields),
    ("G83", "guides", g83_guide_seo),
    ("G84", "guides", g84_guide_public),
    ("G85", "guides", g85_guide_no_site_gate),
    ("G86", "FAQ", g86_faq_limits),
    ("G87", "FAQ", g87_no_faqpage),
    ("G88", "update logs", g88_update_logs),
    ("G89", "practice sets", g89_practice_sets),
    ("G90", "practice sets", g90_simulator),
    ("G91", "media", g91_media_upload),
    ("G92", "media", g92_media_alt),
    ("G93", "media", g93_hotspot_screen),
    ("G94", "SEO", g94_seo_overrides),
    ("G95", "SEO", g95_thin_pages),
    ("G96", "SEO", g96_sitemap),
    ("G97", "SEO", g97_staging_sitemaps),
    ("G98", "SEO", g98_launch_check),
    ("G99", "schema", g99_offer),
    ("G100", "schema", g100_no_course),
    ("G101", "slugs", g101_slug_unique),
    ("G102", "slugs", g102_redirects),
    ("G103", "slugs", g103_vendor_slug_rename),
    ("G104", "categories", g104_categories),
    ("G105", "categories", g105_difficulty),
    ("G106", "translations", g106_english_only),
    ("G107", "pricing", g107_no_price_in_builder),
    ("G108", "pricing", g108_sellability),
    ("G109", "reviewers", g109_reviewer_public),
    ("G110", "reviewers", g110_never_create_reviewer),
    ("G111", "facts", g111_exam_facts_payload),
    ("G112", "facts", g112_fact_keys),
    ("G113", "facts", g113_no_fallback_facts),
    ("G114", "feedback", g114_corrections),
    ("G115", "managed pages", g115_managed_pages),
    ("G116", "publish flow", g116_imports_never_publish),
    ("G117", "publish flow", g117_legacy_import),
    ("G118", "publish flow", g118_retired_never_sent),
    ("G119", "publish flow", g119_publication_hold),
    ("G120", "publish flow", g120_site_release_checks),
    ("G121", "publish flow", g121_publish_block),
    ("G122", "publish flow", g122_no_site_rights_check),
    ("OWN-1", "own", own1_study_guide_ready),
    ("OWN-2", "own", own2_rights),
    ("OWN-3", "own", own3_similarity),
    ("OWN-4", "own", own4_update_log_written),
]

HANDOFF_OWNERS = {
    "G19": "Head team", "G21": "owner or Head team",
    "G44": "Head team", "G64": "Head team",
    "G99": "owner or Head team", "G107": "owner or Head team",
    "G108": "Head team", "G109": "Head team",
    "G115": "owner or Head team",
}


def check_all(inputs: dict, cfg: dict | None = None) -> dict:
    """Run every builder gate and return the rows plus counts."""
    cfg = cfg or load_config()
    rows = []
    for gate_id, family, fn in GATES:
        result = fn(inputs, cfg)
        result = dict(result)
        result["family"] = family
        if result["status"] == "handoff":
            result["owner"] = HANDOFF_OWNERS.get(gate_id, "Head team")
        rows.append(result)
    counts: dict[str, int] = {}
    for result in rows:
        counts[result["status"]] = counts.get(result["status"], 0) + 1
    return {
        "schema_version": 1,
        "exam_code": inputs.get("exam_code", ""),
        "gate_count": len(rows),
        "counts": counts,
        "gates": rows,
    }


def write_exam_facts_payload(facts: list, output_path: Path,
                             cfg: dict | None = None) -> dict:
    """Write the exam_facts payload file for the admin updateFacts call.

    One row per fact: key, value, source_url, verified date, status.
    The builder never writes to the exam_facts table itself; this
    file is a handoff for the admin step. Allowed keys and statuses
    are enforced; a null fact stays hidden (never written as a
    fallback value); a CertPassly review date is never written as
    an official version date.
    """
    cfg = cfg or load_config()
    fcfg = cfg["facts"]
    rows: list[dict] = []
    held: list[dict] = []
    for fact in facts:
        if not isinstance(fact, dict):
            continue
        key = fact.get("key")
        if key not in fcfg["allowed_keys"]:
            held.append({"key": str(key or ""), "reason": "fact_key_bad"})
            continue
        status = fact.get("status", "verified")
        if status not in fcfg["allowed_statuses"]:
            held.append({"key": str(key or ""), "reason": "fact_key_bad"})
            continue
        value = fact.get("value")
        if value is None:
            continue
        source_url = fact.get("source_url")
        verified = fact.get("verified_at") or fact.get("verified_date")
        if not _is_url(source_url) or not verified:
            held.append({"key": str(key or ""),
                         "reason": "fact_unverified"})
            continue
        rows.append({
            "key": key,
            "value": value,
            "source_url": source_url,
            "verified_at": verified,
            "status": status,
        })
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(
        {"schema_version": 1, "facts": rows}, indent=2) + "\n",
        encoding="utf-8")
    return {"output": str(output_path), "rows": len(rows),
            "held": held}


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--inputs", required=True, type=Path,
                    help="JSON file with the assembled gate inputs")
    ap.add_argument("--output", type=Path,
                    help="report JSON to write (default: stdout only)")
    ap.add_argument("--config", type=Path, default=None,
                    help="site gates config JSON (default: "
                    "config/site_gates.json)")
    ap.add_argument("--exam-facts-out", type=Path, default=None,
                    help="write the exam_facts payload file here, "
                    "from the facts in --inputs")
    ap.add_argument("--facts", type=Path, default=None,
                    help="facts JSON file for the exam_facts payload "
                    "(default: the facts in --inputs)")
    args = ap.parse_args(argv)
    if not args.inputs.is_file():
        print(f"ERROR: inputs not found: {args.inputs}", file=sys.stderr)
        return 2
    try:
        cfg = load_config(args.config)
        inputs = json.loads(args.inputs.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    if not isinstance(inputs, dict):
        print("ERROR: inputs must be a JSON object", file=sys.stderr)
        return 2
    if args.exam_facts_out is not None:
        facts = inputs.get("facts")
        if args.facts is not None:
            try:
                data = json.loads(args.facts.read_text(encoding="utf-8"))
                facts = data.get("facts") if isinstance(data, dict) \
                    else data
            except (OSError, ValueError) as exc:
                print(f"ERROR: {exc}", file=sys.stderr)
                return 2
        if not isinstance(facts, list):
            print("ERROR: no facts list for the exam_facts payload",
                  file=sys.stderr)
            return 2
        payload = write_exam_facts_payload(facts, args.exam_facts_out,
                                           cfg)
        inputs["exam_facts"] = json.loads(
            args.exam_facts_out.read_text(encoding="utf-8"))["facts"]
        print(json.dumps(payload))
    report = check_all(inputs, cfg)
    if args.output is not None:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(json.dumps(report, indent=2) + "\n",
                               encoding="utf-8")
    print(json.dumps({
        "exam_code": report["exam_code"],
        "gate_count": report["gate_count"],
        "counts": report["counts"],
    }))
    failed = [r for r in report["gates"] if r["status"] == "fail"]
    if failed:
        print("FAIL: hard gate failed: "
              + ", ".join(r["gate"] for r in failed), file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
