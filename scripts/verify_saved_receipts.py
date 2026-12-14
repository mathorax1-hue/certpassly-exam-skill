#!/usr/bin/env python3
"""Verify saved official-page receipts against exact local bytes, without network.

This script verifies *archive integrity and quote occurrence*, not whether
the vendor actually authored the bytes, whether the quote supports an
option, or whether human review happened. Run on private snapshots only.

Stable reusable helper: verify_receipts(folder, allowed_hosts). Another
script (for example researched_keys.py) may import verify_receipts and use
its returned report; the function name and the report shape are stable.
Do not rename it. The helper checks the saved bytes, the sha256, the
official host, and that the quote occurs in the saved text. It does NOT
decide whether the quote supports an answer. A non-official host fails.
Community blogs, dump sites and third-party practice sites are not
sources. A saved receipt is not an answer approval.

CLI: exit 0 when every receipt verifies, exit 1 with a per-receipt failure
list (the "errors" list in the report) otherwise.

t114 M2-07 adds verify_ledger for the typed per-question receipt
ledgers (see verify_ledger below): passage provenance, stored
excerpt digest, claim/decision split, freshness window, and a
separate immutable capture digest versus the excerpt digest.
Use --ledger for it; the package verifier calls verify_ledger
and blocks on blocked_question_ids.

Owner rule t436u (skill 0.2.78): this script is unchanged as a
verifier; it only reports errors and never decides what happens
to a dependent item. The outcome for a dependent item changed
from held to ready with flag, and that change lives in the
runner (run_three_phase.py _read_receipt_holds) and the
ready-flags sidecar (write_ready_flags.py): only items and facts
that depend on a failed receipt are flagged, with the reason
strings unchanged ("receipt_unverified: <receipt_id>" and
"fact_receipt_unverified: <receipt_id>"). The run still fails
only for a builder fault: the verifier crashing, or the receipts
dir missing entirely. A failed receipt never fails the run.
"""
from __future__ import annotations

import argparse
from datetime import datetime
import hashlib
import json
from pathlib import Path
import re
import sys

sys.path.insert(0, str(Path(__file__).resolve().parent))

from capture_official_source import validate_url, normalized_text, MAX_BYTES
from capture_official_source import normalize_quote, quote_in_text, VALIDITY_DAYS
from datetime import timedelta

SHA = re.compile(r"^[a-f0-9]{64}$")
CONTENT_TYPES = ("text/html", "text/plain", "application/pdf")


def expiry_note(record: dict, now: datetime | None = None) -> str:
    """Freshness note for one receipt record, never a block.

    A receipt is fresh for its validity_days (90 by default) from
    captured_at. After that it is stale and needs re-verification
    before it supports a new shipping decision. The note is
    reported; it does not fail verification, because expiry is a
    freshness fact, not an integrity failure.
    """
    moment = now or datetime.now()
    captured = record.get("captured_at") or record.get("captured_at_utc")
    try:
        parsed = datetime.fromisoformat(str(captured)) if captured else None
    except ValueError:
        parsed = None
    expires = record.get("expires_at")
    try:
        expiry = datetime.fromisoformat(str(expires)) if expires else None
    except ValueError:
        expiry = None
    if expiry is None and parsed is not None:
        days = record.get("validity_days")
        try:
            days = int(days)
        except (TypeError, ValueError):
            days = VALIDITY_DAYS
        expiry = parsed + timedelta(days=days)
    if expiry is None:
        return "no expiry recorded"
    if moment.tzinfo is None and expiry.tzinfo is not None:
        moment = moment.replace(tzinfo=expiry.tzinfo)
    if moment > expiry:
        return "expired on %s; re-verify before use" % expiry.date().isoformat()
    return "valid until %s" % expiry.date().isoformat()


