#!/usr/bin/env python3
"""Canonical question hashing, fleet deduplication and verified reuse cache.

Usage:
  python scripts/question_reuse.py report --fleet PRIVATE_RUN --output PRIVATE_REPORT.json
  python scripts/question_reuse.py apply --draft DRAFT --cache PRIVATE.sqlite --scope SCOPE --output NEW_DRAFT

Exit codes: 0 success; 2 rejected input. Original drafts are never modified.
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
from automation_common import ident, load, now, objhash, private_path, write
from canonical_package import canonical_text
from fleet_recovery import flat

CHOICE_TYPES = {"single_choice", "multiple_select", "true_false"}
LETTER_REF = re.compile(r"\b(?:option|choice|answer)s?\s+[A-H]\b|\([A-H]\)|\b[A-H][.)]\s", re.I)


def normalize(value):
    if isinstance(value, str):
        return " ".join(unicodedata.normalize("NFC", value).split()).casefold()
    if isinstance(value, list):
        return [normalize(v) for v in value]
    if isinstance(value, dict):
        return {k: normalize(v) for k, v in sorted(value.items())}
    return value


def content(q):
    learner = q.get("learner")
    if not isinstance(learner, dict):
        raise ValueError("question learner content missing")
    choices = [normalize(flat(c)) for c in learner.get("choices", [])]
    answer = q.get("answer", {}).get("answer_key")
    kind = q.get("type")
    valid_choice = (kind in CHOICE_TYPES and len(choices) >= 2 and isinstance(answer, list)
                    and bool(answer) and all(type(i) is int and 0 <= i < len(choices) for i in answer)
                    and len(set(answer)) == len(answer))
    extra = {k: normalize(v) for k, v in learner.items() if k not in ("stem", "choices")}
    if valid_choice:
        options = sorted(choices)
        resolved = sorted(choices[i] for i in answer)
    else:
        options = choices
        resolved = normalize(answer)
    return {"type": kind, "stem": normalize(flat(learner.get("stem", []))),
            "options": options, "answer": resolved, "context": extra}


def question_hash(q) -> str:
    return objhash({"canonical": "question-v1", **content(q)})


def reusable(q) -> bool:
    c = content(q)
    if c["type"] not in CHOICE_TYPES or len(c["stem"]) < 12:
        return False
    answer = q.get("answer", {}).get("answer_key")
    choices = c["options"]
    return (len(choices) >= 2 and all(choices) and len(set(choices)) == len(choices)
            and isinstance(answer, list) and bool(answer)
            and all(type(i) is int and 0 <= i < len(choices) for i in answer)
            and len(set(answer)) == len(answer))


def option_order(q):
    return [normalize(flat(c)) for c in q.get("learner", {}).get("choices", [])]


def domain_scope(domains) -> str:
    """Domains are reusable only against the same official domain set."""
    return objhash(sorted(normalize(d["name"] if isinstance(d, dict) else d) for d in domains))


def validate_record(record):
    required = {"question_sha256", "scope", "domain", "explanation", "audit", "option_order"}
    if not isinstance(record, dict) or set(record) != required:
        raise ValueError("invalid cache record")
    if not re.fullmatch(r"[a-f0-9]{64}", str(record["question_sha256"])):
        raise ValueError("invalid question hash")
    if not canonical_text(record["domain"]) or not isinstance(record["scope"], str) or not record["scope"]:
        raise ValueError("invalid cached domain or scope")
    explanation = record["explanation"]
    if not isinstance(explanation, str) or len(explanation.strip()) < 20:
        raise ValueError("invalid cached explanation")
    a = record["audit"]
    if not isinstance(a, dict) or a.get("verdict") != "pass":
        raise ValueError("cache requires a passing independent audit")
    for k in ("author_run_id", "verifier_run_id", "question_sha256", "authored_sha256", "evidence_sha256"):
        if not isinstance(a.get(k), str) or not a[k]:
            raise ValueError("incomplete audit record")
    if a["author_run_id"] == a["verifier_run_id"]:
        raise ValueError("author and verifier runs must differ")
    if a["question_sha256"] != record["question_sha256"]:
        raise ValueError("audit question mismatch")
    if a["authored_sha256"] != objhash({"domain": record["domain"], "explanation": explanation}):
        raise ValueError("audit content mismatch")
    return record


class ReuseCache:
    def __init__(self, path):
        self.path = private_path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True, mode=0o700)
        if not self.path.exists():
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
            os.close(fd)
        self.db = sqlite3.connect(self.path, timeout=30)
        self.db.execute("""CREATE TABLE IF NOT EXISTS verified (
            question_sha256 TEXT NOT NULL, scope TEXT NOT NULL,
            record TEXT NOT NULL, record_sha256 TEXT NOT NULL, created_at TEXT NOT NULL,
            PRIMARY KEY(question_sha256, scope))""")
        self.db.commit()

    def close(self):
        self.db.close()

    def __enter__(self):
        return self

    def __exit__(self, *args):
        self.close()

    def put(self, q, scope, domain, explanation, audit):
        if not reusable(q):
            raise ValueError("question is not eligible for automatic reuse")
        record = validate_record({"question_sha256": question_hash(q), "scope": scope,
                                  "domain": domain, "explanation": explanation,
                                  "audit": copy.deepcopy(audit), "option_order": option_order(q)})
        blob = json.dumps(record, ensure_ascii=False, sort_keys=True)
        h = objhash(record)
        with self.db:
            old = self.db.execute("SELECT record_sha256 FROM verified WHERE question_sha256=? AND scope=?",
                                  (record["question_sha256"], scope)).fetchone()
            if old:
                if old[0] != h:
                    raise ValueError("conflicting verified cache entry; existing entry preserved")
                return False
            self.db.execute("INSERT INTO verified VALUES (?,?,?,?,?)",
                            (record["question_sha256"], scope, blob, h, now()))
        return True

    def get(self, q, scope):
        if not reusable(q):
            return None
        h = question_hash(q)
        row = self.db.execute("SELECT record,record_sha256 FROM verified WHERE question_sha256=? AND scope=?",
                              (h, scope)).fetchone()
        if row is None:
            return None
        record = validate_record(json.loads(row[0]))
        if objhash(record) != row[1] or record["question_sha256"] != h or record["scope"] != scope:
            raise ValueError("cache integrity check failed")
        if record["option_order"] != option_order(q) and LETTER_REF.search(record["explanation"]):
            return None
        return record

    def apply(self, draft, scope, domains=None, blocked_hashes=()):
        from fleet_recovery import rich
        out = copy.deepcopy(draft)
        hits, misses, conflicts = [], [], []
        allowed = None if domains is None else {d["name"] if isinstance(d, dict) else d for d in domains}
        for q in out["questions"]:
            key = q["question_key"]
            h = question_hash(q)
            record = None if h in blocked_hashes else self.get(q, scope)
            if record is None:
                misses.append(key)
                continue
            if allowed is not None and record["domain"] not in allowed:
                misses.append(key)
                continue
            existing_domain = q.get("domain")
            existing_explanation = flat(q.get("answer", {}).get("explanation", []))
            if ((canonical_text(existing_domain) and existing_domain != record["domain"])
                    or (existing_explanation and existing_explanation != record["explanation"])):
                conflicts.append(key)
                continue
            changed = False
            if existing_domain != record["domain"]:
                q["domain"] = record["domain"]
                changed = True
            if not existing_explanation:
                q["answer"]["explanation"] = rich(record["explanation"])
                changed = True
            if changed:
                q["version"] = q.get("version", 1) + 1
            hits.append(key)
        return out, {"hits": hits, "misses": misses, "conflicts": conflicts}

    def count(self):
        return self.db.execute("SELECT count(*) FROM verified").fetchone()[0]


def load_fleet(root):
    root = Path(root)
    drafts, metadata = {}, {}
    for p in sorted(root.glob("*/private-draft.site-format.v2.json")):
        code = p.parent.name
        doc = load(p)
        if doc.get("exam", {}).get("exam_code") != code:
            raise ValueError("fleet draft identity mismatch")
        drafts[code] = doc
        meta = {"name": doc["exam"].get("name", ""), "vendor": doc["exam"].get("vendor", ""),
                "retired": False, "source_hashes": []}
        rp = p.parent / "receipt.json"
        if rp.exists():
            receipt = load(rp)
            expected = receipt.get("artifacts", {}).get(p.name)
            from automation_common import sha
            if expected and sha(p.read_bytes()) != expected:
                raise ValueError("fleet draft hash mismatch")
            meta["source_hashes"] = sorted(s["sha256"] for s in receipt.get("sources", []))
            names = []
            codes = []
            for s in receipt.get("sources", []):
                names.extend(s.get("headers", {}).get("exam name", []))
                codes.extend(s.get("headers", {}).get("exam code", []))
            if len(set(names)) == 1:
                meta["name"] = names[0]
            if len(set(codes)) == 1:
                meta["source_code"] = codes[0]
        mp = p.parent / "original/manifest.json"
        if mp.exists():
            m = load(mp)
            status = str(m.get("status", "") or m.get("sheet_status", "")).casefold()
            meta["retired"] = status in {"retired", "archived", "deprecated"}
        exam_status = str(doc["exam"].get("status", "")).casefold()
        meta["retired"] = meta["retired"] or exam_status in {"retired", "archived", "deprecated"}
        drafts[code] = doc
        metadata[code] = meta
    if not drafts:
        raise ValueError("no fleet drafts found")
    return drafts, metadata


def conflict_hashes(drafts):
    """Return question hashes whose identical learner content has conflicting answers."""
    groups = defaultdict(lambda: defaultdict(set))
    for doc in drafts.values():
        for q in doc["questions"]:
            c = content(q)
            base = objhash({k: c[k] for k in ("type", "stem", "options", "context")})
            groups[base][objhash(c["answer"])].add(question_hash(q))
    conflicts = set()
    count = 0
    for answers in groups.values():
        if len(answers) > 1:
            count += 1
            for hashes in answers.values():
                conflicts.update(hashes)
    return conflicts, count


def fleet_report(drafts, metadata=None, retired=None):
    metadata = copy.deepcopy(metadata or {})
    retired = retired or {}
    groups = defaultdict(list)
    sets = {}
    total = 0
    nonreusable = 0
    for code in sorted(drafts):
        sets[code] = set()
        for q in drafts[code]["questions"]:
            total += 1
            h = question_hash(q)
            groups[h].append({"exam": code, "question_key": q["question_key"]})
            sets[code].add(h)
            if not reusable(q):
                nonreusable += 1

    def info(c):
        return metadata.get(c, {})

    pairs = Counter()
    for members in groups.values():
        exams = sorted({m["exam"] for m in members})
        for pair in itertools.combinations(exams, 2):
            pairs[pair] += 1

    parent = {c: c for c in drafts}

    def find(c):
        while parent[c] != c:
            parent[c] = parent[parent[c]]
            c = parent[c]
        return c

    def union(a, b):
        a, b = find(a), find(b)
        if a != b:
            parent[max(a, b)] = min(a, b)

    pair_rows = []
    for (a, b), shared in sorted(pairs.items()):
        ma, mb = info(a), info(b)
        evidence = []
        base_a = ident(re.sub(r"-ALT-[A-Z0-9_]+$", "", a))
        base_b = ident(re.sub(r"-ALT-[A-Z0-9_]+$", "", b))
        if base_a == base_b:
            evidence.append("alternate_catalog_identifier")
        if ma.get("source_hashes") and ma.get("source_hashes") == mb.get("source_hashes"):
            evidence.append("identical_source_pdfs")
        na, nb = normalize(ma.get("name", "")), normalize(mb.get("name", ""))
        same_vendor = normalize(ma.get("vendor", "")) == normalize(mb.get("vendor", ""))
        if same_vendor and na and na == nb and na not in (normalize(a), normalize(b)):
            evidence.append("same_vendor_and_source_exam_name")
        ca, cb = ma.get("source_code"), mb.get("source_code")
        if same_vendor and ca and cb and ident(ca) == ident(cb) and na and na == nb:
            evidence.append("same_source_exam_code")
        union_size = len(sets[a] | sets[b])
        jaccard = shared / union_size if union_size else 0
        if evidence:
            category = "duplicate_catalog_entry"
            union(a, b)
        elif jaccard >= 0.9:
            category = "probable_duplicate_catalog_entry"
        else:
            category = "cross_certification_overlap"
        pair_rows.append({"exam_a": a, "exam_b": b, "shared_unique_questions": shared,
                          "jaccard": round(jaccard, 4), "classification": category,
                          "evidence": sorted(set(evidence))})

    # Identical sources can also identify empty or otherwise nonoverlapping entries.
    source_groups = defaultdict(list)
    for c in sorted(drafts):
        hs = tuple(info(c).get("source_hashes", []))
        if hs:
            source_groups[hs].append(c)
    for cs in source_groups.values():
        for c in cs[1:]:
            union(cs[0], c)

    clusters = defaultdict(list)
    for c in sorted(drafts):
        clusters[find(c)].append(c)
    duplicate_clusters = []
    for cs in clusters.values():
        if len(cs) > 1:
            representative = sorted(cs, key=lambda c: (
                bool(info(c).get("retired") or c in retired), "-ALT-" in c,
                c.startswith("SF-SALESFORCE-CERTIFIED-"), len(c), c))[0]
            duplicate_clusters.append({"representative": representative, "exams": cs,
                                       "duplicate_entries": [c for c in cs if c != representative]})

    retired_rows = []
    for c in sorted(drafts):
        if c in retired:
            retired_rows.append({"exam": c, "evidence": retired[c]})
        elif info(c).get("retired"):
            retired_rows.append({"exam": c, "evidence": "explicit retired status in local metadata"})

    pair_class = {(p["exam_a"], p["exam_b"]): p["classification"] for p in pair_rows}
    shared_counts = Counter()
    within = 0
    for h, members in groups.items():
        exams = sorted({m["exam"] for m in members})
        within += len(members) - len(exams)
        if len(exams) > 1:
            cats = {pair_class[p] for p in itertools.combinations(exams, 2)}
            if "cross_certification_overlap" in cats:
                shared_counts["includes_cross_certification_overlap"] += 1
            elif "probable_duplicate_catalog_entry" in cats:
                shared_counts["probable_duplicate_catalog_only"] += 1
            else:
                shared_counts["duplicate_catalog_only"] += 1

    conflicts, conflict_count = conflict_hashes(drafts)
    return {
        "schema": "question-dedup-v1",
        "summary": {
            "drafts": len(drafts), "total_questions": total, "unique_questions": len(groups),
            "redundant_occurrences": total - len(groups), "within_exam_redundant_occurrences": within,
            "shared_across_exams": sum(len({m["exam"] for m in ms}) > 1 for ms in groups.values()),
            "duplicate_catalog_clusters": len(duplicate_clusters),
            "duplicate_catalog_entries": sum(len(c["duplicate_entries"]) for c in duplicate_clusters),
            "retired_catalog_entries": len(retired_rows),
            "pair_classifications": dict(Counter(p["classification"] for p in pair_rows)),
            "shared_question_classifications": dict(shared_counts),
            "conflicting_answer_groups": conflict_count,
            "questions_not_eligible_for_automatic_reuse": nonreusable,
        },
        "duplicate_catalog_clusters": sorted(duplicate_clusters, key=lambda x: x["representative"]),
        "retired_catalog_entries": retired_rows,
        "retirement_note": "Only explicit retirement evidence is used; absence of evidence does not establish active status.",
        "pairs": pair_rows,
        "conflicting_question_hashes": sorted(conflicts),
        "deleted_or_modified_drafts": 0,
    }


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="action", required=True)
    r = sub.add_parser("report")
    r.add_argument("--fleet", required=True)
    r.add_argument("--retired", help="JSON object mapping exam codes to retirement evidence")
    r.add_argument("--output", required=True)
    a = sub.add_parser("apply")
    a.add_argument("--draft", required=True)
    a.add_argument("--cache", required=True)
    a.add_argument("--scope", required=True)
    a.add_argument("--output", required=True)
    args = ap.parse_args(argv)
    try:
        if args.action == "report":
            drafts, meta = load_fleet(args.fleet)
            result = fleet_report(drafts, meta, load(args.retired) if args.retired else None)
            write(args.output, result)
            print(json.dumps(result["summary"], sort_keys=True))
        else:
            from automation_common import policy_reason
            draft = load(args.draft)
            exam = draft["exam"]
            reason = policy_reason(exam.get("exam_code"), exam.get("name"), exam.get("certification"))
            if reason:
                raise ValueError(reason)
            with ReuseCache(args.cache) as cache:
                conflicts, _ = conflict_hashes({exam["exam_code"]: draft})
                out, result = cache.apply(draft, args.scope, blocked_hashes=conflicts)
            write(args.output, out)
            print(json.dumps({k: len(v) for k, v in result.items()}))
        return 0
    except (OSError, ValueError, KeyError, TypeError, sqlite3.Error) as e:
        print(json.dumps({"status": "failed", "error": type(e).__name__, "reason": str(e)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
