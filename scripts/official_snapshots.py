#!/usr/bin/env python3
"""Offline ingestion of externally collected official-source snapshots.

  python scripts/official_snapshots.py ingest --snapshot-manifest MANIFEST --output PRIVATE_NEW_DIR
  python scripts/official_snapshots.py verify --store PRIVATE_DIR

This module performs no network requests. Live capture remains in content_pack.py
with its unchanged DNS, public-IP and TLS checks. A local hash proves integrity,
not independent authenticity; external collector provenance is retained.
Exit codes: 0 verified; 2 rejected.
"""
from __future__ import annotations

import argparse
from datetime import datetime, timedelta, timezone
from decimal import Decimal
import json
from pathlib import Path
from urllib.parse import urlsplit
import re
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from automation_common import load, new_dir, now, objhash, policy_reason, safe_code, sha, write
import content_pack
from capture_official_source import normalized_text

FIELDS = {"exam_code", "vendor", "official_title", "official_code", "url", "final_url",
          "path", "sha256", "content_type", "captured_at", "collector"}
ISO = re.compile(r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}:\d{2}(?:\.\d{1,6})?(?:Z|[+-]\d{2}:\d{2})$")
DOMAIN = re.compile(
    r"^(?:#{1,6}\s*|[-*]\s+)?(?:\*\*)?(?:Domain\s+\d+\s*[:.-]\s*)?"
    r"(?P<name>[^\n#|]{2,140}?)(?:\*\*)?\s*"
    r"(?::|\(|–|—|-)\s*(?P<lo>\d{1,3}(?:\.\d+)?)\s*%?"
    r"(?:\s*[-–—]\s*(?P<hi>\d{1,3}(?:\.\d+)?)\s*)?%\)?(?:\*\*)?\s*$", re.I)
START_SECTION = re.compile(r"^(?:exam outline|exam domains|skills measured|content outline|domains|syllabus|exam content|content domains)\s*:?$", re.I)
END_SECTION = re.compile(r"^(?:recommended training.*|recommended resources.*|salesforce certification candidate code.*|maintaining your.*|preparation resources.*|study resources.*|additional resources.*)$", re.I)


class RetiredExam(ValueError):
    """An official snapshot explicitly establishes that an exam is retired."""


def require(ok, message):
    if not ok:
        raise ValueError(message)


def words(s):
    return " ".join(re.findall(r"[a-z0-9]+", str(s).casefold()))


def contains_identity(text, identity):
    # Preserve version punctuation so 7.6 cannot match 7.7.
    identity = " ".join(str(identity).split())
    if not identity:
        return False
    pattern = re.escape(identity).replace(r"\ ", r"\s+")
    return re.search(r"(?<![A-Za-z0-9])" + pattern + r"(?![A-Za-z0-9]|\.\d)", text, re.I) is not None


def timestamp(value, max_age_days=90, current=None):
    require(isinstance(value, str) and ISO.fullmatch(value), "capture timestamp must be ISO-8601 with timezone")
    try:
        t = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as e:
        raise ValueError("invalid capture timestamp") from e
    current = current or datetime.now(timezone.utc)
    require(t <= current + timedelta(minutes=5), "capture timestamp is in the future")
    require(current - t <= timedelta(days=max_age_days), "capture timestamp is stale")
    return t


def number(s):
    d = Decimal(s)
    return int(d) if d == d.to_integral_value() else float(d)


def parse_domains(text):
    lines = text.splitlines()
    starts = [i for i, l in enumerate(lines) if START_SECTION.fullmatch(l.strip().lstrip("#").strip())]
    if starts:
        lines = lines[starts[-1] + 1:]
    domains = []
    current = None
    for raw in lines:
        line = raw.strip()
        bare = line.lstrip("#").strip()
        if (starts or domains) and END_SECTION.fullmatch(bare):
            break
        if starts and not domains:
            intro = re.fullmatch(r".*\bareas below\.\s+([^.!?]+:\s*\d+(?:\.\d+)?%)", line, re.I)
            if intro:
                line = intro.group(1)
        section = starts and re.fullmatch(
            r"Section \d+:\s+(?P<name>[^#|:]{2,140}?)\s+(?P<lo>\d{1,3}(?:\.\d+)?)%", line)
        m = section or DOMAIN.fullmatch(line)
        if m:
            name = m.group("name").strip().strip("*").strip()
            if re.search(r"(?i)passing score|pass score|passing percent|registration|fee", name):
                continue
            lo = number(m.group("lo"))
            upper = m.groupdict().get("hi")
            hi = number(upper) if upper is not None else lo
            require(0 <= lo <= hi <= 100, "invalid domain weight")
            current = {"id": f"domain-{len(domains) + 1}", "name": name,
                       "weight": lo if upper is None else None,
                       "weight_min": lo, "weight_max": hi,
                       "quote": line.lstrip("#").strip(), "objectives": []}
            domains.append(current)
            continue
        if current is not None and line:
            if line.startswith("#"):
                # A new unrelated section ends the syllabus.
                if re.match(r"^#{1,2}\s", line):
                    break
            objective = re.sub(r"^(?:[-*]|\d+(?:\.\d+)*[.)]?)\s+", "", line).strip()
            if objective:
                if len(current["objectives"]) >= 40:
                    from vendor_syllabus import ObjectiveLimitError
                    raise ObjectiveLimitError("syllabus objective limit exceeded")
                current["objectives"].append(objective)
    require(domains, "no syllabus domains found")
    names = [words(d["name"]) for d in domains]
    require(len(names) == len(set(names)), "duplicate syllabus domains")
    content_pack.domains({"domains": domains})
    return domains