def verify_receipts(folder: Path, allowed_hosts: list[str]) -> dict:
    errors = []
    entries = []
    expiry_notes = []
    receipts = sorted(folder.glob("*.source.json"))
    if not receipts:
        errors.append({"file": str(folder), "reason": "no source receipts found"})
    for receipt_path in receipts:
        try:
            if receipt_path.is_symlink():
                raise ValueError("symlink receipt forbidden")
            record = json.loads(receipt_path.read_text(encoding="utf-8"))
            if not isinstance(record, dict):
                raise ValueError("receipt must be an object")
            url = validate_url(record["source_url"], allowed_hosts)
            name = record.get("saved_content_path")
            if (not isinstance(name, str) or not name or name in (".", "..") or
                    "/" in name or "\\" in name or name.startswith(".")):
                raise ValueError("invalid saved content filename")
            saved = folder / name
            if not saved.is_file() or saved.is_symlink():
                raise ValueError("missing or unsafe saved source")
            blob = saved.read_bytes()
            if not blob or len(blob) > MAX_BYTES:
                raise ValueError("saved source missing or oversized")
            digest = record.get("sha256")
            if not isinstance(digest, str) or not SHA.fullmatch(digest):
                raise ValueError("invalid receipt SHA-256")
            if hashlib.sha256(blob).hexdigest() != digest:
                raise ValueError("saved source SHA-256 mismatch")
            if len(blob) != record.get("bytes"):
                raise ValueError("saved source length mismatch")
            content_type = record.get("content_type")
            if content_type not in CONTENT_TYPES:
                raise ValueError("unsupported source content type")
            quote = record.get("quote")
            text = normalized_text(blob, content_type)
            # ORDER-012 item 3 (p039): the quote check is the shared
            # quote_in_text rule (whitespace-collapsed, lowercased),
            # the same comparison answer_research._receipt_supports
            # makes, so a quote differing only in case or spacing
            # gets the same verdict in both paths. The quote must
            # still occur in the saved text; only the case/spacing
            # tolerance is shared. normalize_quote is re-exported
            # here for researched_keys.py, which keys verified
            # receipts by the same normal form.
            if (not isinstance(quote, str) or not quote.strip() or len(quote) > 250 or
                    not quote_in_text(quote, text)):
                raise ValueError("proof quote absent from saved source")
            # t84u MM-16: when the receipt records an exact source
            # span, the quote must sit at that span in the saved
            # text, not merely occur somewhere in it. A quote that
            # was moved or cut fails even when its words still occur
            # elsewhere. Receipts without a span keep the older
            # occurrence check above.
            span = record.get("quote_span")
            if span is not None:
                if (not isinstance(span, dict)
                        or not isinstance(span.get("start"), int)
                        or not isinstance(span.get("end"), int)):
                    raise ValueError("invalid recorded quote span")
                lowered = normalize_quote(text)
                want = normalize_quote(quote)
                if (span["start"] < 0 or span["end"] > len(lowered)
                        or lowered[span["start"]:span["end"]] != want):
                    raise ValueError("recorded quote span does not match saved source")
            when = record.get("captured_at") or record.get("captured_at_utc")
            if not isinstance(when, str):
                raise ValueError("source capture timestamp missing")
            parsed = datetime.fromisoformat(when)
            if parsed.utcoffset() is None:
                raise ValueError("source capture timezone missing")
            if record.get("capture_mode") != "downloaded":
                raise ValueError("offline/unverified source origin cannot satisfy full download provenance")
            entries.append({"receipt": receipt_path.name, "source_file": saved.name,
                            "source_url": url, "sha256": digest, "status": "bytes_and_quote_match"})
            expiry_notes.append("%s: %s" % (receipt_path.name, expiry_note(record)))
        except (KeyError, ValueError, OSError, TypeError, json.JSONDecodeError) as exc:
            errors.append({"file": receipt_path.name, "reason": str(exc)})
    return {
        "status": "blocked" if errors else "stored_source_integrity_consistent_pending_semantic_review",
        "receipt_count": len(receipts),
        "integrity_checked": len(entries),
        "entries": entries,
        "errors": errors,
        "error_count": len(errors),
        "expiry_notes": expiry_notes,
        "answer_correctness_verified": False,
        "human_review_approved": False,
        "release_approved": False,
        "note": "Offline integrity of receipts only; it does not authenticate remote vendor authorship or option truth.",
    }


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument("--private-dir", type=Path, default=None)
    p.add_argument("--allow-host", action="append", required=True)
    p.add_argument("--private-report", type=Path)
    # t114 M2-07: typed ledger verification (see verify_ledger).
    p.add_argument("--ledger", type=Path, default=None,
                   help="receipt ledger JSON to verify (typed rows)")
    p.add_argument("--captures-dir", type=Path, default=None,
                   help="folder of captured page bytes, one file per "
                   "receipt named exactly <receipt_id>")
    p.add_argument("--freshness-days", type=int, default=VALIDITY_DAYS,
                   help="approved freshness window in days (default 90)")
    a = p.parse_args(argv)
    if a.private_dir is None and a.ledger is None:
        p.error("one of --private-dir or --ledger is required")
    code = 0
    if a.private_dir is not None:
        report = verify_receipts(a.private_dir, a.allow_host)
        if a.private_report:
            a.private_report.parent.mkdir(parents=True, exist_ok=True)
            a.private_report.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        print(json.dumps(report, indent=2))
        if report["status"] == "blocked":
            code = 1
    if a.ledger is not None:
        ledger_report = verify_ledger(a.ledger, a.allow_host,
                                      captures_dir=a.captures_dir,
                                      freshness_days=a.freshness_days)
        print(json.dumps(ledger_report, indent=2))
        if ledger_report["status"] != "verified":
            code = 1
    return code


