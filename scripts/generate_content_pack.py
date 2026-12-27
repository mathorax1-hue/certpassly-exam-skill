#!/usr/bin/env python3
"""Generate a private draft Content Pack v1 from verified official snapshots.

  python scripts/generate_content_pack.py --store EVIDENCE --exam CODE --output PRIVATE_NEW_DIR

The pack contains public syllabus information only, never private exam questions.
It is always a draft and is never published by this script.
"""
from __future__ import annotations

import argparse
import copy
import json
from pathlib import Path
import re
import shutil
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from automation_common import ROOT, load, new_dir, policy_reason, sha, write
import content_pack
import official_snapshots

DISCLAIMER = ("CertPassly is independent and is not affiliated with or endorsed by these vendors; "
              "all trademarks belong to their owners.")
AUTHORSHIP = "Prepared from official vendor documentation and checked through multiple verification passes."


def slugify(value):
    s = re.sub(r"[^a-z0-9]+", "-", str(value).lower()).strip("-")
    if not s:
        raise ValueError("cannot create slug")
    return s[:110].strip("-")


def shorten(value, limit):
    value = " ".join(value.split())
    if len(value) <= limit:
        return value
    cut = value[:limit + 1].rsplit(" ", 1)[0]
    return cut[:limit].rstrip(" ,;:-")


def seo_title(title, suffix):
    full = title + " " + suffix
    if len(full) <= 70:
        return full
    short = re.sub(r"^Salesforce Certified\s+", "", title)
    full = short + " " + suffix
    if len(full) <= 70:
        return full
    return shorten(title, 70 - len(suffix) - 1) + " " + suffix


