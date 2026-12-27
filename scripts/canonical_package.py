"""Canonical strict package input parser (t183 Builder).

One strict parser for package inputs: duplicate JSON keys rejected,
missing distinguished from null, unknown fields and wrong types
rejected, typed flag vocabulary enforced, canonical bytes and sha256
deterministic. Legacy untyped flags pass only behind an explicit
input_version legacy-v1 declaration, never by guessing.
"""
from __future__ import annotations

import hashlib
import json
import re
from pathlib import Path

POLICY = json.loads((Path(__file__).resolve().parents[1] / "config" /
                     "site-format-canonical-metadata.json").read_text())

FLAG_CLASSES = {"shipped", "hold_evidence", "pending"}
PACKAGE_FIELDS = {"exam", "site_ids", "exported_ids", "held_ids",
                  "flags", "receipts", "pending_ids", "input_version"}


def strict_loads(text):
    """Parse JSON rejecting duplicate keys at any level."""
    def no_dupes(pairs):
        obj = {}
        for key, value in pairs:
            if key in obj:
                raise ValueError("duplicate JSON key: %s" % key)
            obj[key] = value
        return obj
    return json.loads(text, object_pairs_hook=no_dupes)


def canonical_bytes(data) -> bytes:
    return (json.dumps(data, sort_keys=True, separators=(",", ":"),
                       ensure_ascii=False) + "\n").encode("utf-8")


def canonical_digest(data) -> str:
    return hashlib.sha256(canonical_bytes(data)).hexdigest()


def parse_package(data):
    """Validate one package input dict. Returns it or raises ValueError
    naming every problem found."""
    problems = []
    if not isinstance(data, dict):
        raise ValueError("package input must be an object")
    if not canonical_text(data.get("exam"), "exam_code"):
        problems.append("missing canonical exam")
    unknown = sorted(set(data) - PACKAGE_FIELDS)
    if unknown:
        problems.append("unknown fields: %s" % ", ".join(unknown))
    for field in ("exam", "site_ids", "exported_ids", "held_ids",
                  "flags", "receipts", "pending_ids"):
        if field not in data:
            problems.append("missing field: %s" % field)
        elif data[field] is None:
            problems.append("null field: %s" % field)
    for field in ("site_ids", "exported_ids", "held_ids", "pending_ids"):
        value = data.get(field)
        if isinstance(value, list):
            if not all(stable_key(v) for v in value):
                problems.append("%s must hold non-empty string IDs" % field)
            if len(set(value)) != len(value):
                problems.append("%s holds duplicate IDs" % field)
        elif field in data and value is not None:
            problems.append("%s must be a list" % field)
    receipts = data.get("receipts")
    if isinstance(receipts, dict):
        for key, value in receipts.items():
            if not isinstance(value, str) or len(value) != 64:
                problems.append("receipt %s needs a sha256 digest" % key)
    elif "receipts" in data and receipts is not None:
        problems.append("receipts must be an object of sha256 digests")
    flags = data.get("flags")
    legacy = data.get("input_version") == "legacy-v1"
    if isinstance(flags, dict):
        for qid, entries in flags.items():
            if not isinstance(entries, list):
                problems.append("flags for %s must be a list" % qid)
                continue
            for entry in entries:
                if isinstance(entry, str):
                    if not legacy:
                        problems.append(
                            "untyped flag for %s needs typed class or "
                            "input_version legacy-v1" % qid)
                elif isinstance(entry, dict):
                    if entry.get("class") not in FLAG_CLASSES:
                        problems.append(
                            "flag for %s has unknown class %r"
                            % (qid, entry.get("class")))
                    if not entry.get("name"):
                        problems.append("flag for %s needs a name" % qid)
                else:
                    problems.append("flag entry for %s is malformed" % qid)
    elif "flags" in data and flags is not None:
        problems.append("flags must be an object")
    exported = set(data.get("exported_ids") or [])
    held = set(data.get("held_ids") or [])
    overlap = sorted(exported & held)
    if overlap:
        problems.append("exported and held overlap: %s" % ", ".join(overlap))
    if problems:
        raise ValueError("; ".join(problems))
    return data


def canonical_text(value, field=None):
    return (isinstance(value, str) and bool(value.strip())
            and value.strip().casefold() not in POLICY["unknown"] + ["held", "ambiguous"]
            and value.strip().casefold() not in POLICY["exam_fields"].get(field, []))


def stable_key(key):
    return (canonical_text(key) and not key.casefold().startswith("pdf-review-")
            and bool(re.fullmatch(r"[A-Za-z0-9._-]+", key)))


def canonical_site(doc, code=None):
    if not isinstance(doc, dict):
        return False
    exam, rows = doc.get("exam"), doc.get("questions")
    if (not isinstance(exam, dict) or not isinstance(rows, list) or not rows
            or (code is not None and exam.get("exam_code") != code)
            or not all(canonical_text(exam.get(k), k) for k in POLICY["exam_fields"])):
        return False
    seen = set()
    for row in rows:
        if not isinstance(row, dict):
            return False
        key = row.get("question_key")
        if (not stable_key(key) or key in seen or not canonical_text(row.get("domain"))
                or type(row.get("version")) is not int or row["version"] < 1):
            return False
        seen.add(key)
    return True
