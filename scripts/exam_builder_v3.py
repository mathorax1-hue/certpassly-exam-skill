#!/usr/bin/env python3
"""Exam Builder v3: deterministic planning, offline ingestion, and catalog scorecards.

  python scripts/exam_builder_v3.py plan --config PRIVATE.json --dry-run
  python scripts/exam_builder_v3.py plan --config PRIVATE.json --output NEW_PRIVATE_DIR
  python scripts/exam_builder_v3.py ingest --config PRIVATE.json [BUNDLE ...] --validate-only
  python scripts/exam_builder_v3.py scorecard --config PRIVATE.json --output NEW_PRIVATE_DIR

The private configuration supplies all local paths. Planning and scorecards open
the reuse cache read-only. No command in this CLI makes model calls or pushes Git.
"""
from __future__ import annotations

import argparse
from collections import Counter, defaultdict
import copy
import json
import math
import os
from pathlib import Path
import sys

sys.dont_write_bytecode = True
sys.path.insert(0, str(Path(__file__).resolve().parent))
from automation_common import load, new_dir, policy_reason, private_path, safe_code, sha, write
import automated_builder as ab
import bundle_protocol_v3 as bp
import canonical_aliases as ca
import fleet_recovery as fr
import global_dedup as gd
import pre_ai_gatekeeper as gate
import quality_linter as ql
import question_reuse as qr

CONFIG_SCHEMA = "exam-builder-v3-config-v1"
BATCH_SIZE = 20


def require(ok, message):
    if not ok:
        raise ValueError(message)


def read_config(path):
    path = Path(path).resolve()
    cfg = load(path)
    require(isinstance(cfg, dict) and cfg.get("schema") == CONFIG_SCHEMA, "invalid v3 configuration")
    cfg = copy.deepcopy(cfg)
    base = path.parent

    def absolute(value):
        p = Path(value).expanduser()
        return str(p if p.is_absolute() else (base / p).resolve())

    for key in ("catalog", "fleet", "cache", "historical_bundles", "historical_responses"):
        if cfg.get(key):
            cfg[key] = absolute(cfg[key])
    for key in ("evidence_stores", "jobs", "delivered_roots"):
        cfg[key] = [absolute(v) for v in cfg.get(key, [])]
    for key in ("preflights", "delivered_packages"):
        cfg[key] = {k: absolute(v) for k, v in cfg.get(key, {}).items()}
    ing = cfg.get("ingestion", {})
    for key in ("repo", "bundle_dir", "state_dir", "keys", "trust", "site_root",
                "media_backup_root", "site_artisan_template", "site_template_root",
                "site_template_db", "baseline"):
        if ing.get(key):
            ing[key] = absolute(ing[key])
    for key in ("prior_audits", "prior_packages"):
        if key in ing:
            ing[key] = [absolute(v) for v in ing[key]]
    for binding in ing.get("bindings", {}).values():
        for key in ("preflight", "evidence_store", "job"):
            if binding.get(key):
                binding[key] = absolute(binding[key])
    return cfg


def directory_for(cfg, code):
    if code in cfg.get("preflights", {}):
        return Path(cfg["preflights"][code])
    require(cfg.get("fleet"), "no recovery directory configured for " + code)
    return Path(cfg["fleet"]) / code


def discover_delivered(cfg):
    """Locate delivered packages. Counts are read from package metadata."""
    found = {}
    candidates = [Path(p) for p in cfg.get("delivered_packages", {}).values()]
    for root in cfg.get("delivered_roots", []):
        root = Path(root)
        require(root.is_dir(), "delivered package root missing: " + str(root))
        for current, dirs, files in os.walk(root):
            dirs[:] = sorted(d for d in dirs if d != ".git")
            if "package.json" in files and "signatures.json" in files:
                candidates.append(Path(current))
                dirs[:] = []
    for p in candidates:
        meta = load(p / "package.json")
        code = safe_code(meta["exam_code"])
        require(not policy_reason(code), "delivered package contains excluded exam: " + code)
        require((p / "signatures.json").is_file(), "delivered package is unsigned: " + code)
        if code in found and found[code] != p:
            previous = load(found[code] / "package.json")
            require(previous.get("counts") == meta.get("counts"),
                    "multiple delivered packages disagree: " + code)
        found[code] = p
    return found


