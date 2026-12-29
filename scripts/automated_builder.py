#!/usr/bin/env python3
"""Single private entrypoint for automated Phase 1-4 exam preparation.

  python scripts/automated_builder.py --job JOB.json --snapshot-manifest MANIFEST \
      --cache PRIVATE.sqlite --output PRIVATE_NEW_DIR [--author codex|cache-only]

Job: {"schema":"automated-builder-job-v1","question_schema":"...",
      "exams":[{"exam_code":"...","manifest":"...","source_dir":"...",
                "existing":"..."}]} 
Optional exam fields: previous_recovery (hash-checked extraction cache),
identity_alias, visual_reviews, domain_mapping, holds, protected_keys.

The orchestrator never promotes or publishes. Existing signed Phase 2-4 gates
remain mandatory; unsigned AI verification is recorded separately.
Exit codes: 0 all formal phases pass; 2 held or rejected.
"""
from __future__ import annotations

import argparse
from concurrent.futures import ThreadPoolExecutor
import copy
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import threading
import uuid

sys.path.insert(0, str(Path(__file__).resolve().parent))
from automation_common import (ROOT, child_env, compact, load, new_dir, now, objhash,
                               policy_reason, private_path, replace, safe_code, sha, write)
from canonical_package import canonical_site, canonical_text, strict_loads
import content_pack
import fleet_recovery as fr
import generate_content_pack
import official_snapshots
import source_issuer_identity
import question_reuse as qr
import smart_intake

EXAM_FIELDS = {"exam_code", "manifest", "source_dir", "existing", "previous_recovery",
               "identity_alias", "visual_reviews", "domain_mapping", "holds", "protected_keys"}
USAGE = re.compile(r"usage limit|rate limit|quota|insufficient_quota|limit reached|too many requests|credit balance", re.I)


class ModelUnavailable(RuntimeError):
    pass


def object_schema(properties):
    return {"type": "object", "additionalProperties": False,
            "properties": properties, "required": list(properties)}


S = {"type": "string"}
AUTHOR_SCHEMA = object_schema({"items": {"type": "array", "items": object_schema({
    "id": S, "domain_id": S, "explanation": S,
    "needs_review": {"type": "boolean"}, "reason": S})}})
VERIFY_SCHEMA = object_schema({"items": {"type": "array", "items": object_schema({
    "id": S, "selected_answers": {"type": "array", "items": {"type": "integer"}},
    "domain_ok": {"type": "boolean"}, "explanation_ok": {"type": "boolean"},
    "reason": S})}})


class Audit:
    def __init__(self, path):
        self.path = private_path(path)
        self.lock = threading.Lock()
        self.previous = None
        self.count = 0

    def add(self, event):
        with self.lock:
            row = {"sequence": self.count + 1, "at": now(), "previous_sha256": self.previous, **event}
            row["sha256"] = objhash(row)
            fd = os.open(self.path, os.O_WRONLY | os.O_CREAT | os.O_APPEND, 0o600)
            with os.fdopen(fd, "ab") as f:
                f.write(compact(row) + b"\n")
                f.flush()
                os.fsync(f.fileno())
            self.previous = row["sha256"]
            self.count += 1
            return row


def verify_audit(path):
    previous = None
    rows = []
    for i, line in enumerate(Path(path).read_text(encoding="utf-8").splitlines(), 1):
        row = strict_loads(line)
        if not isinstance(row, dict):
            raise ValueError("invalid audit row")
        body = {k: v for k, v in row.items() if k != "sha256"}
        if row.get("sequence") != i or row.get("previous_sha256") != previous or row.get("sha256") != objhash(body):
            raise ValueError("audit chain mismatch")
        previous = row["sha256"]
        rows.append(row)
    return rows


