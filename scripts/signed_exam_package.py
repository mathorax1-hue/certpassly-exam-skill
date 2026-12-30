#!/usr/bin/env python3
"""Finalize and verify private Decision 30 exam packages.

This produces signed packages for private review only. It never promotes,
publishes, or authorizes a live site action. Verification requires a public-key
registry supplied independently of the package.
"""
from __future__ import annotations

import argparse
import base64
import copy
from datetime import datetime, timezone
import json
import os
from pathlib import Path
import re
import stat
import subprocess
import sys
import tempfile
import time
import unicodedata
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from automation_common import (ROOT, child_env, compact, ident, load, new_dir, now, objhash,
                               policy_reason, private_path, safe_code, sha, write)
from canonical_package import canonical_site, canonical_text, strict_loads
import automated_builder as ab
import content_pack
import fleet_recovery as fr
import generate_content_pack
import official_snapshots
import question_reuse as qr
import question_triage as qt

POLICY = "decision30-2026-12-25"
SCOPE = "private-review-exam"
DOMAIN = b"certpassly-private-exam-decision30-v1\0"
ED25519_DER = bytes.fromhex("302a300506032b6570032100")
SIGNERS = (("phase2", "first"), ("phase3", "second"), ("phase4", "first"), ("phase4", "second"))


def require(ok, message):
    if not ok:
        raise ValueError(message)


def quality_flags(counts):
    """Site minimum and review-only low-yield warning; use exact integer ratios."""
    original, admitted, quarantined = (counts[k] for k in ("original", "admitted", "quarantined"))
    require(all(type(n) is int and n >= 0 for n in (original, admitted, quarantined))
            and original == admitted + quarantined, "question counts do not reconcile")
    require(admitted >= 10, "minimum admitted questions not met: %s < 10" % admitted)
    return ["LOW_YIELD"] if admitted < 60 or 2 * admitted < original else []


def decode(value, size):
    try:
        raw = base64.b64decode(value, validate=True)
    except (ValueError, TypeError) as e:
        raise ValueError("invalid base64") from e
    require(len(raw) == size and base64.b64encode(raw).decode() == value, "invalid key or signature encoding")
    return raw


def trust(path):
    t = load(path)
    require(isinstance(t, dict) and set(t) == {"policy_version", "keys"}, "invalid trust registry")
    require(t["policy_version"] == POLICY, "unapproved signing policy")
    require(isinstance(t["keys"], dict) and set(t["keys"]) == {"first", "second"}, "two trusted keys required")
    a, b = (decode(t["keys"][k], 32) for k in ("first", "second"))
    require(a != b, "signing keys must be distinct")
    return t


def inventory(root, exclude=()):
    root = Path(root)
    require(root.is_dir() and not root.is_symlink(), "unsafe package directory")
    files = {}
    for p in sorted(root.rglob("*")):
        require(not p.is_symlink(), "symlink in package")
        if p.is_dir():
            continue
        require(p.is_file(), "nonregular package file")
        rel = p.relative_to(root).as_posix()
        require(not rel.endswith(".secret.b64"), "private key in package")
        if rel not in exclude:
            files[rel] = sha(p.read_bytes())
    return files


def sign_message(key_dir, who, body, trusted):
    key_dir = Path(key_dir)
    require(key_dir.is_dir() and not key_dir.is_symlink(), "unsafe key directory")
    require(stat.S_IMODE(key_dir.stat().st_mode) == 0o700, "key directory must be mode 0700")
    p = key_dir / (who + ".secret.b64")
    require(p.is_file() and not p.is_symlink(), "signing key missing or unsafe")
    require(stat.S_IMODE(p.stat().st_mode) == 0o600, "signing key must be mode 0600")
    php = r'''
$in=json_decode(stream_get_contents(STDIN),true,512,JSON_THROW_ON_ERROR);
$s=base64_decode(trim(file_get_contents($in['path'])),true);
if($s===false || strlen($s)!==SODIUM_CRYPTO_SIGN_SECRETKEYBYTES){exit(2);}
$pair=sodium_crypto_sign_seed_keypair(substr($s,0,SODIUM_CRYPTO_SIGN_SEEDBYTES));
$pub=sodium_crypto_sign_publickey($pair);
if(!hash_equals($pub,sodium_crypto_sign_publickey(sodium_crypto_sign_keypair_from_secretkey_and_publickey($s,substr($s,32))))){exit(3);}
$sig=sodium_crypto_sign_detached(base64_decode($in['message'],true),$s);
echo json_encode(['public'=>base64_encode($pub),'signature'=>base64_encode($sig)]);
sodium_memzero($s);
'''
    payload = {"path": str(p), "message": base64.b64encode(DOMAIN + compact(body)).decode()}
    result = subprocess.run(["php", "-r", php], input=json.dumps(payload), text=True,
                            capture_output=True, env=child_env(), timeout=20)
    require(result.returncode == 0, "signing failed")
    data = json.loads(result.stdout)
    require(data["public"] == trusted["keys"][who], "signing key does not match trusted public key")
    return data["signature"]


