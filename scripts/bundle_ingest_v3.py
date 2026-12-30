#!/usr/bin/env python3
"""Configurable offline ingestion for Musi v2 and v3 bundles.

All responses must be committed to the configured review repository. This module
reuses the existing v2 signing and isolated site pipeline and never calls a model.
"""
from __future__ import annotations

import copy
from collections import defaultdict
from contextlib import closing
from datetime import datetime, timezone
import fcntl
import json
import os
from pathlib import Path, PurePosixPath
import re
import shutil
import sqlite3
import subprocess
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from automation_common import load, new_dir, objhash, policy_reason, private_path, replace, sha, write
from canonical_package import canonical_text, strict_loads
import alias_reuse
import automated_builder as ab
import bundle_protocol_v3 as bp
import builder_telemetry as bt
import canonical_aliases as ca
import exam_builder_v2 as v2
import fleet_recovery as fr
import global_dedup as gd
import official_snapshots
import pre_ai_gatekeeper as gate
import prompt_router as pr
import quality_linter as ql
import question_reuse as qr
import question_triage as qt
import signed_exam_package as sp

BASELINE_SHA = "f9b2a941202bd44302f92b24a35a1e0111ed3ab7e2cf0fc30bb3886c908bac6d"
SITE_CHECKS = (
    "dry_run", "stage", "repeat", "contamination_rejection", "duplicate_seo_rejection",
    "rollback", "reimport_after_rollback", "questions_dry_run", "contamination",
    "preflight", "seo", "no_live_publication",
)
BUILDER = Path(__file__).resolve().parents[1]


def require(ok, message):
    if not ok:
        raise ValueError(message)


def git(repo, *args):
    p = subprocess.run(["git", "--no-replace-objects", "-C", str(repo), *args], capture_output=True)
    if p.returncode:
        raise ValueError("git " + args[0] + " failed: " + p.stderr.decode(errors="replace").strip())
    return p.stdout


def relative(value, reviews=False):
    require(isinstance(value, str) and bool(value), "empty relative path")
    p = PurePosixPath(value)
    require(not p.is_absolute() and ".." not in p.parts and "\\" not in value
            and ".git" not in p.parts, "unsafe relative path: " + value)
    if reviews:
        require(len(p.parts) >= 2 and p.parts[0] == "reviews", "path must be under reviews/")
    return str(p)


def blob(repo, commit, path):
    return git(repo, "show", f"{commit}:{relative(path)}")


def rows(path):
    with closing(sqlite3.connect(Path(path).resolve().as_uri() + "?mode=ro", uri=True)) as db:
        return {(h, s): (record, digest, created) for h, s, record, digest, created in
                db.execute("SELECT question_sha256,scope,record,record_sha256,created_at FROM verified")}


