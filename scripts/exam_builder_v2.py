#!/usr/bin/env python3
"""Single-command deterministic Phase 1-4 exam builder with canonical alias reuse.

Outputs are private review packages. This command never promotes, publishes,
or imports into a live site.
"""
from __future__ import annotations

import argparse
import copy
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from automation_common import load, new_dir, now, policy_reason, private_path, replace, safe_code, sha, write
import alias_reuse
import automated_builder as ab
import builder_telemetry as bt
import canonical_aliases as ca
import official_snapshots
import preflight_hygiene
import prompt_router as pr
import question_reuse as qr
import question_triage as qt
import signed_exam_package as sp
import vendor_syllabus

ERRORS = (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError, sqlite3.Error)


def parser():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--job", required=True)
    src = ap.add_mutually_exclusive_group(required=True)
    src.add_argument("--evidence-store")
    src.add_argument("--snapshot-manifest")
    ap.add_argument("--manifest-sha256")
    ap.add_argument("--max-age-days", type=int, default=90)
    ap.add_argument("--cache", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--keys", required=True)
    ap.add_argument("--trust", required=True)
    ap.add_argument("--offline", "--cache-only", dest="offline", action="store_true",
                    help="Make no model calls; use verified cache and signed prior packages")
    ap.add_argument("--model")
    ap.add_argument("--batch-size", type=int, default=pr.DEFAULT_BATCH_SIZE)
    ap.add_argument("--token-budget", type=int, default=pr.DEFAULT_TOKEN_BUDGET)
    ap.add_argument("--select", action="append", default=[], help="Select an exam code; repeatable")
    ap.add_argument("--prior-package", action="append", default=[],
                    help="Previously signed package whose verified decisions may be reused")
    ap.add_argument("--prior-audit", action="append", default=[])
    ap.add_argument("--resume", help="Previous v2 output directory to resume without retrying completed calls")
    ap.add_argument("--media-backup-root", help="Directory of hash-inventoried original media backups")
    ap.add_argument("--media-backups", help="JSON mapping exam codes to pinned media backup objects")
    ap.add_argument("--site-root", required=True)
    ap.add_argument("--site-artisan-template", required=True)
    ap.add_argument("--site-template-root", required=True)
    ap.add_argument("--site-template-db", required=True)
    return ap


def copy_store(source, destination):
    source = Path(source)
    bundle = official_snapshots.verify_store(source)
    out = new_dir(destination)
    write(out / "evidence.json", bundle)
    for h in sorted({e["source"]["sha256"] for e in bundle["exams"].values()}):
        blob = (source / "snapshots" / (h + ".bin")).read_bytes()
        if sha(blob) != h:
            raise ValueError("official snapshot changed")
        write(out / "snapshots" / (h + ".bin"), blob)
    # Copy only proof bytes pinned by release-controlled approvals. Missing proof
    # remains fatal if a source actually needs rename admission; no broad copy.
    import source_issuer_identity
    import content_pack
    for code in bundle["exams"]:
        approval = source_issuer_identity.entry(code)
        if approval is None:
            continue
        digest = approval["faq_sha256"]
        proof = source_issuer_identity.proof_file(source, digest, optional=True)
        if proof is None:
            continue
        blob = content_pack.read(proof)
        if sha(blob) != digest:
            raise ValueError("issuer rename proof bytes changed")
        write(out / "issuer-renames" / proof.name, blob)
    return out


def share_evidence(store, group):
    """Give aliases without evidence the canonical member's verified syllabus."""
    store = Path(store)
    bundle = load(store / "evidence.json")
    members = group["members"]
    available = [c for c in members if c in bundle["exams"]]
    if not available:
        raise ValueError("official evidence missing for canonical group")
    source_code = available[0]
    source = official_snapshots.verify_store(store, source_code)
    changed = False
    for code in members:
        if code not in bundle["exams"]:
            e = copy.deepcopy(source)
            e["exam_code"] = code
            bundle["exams"][code] = e
            changed = True
        elif not alias_reuse.compatible(source, bundle["exams"][code]):
            raise ValueError("alias official evidence differs: " + code)
    if changed:
        replace(store / "evidence.json", bundle)
    for code in members:
        official_snapshots.verify_store(store, code)
    return source


def empty_triage(code, directory, evidence):
    path = Path(directory) / "phase1/private-draft.site-format.v2.json"
    return {"exam_code": code, "source_directory": str(directory),
            "phase1_draft_sha256": sha(path.read_bytes()),
            "evidence_sha256": evidence["source"]["sha256"],
            "recovered": {}, "quarantine": {}, "media": {}}


def audit_rows_for_packages(packages):
    """Extract original provenance records into private audit files is unnecessary:
    signed packages embed source_audit rows, which are converted by provenance_file."""
    return packages


def provenance_file(package, output):
    """Rebuild a hash-chained audit containing the original records embedded in a signed package."""
    rows = ab.verify_audit(Path(package) / "audit.jsonl")
    private_path(output).parent.mkdir(parents=True, exist_ok=True, mode=0o700)
    audit = ab.Audit(output)
    for row in rows:
        if row.get("event") == "source_audit":
            record = row["record"]
            # Preserve the original record exactly; the package collector reads these wrappers.
            audit.add({"event": "embedded_source_audit", "record": record})
    return output


def run(args, model=None, canary_factory=None, prepackage=None):
    import isolated_exam_canary

    if not 1 <= args.batch_size <= 120:
        raise ValueError("invalid batch size")
    if args.token_budget < 1:
        raise ValueError("invalid token budget")
    job = load(args.job)
    if (not isinstance(job, dict) or not {"schema", "question_schema", "exams"} <= set(job)
            or set(job) - {"schema", "question_schema", "exams", "ocr"}
            or job["schema"] != "automated-builder-job-v1"
            or not isinstance(job["exams"], list) or not job["exams"]):
        raise ValueError("invalid automation job")
    codes = [safe_code(s["exam_code"]) for s in job["exams"]]
    if len(codes) != len(set(codes)):
        raise ValueError("duplicate exam in job")
    for spec in job["exams"]:
        if (not isinstance(spec, dict) or set(spec) - ab.EXAM_FIELDS
                or not {"exam_code", "manifest", "source_dir"} <= set(spec)):
            raise ValueError("invalid exam job")
    if args.select:
        unknown = set(args.select) - set(codes)
        if unknown:
            raise ValueError("unknown selected exam: " + ", ".join(sorted(unknown)))
        job = {**job, "exams": [s for s in job["exams"] if s["exam_code"] in set(args.select)]}

    private_path(args.cache)
    sp.trust(args.trust)
    out = new_dir(args.output)
    audit = ab.Audit(out / "audit.jsonl")
    audit.add({"event": "v2_started", "job_sha256": sha(Path(args.job).read_bytes()),
               "offline": bool(args.offline)})
    audit.journal = pr.journal_path(args.cache)
    audit.resume_responses = bool(args.resume)
    if args.resume:
        previous = private_path(args.resume)
        old = load(previous / "checkpoint.json")
        if old.get("schema") != "exam-builder-v2-run":
            raise ValueError("resume directory is not a v2 run")
        if old.get("job_sha256") != sha(Path(args.job).read_bytes()):
            raise ValueError("resume job differs from previous run")
        ab.verify_audit(previous / "audit.jsonl")

    if args.snapshot_manifest:
        official_snapshots.ingest(args.snapshot_manifest, out / "official-evidence",
                                  args.max_age_days, args.manifest_sha256, skip_retired=True)
        store = out / "official-evidence"
    else:
        # Work on a private copy so sharing syllabus evidence never changes the input store.
        store = copy_store(args.evidence_store, out / "official-evidence")

    bundle = load(store / "evidence.json")
    filtered = {x["exam_code"]: x["reason"] for x in bundle.get("filtered_retired", [])}
    entries = ca.from_job(job, store)
    resolution = ca.resolve(entries, cache=args.cache if Path(args.cache).exists() else None)
    write(out / "aliases.json", resolution)
    specs = {s["exam_code"]: s for s in job["exams"]}
    swaps = preflight_hygiene.detect_swaps(job)
    write(out / "intake-check.json", swaps)
    intake = {r["exam_code"]: r for r in swaps["exams"]}

    results = {}
    for item in resolution["excluded"]:
        results[item["exam_code"]] = {"exam_code": item["exam_code"], "status": "excluded",
                                      "error": item["reason"]}

    prior_packages = [alias_reuse.SignedDecisions(p, args.trust) for p in args.prior_package]
    audits = [Path(p) for p in args.prior_audit]
    for p in audits:
        ab.verify_audit(p)
    if args.resume:
        audits.append(Path(args.resume) / "audit.jsonl")
    # Recover original provenance for cache entries created by earlier v2 runs.
    # Signing still verifies every record; a missing audit leaves the exam held.
    for previous_audit in pr.registered_audits(args.cache):
        if previous_audit.is_file() and previous_audit not in audits:
            ab.verify_audit(previous_audit)
            audits.append(previous_audit)
    audits.append(out / "audit.jsonl")
    pr.register_audit(args.cache, out / "audit.jsonl")
    for i, decision in enumerate(prior_packages):
        audits.append(provenance_file(decision.root, out / "prior-provenance" / f"{i + 1}.jsonl"))

    if args.offline:
        if model is not None:
            raise ValueError("offline mode cannot use a model")
    elif model is None:
        model = qt.TriageCodex(args.model)

    with qr.ReuseCache(args.cache):
        pass

    explicit_backups = load(args.media_backups) if args.media_backups else {}
    if not isinstance(explicit_backups, dict):
        raise ValueError("media backups must be a JSON object")

    phase_dir = new_dir(out / "phase1")
    final_dir = new_dir(out / "exams")
    stopped = None
    failures = set()
    telemetry_exams = []

    def save_checkpoint():
        replace(out / "checkpoint.json", {
            "schema": "exam-builder-v2-run", "updated_at": now(), "stopped": stopped,
            "job_sha256": sha(Path(args.job).read_bytes()),
            "exams": [results[c] for c in specs if c in results]})

    def pipeline(directory, use_model=None):
        p = ab.Pipeline(job, directory, args.cache, use_model, audit, store,
                        batch_size=args.batch_size, escalate=False)
        p.token_budget = args.token_budget
        p.journal = audit.journal
        p.resume_responses = audit.resume_responses
        p.hygiene = True
        p.media_backup_root = args.media_backup_root
        p.media_backups = copy.deepcopy(explicit_backups)
        p.alias_members = {c: g["members"] for g in resolution["groups"] for c in g["members"]}
        return p

    # Filter every known retired or excluded exam before starting any AI work.
    active_groups = []
    for group in resolution["groups"]:
        members = []
        for code in group["members"]:
            reason = None
            status = "held"
            try:
                reason = policy_reason(code)
                if reason:
                    status = "excluded"
                elif code in filtered:
                    reason, status = filtered[code], "retired"
                elif code in group["retired_members"]:
                    reason, status = "catalog metadata states that the exam is retired", "retired"
                elif intake[code]["status"] != "pass":
                    reason = "intake identity check failed: " + ", ".join(
                        f["kind"] for f in intake[code]["findings"])
                elif code in bundle["exams"]:
                    e = official_snapshots.verify_store(store, code)
                    try:
                        sp.retirement_check(store, e)
                    except ValueError as exc:
                        if "retired" in str(exc) or "availability ended" in str(exc):
                            status = "retired"
                        reason = str(exc)
            except ERRORS as exc:
                reason = f"{type(exc).__name__}: {exc}"
            if reason:
                results[code] = {"exam_code": code, "status": status, "error": reason}
            else:
                members.append(code)
        if members:
            active_groups.append({**group, "members": members, "canonical_exam": members[0],
                                  "aliases": members[1:]})

    # A retired official source applies to aliases that would otherwise share it.
    retired_codes = {c for c, r in results.items() if r["status"] == "retired"}
    for group in list(active_groups):
        original = next(g for g in resolution["groups"] if set(group["members"]) <= set(g["members"]))
        retired_here = retired_codes & set(original["members"])
        if retired_here:
            for code in group["members"]:
                results[code] = {"exam_code": code, "status": "retired",
                                 "error": "alias retired: " + ", ".join(sorted(retired_here))}
            active_groups.remove(group)

    save_checkpoint()

    for group in active_groups:
        canonical = group["canonical_exam"]
        members = group["members"]
        if stopped:
            for code in members:
                results[code] = {"exam_code": code, "status": "not_started", "error": stopped}
            continue
        base = new_dir(out / ("group-" + canonical))
        try:
            share_evidence(store, group)
            evidence = official_snapshots.verify_store(store, canonical)
            write(base / "syllabus.json", vendor_syllabus.from_store(store, canonical))

            prep = pipeline(phase_dir)
            prepared = {}
            for code in members:
                prep.phase1_only = True
                state = prep.run_exam(specs[code])
                if state["status"] == "phase1_ready":
                    prepared[code] = phase_dir / code
                else:
                    results[code] = {"exam_code": code, "status": "held",
                                     "error": (state.get("error") or {}).get("reason", "phase 1 held")}
            if not prepared:
                raise ValueError("no exam in canonical group passed phase 1")
            members = [c for c in members if c in prepared]
            canonical = members[0]
            evidence = official_snapshots.verify_store(store, canonical)
            scope = ab.scope_for(evidence)
            backups = prep.media_backups

            sources = [s for s in prior_packages if alias_reuse.compatible(s.evidence, evidence)]
            # Only reuse decisions from the same exam or a member of this resolved group.
            original_members = set(next(g for g in resolution["groups"]
                                        if canonical in g["members"])["members"])
            sources = [s for s in sources if s.code in original_members or
                       any(ca.normalize_title(s.evidence["official_title"], s.evidence["vendor"]) ==
                           ca.normalize_title(evidence["official_title"], evidence["vendor"])
                           for _ in [0])]

            drafts = {c: load(prepared[c] / "phase1/private-draft.site-format.v2.json") for c in members}
            hygiene = {c: load(prepared[c] / "preflight-hygiene.json") for c in members}
            combined_conflicts, _ = qr.conflict_hashes(drafts)

            # Build one union. Questions already decided by signed packages are not sent to AI.
            union = {}
            normalized_seen = {}
            cache_hits = 0
            prior_hits = 0
            with qr.ReuseCache(args.cache) as cache:
                for code in members:
                    for q in drafts[code]["questions"]:
                        h = qr.question_hash(q)
                        if q["question_key"] in hygiene[code]["quarantine"]:
                            continue
                        if not qr.reusable(q) or h in combined_conflicts:
                            continue
                        decided = any(s.match(code, q) for s in sources)
                        if decided:
                            prior_hits += 1
                            continue
                        rec = cache.get(q, scope)
                        if (rec and rec["audit"]["evidence_sha256"] == evidence["source"]["sha256"]
                                and rec["domain"] in {d["name"] for d in evidence["domains"]}):
                            cache_hits += 1
                            continue
                        nk = ca.alias_question_hash(q, code)
                        if nk in normalized_seen:
                            continue
                        normalized_seen[nk] = h
                        union[h] = q

            flagged = {}
            accepted = {}
            if model is not None and union:
                ai = pipeline(base, model)
                pending = list(union)
                for ids in ai.batches(pending, union, evidence):
                    batch = {h: union[h] for h in ids}
                    try:
                        ok, bad = ai.author_verify(canonical, evidence, batch, "low")
                    except ValueError as exc:
                        ok, bad = {}, {h: "invalid_model_response: " + str(exc) for h in batch}
                    accepted.update(ok)
                    flagged.update(bad)
                    with qr.ReuseCache(args.cache) as cache:
                        for h, a in ok.items():
                            cache.put(union[h], scope, a["domain"], a["explanation"], a["audit"])
                    replace(base / "ai-checkpoint.json", {
                        "status": "running", "canonical_exam": canonical,
                        "accepted": sorted(accepted), "flagged": flagged,
                        "pending": [h for h in pending if h not in accepted and h not in flagged]})
                hard = [h for h in pending if h in flagged]
                for ids in ai.batches(hard, union, evidence):
                    batch = {h: union[h] for h in ids}
                    feedback = {f"q{i + 1}": flagged[h] for i, h in enumerate(batch)}
                    effort = pr.route(feedback.values())
                    try:
                        ok, bad = ai.author_verify(canonical, evidence, batch, effort, feedback)
                    except ValueError as exc:
                        ok, bad = {}, {h: "invalid_model_response: " + str(exc) for h in batch}
                    accepted.update(ok)
                    with qr.ReuseCache(args.cache) as cache:
                        for h, a in ok.items():
                            cache.put(union[h], scope, a["domain"], a["explanation"], a["audit"])
                            flagged.pop(h, None)
                    flagged.update(bad)
                replace(base / "ai-checkpoint.json", {
                    "status": "complete", "canonical_exam": canonical,
                    "accepted": sorted(accepted), "flagged": flagged, "pending": []})

            # Materialize each exam from the shared verified cache, without model calls.
            final = pipeline(final_dir)
            final.prepared = dict(prepared)
            final.media_backups = copy.deepcopy(backups)
            directories = {}
            for code in members:
                local_flags = {}
                for q in drafts[code]["questions"]:
                    h = qr.question_hash(q)
                    nk = ca.alias_question_hash(q, code)
                    representative = normalized_seen.get(nk, h)
                    if representative in flagged:
                        local_flags[h] = flagged[representative]
                    if h in combined_conflicts:
                        local_flags[h] = "conflicting_answers"
                final.initial_flags[code] = local_flags
                state = final.run_exam(specs[code])
                directory = final_dir / code
                if not (directory / "question-holds.json").is_file():
                    results[code] = {"exam_code": code, "status": "held",
                                     "error": (state.get("error") or {}).get("reason", "content pipeline held")}
                    continue
                directories[code] = directory

            transferred = {}
            unresolved = {}
            for code, directory in directories.items():
                transferred[code], unresolved[code] = alias_reuse.transfer(
                    code, directory, store, sources, base / "transferred" / code,
                    media_backup=backups.get(code))

            # Reuse verified cache entries for questions not covered by prior packages.
            with qr.ReuseCache(args.cache) as cache:
                for code in directories:
                    by_key = {q["question_key"]: q for q in drafts[code]["questions"]}
                    remaining = []
                    for key in unresolved[code]:
                        q = by_key[key]
                        rec = cache.get(q, scope)
                        if (rec and rec["audit"]["evidence_sha256"] == evidence["source"]["sha256"]
                                and not qt.needs_visual(q)
                                and qr.question_hash(q) not in combined_conflicts):
                            continue
                        remaining.append(key)
                    unresolved[code] = remaining

            # Questions that still need review are triaged together once per canonical group.
            needs = {c: set(unresolved[c]) for c in directories}
            triage_result = {}
            if any(needs.values()):
                if model is not None:
                    skip = {}
                    for code in directories:
                        all_keys = {q["question_key"] for q in drafts[code]["questions"]}
                        skip[code] = all_keys - needs[code]
                    try:
                        triage_result = qt.triage(
                            [(c, directories[c]) for c in directories], store, args.cache, model, audit,
                            base / "triage", batch_size=args.batch_size, token_budget=args.token_budget,
                            skip=skip)
                    except ab.ModelUnavailable:
                        replace(base / "triage-checkpoint.json", {
                            "status": "paused", "canonical_exam": canonical,
                            "unresolved": {c: sorted(v) for c, v in needs.items()},
                            "retried": False, "at": now()})
                        raise
                for code in directories:
                    data = transferred[code]
                    tri = triage_result.get(code)
                    holds = load(directories[code] / "question-holds.json")
                    for key in sorted(needs[code]):
                        if tri and key in tri["recovered"]:
                            data["recovered"][key] = tri["recovered"][key]
                            if key in tri["media"]:
                                data["media"][key] = tri["media"][key]
                        elif tri and key in tri["quarantine"]:
                            data["quarantine"][key] = tri["quarantine"][key]
                        else:
                            # A cached visual question may still require visual verification.
                            data["quarantine"][key] = {
                                "reason": ("Offline: no verified cached decision. "
                                           + holds.get(key, "verification required")),
                                "previous_reason": holds.get(key, "")}

            group_canonical_decisions = None
            for code, directory in directories.items():
                try:
                    data = transferred[code]
                    # Later aliases reuse the canonical package produced in this same run.
                    if group_canonical_decisions is not None:
                        current, missing = alias_reuse.transfer(
                            code, directory, store, [group_canonical_decisions],
                            base / "canonical-transfer" / code, media_backup=backups.get(code))
                        # Preserve canonical decisions for every matching question.
                        merged = current
                        for key in missing:
                            if key in data["recovered"]:
                                merged["recovered"][key] = data["recovered"][key]
                            elif key in data["quarantine"]:
                                merged["quarantine"][key] = data["quarantine"][key]
                            if key in data["media"]:
                                merged["media"][key] = data["media"][key]
                            if key in data.get("alias_bindings", {}):
                                merged.setdefault("alias_bindings", {})[key] = data["alias_bindings"][key]
                        data = merged

                    if prepackage is not None:
                        # Additional v3 restrictions run before package preparation and signing.
                        data = prepackage(code, directory, data, evidence, args.cache)
                    completion = new_dir(base / code)
                    triage_path = completion / "triage.json"
                    write(triage_path, data)
                    package = sp.prepare(
                        code, directory, data, store, args.cache, job["question_schema"],
                        audits, completion / "package", media_backup=backups.get(code))
                    pre_scan = bt.require_clean(package)
                    if canary_factory:
                        canary = canary_factory(base / code)
                    else:
                        canary = lambda package, code=code: isolated_exam_canary.run_canary(
                            package, base / code / "site-canary", args.site_root,
                            args.site_artisan_template, args.site_template_root, args.site_template_db)
                    signed = sp.sign_package(package, args.keys, args.trust, canary)
                    verified = sp.verify_package(package, args.trust)
                    post_scan = bt.require_clean(package)
                    if group_canonical_decisions is None:
                        group_canonical_decisions = alias_reuse.SignedDecisions(package, args.trust)
                    reused = sum(1 for section in ("recovered", "quarantine")
                                 for item in data[section].values() if item.get("reused_from"))
                    initial = load(directory / "checkpoint.json")
                    result = {
                        "exam_code": code, "canonical_exam": canonical, "status": "complete",
                        "package": str(package), "counts": verified["counts"],
                        "phases": signed["phases"], "signatures_verified": len(sp.SIGNERS),
                        "site_checks": load(package / "site-import.json")["checks"],
                        "secret_scan": {"before_signing": pre_scan["status"],
                                        "after_signing": post_scan["status"]},
                        "cache_hits": initial.get("counts", {}).get("cache_hits", 0),
                        "transferred_decisions": reused,
                        "alias_reused_questions": reused if code != canonical else 0,
                    }
                    results[code] = result
                    telemetry_exams.append({k: result[k] for k in (
                        "exam_code", "canonical_exam", "counts", "cache_hits",
                        "transferred_decisions", "alias_reused_questions")})
                except ERRORS as exc:
                    results[code] = {"exam_code": code, "canonical_exam": canonical, "status": "held",
                                     "error": f"{type(exc).__name__}: {exc}"}
        except ab.ModelUnavailable as exc:
            stopped = str(exc) or "model stopped"
            for code in members:
                if code not in results:
                    results[code] = {"exam_code": code, "canonical_exam": canonical,
                                     "status": "paused", "error": stopped}
            replace(base / "paused.json", {"status": "paused", "error": stopped,
                                           "retried": False, "at": now()})
        except ERRORS as exc:
            for code in members:
                if code not in results:
                    results[code] = {"exam_code": code, "canonical_exam": canonical, "status": "held",
                                     "error": f"{type(exc).__name__}: {exc}"}

        for code in group["members"]:
            r = results.get(code)
            if r and r["status"] == "held":
                failure = r.get("error") or "unspecified hold"
                if failure in failures and not stopped:
                    stopped = "Repeated failure: " + failure
                failures.add(failure)
        save_checkpoint()
        for code in group["members"]:
            if code in results:
                r = results[code]
                print(json.dumps({"exam_code": code, "status": r["status"],
                                  **({"counts": r["counts"]} if "counts" in r else {}),
                                  **({"error": r["error"]} if "error" in r else {})}), flush=True)

    save_checkpoint()
    report = bt.telemetry([out / "audit.jsonl"], resolution, telemetry_exams)
    report["offline"] = bool(args.offline)
    report["statuses"] = {c: results[c]["status"] for c in specs if c in results}
    write(out / "telemetry.json", report)
    return [results[c] for c in specs if c in results]


def main(argv=None):
    os.umask(0o077)
    args = parser().parse_args(argv)
    try:
        results = run(args)
    except ERRORS as exc:
        print(json.dumps({"status": "failed", "error": str(exc)}), file=sys.stderr)
        return 2
    return 0 if results and all(r["status"] in ("complete", "excluded", "retired") for r in results) else 2


if __name__ == "__main__":
    raise SystemExit(main())