def verify_signature(public, body, signature):
    key = ED25519_DER + decode(public, 32)
    sig = decode(signature, 64)
    with tempfile.TemporaryDirectory(prefix="exam-signature-") as tmp:
        tmp = Path(tmp)
        (tmp / "key").write_bytes(key)
        (tmp / "message").write_bytes(DOMAIN + compact(body))
        (tmp / "signature").write_bytes(sig)
        p = subprocess.run(
            ["/usr/bin/openssl", "pkeyutl", "-verify", "-pubin", "-keyform", "DER",
             "-inkey", str(tmp / "key"), "-rawin", "-in", str(tmp / "message"),
             "-sigfile", str(tmp / "signature")],
            stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
            env={"PATH": "/usr/bin:/bin", "LANG": "C"}, timeout=8, check=False)
    require(p.returncode == 0, "invalid signature")


def retirement_check(store, evidence, current=None):
    """Hold exams whose official page says the examination period has ended."""
    text = qt.official_text(store, evidence)
    current = current or datetime.now(timezone.utc)
    for label in ("Last day to take the exam", "Retirement date"):
        for m in re.finditer(re.escape(label) + r"\s*:\s*([A-Z][a-z]+ \d{1,2}, \d{4})", text):
            try:
                day = datetime.strptime(m.group(1), "%B %d, %Y").replace(tzinfo=timezone.utc)
            except ValueError as e:
                raise ValueError("unreadable official retirement date") from e
            ended = current.date() > day.date() if label.startswith("Last") else current >= day
            require(not ended, f"official exam availability ended: {label}: {m.group(1)}")
    import vendor_syllabus
    vendor_syllabus.enforce_available(store, evidence, current)


def identity_check(code, receipt, manifest, draft, evidence):
    reason = policy_reason(code, evidence["official_code"], evidence["official_title"],
                           draft["exam"].get("name"), draft["exam"].get("certification"))
    require(not reason, reason or "policy hold")
    require(receipt["exam_code"] == code and manifest.get("exam_code") == code
            and draft["exam"].get("exam_code") == code, "exam identity mismatch")
    require(receipt["phases"]["phase1"]["status"] == "pass", "phase 1 not passed")
    require(isinstance(manifest.get("owner_rights_statement"), str)
            and manifest["owner_rights_statement"].strip(), "owner rights statement missing")
    vendor_config = load(ROOT / "config/vendor_display_names.json")
    vendors = {**vendor_config.get("syllabus_vendors", {}), **vendor_config["vendors"]}
    vendor = vendors.get(evidence["vendor"], {}).get("display_name")
    require(vendor and manifest.get("vendor_slug") == evidence["vendor"]
            and ident(draft["exam"].get("vendor")) == ident(vendor), "official vendor mismatch")
    declared = {f["sha256"] for f in manifest.get("pdf_files", [])}
    require(declared and declared == {s["sha256"] for s in receipt["sources"]}, "manifest source mismatch")
    for source in receipt["sources"]:
        h = source["headers"]
        names, codes = h.get("exam name", []), h.get("exam code", [])
        match_name = len(names) == 1 and official_snapshots.words(names[0]) == official_snapshots.words(evidence["official_title"])
        match_code = len(codes) == 1 and ident(codes[0]) in {ident(evidence["official_code"]), ident(code)}
        require(match_name or match_code, "official evidence does not match source PDF identity")


def provenance(rows):
    runs, verified = {}, {}
    for row in rows:
        if row.get("event") == "model_run":
            rid = row.get("run_id")
            require(isinstance(rid, str) and rid, "audit model run missing id")
            if rid in runs:
                require(runs[rid] == row, "conflicting audit run")
            runs[rid] = row
        elif row.get("event") == "independent_verification" and row.get("verdict") == "pass":
            key = (row.get("question_sha256"), row.get("author_run_id"), row.get("verifier_run_id"),
                   row.get("authored_sha256"), row.get("evidence_sha256"))
            verified.setdefault(key, []).append(row)
    return runs, verified


def check_provenance(record, runs, verified):
    a = record
    key = (a.get("question_sha256"), a.get("author_run_id"), a.get("verifier_run_id"),
           a.get("authored_sha256"), a.get("evidence_sha256"))
    require(any(row.get("errors") == [] and row.get("media_sha256", []) == a.get("media_sha256", [])
                for row in verified.get(key, [])), "independent verification audit missing")
    author, verifier = runs.get(a["author_run_id"]), runs.get(a["verifier_run_id"])
    require(author is not None and verifier is not None, "model run audit missing")
    require(author["role"] == "author" and verifier["role"] == "verify"
            and author["run_id"] != verifier["run_id"], "author and verifier are not separate")
    require(author.get("prompt_sha256") and verifier.get("prompt_sha256")
            and author["prompt_sha256"] != verifier["prompt_sha256"], "verification prompt is not independent")
    if a.get("media_sha256"):
        for run in (author, verifier):
            require(set(a["media_sha256"]) <= set(run.get("image_sha256", [])),
                    "visual evidence was not reviewed in both passes")