class Codex:
    def __init__(self, model=None, timeout=900):
        self.model = model
        self.timeout = timeout
        self.stopped = threading.Event()
        self.stop_reason = ""

    def __call__(self, role, prompt, effort):
        if self.stopped.is_set():
            raise ModelUnavailable(self.stop_reason or "model stopped")
        schema = AUTHOR_SCHEMA if role == "author" else VERIFY_SCHEMA
        with tempfile.TemporaryDirectory(prefix="exam-builder-codex-") as tmp:
            tmp = Path(tmp)
            sp, op = tmp / "schema.json", tmp / "response.json"
            sp.write_text(json.dumps(schema))
            cmd = ["codex", "exec", "--ephemeral", "--skip-git-repo-check",
                   "--ignore-user-config", "--sandbox", "read-only", "-C", str(tmp),
                   "-c", f'model_reasoning_effort="{effort}"',
                   "--output-schema", str(sp), "--json", "-o", str(op)]
            if self.model:
                cmd += ["--model", self.model]
            cmd.append("-")
            try:
                p = subprocess.run(cmd, input=prompt, text=True, capture_output=True,
                                   timeout=self.timeout, env=child_env(), cwd=tmp)
            except (OSError, subprocess.TimeoutExpired) as e:
                self.stopped.set()
                self.stop_reason = "codex unavailable: " + type(e).__name__
                raise ModelUnavailable(self.stop_reason) from e
            if p.returncode or not op.exists():
                detail = (p.stderr + "\n" + p.stdout)[-4000:]
                self.stopped.set()
                self.stop_reason = ("codex usage limit reached" if USAGE.search(detail)
                                    else f"codex failed with exit code {p.returncode}")
                raise ModelUnavailable(self.stop_reason)
            usage = {}
            for line in p.stdout.splitlines():
                try:
                    event = json.loads(line)
                except ValueError:
                    continue
                if isinstance(event, dict) and event.get("type") == "turn.completed":
                    usage = event.get("usage") or {}
            return strict_loads(op.read_text(encoding="utf-8")), usage


def question_view(q, ident):
    return {"id": ident, "type": q["type"], "question": fr.flat(q["learner"]["stem"]),
            "choices": [fr.flat(c) for c in q["learner"].get("choices", [])]}


def domain_view(evidence):
    return [{"id": d["id"], "name": d["name"], "weight": d["weight"],
             "objectives": d["objectives"][:12]} for d in evidence["domains"]]


def make_prompt(role, evidence, items, feedback=None):
    import prompt_router
    if role not in ("author", "verify"):
        raise ValueError("unknown prompt role")
    payload = {"exam": evidence["official_title"], "official_url": evidence["source"]["url"],
               "domains": domain_view(evidence), "questions": items}
    if feedback:
        payload["previous_review_feedback"] = feedback
    return prompt_router.build(role, payload)


def indexed(response, ids):
    if not isinstance(response, dict) or set(response) != {"items"} or not isinstance(response["items"], list):
        raise ValueError("invalid model response")
    out = {}
    for item in response["items"]:
        if not isinstance(item, dict) or not isinstance(item.get("id"), str):
            raise ValueError("invalid model item")
        if item["id"] not in ids or item["id"] in out:
            raise ValueError("unknown or duplicate model item")
        out[item["id"]] = item
    return out


def explanation_errors(text):
    if not isinstance(text, str) or len(text.strip()) < 20:
        return ["explanation_missing_or_short"]
    errors = []
    words = text.split()
    if len(words) > 140:
        errors.append("explanation_too_long")
    if re.search(r"[<>]|https?://|www\.|[\u2013\u2014]", text):
        errors.append("explanation_markup_or_dash")
    if content_pack.CLAIM.search(text):
        errors.append("explanation_forbidden_claim")
    from check_explanation_style import BANNED, TEMPLATE_PHRASES, EMOJI_RE, _sentences
    low = text.casefold()
    if any(p.casefold() in low for p in (*BANNED, *TEMPLATE_PHRASES)):
        errors.append("explanation_template_or_banned_phrase")
    if EMOJI_RE.search(text):
        errors.append("explanation_emoji")
    if any(len(s.split()) > 25 for s in _sentences(text)):
        errors.append("explanation_sentence_too_long")
    return errors


def read_recovery(path):
    path = Path(path)
    receipt = load(path / "receipt.json")
    for name, expected in receipt.get("artifacts", {}).items():
        rel = Path(name)
        if rel.is_absolute() or ".." in rel.parts:
            raise ValueError("unsafe recovery artifact path")
        p = path / rel
        if p.is_symlink() or not p.is_file() or sha(p.read_bytes()) != expected:
            raise ValueError("recovery artifact hash mismatch: " + name)
    return receipt


def previous_pages(path, code):
    receipt = read_recovery(path)
    if receipt["exam_code"] != code:
        raise ValueError("previous recovery exam mismatch")
    pages = {}
    for i in range(len(receipt["sources"])):
        d = load(Path(path) / "phase1" / f"source-{i + 1}.pages.json")
        rows = copy.deepcopy(d["pages"])
        # Reapply visual reviews from the current job rather than inheriting them.
        for p in rows:
            if "visual_review" in p:
                p.pop("visual_review")
                if p["status"] == "visual_reviewed":
                    p["status"] = "ocr_visual_review"
        pages[i] = {"sha256": d["sha256"], "pages": rows}
    return pages