def text_of(blob, mime):
    if mime == "application/pdf":
        from capture_official_source import extract_pdf_text
        require(blob.startswith(b"%PDF-"), "invalid PDF snapshot")
        return extract_pdf_text(blob)
    try:
        text = blob.decode("utf-8-sig")
    except UnicodeDecodeError as e:
        raise ValueError("snapshot is not UTF-8") from e
    if mime == "text/html":
        from html import unescape
        text = re.sub(r"(?is)<(script|style|head|template|svg|noscript)\b[^>]*>.*?</\1\s*>", " ", text)
        text = re.sub(r"(?i)</?(?:p|div|br|li|h[1-6]|tr|section|article|ul|ol|table)\b[^>]*>", "\n", text)
        text = unescape(re.sub(r"<[^>]+>", " ", text))
    return text


def relative_file(root, name):
    require(isinstance(name, str) and name and "\\" not in name, "invalid snapshot path")
    p = Path(name)
    require(not p.is_absolute() and ".." not in p.parts, "unsafe snapshot path")
    root = Path(root)
    cur = root
    for part in p.parts:
        cur = cur / part
        require(not cur.is_symlink(), "snapshot symlink rejected")
    require(root.resolve() in cur.resolve().parents, "snapshot path escapes manifest directory")
    return cur