def catalog_groups(cfg):
    if cfg.get("catalog"):
        catalog = load(cfg["catalog"])
    else:
        require(cfg.get("fleet"), "configuration requires catalog or fleet")
        catalog = ca.resolve(ca.from_fleet(cfg["fleet"]))
    require(isinstance(catalog.get("groups"), list), "invalid catalog")
    groups = copy.deepcopy(catalog["groups"])
    seen = set()
    excluded = {e["exam_code"]: e["reason"] for e in catalog.get("excluded", [])}
    for g in groups:
        members = g["members"]
        require(members and g["canonical_exam"] in members, "invalid catalog group")
        g["members"] = [g["canonical_exam"]] + [c for c in members if c != g["canonical_exam"]]
        for c in members:
            safe_code(c)
            require(c not in seen, "duplicate catalog exam: " + c)
            seen.add(c)
            reason = policy_reason(c, g.get("title"))
            if reason:
                excluded[c] = reason
    for c in ("CKA", "300-740", "312-50V13", "CEH", "CY0-001"):
        excluded.setdefault(c, policy_reason(c))
    return groups, excluded


def evidence_index(cfg):
    index = {}
    retired = {}
    for store in cfg.get("evidence_stores", []):
        data = load(Path(store) / "evidence.json")
        for code in data.get("exams", {}):
            index.setdefault(code, store)
        for item in data.get("filtered_retired", []):
            retired.setdefault(item["exam_code"], item["reason"])
    return index, retired


def job_index(cfg):
    result = {}
    for path in cfg.get("jobs", []):
        job = load(path)
        require(job.get("schema") == "automated-builder-job-v1", "invalid automation job")
        for spec in job["exams"]:
            result.setdefault(spec["exam_code"], []).append(path)
    return result


def group_evidence(g, index, verified):
    """Return a verified syllabus and store, sharing only within a canonical group."""
    members = g["members"]
    available = [c for c in members if c in index]
    if not available:
        return None, None, None, "official_evidence_missing"
    try:
        first = available[0]
        store = index[first]
        syllabi = {}
        for c in available:
            key = (index[c], c)
            if key not in verified:
                try:
                    verified[key] = (bp.official_domains(index[c], c), None)
                except (OSError, ValueError, KeyError, TypeError) as exc:
                    verified[key] = (None, str(exc))
            syllabus, error = verified[key]
            if error:
                return None, None, None, "official_evidence_invalid: " + error
            syllabi[c] = syllabus
        syllabus = syllabi[first]
        for c, other in syllabi.items():
            require(other["snapshot_sha256"] == syllabus["snapshot_sha256"]
                    and other["domains"] == syllabus["domains"]
                    and ca.vendor_key(other["vendor"]) == ca.vendor_key(syllabus["vendor"])
                    and ca.normalize_title(other["official_title"], other["vendor"])
                    == ca.normalize_title(syllabus["official_title"], syllabus["vendor"]),
                    "alias official evidence differs: " + c)
        evidence = load(Path(store) / "evidence.json")["exams"][first]
        return syllabus, store, evidence, None
    except (OSError, ValueError, KeyError, TypeError) as exc:
        return None, None, None, "official_evidence_invalid: " + str(exc)


def batched_calls(counts):
    return 2 * sum(math.ceil(n / BATCH_SIZE) for n in counts if n)


def historical(cfg):
    """Retrospectively apply the gatekeeper to previously exported bundles."""
    root = cfg.get("historical_bundles")
    if not root:
        return []
    root = Path(root)
    index = load(root / "INDEX.json")
    out = []
    for entry in index["bundles"]:
        bundle = load(root / entry["json"])
        for code in bundle["catalog_members"]:
            directory = directory_for(cfg, code)
            result = gate.check_directory(code, directory)
            sent = {m["question_key"] for item in bundle["id_map"].values()
                    for m in item["members"] if m["exam_code"] == code}
            caught = {k: v for k, v in result["pre_quarantined"].items()
                      if k in sent or any(h.get("question_key") == k for h in result["hold_reasons"])}
            forbidden = {k: v for k, v in result["pre_quarantined"].items()
                         if any(r.startswith("forbidden_or_held_content") for r in v)}
            row = {
                "bundle_id": bundle["bundle_id"], "exam_code": code,
                "gatekeeper_status": result["gatekeeper_status"],
                "hold_reasons": result["hold_reasons"],
                "previously_sent": len(sent),
                "caught": caught, "forbidden": forbidden,
            }
            if result["gatekeeper_status"] == "exam_held_pre_ai":
                row["avoidable_previous_questions"] = len(sent)
            else:
                row["avoidable_previous_questions"] = len(sent & set(result["pre_quarantined"]))
            out.append(row)
    return out