def original_names(code, question):
    prefix = f"/storage/{safe_code(code)}/media/"
    for item in question["learner"].get("media", []):
        require(isinstance(item, dict), "invalid original media")
        url = item.get("url")
        require(isinstance(url, str) and url.startswith(prefix), "foreign media URL")
        name = url[len(prefix):]
        require(re.fullmatch(r"[A-Za-z0-9_-][A-Za-z0-9_.-]*\.(?:png|jpe?g|gif|webp)", name, re.I),
                "unsafe original media name")
        yield name


def checked_media(base, relative, digest):
    path = Path(base)
    for part in Path(relative).parts:
        path /= part
        require(not path.is_symlink(), "linked media evidence")
    require(path.is_file(), "missing media evidence")
    data = path.read_bytes()
    require(sha(data) == digest, "media evidence hash mismatch")
    return data


def original_binding(raw, code, source, name):
    manifest = strict_loads(raw)
    require(isinstance(manifest, dict) and manifest.get("id") == safe_code(source)
            and isinstance(manifest.get("files"), dict), "invalid backup inventory")
    key = f"storage/{source}/media/{name}"
    digest = manifest["files"].get(key)
    require(isinstance(digest, str) and re.fullmatch("[0-9a-f]{64}", digest),
            "original media absent from backup inventory")
    return dict(kind="existing", exam_code=code, source_code=source, manifest_key=key,
                manifest_sha256=sha(raw), sha256=digest)


def restore_original(code, name, backup):
    require(backup and backup["exam_code"] == code, "pinned media backup required")
    base = Path(backup["root"])
    require(not base.is_symlink(), "linked backup root")
    source = safe_code(backup.get("source_code", code))
    raw = checked_media(base, f"{source}/manifest.json", backup["manifest_sha256"])
    entry = original_binding(raw, code, source, name)
    data = checked_media(base, source + "/" + entry["manifest_key"], entry["sha256"])
    if source != code:
        # Explicit aliases must also have a byte-identical target asset.
        checked_media(base, f"{code}/assets/{code}/media/{name}", entry["sha256"])
    return raw, entry, data