def validate_entry(entry, root, max_age_days=90, current=None):
    require(isinstance(entry, dict) and set(entry) == FIELDS, "snapshot entry fields differ from schema")
    code = safe_code(entry["exam_code"])
    for k in FIELDS:
        require(isinstance(entry[k], str) and entry[k].strip(), "snapshot field missing: " + k)
    reason = policy_reason(code, entry["official_code"], entry["official_title"])
    require(not reason, reason or "policy hold")
    content_pack.official(entry["url"], entry["vendor"])
    content_pack.official(entry["final_url"], entry["vendor"])
    import vendor_syllabus
    vendor_syllabus.validate_snapshot_scope(entry)
    captured_at = timestamp(entry["captured_at"], max_age_days, current)
    require(entry["content_type"] in content_pack.TYPES, "unsupported snapshot content type")
    require(re.fullmatch(r"[a-f0-9]{64}", entry["sha256"]), "invalid snapshot SHA-256")
    blob = content_pack.read(relative_file(root, entry["path"]))
    require(sha(blob) == entry["sha256"], "snapshot hash mismatch")
    text = text_of(blob, entry["content_type"])
    normalized = normalized_text(blob, entry["content_type"])
    structured = vendor_syllabus.structured_quotes(blob, entry["content_type"])
    require(normalized.strip() or structured, "empty snapshot")
    title_found = contains_identity(normalized, entry["official_title"])
    if not title_found:
        title_found = any(contains_identity(v, entry["official_title"]) for v in structured)
    require(title_found, "official exam title not found in snapshot")
    qualified = None
    microsoft_guide = entry["vendor"] == "microsoft" and any(
        "/certifications/resources/study-guides/" in urlsplit(entry[k]).path.casefold()
        for k in ("url", "final_url"))
    require(not microsoft_guide or entry["content_type"] == "text/html",
            "Microsoft study guide requires complete HTML")
    bound_doc = None
    profile = vendor_syllabus.bound_html_profile(entry["vendor"])
    if profile and any(urlsplit(u).hostname == profile["host"] for u in (entry["url"], entry["final_url"])):
        require(entry["content_type"] == "text/html", "bound syllabus requires HTML")
        # Exact reviewed local original variants retain the issuer's canonical
        # code/title/URL tuple. Never derive a binding by stripping a suffix.
        bound_code = profile.get("original_aliases", {}).get(code, code)
        require(bound_code == entry["official_code"], "bound syllabus code mismatch")
        bound_doc = vendor_syllabus.bound_html_scope(vendor_syllabus.document(blob, entry["content_type"]), entry["vendor"], entry["official_title"], entry["official_code"], current, entry["url"], entry["final_url"])
        qualified = bound_doc["bound_domains"]
    elif entry["content_type"] == "text/html":
        if entry["vendor"] == "microsoft":
            from microsoft_study_guide import parse
            qualified = parse(blob, entry["vendor"], entry["official_title"],
                              entry["official_code"], current, captured_at, required=microsoft_guide)
        if qualified is None:
            doc = vendor_syllabus.document(blob, entry["content_type"])
            numbered = vendor_syllabus.qualified_numbered_html_profile(
                doc, entry["vendor"], entry["official_title"], entry["official_code"])
            if numbered is not None:
                require(entry["url"] == numbered["official_url"] and entry["final_url"] == numbered["official_url"],
                        "qualified numbered outline URL mismatch")
                qualified = vendor_syllabus.qualified_numbered_html_domains(doc, numbered, current)
            else:
                qualified = vendor_syllabus.qualified_html_domains(doc, entry["vendor"])
    if qualified is not None:
        domains = qualified
    elif vendor_syllabus._special_pdf_profile(entry["vendor"], entry["content_type"]):
        domains = vendor_syllabus.snapshot_domains(blob, entry["content_type"], entry["vendor"], entry["official_title"])
    else:
        try:
            domains = parse_domains(text)
        except ValueError as e:
            if str(e) != "no syllabus domains found" and not (
                    str(e) == "domain total" and entry["content_type"] == "text/html"):
                raise
            doc = vendor_syllabus.document(blob, entry["content_type"])
            domains = vendor_syllabus.extract_domains(doc, entry["vendor"], entry["official_title"])
            for d in domains:
                quote = " ".join(d["quote"].split())
                if quote not in normalized and quote not in structured:
                    # Table rendering adds separators; retain an exact visible domain name instead.
                    if d["name"] in normalized:
                        d["quote"] = d["name"]
    for d in domains:
        quote = " ".join(d["quote"].split())
        require(quote in normalized or quote in structured, "domain quote not found in snapshot")
    # Detect an explicit retirement statement for this credential.
    retired = re.search(
        r"(?i)(?:this|the)\s+(?:certification|credential|exam)\s+(?:has been|was|is)\s+retired\b",
        normalized)
    require(not retired, "official source states that the exam is retired")
    doc = bound_doc if bound_doc is not None else vendor_syllabus.document(blob, entry["content_type"])
    status = vendor_syllabus.retirement(doc, entry["official_title"], entry["official_code"], current)
    if status["status"] == "retired":
        raise RetiredExam("official source states that the exam is retired"
                          + (": " + status["retirement_date"] if status["retirement_date"] else ""))
    return blob, text, domains


def ingest(manifest, output, max_age_days=90, expected_manifest_sha256=None, skip_retired=False):
    manifest = Path(manifest)
    require(type(max_age_days) is int and 1 <= max_age_days <= 365, "invalid freshness limit")
    doc = load(manifest)
    mh = sha(manifest.read_bytes())
    if expected_manifest_sha256 is not None:
        require(mh == expected_manifest_sha256, "snapshot manifest pin mismatch")
    require(isinstance(doc, dict) and set(doc) == {"schema", "snapshots"}
            and doc["schema"] == "official-snapshots-v1" and isinstance(doc["snapshots"], list)
            and doc["snapshots"], "invalid snapshot manifest")
    prepared = []
    filtered = []
    seen = set()
    for entry in doc["snapshots"]:
        try:
            blob, text, domains = validate_entry(entry, manifest.parent, max_age_days)
        except ValueError as e:
            if not skip_retired or not isinstance(e, RetiredExam):
                raise
            require(entry["exam_code"] not in seen, "duplicate exam in snapshot manifest")
            seen.add(entry["exam_code"])
            filtered.append({"exam_code": entry["exam_code"], "reason": str(e),
                             "source_sha256": entry["sha256"], "url": entry["final_url"]})
            continue
        require(entry["exam_code"] not in seen, "duplicate exam in snapshot manifest")
        seen.add(entry["exam_code"])
        prepared.append((entry, blob, text, domains))
    out = new_dir(output)
    try:
        exams = {}
        written = set()
        for entry, blob, text, domains in prepared:
            h = entry["sha256"]
            if h not in written:
                write(out / "snapshots" / (h + ".bin"), blob)
                written.add(h)
            source = {"id": "official-" + h[:16], "url": entry["final_url"], "sha256": h,
                      "content_type": entry["content_type"], "captured_at": entry["captured_at"]}
            facts = [{"id": "official-title", "value": entry["official_title"], "unit": None,
                      "quote": entry["official_title"], "source_id": source["id"], "source_url": source["url"]}]
            # Preserve the exact case of the title as it occurs in the source.
            normalized = normalized_text(blob, entry["content_type"])
            title = " ".join(entry["official_title"].split())
            pos = normalized.casefold().find(title.casefold())
            if pos < 0 or normalized[pos:pos + len(title)].casefold() != title.casefold():
                import vendor_syllabus
                candidates = [v for v in vendor_syllabus.structured_quotes(blob, entry["content_type"])
                              if contains_identity(v, title)]
                if not candidates:
                    raise ValueError("official title quote cannot be located")
                facts[0]["quote"] = candidates[0]
            else:
                facts[0]["quote"] = normalized[pos:pos + len(title)]
            for d in domains:
                facts.append({"id": "fact-" + d["id"], "value": d["name"], "unit": None,
                              "quote": " ".join(d["quote"].split()), "source_id": source["id"],
                              "source_url": source["url"]})
            exams[entry["exam_code"]] = {
                "exam_code": entry["exam_code"], "vendor": entry["vendor"],
                "official_title": entry["official_title"], "official_code": entry["official_code"],
                "source": source, "domains": domains, "facts": facts,
                "collector": entry["collector"], "requested_url": entry["url"],
                "capture_mode": "external_snapshot",
                "authenticity": "integrity_and_allowlist_verified; collector provenance retained",
            }
        bundle = {"schema": "official-evidence-v1", "ingested_at": now(),
                  "manifest_sha256": mh, "max_age_days": max_age_days,
                  "phases": [2, 4], "signed": False, "exams": exams}
        if filtered:
            bundle["filtered_retired"] = filtered
        write(out / "evidence.json", bundle)
        return bundle
    except Exception:
        shutil.rmtree(out)
        raise