def historical_pass1(cfg):
    root = cfg.get("historical_responses")
    if not root:
        return None
    counts = Counter()
    for p in sorted(Path(root).glob("*.pass1.json")):
        doc = load(p)
        items = doc["response"]["items"]
        counts["bundles"] += 1
        counts["pass1_reviews"] += len(items)
        counts["pass1_needs_review"] += sum(i.get("needs_review") is True for i in items)
        second = p.with_name(p.name.replace(".pass1.json", ".pass2.json"))
        if second.is_file():
            v = {i["id"]: i for i in load(second)["response"]["items"]}
            counts["pass2_reviews"] += len(v)
            counts["pass2_reviews_of_pass1_needs_review"] += sum(
                i.get("needs_review") is True and i["id"] in v for i in items)
    return dict(counts)


def build_plan(cfg):
    groups, excluded = catalog_groups(cfg)
    delivered = discover_delivered(cfg)
    index, retired = evidence_index(cfg)
    jobs = job_index(cfg)
    cache = gd.read_cache(cfg["cache"]) if cfg.get("cache") else {}
    skipped = dict(cfg.get("skipped", {}))
    held = dict(cfg.get("held", {}))

    drafts, gates, states = {}, {}, {}
    group_info = {}
    verified = {}

    for g in groups:
        canonical = g["canonical_exam"]
        active = []
        for code in g["members"]:
            if code in excluded:
                states[code] = {"status": "excluded", "blockers": [excluded[code]]}
                continue
            if code in delivered:
                states[code] = {"status": "delivered", "blockers": []}
            elif code in skipped:
                states[code] = {"status": "skipped", "blockers": [skipped[code]]}
            elif code in retired:
                states[code] = {"status": "skipped", "blockers": [retired[code]]}
            elif g.get("retired") or code in g.get("retired_members", []):
                states[code] = {"status": "skipped", "blockers": ["catalog metadata states that the exam is retired"]}
            elif code in held:
                states[code] = {"status": "held", "blockers": [held[code]]}
            else:
                states[code] = {"status": "remaining", "blockers": []}
                active.append(code)

        for code in g["members"]:
            if code in excluded:
                continue
            directory = directory_for(cfg, code)
            try:
                draft, verification, _ = gate.load_recovery(code, directory)
                drafts[code] = draft
            except (OSError, ValueError, KeyError, TypeError):
                draft = None
            gates[code] = gate.check_directory(code, directory)

        if active:
            sub = {**g, "members": active}
            syllabus, store, evidence, error = group_evidence(sub, index, verified)
            group_info[canonical] = {"active": active, "syllabus": syllabus, "store": store,
                                     "evidence": evidence, "error": error}
            if store is not None and evidence is not None:
                import source_issuer_identity
                for code in active:
                    if source_issuer_identity.entry(code) is not None:
                        gates[code] = gate.check_directory(
                            code, directory_for(cfg, code), evidence=evidence, evidence_store=store)

    # Cache records do not contain question text. Recover that text from hash-checked drafts.
    cache_questions = []
    for code, draft in drafts.items():
        for q in draft["questions"]:
            try:
                if qr.question_hash(q) in cache:
                    cache_questions.append((code, q))
            except (ValueError, TypeError, KeyError, AttributeError):
                continue
    dedup = gd.GlobalDedup(cache, cache_questions)

    # Prefer groups that can actually be exported, so a representative is sent to AI.
    ordered = sorted(
        [g for g in groups if g["canonical_exam"] in group_info],
        key=lambda g: group_info[g["canonical_exam"]]["syllabus"] is None)

    eligible_occurrences = []
    for g in ordered:
        info = group_info[g["canonical_exam"]]
        for code in info["active"]:
            result = gates[code]
            if result.get("excluded"):
                states[code] = {"status": "excluded",
                                "blockers": [h["reason"] for h in result["hold_reasons"]]}
                excluded[code] = states[code]["blockers"][0]
                continue
            if result["gatekeeper_status"] == "exam_held_pre_ai":
                states[code] = {"status": "held",
                                "blockers": [
                                    (str(h["question_key"]) + ": " if h.get("question_key") else "")
                                    + h["reason"] for h in result["hold_reasons"]]}
                continue
            if code not in drafts:
                continue
            allowed = set(result["eligible_question_keys"])
            for q in drafts[code]["questions"]:
                key = q["question_key"]
                if key not in allowed:
                    continue
                from canonical_package import canonical_text
                if (info["syllabus"] and canonical_text(q.get("domain"))
                        and q["domain"] not in info["syllabus"]["domain_enum"]):
                    result["pre_quarantined"][key] = ["domain_not_official: existing domain"]
                    result["eligible_question_keys"].remove(key)
                    result["gatekeeper_status"] = "partial_pre_quarantined"
                    continue
                eligible_occurrences.append((code, q))
            result["counts"]["pre_quarantined"] = len(result["pre_quarantined"])
            result["counts"]["eligible"] = len(result["eligible_question_keys"])
            if not result["eligible_question_keys"]:
                result["gatekeeper_status"] = "exam_held_pre_ai"
                result["hold_reasons"].append({"question_key": None, "reason": "no_eligible_questions"})
                states[code] = {"status": "held", "blockers": ["no_eligible_questions"]}

    dedup.detect_conflicts(eligible_occurrences)
    routes = {}
    bundles = []
    bindings = {}
    telemetry = Counter()
    naive_batches = []
    planned_batches = []
    exportable_batches = []

    for g in ordered:
        canonical = g["canonical_exam"]
        info = group_info[canonical]
        syllabus, evidence = info["syllabus"], info["evidence"]
        scope = ab.scope_for(evidence) if evidence else None
        evidence_sha = evidence["source"]["sha256"] if evidence else None
        domains = set(syllabus["domain_enum"]) if syllabus else None
        members = [c for c in info["active"] if states[c]["status"] == "remaining"]
        if not members:
            continue
        items, id_map, linked = [], {}, []
        primary_ids = {}
        ai_count = 0
        for code in members:
            result = gates[code]
            allowed = set(result["eligible_question_keys"])
            qs = drafts[code]["questions"]
            telemetry["naive_question_occurrences"] += len(qs)
            naive_batches.append(len(qs))
            for q in qs:
                key = q["question_key"]
                if key not in allowed:
                    telemetry["pre_quarantined"] += 1
                    continue
                r = dedup.route(code, q, scope, evidence_sha, domains)
                routes[(code, key)] = r
                binding = {k: r[k] for k in ("exam_code", "question_key", "question_sha256")}
                if r["route"] == "ai":
                    ident = f"q{len(items) + 1}"
                    view = ab.question_view(q, ident)
                    view["recorded_answers"] = copy.deepcopy(q["answer"]["answer_key"])
                    from canonical_package import canonical_text
                    if canonical_text(q.get("domain")) and domains and q["domain"] in domains:
                        view["existing_domain"] = q["domain"]
                    existing = fr.flat(q["answer"].get("explanation", []))
                    if existing:
                        view["preserve_explanation"] = existing
                    items.append(view)
                    id_map[ident] = {"members": [binding]}
                    primary_ids[(code, key)] = (ident, code, q)
                    ai_count += 1
                    telemetry["ai"] += 1
                    continue
                if r["route"] in ("exact_duplicate", "normalized_duplicate"):
                    p = r["primary"]
                    primary = primary_ids.get((p["exam_code"], p["question_key"]))
                    if primary and ca.alias_question_hash(q, code) == ca.alias_question_hash(primary[2], primary[1]):
                        id_map[primary[0]]["members"].append(binding)
                        r["transferable"] = True
                        telemetry["alias_or_within_group_duplicate"] += 1
                        continue
                linked.append(copy.deepcopy(r))
                telemetry[r["route"]] += 1

        planned_batches.append(ai_count)
        job = None
        candidates = jobs.get(members[0], [])
        for path in candidates:
            if all(path in jobs.get(c, []) for c in members):
                job = path
                break
        blocker = info["error"]
        if not blocker and not job:
            blocker = "automation_job_missing"
        if blocker:
            for code in members:
                states[code]["blockers"].append(blocker)
            continue

        bundle_id = f"v3-{len(bundles) + 1:03d}-{members[0]}"
        output_dir = cfg.get("ingestion", {}).get("output_dir", "reviews/musi-v3-output")
        bundle = bp.make_bundle(bundle_id, members[0], members, syllabus, items, id_map,
                                gates, scope, linked, output_dir)
        bundles.append(bundle)
        bindings[bundle_id] = {
            "preflights": {c: str(directory_for(cfg, c)) for c in members},
            "evidence_store": info["store"], "job": job,
            "job_sha256": sha(Path(job).read_bytes()),
        }
        exportable_batches.append(ai_count)

    # Independent measurement across canonical representatives, before removing
    # questions for structural or source holds. This isolates normalization effects.
    measurement = gd.GlobalDedup(cache, cache_questions)
    canonical_groups = 0
    canonical_counts = Counter()
    cross_exam = Counter()
    for g in groups:
        canonical = g["canonical_exam"]
        remaining = [c for c in g["members"] if c not in excluded and c not in delivered
                     and states.get(c, {}).get("status") in ("remaining", "held")
                     and c not in held]
        # Previously held exams are excluded from the unprocessed measurement.
        if not remaining:
            continue
        representative = canonical if canonical in remaining else remaining[0]
        if representative not in drafts:
            continue
        canonical_groups += 1
        for q in drafts[representative]["questions"]:
            try:
                if not qr.reusable(q):
                    canonical_counts["unsupported"] += 1
                    continue
                r = measurement.route(representative, q)
            except (ValueError, TypeError, KeyError, AttributeError):
                canonical_counts["unsupported"] += 1
                continue
            canonical_counts[r["route"]] += 1
            if r["route"] in ("exact_duplicate", "normalized_duplicate"):
                if r["primary"]["exam_code"] != representative:
                    cross_exam[r["route"]] += 1

    naive = telemetry["naive_question_occurrences"]
    ai = telemetry["ai"]
    saved = naive - ai
    linked_routes = [r for r in routes.values()
                     if r["route"] in ("normalized_cache", "normalized_duplicate", "exact_cache",
                                       "exact_duplicate")]
    summary = {
        "schema": "exam-builder-v3-plan-v1",
        "new_model_calls": 0,
        "catalog_exams": sum(1 for c, s in states.items() if s["status"] != "excluded"),
        "catalog_statuses": dict(sorted(Counter(s["status"] for s in states.values()).items())),
        "excluded": excluded,
        "planned_canonical_groups": sum(
            any(states[c]["status"] == "remaining" for c in info["active"])
            for info in group_info.values()),
        "gatekeeper_statuses": dict(sorted(Counter(
            gates[c]["gatekeeper_status"] for c in gates if c not in delivered).items())),
        "cache": {
            "records": sum(len(v) for v in cache.values()),
            "unique_question_hashes": len(cache),
            "indexed_question_hashes": len(dedup.indexed_cache_hashes),
        },
        "canonical_dedup_measurement": {
            "canonical_groups": canonical_groups,
            "routes": dict(sorted(canonical_counts.items())),
            "cross_exam_exact_duplicates": cross_exam["exact_duplicate"],
            "cross_exam_additional_normalized_duplicates": cross_exam["normalized_duplicate"],
            "additional_normalized_cache_duplicates": canonical_counts["normalized_cache"],
        },
        "routing": dict(sorted(telemetry.items())),
        "linked_duplicates_not_directly_transferable": sum(not r["transferable"] for r in linked_routes),
        "savings": {
            "unit": "question reviews; two independent passes per question",
            "naive_pass1": naive,
            "naive_two_pass_reviews": 2 * naive,
            "planned_pass1": ai,
            "planned_maximum_two_pass_reviews": 2 * ai,
            "saved_question_reviews": 2 * saved,
            "saved_percent": round(100 * saved / naive, 2) if naive else 0.0,
            "batch_size": BATCH_SIZE,
            "naive_batched_model_calls": batched_calls(naive_batches),
            "planned_maximum_batched_model_calls": batched_calls(planned_batches),
            "saved_batched_model_calls": batched_calls(naive_batches) - batched_calls(planned_batches),
        },
        "exportable_bundles": len(bundles),
        "exportable_ai_questions": sum(exportable_batches),
        "historical_gatekeeper": historical(cfg),
        "historical_passes": historical_pass1(cfg),
    }
    # Broader accounting includes exams held by the pre-AI gatekeeper.
    # Previously skipped retired/blocked exams are reported separately.
    held_counts = Counter()
    held_batches = []
    skipped_questions = 0
    pre_causes = Counter()
    for code, state in states.items():
        if code not in drafts:
            continue
        n = len(drafts[code]["questions"])
        if state["status"] == "held":
            held_counts["exams"] += 1
            held_counts["questions"] += n
            held_batches.append(n)
            for h in gates[code]["hold_reasons"]:
                if h["reason"].startswith("source_verification"):
                    held_counts["source_gap_questions"] += 1
            if any(h["reason"].startswith("source_verification") for h in gates[code]["hold_reasons"]):
                held_counts["source_gap_exams"] += 1
        elif state["status"] == "skipped":
            skipped_questions += n
        elif state["status"] == "remaining":
            for reasons in gates[code]["pre_quarantined"].values():
                pre_causes[ql.classify(reasons)[0]] += 1

    summary["pre_ai"] = {
        "held_exams": held_counts["exams"],
        "held_exam_questions": held_counts["questions"],
        "source_gap_exams": held_counts["source_gap_exams"],
        "source_gap_questions": held_counts["source_gap_questions"],
        "pre_quarantined_questions_in_processable_exams": telemetry["pre_quarantined"],
        "pre_quarantine_root_causes": dict(sorted(pre_causes.items())),
        "previously_skipped_questions": skipped_questions,
    }
    total_naive = naive + held_counts["questions"]
    breakdown = Counter({
        "held_exams": held_counts["questions"],
        "pre_quarantined_questions": telemetry["pre_quarantined"],
        "alias_or_within_group_duplicates": telemetry["alias_or_within_group_duplicate"],
        "exact_cache": telemetry["exact_cache"],
        "normalized_cache": telemetry["normalized_cache"],
        "exact_duplicates": telemetry["exact_duplicate"],
        "normalized_duplicates": telemetry["normalized_duplicate"],
        "answer_conflicts": telemetry["answer_conflict"],
    })
    require(sum(breakdown.values()) + ai == total_naive, "savings accounting does not reconcile")
    summary["overall_savings"] = {
        "scope": "All undelivered catalog exams except previously skipped retired or blocked exams",
        "naive_question_occurrences": total_naive,
        "naive_two_pass_reviews": 2 * total_naive,
        "planned_pass1": ai,
        "planned_maximum_two_pass_reviews": 2 * ai,
        "saved_question_reviews": 2 * (total_naive - ai),
        "saved_percent": round(100 * (total_naive - ai) / total_naive, 2) if total_naive else 0.0,
        "saved_reviews_by_reason": {k: 2 * v for k, v in breakdown.items()},
        "naive_batched_model_calls": batched_calls(naive_batches + held_batches),
        "planned_maximum_batched_model_calls": batched_calls(planned_batches),
        "saved_batched_model_calls": batched_calls(naive_batches + held_batches) - batched_calls(planned_batches),
    }
    summary["savings"]["scope"] = "Processable remaining exams only; held exams are included in overall_savings"
    return {"summary": summary, "groups": groups, "states": states, "gates": gates,
            "drafts": drafts, "routes": routes, "bundles": bundles, "bindings": bindings,
            "delivered": delivered, "dedup": dedup}