# ---------------------------------------------------------------------------
# t114 M2-07: typed verification of receipt ledgers.
#
# verify_receipts above checks saved receipt bytes and quote
# occurrence. It does not read the per-question receipt ledgers
# (t84/musi-2/receipt-ledger/<exam>.json), and it does not decide
# whether a passage supports a claim. verify_ledger does the typed
# half: for every ledger row it validates passage provenance
# (question ids, official URL, source section, precise locator),
# the stored excerpt digest, the claim/decision split, and the
# approved freshness window; and it requires a SEPARATE immutable
# capture digest and excerpt digest. A row whose recorded capture
# digest is just the excerpt digest again (version_or_hash equal
# to passage_sha256, as in the current ledgers) has no separate
# capture proof and is reported capture_unverified, never
# verified. When captured page bytes are supplied (captures_dir,
# one file per receipt named exactly <receipt_id>), the capture
# digest must equal the bytes' SHA-256 and the quoted passage
# must occur in those bytes; otherwise the row is blocked.
#
# Call point for the package verifier (scripts/check_package_
# integrity.py check_package, owned by another worker): call
# verify_ledger(ledger, allowed_hosts, captures_dir=...) and block
# every explanation whose question id is in
# blocked_question_ids(report). A row blocks its questions when
# its status is anything other than "verified": exact bytes with
# supports_claim false, a stale retrieval time, an unsupported
# quote, a digest substitution, a stale capture, an unrelated
# passage, or altered bytes all block. Only a current verified
# official passage passes. No historical signed URL is opened or
# reproduced here: verification is offline, against stored bytes
# and digests only.
# ---------------------------------------------------------------------------

SHA256_PREFIX_RE = re.compile(r"^sha256:([a-f0-9]{64})$")


def _ledger_normalize(passage: str, byte_normalization) -> bytes:
    """Apply the ledger's recorded byte normalization to a passage.

    The recorded form in the ledgers is "UTF-8, LF line endings,
    collapse runs of whitespace to one space, strip leading and
    trailing space": whitespace-collapsed, NOT lowercased. A
    normalization naming lowercasing also lowercases. Anything
    else is rejected: an unknown normalization cannot be
    reproduced, so the digest cannot be checked.
    """
    if byte_normalization is None:
        raise ValueError("byte normalization missing")
    text = str(byte_normalization)
    lowered = text.lower()
    if "collapse" in lowered and "whitespace" in lowered:
        out = " ".join(str(passage).split())
        if "lower" in lowered:
            out = out.lower()
        return out.encode("utf-8")
    if "raw" in lowered or "exact" in lowered:
        return str(passage).encode("utf-8")
    raise ValueError("unknown byte normalization: %s" % text)