def verify_store(store, exam=None):
    store = Path(store)
    require(not store.is_symlink(), "evidence store symlink rejected")
    bundle = load(store / "evidence.json")
    require(bundle.get("schema") == "official-evidence-v1" and isinstance(bundle.get("exams"), dict),
            "invalid official evidence store")
    codes = [exam] if exam is not None else list(bundle["exams"])
    for code in codes:
        require(code in bundle["exams"], "official evidence missing for exam")
        e = bundle["exams"][code]
        s = e["source"]
        entry = {"exam_code": e["exam_code"], "vendor": e["vendor"], "official_title": e["official_title"],
                 "official_code": e["official_code"], "url": e["requested_url"], "final_url": s["url"],
                 "path": "snapshots/" + s["sha256"] + ".bin", "sha256": s["sha256"],
                 "content_type": s["content_type"], "captured_at": s["captured_at"],
                 "collector": e["collector"]}
        require(code == e["exam_code"], "official evidence exam mismatch")
        blob, _, domains = validate_entry(entry, store, bundle["max_age_days"])
        require(domains == e["domains"], "stored syllabus differs from snapshot")
        require(s["id"] == "official-" + s["sha256"][:16], "source identifier mismatch")
        normalized = normalized_text(blob, s["content_type"])
        require(e["facts"], "official facts missing")
        for f in e["facts"]:
            quote = " ".join(f["quote"].split()) if isinstance(f.get("quote"), str) else ""
            supported = bool(quote and quote in normalized)
            if not supported and quote and s["content_type"] == "text/html":
                import vendor_syllabus
                supported = quote in vendor_syllabus.structured_quotes(blob, s["content_type"])
            require(f["source_id"] == s["id"] and f["source_url"] == s["url"]
                    and supported, "official fact differs from snapshot")
    return bundle["exams"][exam] if exam is not None else bundle


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="action", required=True)
    i = sub.add_parser("ingest")
    i.add_argument("--snapshot-manifest", required=True)
    i.add_argument("--manifest-sha256")
    i.add_argument("--output", required=True)
    i.add_argument("--max-age-days", type=int, default=90)
    i.add_argument("--skip-retired", action="store_true",
                   help="Record and exclude retired exams while ingesting the remaining verified snapshots")
    v = sub.add_parser("verify")
    v.add_argument("--store", required=True)
    args = ap.parse_args(argv)
    try:
        if args.action == "ingest":
            result = ingest(args.snapshot_manifest, args.output, args.max_age_days, args.manifest_sha256,
                            skip_retired=args.skip_retired)
        else:
            result = verify_store(args.store)
        print(json.dumps({"status": "verified_snapshot_evidence",
                          "exams": {c: len(e["domains"]) for c, e in result["exams"].items()}}))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(json.dumps({"status": "held", "error": type(e).__name__, "reason": str(e)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