def scorecard_rows(plan):
    rows = []
    by_exam = defaultdict(list)
    for (code, _), r in plan["routes"].items():
        by_exam[code].append(r)
    for g in plan["groups"]:
        for code in g["members"]:
            state = plan["states"][code]
            if state["status"] == "excluded":
                continue
            result = plan["gates"].get(code, {})
            draft = plan["drafts"].get(code)
            original = len(draft["questions"]) if draft else 0
            pre = result.get("pre_quarantined", {})
            tagged = ql.tag_quarantine(pre)
            causes = Counter(t["root_cause"] for t in tagged.values())
            verified = 0
            quarantined = 0
            if code in plan["delivered"]:
                package = plan["delivered"][code]
                meta = load(package / "package.json")
                original = meta["counts"]["original"]
                verified = meta["counts"]["admitted"]
                quarantined = meta["counts"]["quarantined"]
                qdoc = load(package / "quarantined-questions.json")["questions"]
                causes = Counter()
                for item in qdoc:
                    key = item["question_key"]
                    reasons = list(pre.get(key, []))
                    reasons.extend([item.get("reason", ""), item.get("previous_reason", "")])
                    causes[ql.classify(reasons)[0]] += 1
            rs = by_exam.get(code, [])
            hits = sum(r["route"] in ("exact_cache", "normalized_cache") for r in rs)
            ai = sum(r["route"] == "ai" for r in rs)
            rows.append({
                "exam_code": code, "canonical_exam": g["canonical_exam"],
                "vendor": g.get("vendor", ""), "status": state["status"],
                "gatekeeper_status": result.get("gatekeeper_status", "exam_held_pre_ai"),
                "original": original, "verified": verified, "quarantined": quarantined,
                "pre_quarantined": len(pre), "cache_hits": hits,
                "cache_hit_percent": round(100 * hits / original, 2) if original else 0,
                "ai_questions": ai,
                "ai_reviews_saved": 2 * (original - ai) if state["status"] == "remaining" else 0,
                "root_causes": dict(sorted(causes.items())),
                "blockers": compact_blockers(state["blockers"]),
            })
    return rows


