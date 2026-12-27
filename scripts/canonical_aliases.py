#!/usr/bin/env python3
"""Deterministic canonical exam and alias resolution before Phase 1.

  python scripts/canonical_aliases.py --fleet PRIVATE_FLEET --cache PRIVATE.sqlite --output PRIVATE.json

Grouping never changes source questions. Distinct vendors and distinct exam
versions remain separate. Policy holds propagate to every member of a group.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import copy
import itertools
import json
import os
from pathlib import Path
import re
import sqlite3
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
from automation_common import ROOT, ident, load, objhash, policy_reason, safe_code, sha, write

VENDOR_DATA = json.loads((ROOT / "config/vendor_display_names.json").read_text(encoding="utf-8"))["syllabus_parsing"]
VENDOR_ALIASES = VENDOR_DATA["vendor_aliases"]
PREFIXES = {k: tuple(v) for k, v in VENDOR_DATA["code_prefixes"].items()}
ABBREVIATIONS = {
    "plat": "platform", "admn": "administrator", "admin": "administrator",
    "arch": "architect", "dev": "developer", "ux": "user experience",
    "iam": "identity and access management",
}
RETIRED = {"retired", "archived", "deprecated", "discontinued", "end-of-life", "end of life"}


def words(value):
    text = unicodedata.normalize("NFKC", str(value or "")).casefold()
    return re.findall(r"[a-z0-9]+(?:\.[0-9]+)*", text)


def vendor_key(value):
    w = " ".join(words(value))
    if w in VENDOR_ALIASES:
        return VENDOR_ALIASES[w]
    return w.replace(" ", "-")


def strip_alternate(code):
    c = unicodedata.normalize("NFKC", str(code or "")).strip().upper()
    c = re.sub(r"\s+", "-", c)
    # Preserve underscores inside generated suffixes until the suffix is removed.
    c = re.sub(r"[-_]ALT(?:[-_][A-Z0-9_-]+)?$", "", c)
    return c


def generated_suffix(code, vendor=""):
    """Return the generated catalog suffix of a vendor-prefixed descriptive ID."""
    c = strip_alternate(code)
    v = vendor_key(vendor)
    for name, prefixes in PREFIXES.items():
        if v and name != v:
            continue
        for p in prefixes:
            if c.startswith(p):
                rest = c[len(p):]
                # Some descriptive catalog IDs end in a generated token, sometimes split by a hyphen.
                if VENDOR_DATA["descriptive_catalog_prefixes"].get(name) == p:
                    parts = rest.rstrip("-").split("-")
                    if len(parts) >= 3 and len(parts[-1]) <= 3 and len(parts[-2]) + len(parts[-1]) >= 6:
                        tail = parts[-2] + "-" + parts[-1]
                        if not re.fullmatch(r"[A-Z]+-\d+", tail) and (
                                re.search(r"[0-9_]", tail) or len(parts[-2]) >= 3):
                            # Only treat split suffixes as generated when the final part is short
                            # and is not a credential level.
                            if parts[-1] not in {"I", "II", "III", "IV"} and not parts[-1].isdigit():
                                return tail, "-".join(parts[:-2])
                    if len(parts) >= 2:
                        tail = parts[-1]
                        if (len(tail) >= 6 and re.fullmatch(r"[A-Z0-9_]+", tail)
                                and (re.search(r"[0-9_]", tail) or len(tail) == 7)):
                            return tail, "-".join(parts[:-1])
                m = re.fullmatch(r"(.+)-([A-F0-9]{6,64})", rest)
                if m:
                    return m.group(2), m.group(1)
    m = re.fullmatch(r"(.+)-([A-F0-9]{8,64})", c)
    if m and re.search(r"[A-F]", m.group(2)) and re.search(r"[0-9]", m.group(2)):
        return m.group(2), m.group(1)
    return None, c


def normalize_code(code, vendor=""):
    c = strip_alternate(code)
    v = vendor_key(vendor)
    suffix, rest = generated_suffix(c, v)
    if suffix:
        c = rest
    else:
        c = rest
    for name, prefixes in PREFIXES.items():
        if v and name != v:
            continue
        for p in prefixes:
            if c.startswith(p) and len(c) > len(p):
                c = c[len(p):]
                break
    return re.sub(r"[-_\s]+", "-", c).strip("-")


def normalize_title(title, vendor=""):
    text = unicodedata.normalize("NFKC", str(title or "")).strip()
    # A parenthetical catalog code does not change the credential title.
    # Release labels such as (SU18), (SP22) and (V2) remain significant.
    m = re.search(r"\s*\(([A-Za-z0-9][A-Za-z0-9_.-]*)\)\s*$", text)
    if m and re.search(r"\d", m.group(1)) and re.search(r"[-.]", m.group(1)):
        text = text[:m.start()]
    tokens = words(text)
    v = vendor_key(vendor)
    vendor_words = VENDOR_DATA["title_prefixes"]
    changed = True
    while tokens and changed:
        changed = False
        for prefix in vendor_words.get(v, [[v]] if v else []):
            if tokens[:len(prefix)] == prefix:
                tokens = tokens[len(prefix):]
                changed = True
        if tokens and tokens[0] == "certified":
            tokens = tokens[1:]
            changed = True
    while tokens and tokens[-1] in {"exam", "examination"}:
        tokens.pop()
    out = []
    for t in tokens:
        if t in {"and", "the", "of", "for"}:
            continue
        out.extend(ABBREVIATIONS.get(t, t).split())
    return " ".join(out)


def release_label(title):
    m = re.search(r"\((SU|SP|WI|W|V|R)[- ]?\d+(?:\.\d+)?\)\s*$", str(title or ""), re.I)
    return m.group(0).casefold() if m else ""


def source_code(value, vendor=""):
    text = str(value or "").strip()
    m = re.search(r"\(([^()]+)\)\s*$", text)
    if m and re.search(r"\d", m.group(1)):
        text = m.group(1)
    return normalize_code(text, vendor)


def alias_question_content(q, code):
    """Question content with only exam-scoped original media URLs normalized."""
    import question_reuse as qr
    c = copy.deepcopy(qr.content(q))
    media = c.get("context", {}).get("media")
    if isinstance(media, list):
        prefix = f"/storage/{code}/media/".casefold()
        for item in media:
            if isinstance(item, dict) and isinstance(item.get("url"), str) and item["url"].startswith(prefix):
                item["url"] = "/storage/{exam}/media/" + item["url"][len(prefix):]
    return c


def alias_question_hash(q, code):
    return objhash({"canonical": "alias-question-v1", **alias_question_content(q, code)})


def read_cache(path):
    """Read and verify cached records without creating or changing the database."""
    if not path:
        return {}
    path = Path(path)
    if path.is_symlink() or not path.is_file():
        raise ValueError("reuse cache must be an existing regular file")
    import question_reuse as qr
    db = sqlite3.connect(path.resolve().as_uri() + "?mode=ro", uri=True)
    try:
        rows = db.execute("SELECT question_sha256,scope,record,record_sha256 FROM verified").fetchall()
    finally:
        db.close()
    result = defaultdict(list)
    for h, scope, raw, digest in rows:
        record = qr.validate_record(json.loads(raw))
        if objhash(record) != digest or record["question_sha256"] != h or record["scope"] != scope:
            raise ValueError("cache integrity check failed")
        result[h].append(record)
    return dict(result)


def entry_from_draft(code, draft, meta=None):
    import question_reuse as qr
    meta = meta or {}
    exam = draft.get("exam", {})
    hashes = [qr.question_hash(q) for q in draft.get("questions", [])]
    return {
        "exam_code": code,
        "vendor": meta.get("vendor") or exam.get("vendor", ""),
        "title": meta.get("name") or exam.get("name", ""),
        "source_code": meta.get("source_code", ""),
        "source_hashes": sorted(meta.get("source_hashes", [])),
        "question_hashes": sorted(set(hashes)),
        "alias_question_hashes": sorted({alias_question_hash(q, code) for q in draft.get("questions", [])}),
        "question_count": len(hashes),
        "retired": bool(meta.get("retired")),
        "status": str(exam.get("status", "") or ""),
    }


def from_fleet(root):
    import question_reuse as qr
    drafts, meta = qr.load_fleet(root)
    return [entry_from_draft(c, drafts[c], meta[c]) for c in sorted(drafts)]


def from_job(job, store=None):
    """Read hash-checked manifest metadata without extracting or changing PDFs."""
    import smart_intake
    import automated_builder as ab
    evidence = {}
    if store is not None:
        evidence = load(Path(store) / "evidence.json").get("exams", {})
    entries = []
    for spec in job["exams"]:
        code = safe_code(spec["exam_code"])
        reason = policy_reason(code)
        if reason:
            entries.append({"exam_code": code, "vendor": "", "title": "", "question_hashes": [],
                            "source_hashes": [], "policy_reason": reason})
            continue
        manifest = load(spec["manifest"])
        if manifest.get("exam_code") != code:
            raise ValueError("job and manifest exam mismatch: " + code)
        vendor = manifest.get("vendor_slug", "")
        e = {"exam_code": code, "vendor": vendor, "title": "", "source_code": "",
             "source_hashes": sorted(f.get("sha256", "") for f in manifest.get("pdf_files", [])),
             "question_hashes": [], "question_count": 0,
             "retired": any(str(manifest.get(k, "") or "").casefold() in RETIRED
                            for k in ("status", "sheet_status"))}
        try:
            cached = ab.previous_pages(spec["previous_recovery"], code) if spec.get("previous_recovery") else None
            _, _, sources = smart_intake.read_sources(spec["manifest"], spec["source_dir"], cached=cached)
            names = {n for s in sources for n in s["headers"].get("exam name", [])}
            codes = {n for s in sources for n in s["headers"].get("exam code", [])}
            if len(names) == 1:
                e["title"] = next(iter(names))
            if len(codes) == 1:
                e["source_code"] = next(iter(codes))
            policy = policy_reason(*names, *codes)
            if policy:
                e["policy_reason"] = policy
        except (OSError, ValueError, KeyError, TypeError) as exc:
            # The normal Phase 1 run records the same failure as a hold.
            e["intake_error"] = str(exc)
        previous = spec.get("previous_recovery")
        if previous:
            p = Path(previous) / "private-draft.site-format.v2.json"
            if p.is_file():
                receipt = ab.read_recovery(previous)
                if receipt.get("exam_code") != code:
                    raise ValueError("previous recovery exam mismatch")
                d = load(p)
                import question_reuse as qr
                e["question_hashes"] = sorted({qr.question_hash(q) for q in d["questions"]})
                e["alias_question_hashes"] = sorted({alias_question_hash(q, code) for q in d["questions"]})
                e["question_count"] = len(d["questions"])
        if code in evidence:
            ev = evidence[code]
            e["official_title"] = ev["official_title"]
            e["official_code"] = ev["official_code"]
            e["official_sha256"] = ev["source"]["sha256"]
        entries.append(e)
    return entries


def _sets(e):
    return set(e.get("alias_question_hashes") or e.get("question_hashes") or [])


def jaccard(a, b):
    union = a | b
    return len(a & b) / len(union) if union else 0.0


def pair_evidence(a, b):
    va, vb = vendor_key(a.get("vendor")), vendor_key(b.get("vendor"))
    if va != vb:
        return [], 0.0
    ca, cb = a["exam_code"], b["exam_code"]
    qa, qb = _sets(a), _sets(b)
    j = jaccard(qa, qb)
    ta = normalize_title(a.get("title"), va)
    tb = normalize_title(b.get("title"), vb)
    # A title that is only the catalog identifier carries no independent identity.
    if ta and ta == normalize_title(ca, va):
        ta = ""
    if tb and tb == normalize_title(cb, vb):
        tb = ""
    oa = normalize_title(a.get("official_title"), va)
    ob = normalize_title(b.get("official_title"), vb)
    if oa and ob and oa != ob:
        return [], j

    evidence = []
    ra, rb = release_label(a.get("title")), release_label(b.get("title"))
    if ra != rb and (ra or rb):
        return [], j
    na, nb = normalize_code(ca, va), normalize_code(cb, vb)
    fa, _ = generated_suffix(ca, va)
    fb, _ = generated_suffix(cb, vb)
    if na and na == nb:
        # Abbreviated catalog names can collide after their generated suffix is removed.
        if (fa or fb) and fa != fb:
            if (ta and ta == tb) or j >= 0.9:
                evidence.append("normalized_catalog_code")
        else:
            evidence.append("normalized_catalog_code")
    sa, sb = a.get("source_hashes") or [], b.get("source_hashes") or []
    if sa and sorted(sa) == sorted(sb):
        evidence.append("identical_source_pdfs")
    if ta and ta == tb:
        evidence.append("normalized_title")
    if oa and oa == ob and a.get("official_sha256") and a.get("official_sha256") == b.get("official_sha256"):
        # Official snapshots identify a credential, but require corroborating catalog identity.
        if (ta and ta == tb) or j >= 0.8:
            evidence.append("same_official_syllabus")
    xa, xb = source_code(a.get("source_code"), va), source_code(b.get("source_code"), vb)
    if xa and xa == xb and ta and tb:
        wa, wb = set(ta.split()), set(tb.split())
        similarity = jaccard(wa, wb)
        if similarity >= 0.75 and (j >= 0.8 or not qa or not qb):
            evidence.append("same_source_code_and_similar_title")
    if fa and fa == fb and (j >= 0.8 or (ta and ta == tb)):
        evidence.append("shared_catalog_suffix")
    if va and len(qa) >= 5 and len(qb) >= 5 and j == 1.0:
        # Identical question banks alone do not merge differently named credentials
        # unless the titles are compatible or absent.
        if not ta or not tb or ta == tb:
            evidence.append("identical_question_set")
    return sorted(set(evidence)), j


def resolve(entries, cache=None, evidence=None):
    by_code = {}
    for raw in entries:
        e = dict(raw)
        code = safe_code(e.get("exam_code"))
        if code in by_code:
            raise ValueError("duplicate catalog exam: " + code)
        by_code[code] = e
    codes = sorted(by_code)
    parent = {c: c for c in codes}

    def find(c):
        while parent[c] != c:
            parent[c] = parent[parent[c]]
            c = parent[c]
        return c

    # Candidate pairs come from inverted indexes, avoiding a full comparison of large catalogs.
    index = defaultdict(list)
    for c in codes:
        e = by_code[c]
        v = vendor_key(e.get("vendor"))
        index[("code", v, normalize_code(c, v))].append(c)
        t = normalize_title(e.get("title"), v)
        if t:
            index[("title", v, t)].append(c)
        if e.get("source_hashes"):
            index[("sources", v, tuple(sorted(e["source_hashes"])))].append(c)
        sc = source_code(e.get("source_code"), v)
        if sc:
            index[("source_code", v, sc)].append(c)
        suffix, _ = generated_suffix(c, v)
        if suffix:
            index[("suffix", v, suffix)].append(c)
        qs = _sets(e)
        if qs:
            index[("questions", v, objhash(sorted(qs)))].append(c)
        if e.get("official_sha256"):
            index[("official", v, e["official_sha256"])].append(c)

    candidates = set()
    for members in index.values():
        if len(members) > 1:
            candidates.update(itertools.combinations(sorted(set(members)), 2))

    pairs = []
    for a, b in sorted(candidates):
        ev, j = pair_evidence(by_code[a], by_code[b])
        if not ev:
            continue
        ra, rb = find(a), find(b)
        if ra != rb:
            # Prevent transitive merging of conflicting official credentials.
            left = [c for c in codes if find(c) == ra]
            right = [c for c in codes if find(c) == rb]
            titles = {normalize_title(by_code[c].get("official_title"), by_code[c].get("vendor"))
                      for c in left + right if by_code[c].get("official_title")}
            releases = {release_label(by_code[c].get("title")) for c in left + right}
            if len(titles) > 1 or len(releases) > 1:
                continue
            parent[max(ra, rb)] = min(ra, rb)
        pairs.append({"exam_a": a, "exam_b": b, "evidence": ev, "jaccard": round(j, 6)})

    cached = read_cache(cache) if isinstance(cache, (str, os.PathLike)) else (cache or {})
    clusters = defaultdict(list)
    for c in codes:
        clusters[find(c)].append(c)

    groups, excluded, mapping = [], [], {}
    for members in clusters.values():
        reasons = {}
        for c in members:
            e = by_code[c]
            r = e.get("policy_reason") or policy_reason(
                c, e.get("title"), e.get("source_code"), e.get("official_code"), e.get("official_title"))
            if r:
                reasons[c] = r
        if reasons:
            reason = reasons[sorted(reasons)[0]]
            for c in members:
                excluded.append({"exam_code": c, "reason": reasons.get(c, "alias_of_excluded_exam: " + reason)})
            continue

        def retired(c):
            e = by_code[c]
            return bool(e.get("retired") or str(e.get("status", "")).casefold() in RETIRED)

        def rank(c):
            e = by_code[c]
            v = vendor_key(e.get("vendor"))
            generated = generated_suffix(c, v)[0] is not None
            return (retired(c), strip_alternate(c) != c.upper(), generated, len(c), c)

        ordered = sorted(members, key=rank)
        canonical = ordered[0]
        union = set()
        exact = set()
        total = 0
        for c in members:
            e = by_code[c]
            union.update(_sets(e))
            exact.update(e.get("question_hashes") or [])
            total += int(e.get("question_count", len(e.get("question_hashes") or [])))
            mapping[c] = canonical
        hits = exact & set(cached)
        groups.append({
            "canonical_exam": canonical,
            "aliases": sorted(c for c in members if c != canonical),
            "members": [canonical] + sorted(c for c in members if c != canonical),
            "vendor": vendor_key(by_code[canonical].get("vendor")),
            "title": by_code[canonical].get("official_title") or by_code[canonical].get("title", ""),
            "question_occurrences": total,
            "unique_questions": len(union),
            "cached_verified_questions": len(hits),
            "retired": all(retired(c) for c in members),
            "retired_members": sorted(c for c in members if retired(c)),
        })
    groups.sort(key=lambda g: g["canonical_exam"])
    excluded.sort(key=lambda x: x["exam_code"])
    eligible = sum(len(g["members"]) for g in groups)
    total_questions = sum(g["question_occurrences"] for g in groups)
    unique_questions = sum(g["unique_questions"] for g in groups)
    all_unique = set()
    for c in mapping:
        all_unique.update(by_code[c].get("question_hashes") or [])
    return {
        "schema": "canonical-exam-aliases-v1",
        "summary": {
            "catalog_entries": len(codes),
            "eligible_entries": eligible,
            "excluded_entries": len(excluded),
            "canonical_exams": len(groups),
            "alias_entries_saved": eligible - len(groups),
            "multi_entry_groups": sum(bool(g["aliases"]) for g in groups),
            "retired_canonical_exams": sum(g["retired"] for g in groups),
            "question_occurrences": total_questions,
            "unique_questions_within_canonical_exams": unique_questions,
            "unique_questions_across_catalog": len(all_unique),
            "cached_verified_questions": len(all_unique & set(cached)),
            "cache_records": sum(len(v) for v in cached.values()),
        },
        "groups": groups,
        "mapping": dict(sorted(mapping.items())),
        "excluded": excluded,
        "pairs": pairs,
    }


def select_catalog(entries, selected=None):
    if not selected:
        return entries
    wanted = set(selected)
    known = {e["exam_code"] for e in entries}
    missing = wanted - known
    if missing:
        raise ValueError("unknown selected exam: " + ", ".join(sorted(missing)))
    return [e for e in entries if e["exam_code"] in wanted]


def main(argv=None):
    os.umask(0o077)
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--fleet")
    src.add_argument("--job")
    src.add_argument("--catalog", help="JSON list of catalog entries")
    ap.add_argument("--include-catalog", help="Additional JSON list, for example excluded catalog entries")
    ap.add_argument("--catalog-directory", help="Directory whose child names are catalog exam codes; adds missing entries")
    ap.add_argument("--evidence-store")
    ap.add_argument("--cache")
    ap.add_argument("--output", required=True)
    args = ap.parse_args(argv)
    try:
        if args.fleet:
            entries = from_fleet(args.fleet)
        elif args.job:
            entries = from_job(load(args.job), args.evidence_store)
        else:
            entries = load(args.catalog)
        if not isinstance(entries, list):
            raise ValueError("catalog must be a list")
        if args.include_catalog:
            entries += load(args.include_catalog)
        if args.catalog_directory:
            known = {e["exam_code"] for e in entries}
            for p in sorted(Path(args.catalog_directory).iterdir()):
                if p.is_dir() and p.name not in known:
                    entries.append({"exam_code": safe_code(p.name), "vendor": "", "title": "",
                                    "question_hashes": [], "source_hashes": []})
        result = resolve(entries, cache=args.cache)
        write(args.output, result)
        print(json.dumps(result["summary"], sort_keys=True))
        return 0
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as e:
        print(json.dumps({"status": "failed", "error": str(e)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
