#!/usr/bin/env python3
"""Checkpointed private Phase 1-4 completion with triage, signing and site checks."""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import sqlite3
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from automation_common import load, new_dir, now, policy_reason, private_path, replace, write
import automated_builder as ab
import official_snapshots
import question_triage as qt
import signed_exam_package as sp


def complete_exam(code, directory, store, cache, schema, audit_paths, output, model,
                  key_dir, trust_path, canary_runner, triage_file=None, prior=None, media_backup=None):
    output = new_dir(output)
    checkpoint = output / "checkpoint.json"
    state = {"exam_code": code, "status": "running", "started_at": now(), "steps": {}}

    def mark(step, status, **kw):
        state["steps"][step] = {"status": status, "at": now(), **kw}
        replace(checkpoint, state)

    try:
        reason = policy_reason(code)
        if reason:
            raise ValueError(reason)
        directory = Path(directory)
        initial = load(directory / "checkpoint.json")
        state["initial_counts"] = initial.get("counts", {})
        if initial.get("error"):
            raise ValueError("initial pipeline held: " + initial["error"]["reason"])
        if initial["steps"].get("authoring_and_verification", {}).get("model_error"):
            raise ab.ModelUnavailable(initial["steps"]["authoring_and_verification"]["model_error"])
        evidence = official_snapshots.verify_store(store, code)
        sp.retirement_check(store, evidence)
        mark("initial_pipeline", "pass")
        audit_paths = [Path(p) for p in audit_paths]
        if triage_file:
            data = load(triage_file)
        else:
            audit_path = output / "triage-audit.jsonl"
            audit = ab.Audit(audit_path)
            audit.add({"event": "triage_started", "exam_code": code})
            data = qt.triage([(code, directory)], store, cache, model, audit, output / "triage", prior=prior)[code]
            audit_paths.append(audit_path)
        mark("triage", "pass", recovered=len(data["recovered"]), quarantined=len(data["quarantine"]))
        package = sp.prepare(code, directory, data, store, cache, schema, audit_paths, output / "package", media_backup=media_backup)
        mark("content_validation", "pass")
        result = sp.sign_package(package, key_dir, trust_path, canary_runner)
        sp.verify_package(package, trust_path)
        mark("signed_phases", "pass")
        state.update(status="complete", result=result, package=str(package))
    except ab.ModelUnavailable as e:
        state.update(status="paused", error=str(e))
    except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError, sqlite3.Error) as e:
        state.update(status="held", error=f"{type(e).__name__}: {e}")
    state["finished_at"] = now()
    replace(checkpoint, state)
    return state


def parser():
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--job", required=True)
    ap.add_argument("--evidence-store", required=True)
    ap.add_argument("--cache", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--keys", required=True)
    ap.add_argument("--trust", required=True)
    ap.add_argument("--prior-triage", action="append", nargs=3, metavar=("DIRECTORY", "STORE", "AUDIT"))
    ap.add_argument("--prior-audit", action="append", default=[])
    ap.add_argument("--batch-size", type=int, default=60)
    ap.add_argument("--model")
    ap.add_argument("--site-root", required=True)
    ap.add_argument("--site-artisan-template", required=True)
    ap.add_argument("--site-template-root", required=True)
    ap.add_argument("--site-template-db", required=True)
    return ap


def run(args, model=None, canary_factory=None):
    import isolated_exam_canary
    job = load(args.job)
    codes = [ab.safe_code(spec["exam_code"]) for spec in job["exams"]]
    if not codes or len(set(codes)) != len(codes):
        raise ValueError("empty or duplicate exam job")
    for path in args.prior_audit:
        ab.verify_audit(path)
    out = new_dir(args.output)
    store = Path(args.evidence_store)
    official_snapshots.verify_store(store)
    sp.trust(args.trust)
    model = model or qt.TriageCodex(args.model)
    results = []
    audits = [Path(p) for p in args.prior_audit]
    prior = qt.QuarantineIndex()
    for directory, prior_store, audit in args.prior_triage or []:
        for path in sorted(Path(directory).glob("*.json")):
            if not path.name.endswith(".progress.json"):
                prior.add(path, prior_store, audit)
    failures = set()
    stopped = None
    for index, spec in enumerate(job["exams"], 1):
        code = ab.safe_code(spec["exam_code"])
        if stopped:
            results.append({"exam_code": code, "status": "not_started", "error": stopped})
            continue
        base = out / f"{index:02d}-{code}"
        base.mkdir(mode=0o700)
        try:
            reason = policy_reason(code)
            if reason:
                raise ValueError(reason)
            evidence = official_snapshots.verify_store(store, code)
            sp.retirement_check(store, evidence)
            one = {**job, "exams": [spec]}
            jp = base / "job.json"
            write(jp, one)
            # One high-reasoning triage pass handles flagged items after the low pass.
            a = ab.parser().parse_args([
                "--job", str(jp), "--evidence-store", str(store), "--cache", str(args.cache),
                "--output", str(base / "initial"), "--batch-size", str(args.batch_size),
                "--workers", "1", "--no-escalation"])
            ab.run(a, model=model, prior=prior)
            audits.append(base / "initial/audit.jsonl")
            if canary_factory:
                canary = canary_factory(base)
            else:
                canary = lambda package, base=base: isolated_exam_canary.run_canary(
                    package, base / "site-canary", args.site_root, args.site_artisan_template,
                    args.site_template_root, args.site_template_db)
            result = complete_exam(code, base / "initial" / code, store, args.cache,
                                   job["question_schema"], audits, base / "completion", model,
                                   args.keys, args.trust, canary, prior=prior)
        except ab.ModelUnavailable as e:
            result = {"exam_code": code, "status": "paused", "error": str(e)}
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError, sqlite3.Error) as e:
            result = {"exam_code": code, "status": "held", "error": f"{type(e).__name__}: {e}"}
        triage_audit = base / "completion/triage-audit.jsonl"
        if triage_audit.is_file():
            audits.append(triage_audit)
            saved = base / "completion/triage" / (code + ".json")
            if saved.is_file():
                prior.add(saved, store, triage_audit)
        if getattr(model, "stopped", None) is not None and model.stopped.is_set():
            stopped = model.stop_reason or "model stopped"
        if result["status"] == "paused":
            stopped = result.get("error") or stopped or "model stopped"
        if result["status"] == "held":
            failure = result.get("error") or "unspecified hold"
            if failure in failures:
                stopped = "Repeated failure: " + failure
            failures.add(failure)
        results.append(result)
        replace(out / "checkpoint.json", {"updated_at": now(), "stopped": stopped, "exams": results})
        print(json.dumps({"exam_code": code, "status": result["status"],
                          **({"error": result["error"]} if "error" in result else {}),
                          **({"counts": result["result"]["counts"]} if "result" in result else {})}), flush=True)
    replace(out / "checkpoint.json", {"updated_at": now(), "stopped": stopped, "exams": results})
    return results


def main(argv=None):
    os.umask(0o077)
    argv = list(sys.argv[1:] if argv is None else argv)
    if argv and argv[0] == "v2":
        import exam_builder_v2
        return exam_builder_v2.main(argv[1:])
    if argv and argv[0] == "v3":
        import exam_builder_v3
        return exam_builder_v3.main(argv[1:])
    if argv and argv[0] == "aliases":
        import canonical_aliases
        return canonical_aliases.main(argv[1:])
    args = parser().parse_args(argv)
    results = run(args)
    return 0 if results and all(r["status"] == "complete" for r in results) else 2


if __name__ == "__main__":
    raise SystemExit(main())