def compact_blockers(blockers, limit=8):
    blockers = list(blockers)
    if len(blockers) <= limit:
        return blockers
    return blockers[:limit] + [f"{len(blockers) - limit} additional blockers; see gatekeeper.json"]


def private_output(path):
    p = private_path(path)
    require(not any((parent / ".git").exists() for parent in [p, *p.parents]),
            "private output must be outside Git")
    return new_dir(p)


def enrich_scorecard(cfg, plan, rows):
    """Use recorded ingestion decisions to classify delivered quarantine causes."""
    details = {}
    for root in cfg.get("delivered_roots", []):
        for p in sorted(Path(root).rglob("SUMMARY.json")):
            try:
                doc = load(p)
            except (OSError, ValueError):
                continue
            if not isinstance(doc, dict) or doc.get("schema") != "musi-ingestion-summary-v1":
                continue
            for bundle in doc.get("bundles", []):
                for item in bundle.get("quarantine", []):
                    for m in item.get("members", []):
                        details[(m["exam_code"], m["question_key"])] = item.get("reasons", [])
    if not details:
        return rows
    for row in rows:
        code = row["exam_code"]
        if code not in plan["delivered"]:
            continue
        package = plan["delivered"][code]
        pre = plan["gates"].get(code, {}).get("pre_quarantined", {})
        causes = Counter()
        for item in load(package / "quarantined-questions.json")["questions"]:
            key = item["question_key"]
            reasons = list(pre.get(key, [])) + list(details.get((code, key), []))
            reasons.extend([item.get("reason", ""), item.get("previous_reason", "")])
            causes[ql.classify(reasons)[0]] += 1
        row["root_causes"] = dict(sorted(causes.items()))
    return rows