def validate_content(root):
    """Deterministic validation of a finalized private package."""
    from jsonschema import Draft202012Validator
    root = Path(root)
    meta = load(root / "package.json")
    code = safe_code(meta["exam_code"])
    require(meta.get("schema") == "private-exam-package-v1" and meta.get("private") is True
            and meta.get("promoted") is False and meta.get("published") is False,
            "invalid private package status")
    pack = root / "content-pack"
    original = load(root / "source/phase1-draft.site-format.v2.json")
    receipt = load(root / "source/phase1-receipt.json")
    manifest = load(root / "source/manifest.json")
    evidence = official_snapshots.verify_store(root / "official-evidence", code)
    retirement_check(root / "official-evidence", evidence)
    identity_check(code, receipt, manifest, original, evidence)
    require(receipt["artifacts"]["private-draft.site-format.v2.json"] ==
            sha((root / "source/phase1-draft.site-format.v2.json").read_bytes()), "original draft changed")
    require(receipt["manifest_sha256"] == sha((root / "source/manifest.json").read_bytes()), "manifest changed")
    for name, artifact in (("phase1-lineage.json", "lineage/phase1.json"),
                           ("source-verification.json", "phase3/source-verification.json")):
        require(receipt["artifacts"][artifact] == sha((root / "source" / name).read_bytes()),
                "phase 1 evidence changed: " + name)

    bank_path = pack / "questions" / (code + ".json")
    bank = load(bank_path)
    schema_path = root / "source/question.schema.json"
    require(sha(schema_path.read_bytes()) == meta["question_schema_sha256"], "question schema changed")
    schema = load(schema_path)
    errors = list(Draft202012Validator(schema).iter_errors(bank))
    require(not errors, "question schema invalid: " + (errors[0].json_path if errors else ""))
    require(canonical_site(bank, code), "canonical admission failed")
    content_pack.validate(pack)
    pages = load(pack / "exam-pages.json")
    require(len(pages) == 1 and pages[0]["exam_code"] == code, "content pack exam mismatch")
    facts = load(pack / "facts.json")
    require(isinstance(facts, dict) and set(facts) == {"facts", "sources"}
            and facts["sources"] == [evidence["source"]]
            and isinstance(facts["facts"], list)
            and facts["facts"][:len(evidence["facts"])] == evidence["facts"],
            "content pack facts differ from official evidence")
    extra = facts["facts"][len(evidence["facts"]):]
    if extra:
        import vendor_syllabus
        source = evidence["source"]
        blob = (root / "official-evidence/snapshots" / (source["sha256"] + ".bin")).read_bytes()
        syllabus = vendor_syllabus.extract(blob, source["content_type"], evidence["vendor"],
                                           evidence["official_title"], evidence["official_code"])
        allowed = {"fact-exam-duration": ("duration_minutes", "minutes"),
                   "fact-exam-question-count": ("question_count", "questions"),
                   "fact-exam-passing-score": ("passing_score", None)}
        seen_extra = set()
        for fact in extra:
            fid = fact.get("id")
            require(fid in allowed and fid not in seen_extra, "unexpected content pack fact")
            seen_extra.add(fid)
            field, unit = allowed[fid]
            value = syllabus.get(field)
            quote = syllabus["metadata_evidence"].get(field)
            if isinstance(value, dict):
                value = quote
            expected_fact = {"id": fid, "value": value, "unit": unit, "quote": quote,
                             "source_id": source["id"], "source_url": source["url"]}
            require(value is not None and fact == expected_fact,
                    "content pack metadata differs from official evidence")
    for detail, fid in (("duration", "fact-exam-duration"),
                        ("question_count", "fact-exam-question-count"),
                        ("passing_score", "fact-exam-passing-score")):
        linked = pages[0].get("details", {}).get(detail)
        if linked is not None:
            require(linked == fid and any(f["id"] == fid for f in extra),
                    "content pack detail differs from official evidence")
    require([(d["title"], d["weight_min"], d["weight_max"]) for d in pages[0]["domains"]] ==
            [(d["name"], d["weight_min"], d["weight_max"]) for d in evidence["domains"]],
            "content pack domains differ from official evidence")

    quarantine = load(root / "quarantined-questions.json")
    require(quarantine["exam_code"] == code, "quarantine exam mismatch")
    orig = {q["question_key"]: q for q in original["questions"]}
    admitted = {q["question_key"]: q for q in bank["questions"]}
    held = {q["question_key"]: q for q in quarantine["questions"]}
    require(len(orig) == len(original["questions"]) and len(admitted) == len(bank["questions"])
            and len(held) == len(quarantine["questions"]), "duplicate question key")
    require(not (set(admitted) & set(held)) and set(orig) == set(admitted) | set(held),
            "admitted and quarantined questions do not reconcile")
    counts = {"original": len(orig), "admitted": len(admitted), "quarantined": len(held)}
    require(meta["counts"] == counts and bank["exam"].get("question_count") == len(admitted)
            and quarantine["counts"] == counts, "question counts do not reconcile")
    flags = quality_flags(counts)
    # Historical signed packages are immutable; derive their warning from reconciled counts.
    # Unsigned packages have no legacy exemption, and any recorded flags must be exact.
    if "quality_flags" in meta or not (root / "signatures.json").is_file():
        require(meta.get("quality_flags") == flags, "package quality flags mismatch")
    for key, item in held.items():
        require(item["original_question"] == orig[key] and item["question_sha256"] == qr.question_hash(orig[key])
                and isinstance(item.get("reason"), str)
                and item["reason"].strip(), "invalid quarantine record")

    source_rows = load(root / "source/source-verification.json")
    source = {v["question_key"]: v for v in source_rows}
    require(len(source) == len(source_rows) and set(source) == set(orig)
            and all(v["status"] == "source_match" for v in source.values()), "source verification unresolved")

    records = load(root / "verification-records.json")
    require(set(records) == set(admitted), "verification records do not cover admitted questions")
    audit_rows = ab.verify_audit(root / "audit.jsonl")
    originals = [r["record"] for r in audit_rows if r.get("event") == "source_audit"]
    runs, verified = provenance(originals)
    domains = {d["name"] for d in evidence["domains"]}
    media_manifest = load(root / "media-manifest.json")
    used_media = set()
    original_entries = {}
    backup_path = root / "source/media-backup.json"
    conflicts, _ = qr.conflict_hashes({code: bank})
    require(not conflicts, "conflicting admitted answers")

    for key, q in admitted.items():
        before = orig[key]
        rec = records[key]
        a = rec["audit"]
        expected = copy.deepcopy(before)
        require(q["domain"] in domains and q["domain"] == rec["domain"], "question domain mismatch")
        explanation = fr.flat(q["answer"].get("explanation", []))
        require(explanation == rec["explanation"] and not ab.explanation_errors(explanation),
                "question explanation invalid")
        if canonical_text(before.get("domain")):
            require(before["domain"] == q["domain"], "existing domain changed")
        old_explanation = fr.flat(before["answer"].get("explanation", []))
        if old_explanation:
            require(old_explanation == explanation, "existing explanation changed")
        expected["domain"] = q["domain"]
        if not old_explanation:
            expected["answer"]["explanation"] = fr.rich(explanation)
        if rec.get("corrected_answer") is not None:
            quote = " ".join(str(rec.get("official_quote") or "").split())
            require(len(quote) >= 30 and quote in qt.official_text(root / "official-evidence", evidence),
                    "answer correction lacks official evidence")
            expected["answer"].update(answer_key=rec["corrected_answer"], status="researched_official",
                                      source=evidence["source"]["url"], evidence=rec["official_quote"])
        # Triage hashes the answered source before attaching separately audited images.
        answered_hash = qr.question_hash(expected)
        for name in original_names(code, before):
            entry = media_manifest.get(name)
            require(isinstance(entry, dict) and entry.get("kind") == "existing",
                    "missing original media binding")
            raw = checked_media(root, "source/media-backup.json", entry["manifest_sha256"])
            binding = original_binding(raw, code, entry["source_code"], name)
            original_entries.setdefault(name, dict(binding, question_keys=[]))["question_keys"].append(key)
            checked_media(pack, "questions/media/" + name, binding["sha256"])
            used_media.add(name)
        for m in rec.get("media", []):
            require(Path(m["name"]).name == m["name"], "unsafe media name")
            require(m["name"] in media_manifest, "media manifest entry missing")
            entry = media_manifest[m["name"]]
            require(entry.get("kind") != "existing", "media collision")
            p = pack / "questions/media" / m["name"]
            require(p.is_file() and not p.is_symlink() and sha(p.read_bytes()) == m["sha256"]
                    == entry["sha256"], "media hash mismatch")
            require(entry["source_sha256"] in {s["sha256"] for s in receipt["sources"]},
                    "media source mismatch")
            expected["learner"].setdefault("media", []).append({
                "url": f"/storage/{code}/media/{m['name']}", "alt": entry["alt"], "kind": "image"})
            used_media.add(m["name"])
        require(not qt.needs_visual(q) or bool(q["learner"].get("media")), "required visual missing")
        require(a.get("media_sha256", []) == [m["sha256"] for m in rec.get("media", [])],
                "media verification mismatch")
        expected["answer"]["reviewer_needed"] = False
        expected["version"] = before["version"] + (1 if expected != before else 0)
        require(q == expected, "untracked question change: " + key)
        require(qr.reusable(q), "unsupported admitted question")
        alias_path = root / "source/alias-bindings.json"
        alias_bindings = load(alias_path) if alias_path.exists() else {}
        if key in alias_bindings:
            import alias_reuse
            alias_reuse.validate_binding(code, before, expected, rec, alias_bindings[key], media_manifest)
            answered_hash = alias_bindings[key]["source_question_sha256"]
        require(a.get("verdict") == "pass" and a.get("errors") == []
                and a.get("question_sha256") == answered_hash
                and a.get("evidence_sha256") == evidence["source"]["sha256"]
                and a.get("authored_sha256") == objhash({"domain": q["domain"], "explanation": explanation}),
                "question verification mismatch")
        check_provenance(a, runs, verified)
        for value in content_pack.walk(q):
            if isinstance(value, str):
                require(not content_pack.CLAIM.search(
                    re.sub(r"[-_]+", " ", unicodedata.normalize("NFKC", value))),
                    "question contains forbidden or held content")
    require(backup_path.exists() == bool(original_entries), "unexpected backup inventory")
    for name, binding in original_entries.items():
        binding["question_keys"].sort()
        require(media_manifest[name] == binding, "original media provenance mismatch")
    require(used_media == set(media_manifest), "unused media manifest entry")
    media_dir = pack / "questions/media"
    actual_media = {p.name for p in media_dir.iterdir()} if media_dir.exists() else set()
    require(actual_media == used_media, "unreferenced media file")
    require({p.name for p in (pack / "questions").iterdir()} <= {code + ".json", "media"},
            "unexpected question package file")
    return {"exam_code": code, "counts": counts, "quality_flags": flags}


