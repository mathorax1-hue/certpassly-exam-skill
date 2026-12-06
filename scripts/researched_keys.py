#!/usr/bin/env python3
"""Load accepted researched answer keys. Never invent a key.

A researched key is an answer settled by research against official vendor
documentation (source URL + quoted line + confidence), accepted by the
reviewer, and marked "researched, not owner-confirmed". It is stored in a
private overlay file (raw-exam, never in the public skill repo and never
written into an exam file), and the pipeline reads it so a held item whose
rows are built but whose pixel key is not certain can export on the
researched key. The fidelity gate still checks coverage and confidence;
this only settles the key. Items the owner must decide (needs owner) are
not in the file and stay held.

ORDER-009 Phase A item 7: plain http on an official host is never
researched_official. HTTPS only. ORDER-009 Research item 5: a key is
researched_official only when a saved official receipt supports it.
Without a supporting receipt the key stays researched_unverified.
"""
from __future__ import annotations

import json
import os
from pathlib import Path

STATUS = "researched, not owner-confirmed"

# Official vendor hosts, by vendor name (lowercased, from the catalog
# row). A researched source is official only when its host is exactly one
# of the exam vendor's official hosts. ORDER-008 addendum item 1: for
# Microsoft only learn.microsoft.com and azure.microsoft.com count. A
# suffix match would call notmicrosoft.com and evilazure.com official,
# and would accept techcommunity.microsoft.com and portal.azure.com,
# which are not official documentation hosts. A vendor not listed here,
# or a host that is not an exact official host, is
# researched_unverified, never owner_key and never guessed official.
# The hosts live in config/official_vendor_hosts.json, not in code:
# a vendor's official hosts are config data, and a hard-coded vendor
# name in code is a vendor-specific path. This map is loaded from that
# config at import; a missing or unreadable config fails closed to an
# empty map, so no vendor is official.
def _load_official_vendor_hosts():
    path = Path(__file__).resolve().parent.parent / "config" / "official_vendor_hosts.json"
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    hosts = data.get("hosts") if isinstance(data, dict) else None
    if not isinstance(hosts, dict):
        return {}
    out = {}
    for vendor, names in hosts.items():
        if not isinstance(vendor, str) or not vendor.strip():
            continue
        if isinstance(names, list):
            out[vendor.strip().lower()] = tuple(
                str(n) for n in names if isinstance(n, str))
    return out


OFFICIAL_VENDOR_HOSTS = _load_official_vendor_hosts()


def _host(url):
    """Lowercased host of a URL, or '' when it has none."""
    from urllib.parse import urlparse
    try:
        return (urlparse(str(url or "")).hostname or "").lower()
    except ValueError:
        return ""


def _scheme(url):
    """Lowercased scheme of a URL, or '' when it has none."""
    from urllib.parse import urlparse
    try:
        return (urlparse(str(url or "")).scheme or "").lower()
    except ValueError:
        return ""


def researched_status(sources, vendor):
    """Site answer.status for an applied researched key.

    'researched_official' only when every source URL is HTTPS and its
    host is an official vendor host for the exam vendor. ORDER-009
    Phase A item 7: plain http on an official host is never
    researched_official, and a URL with no scheme is not either.
    Anything else (unknown vendor, a host outside the vendor families,
    no sources) is 'researched_unverified'. Never owner_key for an
    overlay row.
    """
    vendor = str(vendor or "").strip().lower()
    suffixes = OFFICIAL_VENDOR_HOSTS.get(vendor)
    if not suffixes:
        return "researched_unverified"
    srcs = sources or []
    if not isinstance(srcs, list) or not srcs:
        return "researched_unverified"
    for s in srcs:
        if not isinstance(s, dict):
            return "researched_unverified"
        # ORDER-009 Phase A item 7: HTTPS only. A plain http URL on an
        # official host is researched_unverified, never official.
        if _scheme(s.get("url")) != "https":
            return "researched_unverified"
        host = _host(s.get("url"))
        # 0.2.44 (p020): exact host match only. A suffix match has no
        # leading dot, so notmicrosoft.com and evilazure.com would be
        # called official. Only the listed hosts count.
        if not host or host not in suffixes:
            return "researched_unverified"
    return "researched_official"


def _normalize_quote(quote):
    """Normalized quote form, or None when the skill module is missing.

    ORDER-012 item 3 (p039): the quote key is the shared normal
    form from capture_official_source.normalize_quote (re-exported
    by verify_saved_receipts): whitespace-collapsed and lowercased,
    so a source quote differing from the receipt quote only in case
    or spacing links to the same receipt. The normalizer is used
    here, not copied, so the export path cannot drift from the
    answer_research comparison. None means the module cannot be
    loaded, and the caller fails closed; this function never raises.
    """
    try:
        import verify_saved_receipts as _vsr
    except ImportError:
        return None
    norm = getattr(_vsr, "normalize_quote", None)
    if norm is None:
        return None
    try:
        return norm(quote)
    except Exception:
        return None