def scope_for(evidence):
    return objhash({"vendor": evidence["vendor"], "domains": qr.domain_scope(evidence["domains"])})


def site_dry_run(pack, output, artisan, site_root):
    report = Path(output)
    cmd = ["php", "-d", "memory_limit=1G", str(artisan), "content-pack:import",
           str(pack), "--dry-run", "--report=" + str(report)]
    p = subprocess.run(cmd, cwd=site_root, env=child_env(), capture_output=True, text=True, timeout=120)
    data = load(report) if report.is_file() else {}
    return {"status": "pass" if p.returncode == 0 and data.get("valid") is True else "held",
            "exit_code": p.returncode, "valid": data.get("valid", False),
            "errors": data.get("errors", []), "dry_run": True}


class Pipeline:
    def __init__(self, job, output, cache, model, audit, store, batch_size=40,
                 escalate=True, site=None):
        self.job = job
        self.out = Path(output)
        self.cache_path = cache
        self.model = model
        self.audit = audit
        self.store = Path(store)
        self.batch_size = batch_size
        self.escalate = escalate
        self.site = site
        self.prior = None
        self.token_budget = None
        self.journal = None
        self.resume_responses = False
        self.phase1_only = False
        self.hygiene = False
        self.initial_flags = {}
        self.media_backups = {}
        self.prepared = {}
        self.media_backup_root = None
        self.alias_members = {}

    def call(self, code, role, evidence, items, effort, feedback=None):
        import prompt_router as pr
        prompt = make_prompt(role, evidence, items, feedback)
        run_id = role + "-" + uuid.uuid4().hex
        key = pr.ResponseJournal.key(role, prompt, effort)
        if self.journal and self.resume_responses:
            with pr.ResponseJournal(self.journal) as journal:
                saved = journal.get(key)
            if saved:
                event = saved["event"]
                self.audit.add({"event": "model_response_reused", "exam_code": code,
                                "record": event, "role": role, "run_id": event["run_id"]})
                return event["run_id"], indexed(saved["response"], {i["id"] for i in items})
        try:
            response, usage = self.model(role, prompt, effort)
        except ModelUnavailable as e:
            self.audit.add({"event": "model_unavailable", "exam_code": code, "role": role,
                            "effort": effort, "reason": str(e), "items": len(items), "retried": False})
            raise
        event = self.audit.add({"event": "model_run", "exam_code": code, "role": role, "run_id": run_id,
                        "effort": effort, "prompt_sha256": sha(prompt.encode()),
                        "prefix_sha256": sha(pr.PREFIXES[role].encode()),
                        "response_sha256": objhash(response), "items": len(items), "usage": usage})
        if self.journal:
            with pr.ResponseJournal(self.journal) as journal:
                journal.put(key, response, event, self.audit.path)
        return run_id, indexed(response, {i["id"] for i in items})

    def batches(self, pending, groups, evidence):
        import prompt_router as pr
        if self.token_budget is None:
            return [pending[start:start + self.batch_size]
                    for start in range(0, len(pending), self.batch_size)]
        overhead = pr.tokens(pr.PREFIXES["author"]) + pr.tokens({
            "exam": evidence["official_title"], "domains": domain_view(evidence)})
        def size(h):
            q = groups[h]
            v = question_view(q, "q1")
            v["recorded_answers"] = q.get("answer", {}).get("answer_key")
            existing = fr.flat(q.get("answer", {}).get("explanation", []))
            if existing:
                v["preserve_explanation"] = existing
            # Reserve space for the explanation sent to independent verification.
            return pr.tokens(v) + 220
        return pr.split_batches(pending, self.batch_size, self.token_budget, overhead, size)

    def author_verify(self, code, evidence, group, effort="low", feedback=None, authored=None):
        """Author and independently verify one batch. Returns accepted and flagged items."""
        import prompt_router as pr
        if effort == "high":
            pr.check_route(effort, [(feedback or {}).get(f"q{i + 1}", "") for i in range(len(group))])
        elif effort != "low":
            raise ValueError("unsupported reasoning effort")
        domains = {d["id"]: d["name"] for d in evidence["domains"]}
        ids = {f"q{i + 1}": h for i, h in enumerate(group)}
        accepted, flagged = {}, {}
        if authored is None:
            items = []
            for ident, h in ids.items():
                q = group[h]
                v = question_view(q, ident)
                v["recorded_answers"] = q["answer"]["answer_key"]
                if canonical_text(q.get("domain")) and q["domain"] in domains.values():
                    v["existing_domain"] = q["domain"]
                existing = fr.flat(q["answer"].get("explanation", []))
                if existing and not feedback:
                    v["preserve_explanation"] = existing
                items.append(v)
            author_id, responses = self.call(code, "author", evidence, items, effort, feedback)
            authored = {}
            for ident, h in ids.items():
                q = group[h]
                r = responses.get(ident)
                if (not isinstance(r, dict) or set(r) != {"id", "domain_id", "explanation", "needs_review", "reason"}
                        or type(r.get("needs_review")) is not bool):
                    flagged[h] = "author_response_missing_or_invalid"
                    continue
                domain = domains.get(r["domain_id"])
                explanation = r["explanation"].strip() if isinstance(r["explanation"], str) else ""
                errors = explanation_errors(explanation)
                if domain is None:
                    errors.append("domain_not_official")
                if canonical_text(q.get("domain")) and domain != q["domain"]:
                    errors.append("existing_domain_conflict")
                existing = fr.flat(q["answer"].get("explanation", []))
                if existing and explanation != existing:
                    errors.append("existing_explanation_conflict")
                if r["needs_review"]:
                    errors.append("author_flagged: " + str(r["reason"])[:500])
                if errors:
                    flagged[h] = "; ".join(errors)
                    self.audit.add({"event": "author_flag", "exam_code": code, "question_sha256": h,
                                    "author_run_id": author_id, "reasons": errors})
                    continue
                authored[h] = {"domain": domain, "explanation": explanation, "author_run_id": author_id}
        review_ids = {ident: h for ident, h in ids.items() if h in authored}
        if not review_ids:
            return accepted, flagged
        items = []
        for ident, h in review_ids.items():
            v = question_view(group[h], ident)
            a = authored[h]
            v.update(proposed_domain=a["domain"], proposed_explanation=a["explanation"])
            items.append(v)
        verifier_id, reviews = self.call(code, "verify", evidence, items, effort)
        for ident, h in review_ids.items():
            q, a, r = group[h], authored[h], reviews.get(ident)
            errors = []
            if (not isinstance(r, dict) or set(r) != {"id", "selected_answers", "domain_ok", "explanation_ok", "reason"}
                    or not isinstance(r.get("selected_answers"), list)
                    or any(type(i) is not int for i in r["selected_answers"])):
                errors.append("verifier_response_missing_or_invalid")
            else:
                if sorted(r["selected_answers"]) != sorted(q["answer"]["answer_key"]):
                    errors.append("independent_answer_disagreement")
                if r["domain_ok"] is not True:
                    errors.append("domain_rejected")
                if r["explanation_ok"] is not True:
                    errors.append("explanation_rejected")
            if verifier_id == a["author_run_id"]:
                errors.append("verification_not_independent")
            record = {
                "question_sha256": h, "verdict": "held" if errors else "pass",
                "author_run_id": a["author_run_id"], "verifier_run_id": verifier_id,
                "authored_sha256": objhash({"domain": a["domain"], "explanation": a["explanation"]}),
                "evidence_sha256": evidence["source"]["sha256"], "errors": errors,
                "verifier_reason": str(r.get("reason", ""))[:1000] if isinstance(r, dict) else "",
                "signed": False}
            self.audit.add({"event": "independent_verification", "exam_code": code, **record})
            if errors:
                flagged[h] = "; ".join(errors + ([record["verifier_reason"]] if record["verifier_reason"] else []))
            else:
                accepted[h] = {**a, "audit": record}
        return accepted, flagged

    def run_exam(self, spec):
        code = safe_code(spec["exam_code"])
        out = new_dir(self.out / code)
        state = {"exam_code": code, "status": "running", "promoted": False, "importable": False,
                 "steps": {}, "counts": {}, "phases": {}}

        def checkpoint(step, status, **details):
            state["steps"][step] = {"status": status, "at": now(), **details}
            replace(out / "checkpoint.json", state)
            self.audit.add({"event": "step", "exam_code": code, "step": step, "status": status})

        try:
            if code in self.prepared:
                import shutil
                prepared = Path(self.prepared[code])
                reason = policy_reason(code)
                if reason:
                    raise ValueError(reason)
                saved = load(prepared / "checkpoint.json")
                if saved.get("exam_code") != code or saved.get("status") != "phase1_ready":
                    raise ValueError("prepared phase 1 is not reusable")
                receipt = read_recovery(prepared / "phase1")
                if receipt["exam_code"] != code:
                    raise ValueError("prepared phase 1 exam mismatch")
                if receipt["manifest_sha256"] != sha(Path(spec["manifest"]).read_bytes()):
                    raise ValueError("manifest changed after phase 1")
                smart_intake.read_sources(spec["manifest"], spec["source_dir"],
                                          cached=previous_pages(prepared / "phase1", code))
                for item in prepared.rglob("*"):
                    if item.is_symlink():
                        raise ValueError("symlink in prepared phase 1")
                shutil.copytree(prepared, out, dirs_exist_ok=True)
                state.update(copy.deepcopy(saved))
                state["status"] = "running"
                draft = load(out / "phase1/private-draft.site-format.v2.json")
                original = copy.deepcopy(draft)
                evidence = official_snapshots.verify_store(self.store, code)
                if state["steps"]["official_source"]["source_sha256"] != evidence["source"]["sha256"]:
                    raise ValueError("official evidence changed after phase 1")
                previous_rename = state["steps"]["official_source"].get("issuer_rename_binding")
                if previous_rename is not None or source_issuer_identity.entry(code) is not None:
                    rename_binding = source_issuer_identity.binding(
                        code, receipt, load(spec["manifest"]), evidence, self.store,
                        sha(Path(spec["manifest"]).read_bytes()))
                    if previous_rename != rename_binding:
                        raise ValueError("issuer rename binding changed after phase 1")
                import vendor_syllabus
                vendor_syllabus.enforce_available(self.store, evidence)
            else:
                reason = policy_reason(code)
                if reason:
                    raise ValueError(reason)
                manifest = load(spec["manifest"])
                if manifest.get("exam_code") != code:
                    raise ValueError("job and manifest exam mismatch")
                alias = load(spec["identity_alias"]) if spec.get("identity_alias") else None
                reviews = load(spec["visual_reviews"]) if spec.get("visual_reviews") else None
                cache_pages = previous_pages(spec["previous_recovery"], code) if spec.get("previous_recovery") else None
                intake = smart_intake.check(spec["manifest"], spec["source_dir"], cached=cache_pages, alias=alias)
                write(out / "intake.json", intake)
                if intake["status"] != "pass":
                    checkpoint("phase1", "held", reasons=[f["kind"] for f in intake["findings"]])
                    raise ValueError("intake identity check failed")
                receipt = fr.recover(
                    spec["manifest"], spec["source_dir"], out / "phase1", self.job["question_schema"],
                    existing=spec.get("existing"), holds=spec.get("holds", []),
                    domain_mapping=load(spec["domain_mapping"]) if spec.get("domain_mapping") else None,
                    ocr=self.job.get("ocr", True), cached_pages=cache_pages,
                    protected_keys=spec.get("protected_keys", []), identity_alias=alias, visual_reviews=reviews)
                if receipt["phases"]["phase1"]["status"] != "pass":
                    checkpoint("phase1", "held", reasons=receipt["phases"]["phase1"]["reasons"])
                    raise ValueError("phase 1 held")
                draft = load(out / "phase1/private-draft.site-format.v2.json")
                original = copy.deepcopy(draft)
                checkpoint("phase1", "pass", questions=len(draft["questions"]))

                evidence = official_snapshots.verify_store(self.store, code)
                from automation_common import ident as normalize_id
                vendor_config = load(ROOT / "config/vendor_display_names.json")
                vendors = {**vendor_config.get("syllabus_vendors", {}), **vendor_config["vendors"]}
                expected_vendor = vendors.get(evidence["vendor"], {}).get("display_name")
                if manifest.get("vendor_slug") != evidence["vendor"] or normalize_id(draft["exam"].get("vendor")) != normalize_id(expected_vendor):
                    raise ValueError("official evidence vendor mismatch")
                rename_binding = source_issuer_identity.binding(
                    code, receipt, manifest, evidence, self.store,
                    sha(Path(spec["manifest"]).read_bytes()))
                import vendor_syllabus
                vendor_syllabus.enforce_available(self.store, evidence)
                checkpoint("official_source", "pass", source_sha256=evidence["source"]["sha256"],
                           **({"issuer_rename_binding": rename_binding} if rename_binding else {}))
                if self.hygiene:
                    import preflight_hygiene
                    import vendor_syllabus
                    vendor_syllabus.enforce_available(self.store, evidence)
                    if code not in self.media_backups and self.media_backup_root:
                        backup = preflight_hygiene.discover_backup(
                            self.media_backup_root, code, draft, self.alias_members.get(code, ()))
                        if backup:
                            self.media_backups[code] = backup
                    hygiene = preflight_hygiene.check_exam(code, out, self.media_backups.get(code))
                    write(out / "preflight-hygiene.json", hygiene)
                    if hygiene["status"] != "pass":
                        checkpoint("preflight_hygiene", "held", reasons=hygiene["blocking"])
                        raise ValueError("pre-AI hygiene held: " + ", ".join(hygiene["blocking"]))
                    checkpoint("preflight_hygiene", "pass", findings=len(hygiene["findings"]))
                if self.phase1_only:
                    state["status"] = "phase1_ready"
                    replace(out / "checkpoint.json", state)
                    return state


            scope = scope_for(evidence)
            conflicts, _ = qr.conflict_hashes({code: draft})
            groups = {}
            flagged = {}
            if self.prior:
                from question_triage import source_images
                images = source_images(out, code)
            reused_holds = set()
            hygiene_holds = {}
            if self.hygiene:
                hygiene_holds = load(out / "preflight-hygiene.json")["quarantine"]
            for q in draft["questions"]:
                h = qr.question_hash(q)
                if q["question_key"] in hygiene_holds:
                    flagged[h] = "preflight_hygiene: " + hygiene_holds[q["question_key"]]
                    continue
                if self.prior and self.prior.match(code, evidence, q, images.get(q["question_key"], [])):
                    reused_holds.add(q["question_key"])
                    continue
                if not qr.reusable(q):
                    flagged[h] = "unsupported_question_for_automated_authoring"
                elif h in conflicts:
                    flagged[h] = "conflicting_answers"
                else:
                    groups.setdefault(h, q)

            accepted = {}
            reused = set()
            with qr.ReuseCache(self.cache_path) as cache:
                for h, q in groups.items():
                    rec = cache.get(q, scope)
                    if rec is None:
                        continue
                    if rec["domain"] not in {d["name"] for d in evidence["domains"]}:
                        continue
                    if rec["audit"]["evidence_sha256"] != evidence["source"]["sha256"]:
                        continue
                    accepted[h] = {"domain": rec["domain"], "explanation": rec["explanation"], "audit": rec["audit"]}
                    reused.add(h)
                checkpoint("dedup", "pass", unique=len(groups), cache_hits=len(reused),
                           uncached=len(groups) - len(reused))

                def save(items):
                    for h, a in items.items():
                        cache.put(groups[h], scope, a["domain"], a["explanation"], a["audit"])
                        accepted[h] = a

                pending = [h for h in groups if h not in accepted]
                unavailable = None
                for h in pending:
                    if h in self.initial_flags.get(code, {}):
                        flagged[h] = self.initial_flags[code][h]
                pending = [h for h in pending if h not in flagged]
                if self.model is not None:
                    for batch_ids in self.batches(pending, groups, evidence):
                        batch = {h: groups[h] for h in batch_ids}
                        try:
                            ok, bad = self.author_verify(code, evidence, batch, "low")
                            save(ok)
                            flagged.update(bad)
                        except ModelUnavailable as e:
                            unavailable = str(e)
                            replace(out / "authoring-progress.json",
                                    {"status": "paused", "accepted": len(accepted), "flagged": flagged,
                                     "pending": [h for h in pending if h not in accepted and h not in flagged],
                                     "error": unavailable, "retried": False, "at": now()})
                            break
                        except ValueError as e:
                            for h in batch:
                                if h not in accepted:
                                    flagged[h] = "invalid_model_response: " + str(e)
                        replace(out / "authoring-progress.json",
                                {"accepted": len(accepted), "flagged": flagged, "at": now()})
                    hard = [h for h in pending if h in flagged]
                    if hard and self.escalate and not unavailable:
                        for batch_ids in self.batches(hard, groups, evidence):
                            batch = {h: groups[h] for h in batch_ids}
                            feedback = {f"q{i + 1}": flagged[h] for i, h in enumerate(batch)}
                            try:
                                ok, bad = self.author_verify(code, evidence, batch, "high", feedback)
                                save(ok)
                                for h in ok:
                                    flagged.pop(h, None)
                                flagged.update(bad)
                            except ModelUnavailable as e:
                                unavailable = str(e)
                                break
                            except ValueError as e:
                                for h in batch:
                                    flagged[h] = "invalid_model_response: " + str(e)
                for h in groups:
                    if h not in accepted and h not in flagged:
                        flagged[h] = unavailable or "authored_content_missing"

            question_holds = {}
            for before, q in zip(original["questions"], draft["questions"]):
                h = qr.question_hash(q)
                if q["question_key"] in reused_holds:
                    question_holds[q["question_key"]] = "prior high-reasoning quarantine"
                    continue
                a = accepted.get(h)
                if a is None:
                    question_holds[q["question_key"]] = flagged.get(h, "unverified")
                    continue
                qr.validate_record({"question_sha256": h, "scope": scope, "domain": a["domain"],
                                    "explanation": a["explanation"], "audit": a["audit"],
                                    "option_order": qr.option_order(q)})
                existing = fr.flat(q["answer"].get("explanation", []))
                if ((canonical_text(q.get("domain")) and q["domain"] != a["domain"])
                        or (existing and existing != a["explanation"])):
                    question_holds[q["question_key"]] = "existing_content_conflict"
                    continue
                if a["audit"]["question_sha256"] != h:
                    raise ValueError("audit does not bind question")
                changed = False
                if q["domain"] != a["domain"]:
                    q["domain"] = a["domain"]
                    changed = True
                if not existing:
                    q["answer"]["explanation"] = fr.rich(a["explanation"])
                    changed = True
                if changed:
                    q["version"] += 1
                if q["learner"] != before["learner"] or q["answer"]["answer_key"] != before["answer"]["answer_key"]:
                    raise ValueError("original question or answer changed")

            draft_hash = write(out / "authored.site-format.v2.json", draft)
            write(out / "question-holds.json", question_holds)
            state["counts"] = {
                "questions": len(draft["questions"]), "unique_questions": len({qr.question_hash(q) for q in draft["questions"]}),
                "cache_hits": len(reused), "verified_questions": len(draft["questions"]) - len(question_holds),
                "held_questions": len(question_holds),
                "domains_assigned": sum(q.get("domain") in {d["name"] for d in evidence["domains"]} for q in draft["questions"]),
                "explanations": sum(bool(fr.flat(q["answer"].get("explanation", []))) for q in draft["questions"])}
            checkpoint("authoring_and_verification", "held" if question_holds else "pass",
                       **({"model_error": unavailable} if unavailable else {}))

            pack_ok = False
            if not question_holds:
                result = generate_content_pack.generate(self.store, code, out / "content-pack")
                pack_ok = True
                checkpoint("content_pack", "pass", validation=result)
            else:
                checkpoint("content_pack", "held", reasons=["questions_require_review"])

            from jsonschema import Draft202012Validator
            schema = load(self.job["question_schema"])
            schema_errors = [e.json_path for e in Draft202012Validator(schema).iter_errors(draft)]
            verification = load(out / "phase1/phase3/source-verification.json")
            source_bad = [v["question_key"] for v in verification if v["status"] != "source_match"]
            p2 = []
            if not canonical_site(draft, code):
                p2.append("canonical_admission_failed")
            if schema_errors:
                p2.append("schema_invalid")
            if state["counts"]["domains_assigned"] != len(draft["questions"]):
                p2.append("domain_unmapped")
            p3 = []
            if question_holds:
                p3.append("independent_verification_incomplete")
            if source_bad or len(verification) != len(draft["questions"]):
                p3.append("source_verification_unresolved")
            p4 = []
            if not pack_ok:
                p4.append("content_pack_missing")
            else:
                content_pack.validate(out / "content-pack")
            official_snapshots.verify_store(self.store, code)
            if state["counts"]["explanations"] != len(draft["questions"]):
                p4.append("authored_explanations_missing")

            signed = {"phase2": ["authenticated_phase2_handoff_missing"],
                      "phase3": ["independent_signed_verification_missing"],
                      "phase4": ["signed_final_acceptance_missing", "isolated_signed_release_canary_missing"]}
            previous = receipt["artifacts"]["lineage/phase1.json"]
            state["phases"]["phase1"] = {"status": "pass", "content_status": "pass", "reasons": []}
            for n, reasons in ((2, p2), (3, p3), (4, p4)):
                key = f"phase{n}"
                formal = sorted(set(reasons + signed[key]))
                record = {"phase": n, "status": "held", "content_status": "held" if reasons else "pass",
                          "content_reasons": sorted(set(reasons)), "reasons": formal,
                          "previous_sha256": previous, "draft_sha256": draft_hash,
                          "evidence_sha256": evidence["source"]["sha256"]}
                previous = write(out / "lineage" / (key + ".json"), record)
                state["phases"][key] = record
            checkpoint("phase4", "held", content_status="held" if p2 or p3 or p4 else "pass",
                       reasons=state["phases"]["phase4"]["reasons"])

            if self.site and pack_ok:
                result = site_dry_run(out / "content-pack", out / "site-dry-run.json", *self.site)
                checkpoint("site_dry_run", result["status"], result=result)
            state["status"] = "held_for_signed_acceptance" if not (p2 or p3 or p4) else "held"
        except (OSError, ValueError, KeyError, TypeError, RuntimeError, subprocess.SubprocessError) as e:
            state["status"] = "held"
            state["error"] = {"type": type(e).__name__, "reason": str(e)}
            self.audit.add({"event": "exam_held", "exam_code": code, **state["error"]})
        replace(out / "checkpoint.json", state)
        return state


