#!/usr/bin/env python3
"""Read-only global normalized deduplication for routing AI review.

Normalized fingerprints only decide which occurrence is sent for review.
They never replace question_reuse.question_hash or authorize signing.
Original question objects are not modified.
"""
from __future__ import annotations

from collections import Counter, defaultdict
import copy
from pathlib import Path
import re
import sys
import unicodedata

sys.path.insert(0, str(Path(__file__).resolve().parent))
from automation_common import objhash
import canonical_aliases as ca
import fleet_recovery as fr
import question_reuse as qr

VERSION = "normalized-question-v3"
INVISIBLE = re.compile("[\u00ad\u200b\u200c\u200d\u2060\ufeff]")
LEADING = re.compile(
    r"^(?:(?:question|questlon|questi0n|q)\s*[.#:\-]?\s*\d+\s*[.):\-]?|"
    r"\(\s*\d+\s*\)|\[\s*\d+\s*\]|\d+\s*[.)\]])\s+", re.I)
OPTION_LABEL = re.compile(r"^\s*(?:\(\s*[A-La-l]\s*\)|[A-La-l]\s*[.)])\s+")
TYPOGRAPHY = str.maketrans({
    "\u2018": "'", "\u2019": "'", "\u201c": '"', "\u201d": '"',
    "\u2010": "-", "\u2011": "-", "\u2012": "-", "\u2013": "-", "\u2014": "-",
})


def normalize_text(value):
    text = unicodedata.normalize("NFKC", value or "")
    text = INVISIBLE.sub("", text).translate(TYPOGRAPHY)
    # Rejoin words split only by a line-break hyphen between letters.
    text = re.sub(r"(?<=[A-Za-z])-\s*\n\s*(?=[a-z])", "", text)
    text = " ".join(text.casefold().split())
    # OCR commonly inserts spaces before punctuation. Preserve all meaningful symbols.
    text = re.sub(r"\s+([,.;:!?])", r"\1", text)
    return text


def normalize_stem(value):
    text = normalize_text(value)
    for _ in range(2):
        stripped = LEADING.sub("", text, count=1)
        if stripped == text or not stripped:
            break
        text = stripped
    return text


def normalize_options(values):
    values = list(values)
    # Strip option labels only when every option carries its expected sequential label.
    labeled = len(values) >= 2
    for i, value in enumerate(values):
        m = OPTION_LABEL.match(unicodedata.normalize("NFKC", value or ""))
        if not m:
            labeled = False
            break
        letter = re.search(r"[A-La-l]", m.group(0)).group(0).upper()
        if letter != chr(ord("A") + i):
            labeled = False
            break
    out = []
    for value in values:
        value = unicodedata.normalize("NFKC", value or "")
        if labeled:
            value = OPTION_LABEL.sub("", value, count=1)
        out.append(normalize_text(value))
    return out


def _context(value):
    if isinstance(value, str):
        return normalize_text(value)
    if isinstance(value, list):
        return [_context(v) for v in value]
    if isinstance(value, dict):
        return {k: _context(v) for k, v in sorted(value.items())}
    return value


def parts(q, code=""):
    learner = q.get("learner")
    if not isinstance(learner, dict):
        raise ValueError("question learner content missing")
    options = normalize_options(fr.flat(c) for c in learner.get("choices", []))
    context = {k: copy.deepcopy(v) for k, v in learner.items() if k not in ("stem", "choices")}
    media = context.get("media")
    if code and isinstance(media, list):
        prefix = f"/storage/{code}/media/"
        for item in media:
            if isinstance(item, dict) and isinstance(item.get("url"), str) and item["url"].startswith(prefix):
                item["url"] = "/storage/{exam}/media/" + item["url"][len(prefix):]
    base = {"type": q.get("type"), "stem": normalize_stem(fr.flat(learner.get("stem", []))),
            "options": sorted(options), "context": _context(context)}
    answer = q.get("answer", {}).get("answer_key")
    if (isinstance(answer, list) and answer
            and all(type(i) is int and 0 <= i < len(options) for i in answer)):
        resolved = sorted(options[i] for i in answer)
    else:
        resolved = answer
    return base, resolved


def fingerprint(q, code=""):
    base, _ = parts(q, code)
    return objhash({"canonical": VERSION, **base})


def answer_fingerprint(q, code=""):
    _, answer = parts(q, code)
    return objhash(answer)


def read_cache(path):
    return ca.read_cache(path)