def prepare(code, directory, triage_data, store, cache_path, question_schema, audit_paths, output, media_backup=None):
    """Create an unsigned package from verified content and explicit quarantine."""
    code = safe_code(code)
    directory = Path(directory)
    receipt = ab.read_recovery(directory / "phase1")
    original_path = directory / "phase1/private-draft.site-format.v2.json"
    original = load(original_path)
    evidence = official_snapshots.verify_store(store, code)
    manifest = load(directory / "phase1/original/manifest.json")
    identity_check(code, receipt, manifest, original, evidence)
    retirement_check(store, evidence)
    require(triage_data["exam_code"] == code
            and triage_data["phase1_draft_sha256"] == sha(original_path.read_bytes())
            and triage_data["evidence_sha256"] == evidence["source"]["sha256"], "triage binding mismatch")
    state = load(directory / "checkpoint.json")
    require(not state["steps"].get("authoring_and_verification", {}).get("model_error"),
            "model run incomplete; cannot finalize")
    require(state["steps"].get("phase1", {}).get("status") == "pass"
            and state["steps"].get("official_source", {}).get("status") == "pass", "initial phases incomplete")

    holds = load(directory / "question-holds.json")
    require(set(holds) <= set(triage_data["recovered"]) | set(triage_data["quarantine"]),
            "initial held question missing from triage")
    rows, seen = [], set()
    for path in audit_paths:
        for row in ab.verify_audit(path):
            if row.get("event") == "embedded_source_audit":
                row = row["record"]
            if row.get("event") == "model_response_reused":
                row = row["record"]
                if row.get("event") != "model_run":
                    raise ValueError("invalid reused model audit")
            if row.get("event") in ("model_run", "independent_verification"):
                digest = objhash(row)
                if digest not in seen:
                    seen.add(digest)
                    rows.append(row)

    bank = copy.deepcopy(original)
    bank["questions"] = []
    records, quarantined, media_manifest = {}, [], {}
    media_files = {}
    backup_raw = None
    source_images = None
    scope = ab.scope_for(evidence)
    with qr.ReuseCache(cache_path) as cache:
        for before in original["questions"]:
            key = before["question_key"]
            if key in triage_data["quarantine"]:
                item = triage_data["quarantine"][key]
                require(key not in triage_data["recovered"], "question both recovered and quarantined")
                quarantined.append({"question_key": key, "question_sha256": qr.question_hash(before),
                                    "reason": item["reason"], "previous_reason": item.get("previous_reason", ""),
                                    "original_question": before})
                continue
            for name in original_names(code, before):
                if name not in media_files:
                    backup_raw, binding, media_files[name] = restore_original(code, name, media_backup)
                    media_manifest[name] = dict(binding, question_keys=[])
                require(media_manifest[name].get("kind") == "existing", "media collision")
                media_manifest[name]["question_keys"].append(key)
            q = copy.deepcopy(before)
            rec = copy.deepcopy(triage_data["recovered"].get(key))
            media = []
            if rec is not None:
                require(rec["original_question_sha256"] == qr.question_hash(before), "triage question changed")
                if rec.get("corrected_answer") is not None:
                    # The correction quote is recorded in the triage output.
                    quote = rec.get("official_quote", "")
                    require(isinstance(quote, str) and len(" ".join(quote.split())) >= 30
                            and " ".join(quote.split()) in qt.official_text(store, evidence),
                            "answer correction lacks official evidence")
                    q["answer"].update(answer_key=rec["corrected_answer"], status="researched_official",
                                       source=evidence["source"]["url"], evidence=quote)
                images = triage_data["media"].get(key, [])
                if images:
                    if source_images is None:
                        source_images = qt.source_images(directory, code)
                    fields = ("sha256", "source_sha256", "page", "bbox")
                    require([[m[k] for k in fields] for m in images] ==
                            [[m[k] for k in fields] for m in source_images.get(key, [])],
                            "media differs from source extraction")
                for m in images:
                    require(Path(m["name"]).name == m["name"], "unsafe media name")
                    data = Path(m["file"]).read_bytes()
                    require(sha(data) == m["sha256"], "recovered media changed")
                    alt = "Original diagram or data table for this question, extracted from the supplied source."
                    media.append({"name": m["name"], "sha256": m["sha256"]})
                    require(m["name"] not in media_manifest, "media collision")
                    media_manifest[m["name"]] = {k: m[k] for k in ("sha256", "source_sha256", "page", "bbox")} | {"alt": alt}
                    media_files[m["name"]] = data
                    q["learner"].setdefault("media", []).append({
                        "url": f"/storage/{code}/media/{m['name']}", "alt": alt, "kind": "image"})
            else:
                cached = cache.get(before, scope)
                require(cached is not None, "question has neither verification nor quarantine: " + key)
                rec = {"domain": cached["domain"], "explanation": cached["explanation"],
                       "audit": cached["audit"], "corrected_answer": None}
            q["domain"] = rec["domain"]
            if not fr.flat(q["answer"].get("explanation", [])):
                q["answer"]["explanation"] = fr.rich(rec["explanation"])
            q["answer"]["reviewer_needed"] = False
            if q != before:
                q["version"] = before["version"] + 1
            bank["questions"].append(q)
            records[key] = {"domain": rec["domain"], "explanation": rec["explanation"],
                            "audit": rec["audit"], "corrected_answer": rec.get("corrected_answer"),
                            "official_quote": rec.get("official_quote", ""), "media": media}

    keys = {q["question_key"] for q in original["questions"]}
    require(set(triage_data["quarantine"]) | set(triage_data["recovered"]) <= keys, "unknown triage question")
    bank["exam"]["question_count"] = len(bank["questions"])
    bank["exam"]["name"] = evidence["official_title"]
    bank["exam"]["certification"] = evidence["official_title"]

    counts = {"original": len(original["questions"]), "admitted": len(bank["questions"]),
              "quarantined": len(quarantined)}
    flags = quality_flags(counts)
    out = new_dir(output)
    generate_content_pack.generate(store, code, out / "content-pack")
    write(out / "content-pack/questions" / (code + ".json"), bank)
    for name, data in media_files.items():
        write(out / "content-pack/questions/media" / name, data)
    for src, dest in (
        (original_path, "phase1-draft.site-format.v2.json"),
        (directory / "phase1/receipt.json", "phase1-receipt.json"),
        (directory / "phase1/original/manifest.json", "manifest.json"),
        (directory / "phase1/lineage/phase1.json", "phase1-lineage.json"),
        (directory / "phase1/phase3/source-verification.json", "source-verification.json"),
        (Path(question_schema), "question.schema.json")):
        write(out / "source" / dest, Path(src).read_bytes())
    bundle = copy.deepcopy(load(Path(store) / "evidence.json"))
    bundle["exams"] = {code: evidence}
    write(out / "official-evidence/evidence.json", bundle)
    h = evidence["source"]["sha256"]
    write(out / "official-evidence/snapshots" / (h + ".bin"),
          (Path(store) / "snapshots" / (h + ".bin")).read_bytes())
    write(out / "quarantined-questions.json", {"exam_code": code, "counts": counts, "questions": quarantined})
    write(out / "verification-records.json", records)
    if triage_data.get("alias_bindings"):
        bindings = triage_data["alias_bindings"]
        require(set(bindings) <= set(records), "alias binding for unknown admitted question")
        write(out / "source/alias-bindings.json", bindings)
    if backup_raw is not None:
        write(out / "source/media-backup.json", backup_raw)
        for entry in media_manifest.values():
            if entry.get("kind") == "existing":
                entry["question_keys"].sort()
    write(out / "media-manifest.json", media_manifest)
    write(out / "package.json", {
        "schema": "private-exam-package-v1", "exam_code": code, "counts": counts,
        "quality_flags": flags,
        "question_schema_sha256": sha(Path(question_schema).read_bytes()),
        "metadata_overlay": {"original_name": original["exam"].get("name"),
                             "original_certification": original["exam"].get("certification"),
                             "official_title": evidence["official_title"],
                             "source_sha256": h},
        "private": True, "promoted": False, "published": False})

    needed_runs = {r["audit"][k] for r in records.values() for k in ("author_run_id", "verifier_run_id")}
    audit = ab.Audit(out / "audit.jsonl")
    for row in rows:
        if ((row["event"] == "model_run" and row["run_id"] in needed_runs)
                or (row["event"] == "independent_verification" and row.get("verifier_run_id") in needed_runs)):
            audit.add({"event": "source_audit", "record": row})
    audit.add({"event": "package_prepared", "exam_code": code, "counts": counts,
               "quality_flags": flags,
               "phase1_sha256": receipt["artifacts"]["lineage/phase1.json"],
               "questions_sha256": sha((out / "content-pack/questions" / (code + ".json")).read_bytes())})
    validate_content(out)
    return out