def plan_command(cfg, args):
    plan = build_plan(cfg)
    summary = copy.deepcopy(plan["summary"])
    summary["dry_run"] = bool(args.dry_run)
    if args.output:
        out = private_output(args.output)
        write(out / "plan.json", summary)
        write(out / "gatekeeper.json", plan["gates"])
        write(out / "dedup-links.json", plan["dedup"].clusters())
        rows = enrich_scorecard(cfg, plan, scorecard_rows(plan))
        ql.write_scorecard(out, rows, "Exam Builder v3 master catalog scorecard", master=True)
        if not args.dry_run:
            bundle_dir = new_dir(out / "bundles")
            entries = []
            for bundle in plan["bundles"]:
                bid = bundle["bundle_id"]
                jp = bundle_dir / (bid + ".bundle.json")
                mp = bundle_dir / (bid + ".bundle.md")
                jsha = write(jp, bundle)
                msha = write(mp, bp.markdown(bundle).encode())
                entries.append({
                    "bundle_id": bid, "batch": "v3", "canonical_exam": bundle["canonical_exam"],
                    "members": bundle["catalog_members"],
                    "questions_for_pass1": len(bundle["id_map"]), "triage": 0,
                    "json": jp.name, "json_sha256": jsha,
                    "markdown": mp.name, "markdown_sha256": msha, "bytes": jp.stat().st_size})
            write(bundle_dir / "INDEX.json", {
                "schema": "musi-bundle-index-v1", "bundles": entries,
                "total_pass1_questions": sum(e["questions_for_pass1"] for e in entries)})
            write(out / "bindings.json", {"schema": "exam-builder-v3-bindings-v1",
                                          "bindings": plan["bindings"]})
    else:
        require(args.dry_run, "plan requires --output unless --dry-run is used")
    print(json.dumps(summary if args.dry_run else {
        "status": "planned", "output": str(Path(args.output).resolve()),
        "exportable_bundles": summary["exportable_bundles"],
        "savings": summary["savings"], "new_model_calls": 0},
        ensure_ascii=False, indent=2, sort_keys=True))
    return 0