def backup(source, destination):
    require(Path(source).is_file() and not Path(source).is_symlink(), "cache missing or unsafe")
    require(not Path(destination).exists(), "cache backup already exists")
    fd = os.open(destination, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    os.close(fd)
    with closing(sqlite3.connect(Path(source).resolve().as_uri() + "?mode=ro", uri=True)) as src:
        with closing(sqlite3.connect(destination)) as dst:
            src.backup(dst)


def baseline(ing):
    path = Path(ing.get("baseline") or Path(ing["site_root"]) / "scripts/hardcoding/baseline.json")
    require(path.is_file() and sha(path.read_bytes()) == BASELINE_SHA, "hardcoding baseline changed")
    return path


def load_bindings(ing):
    bindings = copy.deepcopy(ing.get("bindings", {}))
    bundle_dir = Path(ing["bundle_dir"])
    sidecar = bundle_dir.parent / "bindings.json"
    if sidecar.is_file():
        doc = load(sidecar)
        require(doc.get("schema") == "exam-builder-v3-bindings-v1", "invalid bindings file")
        for bid, value in doc["bindings"].items():
            require(bid not in bindings or bindings[bid] == value, "conflicting bundle binding: " + bid)
            bindings[bid] = value
    return bindings


def member_directory(binding, code):
    if code in binding.get("preflights", {}):
        return Path(binding["preflights"][code])
    require(binding.get("preflight"), "preflight missing for " + code)
    p = Path(binding["preflight"])
    candidate = p / "phase1" / code
    return candidate if candidate.is_dir() else p


def evidence_for_members(store, canonical, members):
    syllabus = bp.official_domains(store, canonical)
    data = load(Path(store) / "evidence.json")["exams"]
    evidence = official_snapshots.verify_store(store, canonical)
    for code in members:
        require(not policy_reason(code), "excluded exam: " + code)
        if code in data:
            other = official_snapshots.verify_store(store, code)
            require(alias_reuse.compatible(evidence, other), "alias evidence differs: " + code)
    return syllabus, evidence


def verify_exact_private_variant_source(code, job, draft, result):
    """Bind an explicitly scoped original variant to its immutable private source."""
    from content_pack import EXACT_SYLLABUS_PRIVATE_VARIANTS
    binding = EXACT_SYLLABUS_PRIVATE_VARIANTS.get(code)
    if binding is None:
        return
    specs = [spec for spec in job["exams"] if spec["exam_code"] == code]
    require(len(specs) == 1, "exact private variant job identity mismatch")
    spec = specs[0]
    manifest = Path(spec["manifest"])
    require(sha(manifest.read_bytes()) == binding["source_manifest_sha256"],
            "exact private variant manifest hash mismatch")
    m = load(manifest)
    require(m["exam_code"] == code and m["pdf_files"] == [{
        "name": binding["source_pdf_name"], "sha256": binding["source_pdf_sha256"],
        "bytes": binding["source_pdf_bytes"]}], "exact private variant source identity mismatch")
    source = Path(spec["source_dir"]) / binding["source_pdf_name"]
    require(source.is_file() and source.stat().st_size == binding["source_pdf_bytes"]
            and sha(source.read_bytes()) == binding["source_pdf_sha256"],
            "exact private variant source hash mismatch")
    require(result.get("phase1_draft_sha256") == binding["draft_sha256"]
            and result.get("source_verification_sha256") == binding["source_verification_sha256"],
            "exact private variant recovery hash mismatch")
    ids = [f"{code}-q{i:03d}" for i in range(1, binding["question_count"] + 1)]
    require([q["question_key"] for q in draft["questions"]] == ids,
            "exact private variant stable ID mismatch")


def validate_bundle(cfg, entry, repo, commit, bindings):
    ing = cfg["ingestion"]
    bid = entry["bundle_id"]
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", bid) is not None, "invalid bundle id")
    name = entry["json"]
    require(Path(name).name == name, "invalid bundle filename")
    path = Path(ing["bundle_dir"]) / name
    bundle = load(path)
    raw = path.read_bytes()
    input_dir = relative(ing["input_dir"], reviews=True)
    output_dir = relative(ing["output_dir"], reviews=True)
    require(sha(raw) == entry["json_sha256"], bid + ": input bundle hash mismatch")
    require(blob(repo, commit, f"{input_dir}/{name}") == raw,
            bid + ": local input differs from committed input")
    require(bundle.get("schema") in (bp.V2, bp.V3) and bundle.get("bundle_id") == bid,
            bid + ": invalid input bundle")
    members = bundle["catalog_members"]
    canonical = bundle["canonical_exam"]
    require(members == entry["members"] and members and members[0] == canonical
            and canonical == entry["canonical_exam"] and len(set(members)) == len(members),
            bid + ": catalog mapping mismatch")
    for code in members:
        require(not policy_reason(code), bid + ": excluded exam " + code)
        require(code not in cfg.get("skipped", {}), bid + ": skipped exam " + code)
    require(bid in bindings, bid + ": ingestion binding missing")
    binding = bindings[bid]
    store = Path(binding["evidence_store"])
    syllabus, evidence = evidence_for_members(store, canonical, members)
    bp.validate_bundle_protocol(bundle, syllabus)
    scope = ab.scope_for(evidence)
    require(scope == bundle["deterministic_status"]["cache_scope"], bid + ": cache scope changed")

    job_path = Path(binding["job"])
    job = load(job_path)
    if binding.get("job_sha256"):
        require(sha(job_path.read_bytes()) == binding["job_sha256"], bid + ": job changed")
    require(set(members) <= {e["exam_code"] for e in job["exams"]}, bid + ": job missing exam")

    drafts, gates, directories = {}, {}, {}
    for code in members:
        directory = member_directory(binding, code)
        draft, verification, _ = gate.load_recovery(code, directory)
        result = gate.check_directory(code, directory, evidence=evidence)
        require(result["gatekeeper_status"] != "exam_held_pre_ai",
                bid + ": " + code + ": exam held before AI: " +
                "; ".join(str(h.get("question_key") or "") + " " + h["reason"]
                          for h in result["hold_reasons"]))
        verify_exact_private_variant_source(code, job, draft, result)
        if bundle["schema"] == bp.V3:
            previous = bundle["deterministic_status"]["gatekeeper"][code]
            require(previous.get("phase1_draft_sha256") == result.get("phase1_draft_sha256")
                    and previous.get("source_verification_sha256") == result.get("source_verification_sha256"),
                    bid + ": source changed after planning: " + code)
        drafts[code] = {q["question_key"]: q for q in draft["questions"]}
        gates[code] = result
        directories[code] = directory

    payload = bundle["instructions"]["pass1_author"]["payload"]
    questions = {q["id"]: q for q in payload["questions"]}
    require(len(questions) == len(payload["questions"]) == entry["questions_for_pass1"],
            bid + ": input question count mismatch")
    mapped, seen = {}, set()
    for ident, view in questions.items():
        ms = bundle["id_map"][ident]["members"]
        require(ms, bid + ": empty mapping for " + ident)
        mapped[ident] = []
        for m in ms:
            code, key = m["exam_code"], m["question_key"]
            require(code in drafts and key in drafts[code], bid + ": unknown mapped question")
            require((code, key) not in seen, bid + ": question mapped more than once")
            seen.add((code, key))
            q = drafts[code][key]
            require(qr.question_hash(q) == m["question_sha256"], bid + ": question hash changed: " + key)
            require(qr.reusable(q), bid + ": mapped question is not reusable: " + key)
            if bundle["schema"] == bp.V3:
                require(key in gates[code]["eligible_question_keys"],
                        bid + ": v3 bundle contains pre-quarantined question: " + key)
            mapped[ident].append((code, key, q))
        sc, _, source = mapped[ident][0]
        expected = ab.question_view(source, ident)
        require(all(view.get(k) == value for k, value in expected.items())
                and view.get("recorded_answers") == source["answer"]["answer_key"],
                bid + ": bundle question differs from source: " + ident)
        for code, key, q in mapped[ident]:
            require(ca.alias_question_hash(q, code) == ca.alias_question_hash(source, sc),
                    bid + ": alias question differs: " + key)

    linked = {}
    for item in bundle.get("linked_questions", []):
        code, key = item["exam_code"], item["question_key"]
        require(code in drafts and key in drafts[code], bid + ": unknown linked question")
        require((code, key) not in seen, bid + ": linked question mapped more than once")
        seen.add((code, key))
        q = drafts[code][key]
        require(qr.question_hash(q) == item["question_sha256"]
                and gd.fingerprint(q, code) == item["normalized_sha256"],
                bid + ": linked question changed: " + key)
        linked[(code, key)] = item

    if bundle["schema"] == bp.V3:
        fingerprints = [gd.fingerprint(mapped[i][0][2], mapped[i][0][0]) for i in mapped]
        require(len(fingerprints) == len(set(fingerprints)), bid + ": duplicate normalized AI questions")
        for code in members:
            for key in gates[code]["eligible_question_keys"]:
                require((code, key) in seen, bid + ": eligible question omitted from bundle: " + key)

    responses, files = {}, {}
    for pn in ("pass1", "pass2"):
        name = f"{bid}.{pn}.json"
        data = blob(repo, commit, f"{output_dir}/{name}")
        responses[pn] = strict_loads(data.decode("utf-8"))
        files[pn] = {"path": f"{output_dir}/{name}", "sha256": sha(data)}
    sources = {i: mapped[i][0][2] for i in mapped}
    checked = bp.validate_responses(bundle, responses["pass1"], responses["pass2"],
                                    sources, entry["json_sha256"])
    for pn in ("pass1", "pass2"):
        files[pn]["items"] = len(checked[pn])
    return dict(bid=bid, bundle=bundle, members=members, canonical=canonical,
                directories=directories, store=store, evidence=evidence, scope=scope,
                job_path=job_path, job=job, drafts=drafts, gates=gates, mapped=mapped,
                linked=linked, questions=questions, responses=responses, checked=checked,
                files=files, input_sha256=entry["json_sha256"])


class RecordedMusi:
    """Replay committed responses only; never produce a new verification."""

    def __init__(self, c):
        self.c = c
        self.mapping = {}

    def __call__(self, role, prompt, effort):
        require(role in ("author", "verify") and effort == "low",
                "only recorded author and verifier responses are available")
        parsed, _, payload = pr.split_prompt(prompt)
        require(parsed == role, "prompt role mismatch")
        c = self.c
        base = c["bundle"]["instructions"]["pass1_author"]["payload"]
        require(payload["exam"] == base["exam"] and payload["official_url"] == base["official_url"]
                and payload["domains"] == base["domains"]
                and "previous_review_feedback" not in payload, "unexpected replay prompt")
        pn = "pass1" if role == "author" else "pass2"
        recorded = c["checked"][pn]
        authors = c["checked"]["pass1"]
        domains = {d["id"]: d["name"] for d in c["evidence"]["domains"]}
        out = []
        for q in payload["questions"]:
            require(q["id"] in self.mapping, "unmapped replay question")
            ident = self.mapping[q["id"]]
            source = c["mapped"][ident][0][2]
            expected = ab.question_view(source, q["id"])
            require(all(q.get(k) == value for k, value in expected.items()),
                    "replay question content mismatch")
            if role == "author":
                require(q.get("recorded_answers") == source["answer"]["answer_key"],
                        "replay answer mismatch")
            else:
                a = authors[ident]
                require(ident in recorded, "missing independent verification")
                require(q.get("proposed_domain") == domains.get(a["domain_id"])
                        and q.get("proposed_explanation") == a["explanation"].strip(),
                        "replay verification content mismatch")
            item = copy.deepcopy(recorded[ident])
            item.pop("domain", None)
            item["id"] = q["id"]
            out.append(item)
        return {"items": out}, {"input_tokens": 0, "cached_input_tokens": 0,
                                "output_tokens": 0, "reasoning_output_tokens": 0}


def decide(c, audit, registry):
    domains = {d["id"]: d["name"] for d in c["evidence"]["domains"]}
    a, v = c["checked"]["pass1"], c["checked"]["pass2"]
    previous = [entry for entry in registry["runs"]
                if entry["bundle_id"] != c["bid"]
                and entry["evidence_sha256"] == c["evidence"]["source"]["sha256"]
                and entry["scope"] == c["scope"]]
    conflicts, _ = qr.conflict_hashes({
        code: {"questions": list(qs.values())} for code, qs in c["drafts"].items()})
    decisions = {}
    for ident in c["questions"]:
        x, y = a[ident], v.get(ident)
        _, _, source = c["mapped"][ident][0]
        reasons = list(c["checked"]["skipped"].get(ident, []))
        if x["needs_review"]:
            reasons.append("author_flagged: " + x["reason"])
        elif x["reason"].strip():
            reasons.append("author_reason_present: " + x["reason"])
        explanation = x["explanation"].strip()
        domain = domains.get(x["domain_id"])
        if y is None:
            reasons.append("pass2_skipped" if ident in c["checked"]["skipped"]
                           else "verifier_response_missing_or_invalid")
        else:
            if not y["domain_ok"]:
                reasons.append("domain_rejected")
            if not y["explanation_ok"]:
                reasons.append("explanation_rejected")
            if sorted(y["selected_answers"]) != sorted(source["answer"]["answer_key"]):
                reasons.append("independent_answer_disagreement")
            if y["reason"].strip() and y["reason"] != bp.POSITIVE_VERIFICATION_NOTE:
                reasons.append("verifier_reason: " + y["reason"])
        if domain is None:
            reasons.append("domain_not_official")
        for code, key, q in c["mapped"][ident]:
            h = qr.question_hash(q)
            reasons.extend(c["gates"][code]["pre_quarantined"].get(key, []))
            reasons.extend(ql.lint(q, explanation, domain, list(domains.values())))
            if h in conflicts:
                reasons.append("conflicting_answers")
            if qt.needs_visual(q):
                reasons.append("visual_verification_required: " + key)
            if canonical_text(q.get("domain")) and q["domain"] != domain:
                reasons.append("existing_domain_conflict: " + key)
            existing = fr.flat(q["answer"].get("explanation", []))
            if existing and existing != explanation:
                reasons.append("existing_explanation_conflict: " + key)
            if qr.option_order(source) != qr.option_order(q) and qr.LETTER_REF.search(explanation):
                reasons.append("reordered_options_with_letter_reference: " + key)
            if y is not None:
                try:
                    if any(i < 0 or i >= len(source["learner"]["choices"]) for i in y["selected_answers"]):
                        raise ValueError("answer index out of range")
                    selected = alias_reuse.remap_answers(source, q, y["selected_answers"])
                    if sorted(selected) != sorted(q["answer"]["answer_key"]):
                        reasons.append("alias_answer_disagreement: " + key)
                except (ValueError, IndexError):
                    reasons.append("invalid_answer_index: " + key)
            nk = ca.alias_question_hash(q, code)
            for entry in previous:
                if nk in entry["quarantined_alias_hashes"]:
                    reasons.append("previously_quarantined_by: " + entry["bundle_id"])
        decisions[ident] = {"status": "quarantined" if reasons else "accepted",
                            "reasons": list(dict.fromkeys(reasons)),
                            "domain": domain, "explanation": explanation}

    replay = RecordedMusi(c)
    # The pipeline reads prepared recovery data only through the supplied job.
    # Use the directory containing each member when the legacy layout is available.
    by_code = defaultdict(list)
    for ident in c["questions"]:
        by_code[c["mapped"][ident][0][0]].append(ident)
    for code, identifiers in by_code.items():
        pipeline = ab.Pipeline(c["job"], c["directories"][code].parent, None, replay, audit,
                               c["store"], batch_size=20, escalate=False)
        for start in range(0, len(identifiers), 20):
            batch = identifiers[start:start + 20]
            group = {}
            replay.mapping = {}
            for i, ident in enumerate(batch):
                q = c["mapped"][ident][0][2]
                h = qr.question_hash(q)
                require(h not in group, c["bid"] + ": duplicate question within batch")
                group[h] = q
                replay.mapping[f"q{i + 1}"] = ident
            ok, bad = pipeline.author_verify(code, c["evidence"], group, "low")
            for ident in batch:
                h = qr.question_hash(c["mapped"][ident][0][2])
                d = decisions[ident]
                if h in bad:
                    d["reasons"].append(bad[h])
                    d["status"] = "quarantined"
                elif h in ok:
                    d["audit"] = ok[h]["audit"]
                else:
                    raise ValueError(c["bid"] + ": builder returned no decision for " + ident)
                d["reasons"] = list(dict.fromkeys(d["reasons"]))
                if d["status"] != "accepted":
                    d.pop("audit", None)
                    d["root_causes"] = ql.classify(d["reasons"])
    return decisions


def populate(c, decisions, cache_path):
    """Prepare a private build cache. The shared cache is unchanged here."""
    for ident, d in decisions.items():
        source = c["mapped"][ident][0][2]
        for code, key, q in c["mapped"][ident]:
            h = qr.question_hash(q)
            with closing(sqlite3.connect(cache_path)) as db:
                old = db.execute(
                    "SELECT record,record_sha256 FROM verified WHERE question_sha256=? AND scope=?",
                    (h, c["scope"])).fetchone()
            if d["status"] != "accepted":
                if old:
                    with closing(sqlite3.connect(cache_path)) as db, db:
                        db.execute("DELETE FROM verified WHERE question_sha256=? AND scope=?",
                                   (h, c["scope"]))
                continue
            if h != qr.question_hash(source):
                continue
            if old:
                rec = qr.validate_record(json.loads(old[0]))
                require(objhash(rec) == old[1], "cache integrity check failed")
                if (rec["domain"] == d["domain"] and rec["explanation"] == d["explanation"]
                        and rec["audit"]["evidence_sha256"] == c["evidence"]["source"]["sha256"]
                        and not (rec["option_order"] != qr.option_order(q)
                                 and qr.LETTER_REF.search(rec["explanation"]))):
                    d["audit"] = rec["audit"]
                    continue
                with closing(sqlite3.connect(cache_path)) as db, db:
                    db.execute("DELETE FROM verified WHERE question_sha256=? AND scope=?",
                               (h, c["scope"]))
            with qr.ReuseCache(cache_path) as cache:
                cache.put(q, c["scope"], d["domain"], d["explanation"], d["audit"])


def prepackage_hook(c, decisions, registry):
    """Apply additional restrictions to every admission before signing."""
    mapped = {}
    for ident, d in decisions.items():
        for code, key, q in c["mapped"][ident]:
            mapped[(code, key)] = d
    rejected_fingerprints = set()
    for entry in registry["runs"]:
        rejected_fingerprints.update(entry.get("quarantined_normalized", []))
    for ident, d in decisions.items():
        if d["status"] != "accepted":
            for code, _, q in c["mapped"][ident]:
                rejected_fingerprints.add(gd.fingerprint(q, code))

    def hook(code, directory, data, evidence, cache_path):
        data = copy.deepcopy(data)
        draft = load(Path(directory) / "phase1/private-draft.site-format.v2.json")
        verification = load(Path(directory) / "phase1/phase3/source-verification.json")
        problems = gate.source_problems(draft["questions"], verification)
        require(not problems, code + ": source verification unresolved")
        current = {q["question_key"]: q for q in draft["questions"]}
        require(current == c["drafts"][code], code + ": rebuilt source questions differ from preflight")
        scope = ab.scope_for(evidence)
        with qr.ReuseCache(cache_path) as cache:
            for key, q in current.items():
                if key in data["quarantine"]:
                    continue
                reasons = list(c["gates"][code]["pre_quarantined"].get(key, []))
                d = mapped.get((code, key))
                if d is not None and d["status"] != "accepted":
                    reasons.extend(d["reasons"])
                link = c["linked"].get((code, key))
                rec = data["recovered"].get(key)
                if rec is None:
                    rec = cache.get(q, scope)
                if link is not None:
                    if link["route"] == "answer_conflict":
                        reasons.append("conflicting_answers: normalized duplicate")
                    elif gd.fingerprint(q, code) in rejected_fingerprints:
                        reasons.append("previously_quarantined: linked duplicate")
                    primary = link.get("primary") or {}
                    primary_hash = primary.get("question_sha256")
                    # Normalized fingerprints never authorize a new signed binding.
                    # Only an existing exact-hash cache record or the unchanged alias
                    # transfer mechanism may admit a linked occurrence.
                    exact_cache = cache.get(q, scope)
                    transferred = key in data["recovered"] and bool((rec or {}).get("reused_from"))
                    if not transferred:
                        if not (exact_cache and primary_hash == qr.question_hash(q)):
                            reasons.append("linked_duplicate_requires_compatible_exact_verification")
                if rec is None:
                    reasons.append("verification_missing")
                else:
                    checked_q = q
                    if rec.get("corrected_answer") is not None:
                        checked_q = copy.deepcopy(q)
                        checked_q["answer"]["answer_key"] = rec["corrected_answer"]
                    reasons.extend(ql.lint(checked_q, rec["explanation"], rec["domain"],
                                           evidence["domains"]))
                    audit = rec.get("audit", {})
                    if (audit.get("verdict") != "pass" or not audit.get("author_run_id")
                            or not audit.get("verifier_run_id")
                            or audit.get("author_run_id") == audit.get("verifier_run_id")):
                        reasons.append("verification_not_independent")
                if reasons:
                    data["recovered"].pop(key, None)
                    data.get("media", {}).pop(key, None)
                    data.get("alias_bindings", {}).pop(key, None)
                    data["quarantine"][key] = {
                        "reason": "; ".join(dict.fromkeys(reasons)), "previous_reason": ""}
        return data

    return hook


def verify_exam(c, decisions, result, trust):
    code = result["exam_code"]
    require(result["status"] == "complete",
            f"{code}: {result['status']}: {result.get('error', '')}")
    require(code in c["members"] and not policy_reason(code), "unexpected or excluded exam")
    package = Path(result["package"])
    verified = sp.verify_package(package, trust)
    require(verified["exam_code"] == code, code + ": package identity mismatch")
    require(all(verified["phases"].get(f"phase{i}") == "pass" for i in range(1, 5)),
            code + ": phase did not pass")
    require(len(load(package / "signatures.json")["signatures"]) == 4,
            code + ": expected four signatures")
    site = load(package / "site-import.json")
    require(site["status"] == "pass" and site["isolated"] is True
            and set(site["checks"]) == set(SITE_CHECKS)
            and all(site["checks"][k] is True for k in SITE_CHECKS),
            code + ": isolated site checks failed")
    bt.require_clean(package)
    original = load(package / "source/phase1-draft.site-format.v2.json")
    before = {q["question_key"]: q for q in original["questions"]}
    require(before == c["drafts"][code], code + ": rebuilt source questions differ from preflight")
    admitted_list = load(package / "content-pack/questions" / (code + ".json"))["questions"]
    admitted = {q["question_key"]: q for q in admitted_list}
    quarantined_list = load(package / "quarantined-questions.json")["questions"]
    quarantined = {q["question_key"]: q for q in quarantined_list}
    require(len(admitted) == len(admitted_list) and len(quarantined) == len(quarantined_list),
            code + ": duplicate final questions")
    require(not (set(admitted) & set(quarantined))
            and set(admitted) | set(quarantined) == set(before),
            code + ": final questions do not partition source")
    records = load(package / "verification-records.json")
    require(set(records) == set(admitted), code + ": verification records mismatch")
    for key, q in admitted.items():
        require({k: value for k, value in q["learner"].items() if k != "media"} ==
                {k: value for k, value in before[key]["learner"].items() if k != "media"},
                code + ": original question changed")
        if records[key].get("corrected_answer") is None:
            require(q["answer"]["answer_key"] == before[key]["answer"]["answer_key"],
                    code + ": original answer changed")
        require(records[key]["audit"]["verdict"] == "pass", code + ": admitted without verification")
        require(not ql.lint(q, records[key]["explanation"], records[key]["domain"],
                            c["evidence"]["domains"]),
                code + ": admitted explanation failed deterministic checks")
    for key in c["gates"][code]["pre_quarantined"]:
        require(key in quarantined, code + ": preflight quarantine was admitted")
    for key in c["bundle"]["deterministic_status"].get("preflight_quarantine", {}).get(code, {}):
        require(key in quarantined, code + ": bundle quarantine was admitted")
    for ident, d in decisions.items():
        for mcode, key, q in c["mapped"][ident]:
            if mcode != code:
                continue
            if d["status"] == "quarantined":
                require(key in quarantined, code + ": flagged item admitted: " + ident)
            else:
                require(key in admitted, code + ": verified item not admitted: " + ident)
                require(records[key]["domain"] == d["domain"]
                        and records[key]["explanation"] == d["explanation"],
                        code + ": admitted content differs from Musi response: " + ident)
    counts = verified["counts"]
    require(counts == {"original": len(before), "admitted": len(admitted),
                       "quarantined": len(quarantined)}, code + ": count mismatch")
    tagged = ql.tag_quarantine({
        key: list(c["gates"][code]["pre_quarantined"].get(key, []))
        + [item.get("reason", ""), item.get("previous_reason", "")]
        for key, item in quarantined.items()})
    return {"exam_code": code, "canonical_exam": c["canonical"], "bundle_id": c["bid"],
            "package": str(package), "counts": counts, "phases": verified["phases"],
            "signatures_verified": 4, "site_checks_passed": 12, "site_checks_total": 12,
            "site_checks": site["checks"], "secret_scan": "pass",
            "quarantine_root_causes": tagged,
            "package_inventory_sha256": objhash(sp.inventory(package)),
            "signatures_sha256": sha((package / "signatures.json").read_bytes())}


def merge_cache(active, build_cache, c, decisions, audit_path):
    built = rows(build_cache)
    added, preserved = 0, 0
    pr.register_audit(active, audit_path)
    with closing(sqlite3.connect(active, timeout=30)) as db, db:
        db.execute("BEGIN IMMEDIATE")
        seen = set()
        for ident, d in decisions.items():
            if d["status"] != "accepted":
                continue
            source = c["mapped"][ident][0][2]
            key = (qr.question_hash(source), c["scope"])
            if key in seen:
                continue
            seen.add(key)
            require(key in built, "verified record missing from build cache")
            record, digest, created = built[key]
            rec = qr.validate_record(json.loads(record))
            require(objhash(rec) == digest, "build cache integrity check failed")
            old = db.execute("SELECT record_sha256 FROM verified WHERE question_sha256=? AND scope=?",
                             key).fetchone()
            if old is None:
                db.execute("INSERT INTO verified VALUES (?,?,?,?,?)",
                           (key[0], key[1], record, digest, created))
                added += 1
            elif old[0] != digest:
                preserved += 1
    return {"added": added, "existing_different_records_preserved": preserved}


def secret_values(keys):
    values = []
    for p in sorted(Path(keys).iterdir()):
        require(p.is_file() and not p.is_symlink(), "unsafe key file")
        data = p.read_bytes().strip()
        require(data, "empty key file")
        values.append(data)
    for name in ("GH_PAT", "SITE_PAT", "ROUTINE_WEBHOOK_SECRET_FF82750B5F24"):
        if os.environ.get(name):
            values.append(os.environ[name].encode())
    return values


def clean_bytes(name, data, secrets):
    require(not re.search(r"[.](pdf|sqlite[0-9]*|db|pem|key|p12|pfx|secret[.]b64)(-wal|-shm)?$",
                          str(name), re.I), "forbidden delivery file type")
    require(not data.startswith((b"SQLite format 3", b"%PDF-")), "forbidden delivery content")
    require(not bt.scan_blob(str(name), data) and not any(s in data for s in secrets),
            "secret scan failed for delivery")
    return data


def report_text(summary):
    lines = [
        "# Exam Builder v3 ingestion", "",
        "Source commit: " + summary["source_commit"] + ".", "",
        "Private review packages only. Nothing was published. No new AI calls were made.", "",
        "| Exam | Original | Verified | Quarantined | Signatures | Isolated site checks |",
        "|---|---:|---:|---:|---:|---:|",
    ]
    for e in summary["exams"]:
        n = e["counts"]
        lines.append(f"| {e['exam_code']} | {n['original']} | {n['admitted']} | "
                     f"{n['quarantined']} | 4/4 | 12/12 |")
    for e in summary.get("held_exams", []):
        lines += ["", "Held: " + e["exam_code"] + ": " + e["reason"]]
    lines += ["", "Every admitted question passed independent two-pass verification and the explanation linter.",
              "Hardcoding baseline SHA-256: " + summary["baseline_sha256"] + ".", ""]
    return "\n".join(lines)


def stage_delivery(cfg, summary, repo):
    ing = cfg["ingestion"]
    require(summary["status"] == "complete", "cannot stage an incomplete run")
    require(summary["exams"], "no verified exams to deliver")
    branch = git(repo, "rev-parse", "--abbrev-ref", "HEAD").decode().strip()
    require(branch == "review-inbox", "delivery requires the review-inbox branch")
    root = relative(ing["delivery_root"], reviews=True)
    dest_rel = f"{root}/{summary['label']}"
    dest = Path(repo) / dest_rel
    require(not dest.exists() and not dest.is_symlink(), "delivery destination already exists")
    for parent in [dest.parent, *dest.parent.parents]:
        require(not parent.is_symlink(), "unsafe delivery parent")
        if parent == Path(repo):
            break
    secrets = secret_values(ing["keys"])
    trust = ing["trust"]
    staging = Path(summary["local_output"]) / "delivery"
    new_dir(staging)
    for e in summary["exams"]:
        src = Path(e["package"])
        sp.verify_package(src, trust)
        for rel, expected in sp.inventory(src).items():
            data = clean_bytes(rel, (src / rel).read_bytes(), secrets)
            require(sha(data) == expected, "package changed during delivery")
            write(staging / e["exam_code"] / rel, data)
        sp.verify_package(staging / e["exam_code"], trust)
    pub = copy.deepcopy(summary)
    for e in pub["exams"]:
        e["package"] = e["exam_code"]
    pub.pop("local_output", None)
    write(staging / "SUMMARY.json", clean_bytes(
        "SUMMARY.json", (json.dumps(pub, ensure_ascii=False, indent=2, sort_keys=True) + "\n").encode(),
        secrets))
    write(staging / "REPORT.md", clean_bytes("REPORT.md", report_text(summary).encode(), secrets))
    write(staging / "trusted-public-keys.json",
          clean_bytes("trusted-public-keys.json", Path(trust).read_bytes(), secrets))
    bt.require_clean(staging)
    dest.parent.mkdir(parents=True, exist_ok=True)
    shutil.copytree(staging, dest)
    for e in summary["exams"]:
        sp.verify_package(dest / e["exam_code"], trust)
        require(sp.inventory(dest / e["exam_code"]) == sp.inventory(Path(e["package"])),
                "delivered package differs")
    bt.require_clean(dest)
    return dest_rel


def order_contexts(contexts):
    """Ingest primary questions before bundles that link to them."""
    owner = {}
    for c in contexts:
        for code in c["members"]:
            require(code not in owner, "exam appears in multiple selected bundles: " + code)
            owner[code] = c["bid"]
    by_id = {c["bid"]: c for c in contexts}
    ordered, visiting, done = [], set(), set()

    def visit(bid):
        if bid in done:
            return
        require(bid not in visiting, "cyclic linked bundle dependency")
        visiting.add(bid)
        for link in by_id[bid]["linked"].values():
            primary = link.get("primary") or {}
            other = owner.get(primary.get("exam_code"))
            if other and other != bid:
                visit(other)
        visiting.remove(bid)
        done.add(bid)
        ordered.append(by_id[bid])

    for c in contexts:
        visit(c["bid"])
    return ordered


def run(cfg, args, canary_factory=None):
    ing = cfg.get("ingestion")
    require(isinstance(ing, dict), "ingestion configuration missing")
    for key in ("repo", "bundle_dir", "input_dir", "output_dir", "state_dir",
                "keys", "trust", "site_root"):
        require(ing.get(key), "ingestion configuration missing: " + key)
    repo = Path(ing["repo"]).resolve()
    commit = git(repo, "rev-parse", "--verify", (args.source_commit or "HEAD") + "^{commit}").decode().strip()
    if args.source_commit:
        require(re.fullmatch(r"[0-9a-f]{40}", args.source_commit) is not None and commit == args.source_commit,
                "--source-commit must be a full matching 40-character SHA")
    index_path = Path(ing["bundle_dir"]) / "INDEX.json"
    index = load(index_path)
    require(index_path.read_bytes() == blob(repo, commit, relative(ing["input_dir"], True) + "/INDEX.json"),
            "local bundle index differs from committed index")
    entries = index["bundles"]
    require(len({e["bundle_id"] for e in entries}) == len(entries), "duplicate bundle in index")
    if args.bundles:
        requested = []
        for value in args.bundles:
            requested.extend(value.split(","))
        require(len(requested) == len(set(requested)), "duplicate bundle selection")
        selected = []
        for value in requested:
            matches = [e for e in entries if e["bundle_id"] == value]
            if not matches and re.fullmatch(r"\d{1,3}", value):
                matches = [e for e in entries if e["bundle_id"].split("-")[0] == f"{int(value):02d}"]
            require(len(matches) == 1, "unknown or ambiguous bundle: " + value)
            selected.append(matches[0])
        entries = selected
    require(entries, "no bundles selected")
    baseline(ing)
    bindings = load_bindings(ing)
    contexts, held = [], []
    for entry in entries:
        try:
            contexts.append(validate_bundle(cfg, entry, repo, commit, bindings))
        except ValueError as exc:
            # A source-held exam must not prevent other valid bundles from being built.
            if ": exam held before AI:" not in str(exc):
                raise
            for code in entry["members"]:
                held.append({"exam_code": code, "bundle_id": entry["bundle_id"], "reason": str(exc)})
    contexts = order_contexts(contexts)
    for c in contexts:
        print(json.dumps({"bundle_id": c["bid"], "validated": True,
                          "schema": c["bundle"]["schema"],
                          "pass1": c["files"]["pass1"]["items"],
                          "pass2": c["files"]["pass2"]["items"],
                          "exams": c["members"]}), flush=True)
    if args.validate_only:
        if held:
            print(json.dumps({"held_exams": held}), flush=True)
        return 2 if held else 0
    if not contexts:
        print(json.dumps({"status": "held", "held_exams": held}), flush=True)
        return 2

    trust = ing["trust"]
    sp.trust(trust)
    active = private_path(cfg["cache"])
    require(active.is_file(), "active reuse cache does not exist")
    state = private_path(ing["state_dir"])
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    registry_path = state / "registry.json"
    stamp = datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")
    label = ing.get("delivery_label") or ("v3-" + stamp.lower())
    require(re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9._-]*", label) is not None, "invalid delivery label")
    from exam_builder_v3 import private_output
    out = private_output(args.output or state / f"{label}-{stamp}")
    registry = load(registry_path) if registry_path.exists() else {
        "schema": "musi-ingestion-registry-v1", "runs": []}
    initial = rows(active)
    backup(active, out / "reuse-before.sqlite")
    summary = {"schema": "musi-ingestion-summary-v1", "builder": "v3", "status": "running",
               "label": label, "source_repository": "mathorax1-hue/raw-exam",
               "source_branch": "review-inbox", "source_commit": commit,
               "builder_commit": git(BUILDER, "rev-parse", "HEAD").decode().strip(),
               "new_model_calls": 0, "bundles": [], "exams": [], "held_exams": held,
               "cache": {"before": len(initial), "after": len(initial)},
               "baseline_sha256": BASELINE_SHA, "local_output": str(out)}
    replace(out / "summary.json", summary)
    try:
        for c in contexts:
            base = new_dir(out / c["bid"])
            audit_path = base / "ingestion-audit.jsonl"
            audit = ab.Audit(audit_path)
            audit.add({"event": "musi_ingestion", "bundle_id": c["bid"], "source_commit": commit,
                       "input_sha256": c["input_sha256"], "files": c["files"],
                       "executor": "musi", "new_model_calls": 0,
                       "model_labels": {p: c["responses"][p]["model_label"] for p in ("pass1", "pass2")}})
            decisions = decide(c, audit, registry)
            cache_path = base / "reuse.sqlite"
            backup(active, cache_path)
            populate(c, decisions, cache_path)
            write(base / "decisions.json", decisions)
            audits = []
            for p in [*ing.get("prior_audits", []), *pr.registered_audits(active), audit_path]:
                p = Path(p)
                if p not in audits:
                    require(p.is_file(), "provenance audit missing: " + str(p))
                    audits.append(p)
            store = c["store"]
            stored = load(store / "evidence.json")["exams"]
            if any(code not in stored for code in c["members"]):
                store = v2.copy_store(store, base / "official-evidence")
                v2.share_evidence(store, {"members": c["members"]})
            argv = [
                "--job", str(c["job_path"]), "--evidence-store", str(store),
                "--cache", str(cache_path), "--output", str(base / "run"),
                "--keys", str(ing["keys"]), "--trust", str(trust), "--offline", "--batch-size", "20",
                "--site-root", str(ing["site_root"]),
                "--site-artisan-template", str(ing.get("site_artisan_template") or Path(ing["site_root"]) / "artisan"),
                "--site-template-root", str(ing.get("site_template_root") or ing["site_root"]),
                "--site-template-db", str(ing.get("site_template_db") or Path(ing["site_root"]) / "database.sqlite"),
            ]
            if ing.get("media_backup_root"):
                argv += ["--media-backup-root", str(ing["media_backup_root"])]
            for member in c["members"]:
                argv += ["--select", member]
            for p in audits:
                argv += ["--prior-audit", str(p)]
            prior = list(ing.get("prior_packages", []))
            for entry in registry["runs"]:
                prior.extend(entry.get("packages", {}).values())
            seen_prior = set()
            for p in prior:
                p = Path(p)
                if str(p) in seen_prior:
                    continue
                seen_prior.add(str(p))
                code = load(p / "package.json")["exam_code"]
                require(not policy_reason(code), "excluded prior package")
                ev = load(p / "official-evidence/evidence.json")["exams"][code]
                if alias_reuse.compatible(ev, c["evidence"]):
                    argv += ["--prior-package", str(p)]
            results = v2.run(v2.parser().parse_args(argv), canary_factory=canary_factory,
                             prepackage=prepackage_hook(c, decisions, registry))
            require({r["exam_code"] for r in results} == set(c["members"]),
                    c["bid"] + ": builder did not return every catalog exam")
            by_code = {r["exam_code"]: r for r in results}
            checked = [verify_exam(c, decisions, by_code[member], trust) for member in c["members"]]
            merged = merge_cache(active, cache_path, c, decisions, audit_path)
            quarantined_hashes = sorted({
                ca.alias_question_hash(q, code)
                for i, d in decisions.items() if d["status"] == "quarantined"
                for code, _, q in c["mapped"][i]})
            quarantined_normalized = sorted({
                gd.fingerprint(q, code)
                for i, d in decisions.items() if d["status"] == "quarantined"
                for code, _, q in c["mapped"][i]})
            registry["runs"].append({
                "bundle_id": c["bid"], "source_commit": commit, "scope": c["scope"],
                "evidence_sha256": c["evidence"]["source"]["sha256"],
                "audit": str(audit_path), "quarantined_alias_hashes": quarantined_hashes,
                "quarantined_normalized": quarantined_normalized,
                "packages": {e["exam_code"]: e["package"] for e in checked}})
            replace(registry_path, registry)
            summary["bundles"].append({
                "bundle_id": c["bid"], "schema": c["bundle"]["schema"],
                "input_sha256": c["input_sha256"], "files": c["files"],
                "pass1": len(c["checked"]["pass1"]), "pass2": len(c["checked"]["pass2"]),
                "pass2_skipped": len(c["checked"]["skipped"]),
                "needs_review": sum(x["needs_review"] for x in c["checked"]["pass1"].values()),
                "accepted": sum(d["status"] == "accepted" for d in decisions.values()),
                "quarantined": sum(d["status"] == "quarantined" for d in decisions.values()),
                "quarantine": [{"id": i, "reasons": d["reasons"],
                                "root_causes": d.get("root_causes", []),
                                "members": c["bundle"]["id_map"][i]["members"]}
                               for i, d in decisions.items() if d["status"] == "quarantined"],
                "cache": merged})
            summary["exams"].extend(checked)
            summary["cache"]["after"] = len(rows(active))
            replace(out / "summary.json", summary)

        final = rows(active)
        require(all(final.get(k) == value for k, value in initial.items()),
                "an existing shared cache record changed")
        baseline(ing)
        summary["status"] = "complete"
        replace(out / "summary.json", summary)
        card = []
        for e in summary["exams"]:
            causes = defaultdict(int)
            for item in e["quarantine_root_causes"].values():
                causes[item["root_cause"]] += 1
            card.append({"exam_code": e["exam_code"], "canonical_exam": e["canonical_exam"],
                         "status": "delivered", "gatekeeper_status": "pass",
                         "original": e["counts"]["original"], "verified": e["counts"]["admitted"],
                         "quarantined": e["counts"]["quarantined"],
                         "root_causes": dict(causes)})
        ql.write_scorecard(out, card, "Exam Builder v3 ingestion scorecard")
        if args.stage_delivery:
            summary["delivery"] = stage_delivery(cfg, summary, repo)
            replace(out / "summary.json", summary)
    except Exception as exc:
        summary["status"] = "failed"
        summary["error"] = f"{type(exc).__name__}: {exc}"
        summary["cache"]["after"] = len(rows(active))
        replace(out / "summary.json", summary)
        raise
    print(json.dumps({"status": summary["status"], "output": str(out),
                      "cache": summary["cache"], "delivery": summary.get("delivery"),
                      "held_exams": held}), flush=True)
    return 2 if held else 0


def main(cfg, args, canary_factory=None):
    if args.validate_only:
        return run(cfg, args, canary_factory)
    ing = cfg.get("ingestion", {})
    require(ing.get("state_dir"), "ingestion configuration missing: state_dir")
    state = private_path(ing["state_dir"])
    state.mkdir(parents=True, exist_ok=True, mode=0o700)
    lock_path = state / ".ingest.lock"
    require(not lock_path.is_symlink(), "unsafe ingestion lock")
    with open(lock_path, "a") as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            raise ValueError("another ingestion is already running")
        return run(cfg, args, canary_factory)


def pass2_command(cfg, args):
    bundle_path = Path(args.bundle)
    bundle = load(bundle_path)
    require(bundle.get("schema") == bp.V3, "pass2 requires a v3 bundle")
    sources = {}
    drafts = {}
    for ident, item in bundle["id_map"].items():
        require(item.get("members"), "empty bundle mapping")
        m = item["members"][0]
        code = m["exam_code"]
        require(not policy_reason(code), "excluded exam: " + code)
        if code not in drafts:
            from exam_builder_v3 import directory_for
            drafts[code] = {q["question_key"]: q for q in
                            gate.load_recovery(code, directory_for(cfg, code))[0]["questions"]}
        q = drafts[code][m["question_key"]]
        require(qr.question_hash(q) == m["question_sha256"], "source question changed")
        sources[ident] = q
    result = bp.pass2_payload(bundle, load(args.pass1), sources, sha(bundle_path.read_bytes()))
    write(private_path(args.output), result)
    print(json.dumps({"pass2_questions": len(result["payload"]["questions"]),
                      "skipped": len(result["skipped"]), "new_model_calls": 0}))
    return 0