def subject(root, phase):
    root = Path(root)
    if phase in ("phase2", "phase3"):
        return objhash(inventory(root, exclude=("signatures.json", "site-import.json", "phase-status.json")))
    return objhash(inventory(root, exclude=("signatures.json", "phase-status.json")))


def evidence_for(root, phase, who):
    root = Path(root)
    records = load(root / "verification-records.json")
    if who == "first":
        data = [{"question_key": k, "run": v["audit"]["author_run_id"],
                 "authored": v["audit"]["authored_sha256"]} for k, v in sorted(records.items())]
    else:
        data = [{"question_key": k, "run": v["audit"]["verifier_run_id"],
                 "verdict": v["audit"]["verdict"], "question": v["audit"]["question_sha256"]}
                for k, v in sorted(records.items())]
    summary = json.dumps({"phase": phase, "role": "author" if who == "first" else "independent_verifier",
                          "questions": len(data), "records_sha256": objhash(data)},
                         sort_keys=True, separators=(",", ":"))
    return summary


def check_canary(canary, code):
    require(isinstance(canary, dict) and canary.get("exam_code") == code
            and canary.get("status") == "pass" and canary.get("isolated") is True,
            "isolated site canary did not pass")
    checks = canary.get("checks", {})
    required = ("dry_run", "stage", "repeat", "contamination_rejection", "duplicate_seo_rejection",
                "rollback", "reimport_after_rollback", "questions_dry_run",
                "contamination", "preflight", "seo", "no_live_publication")
    require(isinstance(checks, dict) and all(checks.get(k) is True for k in required) and all(v is True for v in checks.values()), "isolated site canary checks incomplete")