def scorecard_command(cfg, args):
    plan = build_plan(cfg)
    rows = enrich_scorecard(cfg, plan, scorecard_rows(plan))
    expected = cfg.get("expected_catalog_size")
    if expected is not None:
        require(len(rows) == expected, f"scorecard has {len(rows)} exams; expected {expected}")
    if args.output:
        out = private_output(args.output)
        ql.write_scorecard(out, rows, "Exam Builder v3 master catalog scorecard", master=True)
        write(out / "scorecard.json", {
            "schema": "exam-builder-v3-scorecard-v1", "catalog_exams": len(rows),
            "statuses": dict(sorted(Counter(r["status"] for r in rows).items())),
            "excluded": plan["summary"]["excluded"], "rows": rows, "new_model_calls": 0})
    else:
        tsv, _ = ql.render_scorecard(rows)
        sys.stdout.write(tsv)
        return 0
    print(json.dumps({"status": "complete", "catalog_exams": len(rows),
                      "statuses": dict(sorted(Counter(r["status"] for r in rows).items())),
                      "output": str(out), "new_model_calls": 0}, sort_keys=True))
    return 0


def parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    sub = ap.add_subparsers(dest="command", required=True)
    p = sub.add_parser("plan", help="Run pre-AI checks and global deduplication; export v3 bundles")
    p.add_argument("--config", required=True)
    p.add_argument("--output", help="New private output directory")
    p.add_argument("--dry-run", action="store_true", help="Measure without exporting AI bundles")
    s = sub.add_parser("scorecard", help="Generate the master catalog scorecard")
    s.add_argument("--config", required=True)
    s.add_argument("--output", help="New private output directory; omit to print TSV")
    i = sub.add_parser("ingest", help="Ingest committed v2 or v3 responses and build signed packages")
    i.add_argument("--config", required=True)
    i.add_argument("bundles", nargs="*", help="Bundle IDs; default: all bundles in the index")
    i.add_argument("--source-commit", help="Full commit SHA containing committed responses")
    i.add_argument("--output", help="New private output directory")
    i.add_argument("--validate-only", action="store_true")
    i.add_argument("--stage-delivery", action="store_true")
    v = sub.add_parser("pass2", help="Generate Pass 2 input from a v3 Pass 1 response")
    v.add_argument("--bundle", required=True)
    v.add_argument("--pass1", required=True)
    v.add_argument("--config", required=True)
    v.add_argument("--output", required=True)
    return ap


def main(argv=None):
    os.umask(0o077)
    args = parser().parse_args(argv)
    try:
        cfg = read_config(args.config)
        if args.command == "plan":
            return plan_command(cfg, args)
        if args.command == "scorecard":
            return scorecard_command(cfg, args)
        import bundle_ingest_v3
        if args.command == "pass2":
            return bundle_ingest_v3.pass2_command(cfg, args)
        return bundle_ingest_v3.main(cfg, args)
    except (OSError, ValueError, KeyError, TypeError, RuntimeError) as exc:
        print(json.dumps({"status": "failed", "error": f"{type(exc).__name__}: {exc}"}),
              file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
