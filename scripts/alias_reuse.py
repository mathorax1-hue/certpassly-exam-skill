#!/usr/bin/env python3
"""Transfer verified decisions from signed packages to the same exam or its aliases."""
from __future__ import annotations

import copy
from collections import defaultdict
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))
from automation_common import load, sha, write
import canonical_aliases as ca


def compatible(a, b):
    return (ca.vendor_key(a["vendor"]) == ca.vendor_key(b["vendor"])
            and ca.normalize_title(a["official_title"], a["vendor"])
            == ca.normalize_title(b["official_title"], b["vendor"])
            and a["source"]["sha256"] == b["source"]["sha256"])


class SignedDecisions:
    def __init__(self, package, trust):
        import signed_exam_package as sp
        import question_reuse as qr
        self.root = Path(package)
        sp.verify_package(self.root, trust)
        self.meta = load(self.root / "package.json")
        self.code = self.meta["exam_code"]
        self.evidence = load(self.root / "official-evidence/evidence.json")["exams"][self.code]
        self.original = load(self.root / "source/phase1-draft.site-format.v2.json")
        self.records = load(self.root / "verification-records.json")
        self.media_manifest = load(self.root / "media-manifest.json")
        self.quarantine = {q["question_key"]: q for q in
                           load(self.root / "quarantined-questions.json")["questions"]}
        self.signature_sha256 = sha((self.root / "signatures.json").read_bytes())
        self.exact = defaultdict(list)
        self.normalized = defaultdict(list)
        for q in self.original["questions"]:
            self.exact[qr.question_hash(q)].append(q)
            self.normalized[ca.alias_question_hash(q, self.code)].append(q)

    def match(self, code, q):
        import question_reuse as qr
        exact = self.exact.get(qr.question_hash(q), [])
        if exact:
            return exact
        return self.normalized.get(ca.alias_question_hash(q, code), [])


def original_media_hashes(decisions, q):
    import signed_exam_package as sp
    result = []
    for name in sp.original_names(decisions.code, q):
        entry = decisions.media_manifest.get(name)
        if not entry:
            return None
        result.append(entry["sha256"])
    return result


def target_media_hashes(code, q, backup):
    import signed_exam_package as sp
    result = []
    for name in sp.original_names(code, q):
        _, entry, _ = sp.restore_original(code, name, backup)
        result.append(entry["sha256"])
    return result


def remap_answers(source, target, answers):
    import question_reuse as qr
    a, b = qr.option_order(source), qr.option_order(target)
    if a == b:
        return list(answers)
    if len(a) != len(b) or len(set(b)) != len(b):
        raise ValueError("cannot remap answer options")
    return sorted(b.index(a[i]) for i in answers)