def sign_package(root, key_dir, trust_path, canary_runner):
    root = Path(root)
    private_path(root)
    trusted = trust(trust_path)
    require(not (root / "signatures.json").exists(), "package already signed")
    info = validate_content(root)
    code = info["exam_code"]
    signatures = []
    batch = str(uuid.uuid4())

    def add(phase, who):
        summary = evidence_for(root, phase, who)
        t = int(time.time())
        body = {
            "schema": "private-exam-signature-v1", "exam_code": code, "phase": phase,
            "verifier": who, "scope": SCOPE, "policy_version": POLICY, "batch_id": batch,
            "run_id": str(uuid.uuid4()), "subject_sha256": subject(root, phase),
            "previous_sha256": objhash(signatures[-1]) if signatures else
                sha((root / "source/phase1-lineage.json").read_bytes()),
            "verdict": "approve", "executed_at": t, "expires_at": t + 90 * 86400,
            "audit": {"model_version": "codex-cli-default", "evidence_log": summary,
                      "evidence_sha256": sha(summary.encode())}}
        signatures.append({"body": body, "signature": sign_message(key_dir, who, body, trusted)})

    add("phase2", "first")
    add("phase3", "second")
    canary = canary_runner(root)
    check_canary(canary, code)
    write(root / "site-import.json", canary)
    add("phase4", "first")
    add("phase4", "second")
    write(root / "signatures.json", {
        "schema": "private-exam-signatures-v1", "policy_version": POLICY,
        "public_keys": trusted["keys"], "signatures": signatures,
        "custody": "Locally provisioned keys for private review; not deployed to production."})
    result = verify_package(root, trust_path)
    write(root / "phase-status.json", result)
    return result