def run(args, model=None, prior=None):
    job = load(args.job)
    if (not isinstance(job, dict) or not {"schema", "question_schema", "exams"} <= set(job)
            or set(job) - {"schema", "question_schema", "exams", "ocr"}
            or job["schema"] != "automated-builder-job-v1"
            or not isinstance(job["exams"], list) or not job["exams"]):
        raise ValueError("invalid automation job")
    codes = []
    for spec in job["exams"]:
        if not isinstance(spec, dict) or set(spec) - EXAM_FIELDS or not {"exam_code", "manifest", "source_dir"} <= set(spec):
            raise ValueError("invalid exam job")
        codes.append(safe_code(spec["exam_code"]))
    if len(codes) != len(set(codes)):
        raise ValueError("duplicate exam in job")
    if not 1 <= args.batch_size <= 120 or not 1 <= args.workers <= 8:
        raise ValueError("invalid batch size or worker count")
    if bool(args.site_artisan) != bool(args.site_root):
        raise ValueError("--site-artisan and --site-root must be used together")
    private_path(args.cache)
    out = new_dir(args.output)
    audit = Audit(out / "audit.jsonl")
    if args.snapshot_manifest:
        official_snapshots.ingest(args.snapshot_manifest, out / "official-evidence",
                                  args.max_age_days, args.manifest_sha256)
        store = out / "official-evidence"
    else:
        store = Path(args.evidence_store)
        official_snapshots.verify_store(store)
    if model is None and args.author == "codex":
        model = Codex(args.model)
    # Initialize the database before worker threads open it.
    with qr.ReuseCache(args.cache):
        pass
    site = (args.site_artisan, args.site_root) if args.site_artisan else None
    pipeline = Pipeline(job, out, args.cache, model, audit, store, args.batch_size,
                        not args.no_escalation, site)
    pipeline.prior = prior
    pipeline.token_budget = getattr(args, "token_budget", None)
    if pipeline.token_budget is not None and pipeline.token_budget < 1:
        raise ValueError("invalid token budget")
    import prompt_router
    if getattr(args, "resume_responses", False):
        pipeline.journal = prompt_router.journal_path(args.cache)
        pipeline.resume_responses = True
    with ThreadPoolExecutor(max_workers=args.workers) as pool:
        results = list(pool.map(pipeline.run_exam, job["exams"]))
    verify_audit(out / "audit.jsonl")
    summary = {"schema": "automated-builder-run-v1", "finished_at": now(), "promoted": False,
               "exams": results, "audit_sha256": sha((out / "audit.jsonl").read_bytes())}
    write(out / "summary.json", summary)
    return summary