def _ledger_row_errors(row: dict, allowed_hosts: list[str],
                       captures: dict | None, freshness_days: int,
                       now: datetime, seen_ids: set) -> list[str]:
    """Validate one ledger row; return its error list (empty = clean)."""
    errors: list[str] = []
    receipt_id = row.get("receipt_id")
    if not isinstance(receipt_id, str) or not receipt_id.strip():
        errors.append("receipt_id missing")
        return errors
    if receipt_id in seen_ids:
        errors.append("duplicate receipt_id: %s" % receipt_id)
    seen_ids.add(receipt_id)
    question_ids = row.get("question_ids")
    if (not isinstance(question_ids, list) or not question_ids
            or any(not isinstance(q, str) or not q.strip()
                   for q in question_ids)):
        errors.append("question_ids missing or empty")
    url = row.get("official_url")
    try:
        validate_url(url, allowed_hosts)
    except (ValueError, TypeError, AttributeError) as exc:
        errors.append("official URL not on an approved official host: %s" % exc)
    if not isinstance(row.get("claim"), str) or not row.get("claim", "").strip():
        errors.append("claim missing")
    if not isinstance(row.get("source_section"), str) or not row.get("source_section", "").strip():
        errors.append("source section missing")
    locator = row.get("extraction_locator")
    if not isinstance(locator, str) or not locator.strip():
        errors.append("precise locator missing")
    passage = row.get("quoted_passage")
    if not isinstance(passage, str) or not passage.strip():
        errors.append("quoted passage missing")
        return errors
    digest = row.get("passage_sha256")
    if not isinstance(digest, str) or not SHA.fullmatch(digest):
        errors.append("invalid passage SHA-256")
    else:
        try:
            actual = hashlib.sha256(
                _ledger_normalize(passage, row.get("byte_normalization"))
            ).hexdigest()
        except ValueError as exc:
            errors.append(str(exc))
            actual = None
        if actual is not None and actual != digest:
            errors.append("passage digest substitution: quoted passage "
                          "does not hash to passage_sha256")
    if row.get("supports_claim") is not True:
        errors.append("supports_claim is false: exact bytes do not "
                      "support the claim")
    if row.get("verbatim_present") is not True:
        errors.append("quoted passage is not verbatim in the source")
    if row.get("disposition") != "verified":
        errors.append("disposition is not verified: %s"
                      % row.get("disposition"))
    retrieval = row.get("retrieval_time")
    try:
        retrieved = datetime.fromisoformat(str(retrieval))
        if retrieved.utcoffset() is None:
            raise ValueError("retrieval timezone missing")
    except (ValueError, TypeError) as exc:
        errors.append("retrieval time missing or unparsable: %s" % exc)
        retrieved = None
    if retrieved is not None:
        moment = now
        if moment.tzinfo is None and retrieved.tzinfo is not None:
            moment = moment.replace(tzinfo=retrieved.tzinfo)
        if moment - retrieved > timedelta(days=freshness_days):
            errors.append("stale capture: retrieved %s, older than the "
                          "%d-day approved freshness window"
                          % (retrieved.date().isoformat(), freshness_days))
    capture = row.get("version_or_hash")
    match = (SHA256_PREFIX_RE.match(str(capture))
             if isinstance(capture, str) else None)
    if match is None:
        errors.append("capture digest missing or malformed")
    if captures is not None and match is not None:
        blob = captures.get(receipt_id)
        if blob is None:
            errors.append("capture bytes not supplied for this receipt")
        else:
            if hashlib.sha256(blob).hexdigest() != match.group(1):
                errors.append("altered bytes: capture bytes do not hash "
                              "to the recorded capture digest")
            else:
                try:
                    captured_text = blob.decode("utf-8", errors="ignore")
                except Exception:
                    captured_text = ""
                want = " ".join(str(passage).split()).lower()
                got = " ".join(captured_text.split()).lower()
                if want not in got:
                    errors.append("unrelated passage: quoted passage does "
                                  "not occur in the captured bytes")
    return errors


