#!/usr/bin/env python3
"""Ready-flags sidecar for owner rule t436u (ORDER-027).

Anything that can be verified in any way goes to ready-exams with a
clear flag, a reason and a confidence level, and is not held. The v2
schema forbids new fields on the question (additionalProperties is
false under the live site pin), so flags live in a sidecar file next
to the ready exam, not in the v2 question object:

  exams/<CODE>/review/ready-flags-<CODE>.json
  {
    "exam": "<CODE>",
    "rule": "t436u",
    "schema_version": 1,
    "items": [
      {"question_key": "<CODE>-qNNN",
       "flags": ["invalid_researched_key"],
       "flag_reason": "<why it is flagged>",
       "confidence_pct": 30,
       "confidence_source": "c4_pdf_only",
       "reviewer_needed": true,
       "answer_status": "answer_not_found"}
    ]
  }

The only in-file signals are the existing answer.status and
answer.reviewer_needed fields. Do not use question.tags for flags,
and do not add a field to the v2 schema.

Confidence sources follow the audit order C1, C2, C3, C4. This module
only implements the C2 and C4 ends a flag writer can decide locally:
C2, the pct from the answer-keys record, when one exists; C4, the
fallback, 50 when the item is verified by at least one independent
check and 30 when only the PDF supports it. Never 100. A caller with
a Z7 evidence set (C1) or an ensemble score (C3) passes its own pct
and source in; this module never invents one.

Usage as a library:
    from ready_flags import build_entry, merge_sidecar, write_sidecar
    entry = build_entry(key, ["invalid_researched_key"], reason,
                        30, "c4_pdf_only", "answer_not_found")
    write_sidecar(path, exam, [entry])

Usage as a CLI (merge an entries JSON file into a sidecar):
    python scripts/ready_flags.py --exam CODE --sidecar <path>
        --entries <entries.json>
Exit codes: 0 ok, 1 bad input, 2 usage error.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

SCHEMA_VERSION = 1
RULE = "t436u"

# C4 fallback pcts (audit). 50 when at least one independent check
# verifies the item, 30 when only the PDF supports it. Never 100.
C4_VERIFIED = 50
C4_PDF_ONLY = 30
C4_SOURCE_VERIFIED = "c4_verified"
C4_SOURCE_PDF_ONLY = "c4_pdf_only"
C2_SOURCE = "answer_keys_record"
MAX_PCT = 97


def clamp_pct(pct):
    """A confidence pct as an int in 0..97, or None when unusable."""
    if isinstance(pct, bool):
        return None
    try:
        value = int(pct)
    except (TypeError, ValueError):
        return None
    if value < 0 or value > MAX_PCT:
        return None
    return value


def confidence_from_record(pct, verified_by_check=False):
    """The (pct, source) pair for a flag, C2 then C4 (audit order).

    C2: the pct from the answer-keys record, when it is a usable
    number. C4: 50 when an independent check verifies the item, else
    30 (only the PDF supports it)."""
    value = clamp_pct(pct)
    if value is not None:
        return value, C2_SOURCE
    if verified_by_check:
        return C4_VERIFIED, C4_SOURCE_VERIFIED
    return C4_PDF_ONLY, C4_SOURCE_PDF_ONLY


def build_entry(question_key, flags, flag_reason, confidence_pct,
                confidence_source, answer_status, citation=""):
    """One sidecar item. Flags is a list of snake_case flag names.

    citation is the official source URL behind the flag
    (ORDER-028 addendum A1 rulings 1 and 2), or "" when no official
    source URL is available. Only a non-empty https URL is stored;
    anything else becomes "". No URL is ever invented.
    """
    clean = str(citation or "").strip()
    if not clean.startswith("https://"):
        clean = ""
    return {
        "question_key": str(question_key or "").strip(),
        "flags": [str(f).strip() for f in (flags or []) if str(f).strip()],
        "flag_reason": str(flag_reason or "").strip(),
        "confidence_pct": int(confidence_pct),
        "confidence_source": str(confidence_source or "").strip(),
        "reviewer_needed": True,
        "answer_status": str(answer_status or "").strip(),
        "citation": clean,
    }


def read_sidecar(path):
    """The sidecar at path as a dict, or an empty shell when absent."""
    if path is None:
        return {"exam": "", "rule": RULE, "schema_version": SCHEMA_VERSION,
                "items": []}
    p = Path(path)
    if not p.is_file():
        return {"exam": "", "rule": RULE, "schema_version": SCHEMA_VERSION,
                "items": []}
    data = json.loads(p.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError("sidecar is not a JSON object: %s" % p)
    items = data.get("items")
    if items is None:
        items = []
    if not isinstance(items, list):
        raise ValueError("sidecar items is not a list: %s" % p)
    data["items"] = [e for e in items if isinstance(e, dict)]
    return data


def merge_entries(existing, new):
    """Merge new sidecar entries into existing ones, by question_key.

    An entry for a key already present keeps its flags (union, new
    flags appended) and takes the new reason, pct, source and status
    for the flags it names. Entries are never deleted by a merge."""
    merged = {}
    order = []
    for entry in existing or []:
        key = str(entry.get("question_key") or "").strip()
        if not key:
            continue
        if key not in merged:
            order.append(key)
        merged[key] = dict(entry)
        merged[key]["flags"] = list(entry.get("flags") or [])
    for entry in new or []:
        key = str(entry.get("question_key") or "").strip()
        if not key:
            continue
        if key not in merged:
            order.append(key)
            merged[key] = dict(entry)
            merged[key]["flags"] = list(entry.get("flags") or [])
            continue
        old = merged[key]
        flags = list(old.get("flags") or [])
        for flag in entry.get("flags") or []:
            if flag not in flags:
                flags.append(flag)
        old["flags"] = flags
        # The newest entry states the reason and confidence.
        for field in ("flag_reason", "confidence_pct",
                      "confidence_source", "answer_status"):
            if entry.get(field) not in (None, ""):
                old[field] = entry[field]
        # A citation survives a merge: the newest non-empty one
        # wins, an empty one keeps the old citation. Only a
        # non-empty https URL is ever stored.
        new_citation = str(entry.get("citation") or "").strip()
        if new_citation.startswith("https://"):
            old["citation"] = new_citation
        old["reviewer_needed"] = True
    return [merged[key] for key in order]


def write_sidecar(path, exam, entries):
    """Merge entries into the sidecar at path and write it back.

    Returns the full sidecar dict. An existing sidecar is read first,
    so flags written by other steps are kept, never overwritten."""
    p = Path(path)
    data = read_sidecar(p)
    if exam:
        data["exam"] = str(exam)
    data["rule"] = RULE
    data["schema_version"] = SCHEMA_VERSION
    data["items"] = merge_entries(data.get("items") or [], entries or [])
    p.parent.mkdir(parents=True, exist_ok=True)
    p.write_text(json.dumps(data, indent=2, ensure_ascii=False) + "\n",
                 encoding="utf-8")
    return data


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--exam", required=True,
                    help="exam code for the sidecar")
    ap.add_argument("--sidecar", required=True, type=Path,
                    help="ready-flags sidecar path to merge into")
    ap.add_argument("--entries", required=True, type=Path,
                    help="JSON file with a list of sidecar entries")
    args = ap.parse_args(argv)
    try:
        entries = json.loads(args.entries.read_text(encoding="utf-8"))
    except (OSError, ValueError) as exc:
        print("ready_flags: bad entries file: %s" % exc, file=sys.stderr)
        return 1
    if not isinstance(entries, list):
        print("ready_flags: entries file is not a list", file=sys.stderr)
        return 1
    try:
        data = write_sidecar(args.sidecar, args.exam, entries)
    except (OSError, ValueError) as exc:
        print("ready_flags: %s" % exc, file=sys.stderr)
        return 1
    print("ready_flags: %d items in %s"
          % (len(data["items"]), args.sidecar))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
