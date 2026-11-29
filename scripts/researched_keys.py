#!/usr/bin/env python3
"""Load accepted researched answer keys. Never invent a key.

A researched key is an answer settled by research against official vendor
documentation (source URL + quoted line + confidence), accepted by the
reviewer, and marked "researched, not owner-confirmed". It is stored in a
private overlay file (raw-exam, never in the public skill repo and never
written into an exam file), and the pipeline reads it so a held item whose
rows are built but whose pixel key is not certain can export on the
researched key. The fidelity gate still checks coverage and confidence;
this only settles the key. Items the owner must decide (needs owner) are
not in the file and stay held.
"""
from __future__ import annotations

import json
import os

STATUS = "researched, not owner-confirmed"


def _load(path):
    if not path or not os.path.isfile(path):
        return None
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def find_researched_keys_path(root, exam, explicit=None):
    candidates = []
    if explicit:
        candidates.append(explicit)
    if root:
        candidates.extend([
            os.path.join(root, "exams", exam or "", "review", "researched-keys.json"),
            os.path.join(root, "review", "researched-keys.json"),
            # The overlay lives under docs/ in raw-exam (pushes to
            # raw-exam may only add files under docs/; it never lives
            # under exams/ and never in the public skill repo).
            os.path.join(root, "docs", "musi", "researched-keys", (exam or "") + ".json"),
        ])
    for path in candidates:
        if path and os.path.isfile(path):
            return path
    return None


def is_complete(row) -> bool:
    """A researched key is used only when it is accepted, has a key, a
    type, and its official sources (URL + quote). Anything else is
    skipped, never guessed."""
    if not isinstance(row, dict):
        return False
    if str(row.get("status") or "") != STATUS:
        return False
    if not str(row.get("question_key") or "").strip():
        return False
    key = row.get("key")
    if not isinstance(key, list) or not key:
        return False
    if not all(str(v or "").strip().lower() in ("yes", "no") for v in key):
        return False
    if str(row.get("type") or "") != "yes_no_matrix":
        return False
    sources = row.get("sources") or []
    if not isinstance(sources, list) or not sources:
        return False
    for s in sources:
        if not isinstance(s, dict):
            return False
        if not str(s.get("url") or "").strip():
            return False
        if not str(s.get("quote") or "").strip():
            return False
    return True


def _norm_key(key, exam):
    """The split key ("q060"). The overlay may write the long form
    ("AZ-900-q060"); strip the exam prefix so both match."""
    k = str(key or "").strip()
    prefix = (exam or "").strip() + "-"
    if prefix and k.startswith(prefix):
        k = k[len(prefix):]
    return k


def load_researched_keys(root, exam, explicit=None) -> dict:
    """Return {question_key: record} for complete, accepted records only.
    Keys are the split keys ("q060"), matching the owner-corrections
    convention."""
    path = find_researched_keys_path(root, exam, explicit)
    data = _load(path) if path else None
    out = {}
    if not isinstance(data, dict):
        return out
    rows = data.get("keys") or data.get("items") or []
    if not isinstance(rows, list):
        return out
    for row in rows:
        if not isinstance(row, dict):
            continue
        if not is_complete(row):
            continue
        rec = dict(row)
        rec["_source_path"] = path
        out[_norm_key(row.get("question_key"), exam)] = rec
    return out