def transfer(code, directory, store, sources, output, media_backup=None):
    """Create a partial triage record from verified signed decisions.

    Returns (triage data, unresolved question keys). Unresolved questions are not
    silently admitted.
    """
    import automated_builder as ab
    import fleet_recovery as fr
    import official_snapshots
    import question_reuse as qr
    import question_triage as qt
    from canonical_package import canonical_text

    directory = Path(directory)
    evidence = official_snapshots.verify_store(store, code)
    path = directory / "phase1/private-draft.site-format.v2.json"
    draft = load(path)
    holds = load(directory / "question-holds.json")
    data = {"exam_code": code, "source_directory": str(directory),
            "phase1_draft_sha256": sha(path.read_bytes()),
            "evidence_sha256": evidence["source"]["sha256"],
            "recovered": {}, "quarantine": {}, "media": {}}
    conflicts, _ = qr.conflict_hashes({code: draft})
    hygiene_path = directory / "preflight-hygiene.json"
    hygiene = load(hygiene_path)["quarantine"] if hygiene_path.exists() else {}
    eligible = [s for s in sources if compatible(s.evidence, evidence)]
    # Prefer this exam's own signed package, then the supplied canonical order.
    eligible.sort(key=lambda s: s.code != code)
    target_images = None
    unresolved = []
    bindings = {}

    for q in draft["questions"]:
        key = q["question_key"]
        h = qr.question_hash(q)
        if key in hygiene:
            data["quarantine"][key] = {"reason": "Pre-AI structural check: " + hygiene[key],
                                       "previous_reason": holds.get(key, "")}
            continue
        matched = False
        for source in eligible:
            candidates = source.match(code, q)
            if not candidates:
                continue
            quarantined = [c for c in candidates if c["question_key"] in source.quarantine]
            origin = {"exam_code": source.code, "package_signatures_sha256": source.signature_sha256}
            if quarantined:
                c = quarantined[0]
                item = source.quarantine[c["question_key"]]
                data["quarantine"][key] = {
                    "reason": item["reason"], "previous_reason": holds.get(key, ""),
                    "reused_from": {**origin, "question_key": c["question_key"]}}
                matched = True
                break
            c = candidates[0]
            rec = copy.deepcopy(source.records[c["question_key"]])
            if h in conflicts or not qr.reusable(q):
                data["quarantine"][key] = {"reason": "Unsupported or conflicting source question.",
                                           "previous_reason": holds.get(key, "")}
                matched = True
                break
            if canonical_text(q.get("domain")) and q["domain"] != rec["domain"]:
                data["quarantine"][key] = {"reason": "existing_content_conflict",
                                           "previous_reason": holds.get(key, "")}
                matched = True
                break
            existing = fr.flat(q["answer"].get("explanation", []))
            if existing and existing != rec["explanation"]:
                data["quarantine"][key] = {"reason": "existing_content_conflict",
                                           "previous_reason": holds.get(key, "")}
                matched = True
                break
            if (qr.option_order(c) != qr.option_order(q)
                    and qr.LETTER_REF.search(rec["explanation"])):
                continue

            scoped = qr.question_hash(c) != h
            if q["learner"].get("media") or c["learner"].get("media"):
                a = original_media_hashes(source, c)
                b = target_media_hashes(code, q, media_backup)
                if a is None or a != b:
                    continue

            media = []
            if rec.get("media"):
                if target_images is None:
                    target_images = qt.source_images(directory, code)
                current = target_images.get(key, [])
                fields = ("sha256", "source_sha256", "page", "bbox")
                old = [source.media_manifest[m["name"]] for m in rec["media"]]
                if [[m[k] for k in fields] for m in old] != [[m[k] for k in fields] for m in current]:
                    continue
                for n, (m, im) in enumerate(zip(rec["media"], current), 1):
                    blob = (source.root / "content-pack/questions/media" / m["name"]).read_bytes()
                    if sha(blob) != m["sha256"]:
                        raise ValueError("signed source media changed")
                    name = f"{code}-{key[-40:]}-{n}-{im['sha256'][:12]}.png"
                    dest = Path(output) / "media" / code / name
                    if not dest.exists():
                        write(dest, blob)
                    media.append({k: im[k] for k in fields} | {"file": str(dest), "name": name})

            corrected = rec.get("corrected_answer")
            if corrected is not None:
                corrected = remap_answers(c, q, corrected)
            audit = copy.deepcopy(rec["audit"])
            if scoped:
                # Preserve the original independent audit. The signed package validates
                # this explicit equivalence binding against both original questions.
                bindings[key] = {
                    "source_exam": source.code,
                    "source_question": copy.deepcopy(c),
                    "source_question_sha256": qr.question_hash(c),
                    "target_question_sha256": h,
                    "media_sha256": original_media_hashes(source, c),
                    "source_signatures_sha256": source.signature_sha256,
                }
            data["recovered"][key] = {
                "domain": rec["domain"], "explanation": rec["explanation"], "audit": audit,
                "corrected_answer": corrected,
                "official_quote": rec.get("official_quote", "") if corrected is not None else "",
                "original_question_sha256": h,
                "reused_from": {**origin, "question_key": c["question_key"]}}
            if media:
                data["media"][key] = media
            matched = True
            break
        if not matched:
            unresolved.append(key)
    if bindings:
        data["alias_bindings"] = bindings
    return data, unresolved


def validate_binding(code, before, answered, record, binding, media_manifest):
    """Verify that an alias differs only in exam-scoped original media locations."""
    import question_reuse as qr
    import signed_exam_package as sp
    sp.require(isinstance(binding, dict), "invalid alias verification binding")
    source_code = binding.get("source_exam")
    source = binding.get("source_question")
    sp.require(isinstance(source, dict) and isinstance(source_code, str), "invalid alias binding source")
    sp.require(source_code != code, "alias binding must reference another exam")
    sp.require(qr.question_hash(source) == binding.get("source_question_sha256")
               and qr.question_hash(before) == binding.get("target_question_sha256"),
               "alias binding question mismatch")
    sp.require(record.get("corrected_answer") is None, "corrected answers cannot use alias media binding")
    sp.require(ca.alias_question_hash(source, source_code) == ca.alias_question_hash(before, code),
               "alias questions are not equivalent")
    source_media = source["learner"].get("media") or []
    target_media = before["learner"].get("media") or []
    sp.require(bool(source_media) and len(source_media) == len(target_media),
               "alias binding requires scoped original media")
    names = list(sp.original_names(code, before))
    hashes = [media_manifest[n]["sha256"] for n in names]
    sp.require(hashes == binding.get("media_sha256"), "alias binding media mismatch")
    sp.require(record["audit"].get("question_sha256") == qr.question_hash(source),
               "alias binding audit mismatch")
    return True