def parser():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--job", required=True)
    source = ap.add_mutually_exclusive_group(required=True)
    source.add_argument("--snapshot-manifest")
    source.add_argument("--evidence-store")
    ap.add_argument("--manifest-sha256")
    ap.add_argument("--max-age-days", type=int, default=90)
    ap.add_argument("--cache", required=True)
    ap.add_argument("--output", required=True)
    ap.add_argument("--author", choices=("codex", "cache-only"), default="codex")
    ap.add_argument("--model")
    ap.add_argument("--batch-size", type=int, default=40)
    ap.add_argument("--token-budget", type=int, default=None,
                    help="Maximum estimated input tokens per model call")
    ap.add_argument("--resume-responses", action="store_true",
                    help="Reuse checkpointed model responses from an interrupted run")
    ap.add_argument("--workers", type=int, default=1)
    ap.add_argument("--no-escalation", action="store_true")
    ap.add_argument("--site-artisan")
    ap.add_argument("--site-root")
    return ap


def main(argv=None):
    args = parser().parse_args(argv)
    os.umask(0o077)
    try:
        summary = run(args)
    except (OSError, ValueError, KeyError, TypeError) as e:
        print(json.dumps({"status": "failed", "error": str(e)}), file=sys.stderr)
        return 2
    print(json.dumps({"exams": [{"exam_code": r["exam_code"], "status": r["status"],
                                 "counts": r["counts"], **({"error": r["error"]} if "error" in r else {})}
                                for r in summary["exams"]]}))
    return 0 if all(all(p["status"] == "pass" for p in r["phases"].values())
                    and len(r["phases"]) == 4 for r in summary["exams"]) else 2


if __name__ == "__main__":
    raise SystemExit(main())