def verify_ledger(ledger, allowed_hosts: list[str],
                  captures_dir: Path | None = None,
                  freshness_days: int = VALIDITY_DAYS,
                  now: datetime | None = None) -> dict:
    """Typed verification of a receipt ledger.

    ledger is a ledger dict or a path to one. captures_dir, when
    given, holds captured page bytes, one file per receipt named
    exactly <receipt_id>. freshness_days is the approved freshness
    window (90 by default). now is injectable for tests.

    Per-row status is "verified" (excerpt digest, capture digest,
    provenance, claim decision and freshness all check out),
    "capture_unverified" (nothing is wrong, but the capture has no
    separate proof: no capture bytes were supplied, or the recorded
    capture digest is the excerpt digest again), or "blocked"
    (a hard failure listed in the row's errors). Top-level status
    is "verified" only when every row is verified, "blocked" when
    any row is blocked, else "capture_unverified".
    """
    moment = now or datetime.now()
    if isinstance(ledger, (str, Path)):
        try:
            data = json.loads(Path(ledger).read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            return {"status": "blocked", "receipt_count": 0,
                    "verified_count": 0, "blocked_count": 0,
                    "capture_unverified_count": 0, "rows": [],
                    "errors": [{"receipt_id": None,
                                "reason": "ledger unreadable: %s" % exc}],
                    "blocked_question_ids": []}
    else:
        data = ledger
    rows_in = data.get("receipts") if isinstance(data, dict) else None
    if not isinstance(rows_in, list):
        return {"status": "blocked", "receipt_count": 0,
                "verified_count": 0, "blocked_count": 0,
                "capture_unverified_count": 0, "rows": [],
                "errors": [{"receipt_id": None,
                            "reason": "ledger has no receipts list"}],
                "blocked_question_ids": []}
    captures: dict | None = None
    if captures_dir is not None:
        captures = {}
        folder = Path(captures_dir)
        if folder.is_dir():
            for path in folder.iterdir():
                if path.is_file() and not path.is_symlink():
                    captures[path.name] = path.read_bytes()
    rows: list[dict] = []
    errors: list[dict] = []
    seen_ids: set[str] = set()
    for row in rows_in:
        if not isinstance(row, dict):
            errors.append({"receipt_id": None,
                           "reason": "ledger row is not an object"})
            rows.append({"receipt_id": None, "question_ids": [],
                         "status": "blocked",
                         "errors": ["ledger row is not an object"]})
            continue
        row_errors = _ledger_row_errors(
            row, allowed_hosts, captures, freshness_days, moment, seen_ids)
        receipt_id = row.get("receipt_id")
        question_ids = row.get("question_ids") or []
        if row_errors:
            status = "blocked"
        else:
            # Verified needs a SEPARATE capture digest: when the
            # recorded capture digest is the excerpt digest again,
            # it proves the excerpt, not the captured page, so the
            # capture stays unverified even when bytes were supplied.
            capture = row.get("version_or_hash")
            match = (SHA256_PREFIX_RE.match(str(capture))
                     if isinstance(capture, str) else None)
            digest = row.get("passage_sha256")
            if captures is None or match is None or match.group(1) == digest:
                status = "capture_unverified"
            else:
                status = "verified"
        rows.append({
            "receipt_id": receipt_id,
            "question_ids": question_ids,
            "status": status,
            "errors": row_errors,
            "claim": row.get("claim"),
            "decision": {
                "disposition": row.get("disposition"),
                "supports_claim": row.get("supports_claim"),
                "checker": row.get("checker"),
                "check_note": row.get("check_note"),
            },
        })
        for reason in row_errors:
            errors.append({"receipt_id": receipt_id, "reason": reason})
    verified = sum(1 for r in rows if r["status"] == "verified")
    blocked = sum(1 for r in rows if r["status"] == "blocked")
    unverified = sum(1 for r in rows if r["status"] == "capture_unverified")
    if blocked:
        status = "blocked"
    elif unverified:
        status = "capture_unverified"
    else:
        status = "verified"
    return {
        "status": status,
        "ledger_exam_id": data.get("exam_id") if isinstance(data, dict) else None,
        "receipt_count": len(rows),
        "verified_count": verified,
        "blocked_count": blocked,
        "capture_unverified_count": unverified,
        "rows": rows,
        "errors": errors,
        "blocked_question_ids": sorted(blocked_question_ids(
            {"status": status, "rows": rows})),
    }


def blocked_question_ids(report: dict) -> list[str]:
    """Question ids whose ledger rows are not verified.

    The package verifier (check_package_integrity.py check_package)
    blocks every explanation whose question id is in this list.
    """
    blocked: set[str] = set()
    for row in report.get("rows") or []:
        if row.get("status") != "verified":
            for qid in row.get("question_ids") or []:
                if isinstance(qid, str) and qid.strip():
                    blocked.add(qid)
    return sorted(blocked)


if __name__ == "__main__":
    sys.exit(main())