def generate(store, exam, output):
    store = Path(store)
    e = official_snapshots.verify_store(store, exam)
    reason = policy_reason(exam, e["official_code"], e["official_title"])
    if reason:
        raise ValueError(reason)
    vendor = e["vendor"]
    vendor_config = load(ROOT / "config/vendor_display_names.json")
    vendors = {**vendor_config.get("syllabus_vendors", {}), **vendor_config["vendors"]}
    vendor_name = vendors.get(vendor, {}).get("display_name")
    if not vendor_name:
        raise ValueError("vendor display name missing")
    title = e["official_title"]
    slug = slugify(title)
    domains = e["domains"]
    facts = copy.deepcopy(e["facts"])
    sources = [copy.deepcopy(e["source"])]
    all_facts = [f["id"] for f in facts]
    domain_facts = ["fact-" + d["id"] for d in domains]
    names = ", ".join(d["name"] for d in domains)
    paths = {
        "vendor": "/" + slugify(vendor),
        "certification": "/" + slugify(vendor) + "/" + slug,
        "exam_page": "/" + slugify(vendor) + "/" + slug + "/exam",
        "study_guide": "/" + slugify(vendor) + "/" + slug + "/study-guide",
    }
    labels = {
        "vendor": vendor_name + " certifications",
        "certification": title,
        "exam_page": title + " exam overview",
        "study_guide": title + " study guide",
    }
    ids = {"vendor": slugify(vendor), "certification": slug + "-certification",
           "exam_page": slug + "-exam", "study_guide": slug + "-study-guide"}

    def page(kind, heading, seo, intent, description, body):
        p = {
            "sources": copy.deepcopy(sources), "facts": copy.deepcopy(facts),
            "id": ids[kind], "slug": slugify(ids[kind]), "name": heading, "h1": heading,
            "locale": "en",
            "seo": {"title": seo, "primary_keyword": heading.casefold(),
                    "canonical_path": paths[kind], "meta_description": shorten(description, 170),
                    "robots": "noindex, follow", "primary_intent": intent},
            "blocks": [{"id": "overview", "heading": heading, "body": body, "fact_ids": all_facts}],
            "unknown_facts": [], "faqs": [],
            "internal_links": [{"label": labels[k], "path": paths[k]} for k in paths if k != kind],
            "structured_data": [], "type": kind, "schema_version": "1.0",
            "authorship": AUTHORSHIP, "disclaimer": DISCLAIMER, "status": "draft",
        }
        if kind != "study_guide":
            p["logo"] = {"slot_id": ids[kind] + "-logo", "admin_uploadable": True,
                         "local_path": None, "surface": "light", "aspect_ratio": "1:1",
                         "alt_text": heading, "fallback_text": heading[0].upper()}
        if kind != "vendor":
            p["vendor_id"] = ids["vendor"]
        return p

    overview = f"The {title} exam covers {len(domains)} domains: {names}."
    import vendor_syllabus
    h0 = e["source"]["sha256"]
    blob0 = (store / "snapshots" / (h0 + ".bin")).read_bytes()
    if sha(blob0) != h0:
        raise ValueError("snapshot changed during content pack generation")
    vendor_syllabus.enforce_available(store, e)
    syllabus = vendor_syllabus.extract(blob0, e["source"]["content_type"], vendor,
                                       e["official_title"], e["official_code"])
    from capture_official_source import normalized_text
    visible = normalized_text(blob0, e["source"]["content_type"])
    structured = vendor_syllabus.structured_quotes(blob0, e["source"]["content_type"])
    details = {k: None for k in ("duration", "question_count", "passing_score", "fee", "languages", "delivery")}
    for detail, field, unit in (("duration", "duration_minutes", "minutes"),
                                ("question_count", "question_count", "questions"),
                                ("passing_score", "passing_score", None)):
        value = syllabus.get(field)
        quote = syllabus["metadata_evidence"].get(field)
        if value is None or not quote:
            continue
        if quote not in visible and quote not in structured:
            continue
        if isinstance(value, dict):
            # Preserve published ranges or maximums as the exact quoted statement.
            value = quote
        fid = "fact-exam-" + detail.replace("_", "-")
        facts.append({"id": fid, "value": value, "unit": unit, "quote": quote,
                      "source_id": e["source"]["id"], "source_url": e["source"]["url"]})
        details[detail] = fid
    all_facts[:] = [f["id"] for f in facts]
    v = page("vendor", labels["vendor"], seo_title(vendor_name, "Certifications"), "directory",
             f"Explore {vendor_name} certification information, including {title}.",
             f"{vendor_name} publishes the exam guide for {title}.")
    v.update(overview=f"Find certification details and study resources for {vendor_name} exams.",
             official_links=[{"label": title + " exam guide", "url": e["source"]["url"]}],
             certification_ids=[ids["certification"]], policies=[])
    c = page("certification", title, seo_title(title, "Certification"), "career_path",
             f"Learn what {title} covers and plan your preparation by domain.", overview)
    c.update(family=None, aliases=[e["official_code"]], exam_ids=[ids["exam_page"]],
             career_roles=[], prerequisites=[],
             renewal={"text": f"Check the current {vendor_name} certification guide for renewal requirements.",
                      "fact_ids": []})
    x = page("exam_page", labels["exam_page"], seo_title(title, "Exam Overview"), "exam_overview",
             f"See the official domains and weights for {title}.", overview)
    x.update(exam_code=exam, certification_ids=[ids["certification"]],
             details=details, domains=[])
    x["unknown_facts"] = [{"field": k, "reason": "Not extracted from the captured exam guide."}
                          for k in x["details"] if details[k] is None]
    sections, plan = [], []
    for i, d in enumerate(domains, 1):
        fid = "fact-" + d["id"]
        objectives = d["objectives"] or [d["name"]]
        x["domains"].append({
            "id": d["id"], "title": d["name"], "weight_min": d["weight_min"],
            "weight_max": d["weight_max"], "weight": d["weight"],
            "objectives": [{"id": f"{d['id']}-objective-{j}", "text": t}
                           for j, t in enumerate(objectives, 1)],
            "fact_ids": [fid]})
        weight = (f"{d['weight']}%" if d["weight"] is not None
                  else f"{d['weight_min']}% to {d['weight_max']}%")
        topics = [re.sub(r"^\d+(?:\.\d+)*[.)]?\s*", "", t).strip() for t in objectives[:4]]
        body = f"{d['name']} accounts for {weight} of the exam. Review these topics: " + "; ".join(
            t.rstrip(".") for t in topics) + "."
        sections.append({"domain_id": d["id"], "heading": d["name"], "body": body, "fact_ids": [fid]})
        plan.append({"step": i, "heading": "Study " + d["name"],
                     "body": f"Work through each objective in {d['name']}, then practice applying the concepts in hands-on exercises.",
                     "domain_ids": [d["id"]]})
    x["faqs"] = [{"question": f"What topics does {title} cover?",
                  "answer": f"The official exam guide lists {names}.", "fact_ids": domain_facts}]
    g = page("study_guide", labels["study_guide"], seo_title(title, "Study Guide"), "informational",
             f"Prepare for {title} with a study plan organized by official exam domain.", overview)
    g.update(exam_code=exam, exam_id=ids["exam_page"], domain_sections=sections, study_plan=plan,
             article={"headline": labels["study_guide"], "date_published": None, "date_modified": None})

    out = new_dir(output)
    try:
        for name, data in (("vendor", v), ("certifications", [c]), ("exam-pages", [x]),
                           ("study-guides", [g]), ("facts", {"facts": facts, "sources": sources})):
            write(out / (name + ".json"), data)
        h = e["source"]["sha256"]
        blob = (store / "snapshots" / (h + ".bin")).read_bytes()
        if sha(blob) != h:
            raise ValueError("snapshot changed during content pack generation")
        write(out / "snapshots" / (h + ".bin"), blob)
        return content_pack.validate(out)
    except Exception:
        shutil.rmtree(out)
        raise


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--store", required=True)
    ap.add_argument("--exam", required=True)
    ap.add_argument("--output", required=True)
    a = ap.parse_args(argv)
    try:
        print(json.dumps(generate(a.store, a.exam, a.output)))
        return 0
    except (OSError, ValueError, KeyError, TypeError) as exc:
        print(json.dumps({"status": "held", "error": str(exc)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
