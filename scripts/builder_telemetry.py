#!/usr/bin/env python3
"""Secret scanning and structured usage telemetry for private exam builds."""
from __future__ import annotations

import argparse
from collections import Counter
import json
import os
from pathlib import Path
import re
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from automation_common import load, sha, write

PATTERNS = {
    "private_key": re.compile(rb"-----BEGIN [A-Z0-9 -]*PRIVATE KEY(?: BLOCK)?-----"),
    "putty_private_key": re.compile(rb"PuTTY-" + rb"User-Key-File-"),
    "github_token": re.compile(rb"\b(?:gh[pousr]_[A-Za-z0-9_]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
    "aws_access_key": re.compile(rb"\b(?:AKIA|ASIA)[A-Z0-9]{16}\b"),
    "openai_key": re.compile(rb"\bsk-(?:proj-|svcacct-)?[A-Za-z0-9_-]{32,}"),
    "slack_token": re.compile(rb"\bxox[baprs]-[A-Za-z0-9-]{10,}"),
    "private_jwk": re.compile(rb'"kty"\s*:\s*"(?:RSA|EC|OKP)"[^}]*"d"\s*:', re.I),
    "url_credentials": re.compile(rb"https?://[^\s/:@]+:[^\s/@]{8,}@"),
}


def scan_blob(name, data):
    findings = []
    p = Path(name)
    if p.name.endswith((".secret.b64", ".pem.key")) or p.name in {".env", "id_rsa", "id_ed25519"}:
        findings.append({"path": str(name), "kind": "sensitive_filename"})
    for kind, pattern in PATTERNS.items():
        if pattern.search(data):
            findings.append({"path": str(name), "kind": kind})
    return findings


def scan_tree(root):
    root = Path(root)
    if root.is_symlink() or not root.exists():
        raise ValueError("secret scan requires an existing regular path")
    files = [root] if root.is_file() else sorted(root.rglob("*"))
    findings = []
    count = 0
    for p in files:
        if p.is_symlink():
            raise ValueError("symlink rejected by secret scan")
        if p.is_dir():
            continue
        if not p.is_file():
            raise ValueError("nonregular file rejected by secret scan")
        count += 1
        name = p.name if root.is_file() else p.relative_to(root).as_posix()
        findings.extend(scan_blob(name, p.read_bytes()))
    return {"schema": "secret-scan-v1", "status": "fail" if findings else "pass",
            "files_scanned": count, "findings": findings}


def scan_staged(repo):
    def git(*args):
        return subprocess.check_output(["git", "--no-replace-objects", "-C", str(repo), *args],
                                       stderr=subprocess.DEVNULL)
    raw = git("diff", "--cached", "--name-only", "--diff-filter=ACMR", "-z")
    findings = []
    count = 0
    for name in raw.split(b"\0"):
        if not name:
            continue
        path = name.decode("utf-8")
        data = git("show", ":" + path)
        count += 1
        findings.extend(scan_blob(path, data))
    return {"schema": "secret-scan-v1", "status": "fail" if findings else "pass",
            "files_scanned": count, "findings": findings}


def require_clean(root):
    result = scan_tree(root)
    if result["status"] != "pass":
        kinds = sorted({f["kind"] for f in result["findings"]})
        raise ValueError("secret scan failed: " + ", ".join(kinds))
    return result


def integer(value):
    return value if type(value) is int and value >= 0 else 0


def telemetry(audit_paths, resolution=None, exams=None):
    import automated_builder as ab
    usage = Counter()
    roles = Counter()
    efforts = Counter()
    prefixes = Counter()
    reused_responses = 0
    unavailable = 0
    seen = set()
    questions_sent = 0
    for path in audit_paths:
        for row in ab.verify_audit(path):
            event = row.get("event")
            if event == "model_run":
                rid = row.get("run_id")
                if rid in seen:
                    continue
                seen.add(rid)
                roles[row.get("role", "unknown")] += 1
                efforts[row.get("effort", "unknown")] += 1
                if row.get("prefix_sha256"):
                    prefixes[row["prefix_sha256"]] += 1
                questions_sent += integer(row.get("items"))
                u = row.get("usage") or {}
                for key in ("input_tokens", "cached_input_tokens", "output_tokens", "reasoning_output_tokens"):
                    usage[key] += integer(u.get(key))
                if "reasoning_output_tokens" not in u:
                    usage["reasoning_output_tokens"] += integer(u.get("reasoning_tokens"))
            elif event == "model_response_reused":
                reused_responses += 1
            elif event == "model_unavailable":
                unavailable += 1
    exams = exams or []
    cache_hits = sum(integer(e.get("cache_hits")) for e in exams)
    alias_reused = sum(integer(e.get("alias_reused_questions")) for e in exams)
    summary = (resolution or {}).get("summary", {})
    inp = usage["input_tokens"]
    total = integer(summary.get("question_occurrences"))
    unique = integer(summary.get("unique_questions_within_canonical_exams"))
    savings = {
        "alias_exam_builds_avoided": integer(summary.get("alias_entries_saved")),
        "question_occurrences": total,
        "unique_questions_within_canonical_exams": unique,
        "duplicate_question_occurrences_avoided": max(0, total - unique),
        "duplicate_question_reduction_ratio": round(max(0, total - unique) / total, 6) if total else None,
        "transferred_signed_decisions": sum(integer(e.get("transferred_decisions")) for e in exams),
    }
    return {
        "schema": "exam-builder-telemetry-v1",
        "savings": savings,
        "model_calls": sum(roles.values()),
        "calls_by_role": dict(sorted(roles.items())),
        "calls_by_reasoning_effort": dict(sorted(efforts.items())),
        "question_items_sent": questions_sent,
        "tokens": {k: usage[k] for k in ("input_tokens", "cached_input_tokens",
                                        "output_tokens", "reasoning_output_tokens")},
        "cached_input_token_ratio": round(usage["cached_input_tokens"] / inp, 6) if inp else None,
        "static_prefix_calls": dict(sorted(prefixes.items())),
        "checkpoint_responses_reused": reused_responses,
        "model_interruptions": unavailable,
        "automatic_retries": 0,
        "cache_hits": cache_hits,
        "alias_reused_questions": alias_reused,
        "catalog": summary,
        "exams": exams,
        "promoted": False,
        "published": False,
    }


def main(argv=None):
    os.umask(0o077)
    ap = argparse.ArgumentParser(description=__doc__)
    sub = ap.add_subparsers(dest="action", required=True)
    a = sub.add_parser("scan")
    a.add_argument("path")
    a.add_argument("--staged", action="store_true")
    b = sub.add_parser("report")
    b.add_argument("--audit", action="append", required=True)
    b.add_argument("--output", required=True)
    args = ap.parse_args(argv)
    try:
        if args.action == "scan":
            result = scan_staged(args.path) if args.staged else scan_tree(args.path)
        else:
            result = telemetry(args.audit)
            write(args.output, result)
        print(json.dumps(result, sort_keys=True))
        return 0 if result.get("status") != "fail" else 2
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as e:
        print(json.dumps({"status": "failed", "error": str(e)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