def verify_package(root, trust_path, current=None):
    root = Path(root)
    trusted = trust(trust_path)
    inventory(root)
    info = validate_content(root)
    doc = load(root / "signatures.json")
    require(doc.get("schema") == "private-exam-signatures-v1" and doc.get("policy_version") == POLICY,
            "invalid signature bundle")
    require(doc.get("public_keys") == trusted["keys"], "package public keys differ from trusted registry")
    sigs = doc.get("signatures")
    require(isinstance(sigs, list) and len(sigs) == len(SIGNERS), "required signatures missing")
    current = int(time.time()) if current is None else current
    previous = sha((root / "source/phase1-lineage.json").read_bytes())
    runs, evidences = set(), set()
    last_time = 0
    batch = sigs[0].get("body", {}).get("batch_id")
    for sig, (phase, who) in zip(sigs, SIGNERS):
        require(isinstance(sig, dict) and set(sig) == {"body", "signature"}, "invalid signature record")
        b = sig["body"]
        verify_signature(trusted["keys"][who], b, sig["signature"])
        require(b.get("schema") == "private-exam-signature-v1" and b.get("exam_code") == info["exam_code"]
                and b.get("phase") == phase and b.get("verifier") == who and b.get("scope") == SCOPE
                and b.get("policy_version") == POLICY and b.get("verdict") == "approve"
                and b.get("batch_id") == batch, "signature scope mismatch")
        require(b.get("subject_sha256") == subject(root, phase), "signed package content changed")
        require(b.get("previous_sha256") == previous, "signed phase lineage mismatch")
        t, expiry = b.get("executed_at"), b.get("expires_at")
        require(type(t) is int and type(expiry) is int and 0 < t <= current < expiry
                and t >= last_time, "signature expired or timestamp invalid")
        a = b.get("audit", {})
        summary = evidence_for(root, phase, who)
        require(a.get("evidence_log") == summary and a.get("evidence_sha256") == sha(summary.encode()),
                "signed audit evidence mismatch")
        require(b.get("run_id") not in runs and a["evidence_sha256"] not in evidences,
                "signature passes are not distinct")
        runs.add(b["run_id"])
        evidences.add(a["evidence_sha256"])
        previous = objhash(sig)
        last_time = t
    check_canary(load(root / "site-import.json"), info["exam_code"])
    status = {"schema": "private-exam-phase-status-v1", "exam_code": info["exam_code"],
            "counts": info["counts"], "quality_flags": info["quality_flags"],
            "phases": {f"phase{i}": "pass" for i in range(1, 5)},
            "scope": SCOPE, "promoted": False, "published": False}
    if (root / "phase-status.json").exists():
        saved = load(root / "phase-status.json")
        if "quality_flags" not in load(root / "package.json") and "quality_flags" not in saved:
            # Old signed bytes remain unchanged. The returned view always exposes derived flags.
            require(saved == {k: v for k, v in status.items() if k != "quality_flags"},
                    "phase status mismatch")
        else:
            require(saved == status, "phase status mismatch")
    return status


def main(argv=None):
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("package")
    ap.add_argument("--trust", required=True, help="operator-controlled public key registry")
    args = ap.parse_args(argv)
    try:
        print(json.dumps(verify_package(args.package, args.trust)))
        return 0
    except (OSError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as e:
        print(json.dumps({"status": "held", "error": str(e)}), file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
