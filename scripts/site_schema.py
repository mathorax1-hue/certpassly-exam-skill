#!/usr/bin/env python3
"""Resolve the live site main question.schema.json (04ff67b84).

ORDER-009 Phase A item 1: the gate must use the live 04ff67b84 main
question.schema.json, file sha256
a946be9df045ee5c335b56a91723c81dfd10242d06af4f70436d2cbde2d8c55d,
in the Python gate and in the pipeline PHP check. The patched pin
schema (sha256 caa0af25383aa0e25d9eca7131e96b99f93fb1920678d2007946b2931de23177)
is NOT the site copy, and the pin working-tree schema (sha256
da9331c562a0e08cd156cc5efe6181cb8910ec19c523ff83dc43687190dc728e)
is neither site file. Never call either of them the site copy.

The 04ff main schema bytes are NOT in any repo this skill can read:
raw-exam docs/musi/site-types/04ff67b84/ holds only the 29 type
files, the exam repo has no schema, and there is no local site tree.
This module is a hash gate, not a copy: it refuses every candidate
whose sha256 is not the live 04ff hash, and raises SiteSchemaMissing
naming the file, the expected hash, and that Exam must vendor the
file from the site tree. Do not fabricate or reconstruct the file.

Standard library only. No network.
"""
from __future__ import annotations

import hashlib
import os
from pathlib import Path

SITE_MAIN_SCHEMA_SHA256_04FF = "a946be9df045ee5c335b56a91723c81dfd10242d06af4f70436d2cbde2d8c55d"

# Hashes that must never be accepted as the site copy.
PIN_PATCHED_SCHEMA_SHA256 = "caa0af25383aa0e25d9eca7131e96b99f93fb1920678d2007946b2931de23177"
PIN_WORKING_TREE_SCHEMA_SHA256 = "da9331c562a0e08cd156cc5efe6181cb8910ec19c523ff83dc43687190dc728e"

VENDORED_REL = Path("docs") / "musi" / "site-types" / "04ff67b84" / "question.schema.json"


class SiteSchemaMissing(Exception):
    """No candidate file verified as the live 04ff main schema."""


def _sha256_file(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def schema_is_04ff(path) -> bool:
    """True only when the file at path hashes to the live 04ff hash.

    A missing or unreadable file is False, never an exception: the
    resolver reports it as a missing candidate.
    """
    try:
        return _sha256_file(Path(path)) == SITE_MAIN_SCHEMA_SHA256_04FF
    except (OSError, ValueError):
        return False


def _skill_root() -> Path:
    return Path(__file__).resolve().parents[1]


def resolve_04ff_schema(explicit=None) -> Path:
    """Return the path of the verified live 04ff main schema.

    Search order: the explicit path argument, the
    CERTPASSLY_SITE_SCHEMA environment variable, then the skill
    vendored copy at docs/musi/site-types/04ff67b84/question.schema.json.
    Every candidate must hash to SITE_MAIN_SCHEMA_SHA256_04FF. The
    vendor working-tree schema is never accepted as the site copy:
    it is not a candidate here at all. When no candidate verifies,
    raise SiteSchemaMissing naming the file, the expected hash, and
    that Exam must vendor it from the site tree.
    """
    candidates = []
    if explicit is not None:
        candidates.append(Path(explicit))
    env = os.environ.get("CERTPASSLY_SITE_SCHEMA")
    if env:
        candidates.append(Path(env))
    candidates.append(_skill_root() / VENDORED_REL)
    tried = []
    for cand in candidates:
        tried.append(str(cand))
        if cand.is_file() and schema_is_04ff(cand):
            return cand
    raise SiteSchemaMissing(
        "live 04ff main question.schema.json not found: no candidate "
        "verified as sha256 %s (tried: %s). Exam must vendor the file "
        "from the site tree (reference/site-format/v2/question.schema.json "
        "at 04ff67b84, the same source as the 29 type files) into %s."
        % (SITE_MAIN_SCHEMA_SHA256_04FF, "; ".join(tried),
           _skill_root() / VENDORED_REL))