def _verified_receipt_keys(receipts_dir, vendor):
    """{(source_url, quote): receipt name} for saved receipts that pass.

    The check is done by verify_saved_receipts.verify_receipts, which
    is reused here, not copied: a receipt passes only when the saved
    bytes hash matches, the sha256 matches, the host is official, and
    the quote occurs in the saved text. This helper only links a
    passing receipt to the source URL and quote it was saved for.
    The quote in the key is the shared normal form (ORDER-012 item 3,
    p039), so a source quote differing only in case or spacing still
    links. Anything missing, unreadable, or failing returns no keys, so the
    caller fails closed to researched_unverified.
    """
    vendor = str(vendor or "").strip().lower()
    hosts = OFFICIAL_VENDOR_HOSTS.get(vendor)
    if not hosts or not receipts_dir:
        return {}
    folder = Path(receipts_dir)
    if not folder.is_dir():
        return {}
    try:
        import verify_saved_receipts as _vsr
    except ImportError:
        return {}
    if getattr(_vsr, "normalize_quote", None) is None:
        return {}
    try:
        report = _vsr.verify_receipts(folder, list(hosts))
    except Exception:
        return {}
    ok_names = {e.get("receipt") for e in (report.get("entries") or [])}
    out = {}
    for path in sorted(folder.glob("*.source.json")):
        if path.name not in ok_names:
            continue
        try:
            record = json.loads(path.read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(record, dict):
            continue
        url = record.get("source_url")
        quote = record.get("quote")
        if isinstance(url, str) and isinstance(quote, str) and url and quote.strip():
            out[(url, _normalize_quote(quote))] = path.name
    return out


def receipt_supports_source(source, receipts_dir, vendor, verified=None):
    """True only when a saved official receipt supports this source.

    A receipt supports a source when the source URL is HTTPS on an
    exact official host and a receipt in receipts_dir passes the
    verify_saved_receipts check for that exact URL and quote. The
    quote must be the receipt quote, not a different line; a quote
    differing only in case or spacing still counts (ORDER-012 item 3,
    p039). When verified is given it is a precomputed
    _verified_receipt_keys result, so one folder scan covers every
    source of a row.
    """
    if not isinstance(source, dict):
        return False
    url = source.get("url")
    quote = source.get("quote")
    if not url or not quote or not str(quote).strip():
        return False
    if researched_status([source], vendor) != "researched_official":
        return False
    if verified is None:
        verified = _verified_receipt_keys(receipts_dir, vendor)
    norm_quote = _normalize_quote(quote)
    if norm_quote is None:
        return False
    return (str(url), norm_quote) in verified


def researched_status_with_receipt(sources, vendor, receipts_dir):
    """Site answer.status for an applied researched key, receipt gated.

    ORDER-009 Research item 5: researched_official only when the URL
    check passes (HTTPS, exact official host) AND every source has a
    supporting saved receipt. With no receipts dir, no receipt, a
    receipt whose quote does not occur in the saved text, or a receipt
    from a non-official host, the answer stays
    researched_unverified. This function never looks up or guesses an
    answer; it only grades the sources the row already names.
    """
    if researched_status(sources, vendor) != "researched_official":
        return "researched_unverified"
    if not isinstance(sources, list) or not sources:
        return "researched_unverified"
    verified = _verified_receipt_keys(receipts_dir, vendor)
    for s in sources:
        if not receipt_supports_source(s, receipts_dir, vendor, verified=verified):
            return "researched_unverified"
    return "researched_official"


def flag_entries(rows, vendor, receipts_dir=None):
    """Ready-flag entries for researched-key rows (t436u).

    A row whose sources are not all HTTPS official vendor hosts,
    or which has no supporting saved receipt when receipts_dir
    is given, ships flagged researched_unverified, with the
    audit reason text and a C4 fallback confidence of 50 (the
    key is verified by official docs, only the receipt backing
    is missing). A researched_official row carries no flag.
    Rows that are not complete are skipped, never guessed.
    Returns a list of sidecar-shaped entries, one per flagged
    row. The grading itself is unchanged: researched_status
    and researched_status_with_receipt own it.
    """
    out = []
    for row in rows or []:
        if not isinstance(row, dict):
            continue
        if not is_complete(row):
            continue
        key = str(row.get("question_key") or "").strip()
        if not key:
            continue
        if receipts_dir is not None:
            status = researched_status_with_receipt(
                row.get("sources") or [], vendor, receipts_dir)
        else:
            status = researched_status(row.get("sources") or [],
                                       vendor)
        if status != "researched_unverified":
            continue
        out.append({
            "question_key": key,
            "flags": ["researched_unverified"],
            "flag_reason": ("The researched key is not verified "
                            "against official vendor sources. The "
                            "item ships with the researched key, the "
                            "citation, and reviewer_needed true."),
            "confidence_pct": 50,
            "confidence_source": "fallback",
            "reviewer_needed": True,
            "answer_status": "researched_unverified",
        })
    return out


def _load(path):
    if not path or not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def find_researched_keys_path(root, exam, explicit=None):
    candidates = []
    if explicit:
        candidates.append(explicit)
    if root:
        candidates.extend([
            os.path.join(root, "exams", exam or "", "review", "researched-keys.json"),
            os.path.join(root, "review", "researched-keys.json"),
            # The overlay lives under docs/ in raw-exam (pushes to
            # raw-exam may only add files under docs/; it never lives
            # under exams/ and never in the public skill repo).
            os.path.join(root, "docs", "musi", "researched-keys", (exam or "") + ".json"),
        ])
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


# ORDER-014B item 6 (p046): the types a researched key can settle, with
# the key shape each one takes. Derived from the export applier
# (build_technical_export.py) and the vendored per-type files: a row type
# is accepted only when the export can carry its key. yes_no_matrix keys
# are yes/no values, one per visual row (p009). The letter types take
# option letters through answer_raw (build_answer_key letter_indexes):
# exactly one letter for single_choice, true_false and image_based_choice
# (their type files require answer_key minItems 1 maxItems 1), at least
# two letters for multiple_select (its type file requires minItems 2).
# Every other type is skipped: single_choice_matrix and
# multi_select_matrix need a dict keyed by row ids, and hotspot,
# drag_drop, ordering, matching, categorization, dropdown, cloze, text,
# numeric, scenario and case-study types take region ids, pairs, dicts
# or text, which a flat list of values cannot express.
LETTER_TYPES = ("single_choice", "true_false", "image_based_choice")
MULTI_LETTER_TYPES = ("multiple_select",)


def _is_option_letter(value):
    """True when value is one option letter (a to h)."""
    text = str(value or "").strip()
    return len(text) == 1 and text.lower() in "abcdefgh"


def _key_values_ok(key, typ):
    """True when the key values fit the row type. Per type: yes/no
    values for yes_no_matrix, one option letter for the single-answer
    letter types, at least two option letters for multiple_select."""
    if typ == "yes_no_matrix":
        return all(str(v or "").strip().lower() in ("yes", "no") for v in key)
    if typ in LETTER_TYPES:
        return len(key) == 1 and _is_option_letter(key[0])
    if typ in MULTI_LETTER_TYPES:
        return len(key) >= 2 and all(_is_option_letter(v) for v in key)
    return False


def is_complete(row) -> bool:
    """A researched key is used only when it is accepted, has a key, a
    type, and its official sources (URL + quote). The key values must
    fit the type (yes/no for yes_no_matrix, option letters for the
    letter types). Anything else is skipped, never guessed."""
    if not isinstance(row, dict):
        return False
    if str(row.get("status") or "") != STATUS:
        return False
    if not str(row.get("question_key") or "").strip():
        return False
    key = row.get("key")
    if not isinstance(key, list) or not key:
        return False
    if not _key_values_ok(key, str(row.get("type") or "")):
        return False
    sources = row.get("sources") or []
    if not isinstance(sources, list) or not sources:
        return False
    for s in sources:
        if not isinstance(s, dict):
            return False
        if not str(s.get("url") or "").strip():
            return False
        if not str(s.get("quote") or "").strip():
            return False
    return True


def _norm_key(key, exam):
    """The split key ("q060"). The overlay may write the long form
    ("AZ-900-q060"); strip the exam prefix so both match."""
    k = str(key or "").strip()
    prefix = (exam or "").strip() + "-"
    if prefix and k.startswith(prefix):
        k = k[len(prefix):]
    return k


def load_researched_keys(root, exam, explicit=None, receipts_dir=None,
                         vendor=None) -> dict:
    """Return {question_key: record} for complete, accepted records only.
    Keys are the split keys ("q060"), matching the owner-corrections
    convention. When receipts_dir and vendor are given, each record
    also carries site_status from researched_status_with_receipt and
    _receipt_supported (True only when a saved official receipt
    supports every source). Without receipts_dir the loader does not
    grade receipts, and site_status is not set; callers that decide
    the site status must pass receipts_dir and vendor, or use
    researched_status_with_receipt, so a key with no supporting
    receipt is never applied as researched_official."""
    path = find_researched_keys_path(root, exam, explicit)
    data = _load(path) if path else None
    out = {}
    if not isinstance(data, dict):
        return out
    rows = data.get("keys") or data.get("items") or []
    if not isinstance(rows, list):
        return out
    grade_receipts = receipts_dir is not None
    verified = _verified_receipt_keys(receipts_dir, vendor) if grade_receipts else {}
    for row in rows:
        if not isinstance(row, dict):
            continue
        if not is_complete(row):
            continue
        rec = dict(row)
        rec["_source_path"] = path
        if grade_receipts:
            rec["_receipt_supported"] = all(
                receipt_supports_source(s, receipts_dir, vendor, verified=verified)
                for s in (row.get("sources") or []))
            rec["site_status"] = (
                "researched_official" if rec["_receipt_supported"]
                else "researched_unverified")
        out[_norm_key(row.get("question_key"), exam)] = rec
    return out