def occurrence(code, q):
    return {"exam_code": code, "question_key": q["question_key"],
            "question_sha256": qr.question_hash(q)}


class GlobalDedup:
    """Route each unique question once, across the cache and the remaining catalog."""

    def __init__(self, cache=None, cache_questions=()):
        self.cache = cache or {}
        self.cached = defaultdict(list)
        self.seen = {}
        self.routes = []
        self.counts = Counter()
        self.conflicts = set()
        indexed = set()
        for code, q in cache_questions:
            try:
                h = qr.question_hash(q)
                if h not in self.cache:
                    continue
                f = fingerprint(q, code)
            except (ValueError, TypeError, KeyError, AttributeError):
                continue
            marker = (h, f)
            if marker in indexed:
                continue
            indexed.add(marker)
            for record in self.cache[h]:
                self.cached[f].append({
                    **occurrence(code, q), "scope": record["scope"],
                    "evidence_sha256": record["audit"]["evidence_sha256"],
                    "domain": record["domain"],
                    "answer_fingerprint": answer_fingerprint(q, code),
                })
        self.indexed_cache_hashes = indexed and {h for h, _ in indexed} or set()

    def detect_conflicts(self, occurrences):
        """Find normalized questions with conflicting recorded answers, including cache."""
        answers = defaultdict(set)
        for f, entries in self.cached.items():
            for e in entries:
                answers[f].add(e["answer_fingerprint"])
        for code, q in occurrences:
            answers[fingerprint(q, code)].add(answer_fingerprint(q, code))
        self.conflicts = {f for f, values in answers.items() if len(values) > 1}
        return self.conflicts

    def route(self, code, q, scope=None, evidence_sha256=None, domains=None):
        binding = occurrence(code, q)
        h = binding["question_sha256"]
        f = fingerprint(q, code)
        result = {**binding, "normalized_sha256": f, "route": "ai",
                  "primary": None, "transferable": False}
        if f in self.conflicts:
            result["route"] = "answer_conflict"
        else:
            cached = self.cached.get(f, [])
            exact = [e for e in cached if e["question_sha256"] == h]
            if h in self.cache or cached:
                compatible = []
                for record in self.cache.get(h, []):
                    if scope is None or evidence_sha256 is None:
                        continue
                    if (record["scope"] == scope
                            and record["audit"]["evidence_sha256"] == evidence_sha256
                            and (domains is None or record["domain"] in domains)
                            and not (record["option_order"] != qr.option_order(q)
                                     and qr.LETTER_REF.search(record["explanation"]))):
                        compatible.append(record)
                if h in self.cache:
                    result["route"] = "exact_cache"
                    source = exact[0] if exact else {
                        "exam_code": None, "question_key": None, "question_sha256": h}
                else:
                    result["route"] = "normalized_cache"
                    source = cached[0]
                result["primary"] = {k: source.get(k) for k in
                                     ("exam_code", "question_key", "question_sha256")}
                result["primary"]["source"] = "reuse_cache"
                result["transferable"] = bool(compatible)
            elif f in self.seen:
                primary = self.seen[f]
                result["route"] = ("exact_duplicate" if primary["question_sha256"] == h
                                   else "normalized_duplicate")
                result["primary"] = {k: primary[k] for k in
                                     ("exam_code", "question_key", "question_sha256")}
                result["primary"]["source"] = "planned_ai"
                result["cross_exam"] = primary["exam_code"] != code
                result["transferable"] = bool(
                    h == primary["question_sha256"] and scope is not None
                    and scope == primary.get("scope")
                    and evidence_sha256 is not None
                    and evidence_sha256 == primary.get("evidence_sha256"))
            else:
                self.seen[f] = {**binding, "scope": scope, "evidence_sha256": evidence_sha256}
        self.counts[result["route"]] += 1
        self.routes.append(result)
        return result

    def clusters(self):
        groups = defaultdict(list)
        for r in self.routes:
            if r["route"] in ("exact_duplicate", "normalized_duplicate", "exact_cache", "normalized_cache"):
                groups[r["normalized_sha256"]].append(r)
        out = []
        for f, duplicates in sorted(groups.items()):
            out.append({"normalized_sha256": f, "primary": duplicates[0]["primary"],
                        "duplicates": [{k: r[k] for k in
                                        ("exam_code", "question_key", "question_sha256",
                                         "route", "transferable")} for r in duplicates]})
        return out
