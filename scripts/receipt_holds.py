#!/usr/bin/env python3
"""Hold only the items and facts that depend on a failed receipt (t377u).

Owner rule t377u (ORDER-025, FULL-PLAN 24.2): a single missing or
unverifiable receipt must never fail the whole run. Hold only the
items or facts that depend on that receipt, list each held item or
fact with its reason in the run report, and build everything else.
The run still fails only for a builder fault (the receipt verifier
crashes, or the receipts dir is missing entirely).

This helper reads a receipt-verification report (the JSON written by
verify_saved_receipts.py) and the workspace, and returns the held
items and facts. An item depends on a receipt when the receipt id
appears in its review record (receipt_ids, the t416u block, the
ai_suggestion per-option receipt ids, or any other field naming it)
or in the answer-keys record. A fact depends on a receipt when the
fact's receipt sha256 or URL matches the failed receipt's recorded
sha256 or source URL. A receipt whose file cannot be read (missing
or unreadable) holds no fact, because there is nothing to match
against; the item match still works, because it uses the receipt id
from the report, not the file.

Hold reasons name the receipt id:
- an item: "receipt_unverified: <receipt_id>"
- a fact: "fact_receipt_unverified: <receipt_id>"

Usage:
    python scripts/receipt_holds.py --report <receipt-verification.json>
        --review-dir <ws/review> [--facts-file <facts.json>]
        [--answer-keys <answer-keys.json>] [--receipts-dir <dir>]
        --output <receipt-holds.json>
Exit 0 always when the report was read (holds are not failures).
Exit 2 on a real error (missing report, bad JSON).
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

ITEM_REASON = "receipt_unverified"
FACT_REASON = "fact_receipt_unverified"


def receipt_id_from_file(name: str) -> str | None:
    """The receipt id from a receipt filename, or None when it is not
    a receipt file. A receipt file is "<id>.source.json". The
    "no source receipts found" error names the folder, not a file,
    so it returns None and holds nothing."""
    name = str(name or "")
    if name.endswith(".source.json"):
        stem = name[: -len(".source.json")]
        return stem or None
    return None


def failed_receipt_ids(report: dict) -> list[str]:
    """Receipt ids that failed verification, in report order, deduped.
    Only errors naming a *.source.json file count; a folder-level
    error (no receipts found) names no receipt and holds nothing."""
    out: list[str] = []
    for err in (report or {}).get("errors") or []:
        if not isinstance(err, dict):
            continue
        rid = receipt_id_from_file(err.get("file") or "")
        if rid and rid not in out:
            out.append(rid)
    return out


def _strings_in(node: object) -> list[str]:
    """Every string value in a JSON tree, in order."""
    out: list[str] = []
    if isinstance(node, str):
        out.append(node)
    elif isinstance(node, list):
        for item in node:
            out.extend(_strings_in(item))
    elif isinstance(node, dict):
        for value in node.values():
            out.extend(_strings_in(value))
    return out


def _question_key(record: dict, fallback: str) -> str:
    """The question key for a review record: its question_key field,
    else the file stem (which is the question key for a review file
    named <key>.json)."""
    key = str(record.get("question_key") or "").strip()
    if key:
        return key
    return str(fallback or "").strip()


def find_dependent_items(failed_ids: list[str], review_dir: Path | None,
                         answer_keys_paths: list[Path] | None) -> list[dict]:
    """Items whose review record or answer-keys entry names a failed
    receipt id. Returns one entry per (question, receipt) pair, in
    review-file order, deduped."""
    wanted = set(failed_ids)
    found: list[dict] = []
    seen: set[tuple[str, str]] = set()

    def scan(record: dict, fallback_key: str):
        if not isinstance(record, dict):
            return
        key = _question_key(record, fallback_key)
        if not key:
            return
        for rid in sorted(set(_strings_in(record)) & wanted):
            pair = (key, rid)
            if pair in seen:
                continue
            seen.add(pair)
            found.append({"question_key": key, "receipt_id": rid})

    if review_dir is not None and Path(review_dir).is_dir():
        for path in sorted(Path(review_dir).glob("*.json")):
            try:
                data = json.loads(path.read_text(encoding="utf-8"))
            except (OSError, ValueError):
                continue
            if isinstance(data, dict):
                scan(data, path.stem)
    for path in answer_keys_paths or []:
        if path is None or not Path(path).is_file():
            continue
        try:
            data = json.loads(Path(path).read_text(encoding="utf-8"))
        except (OSError, ValueError):
            continue
        if not isinstance(data, dict):
            continue
        for item in data.get("items") or []:
            if isinstance(item, dict):
                scan(item, str(item.get("question_key") or item.get("question") or ""))
    return found


def _receipt_file_values(receipts_dir: Path | None,
                         receipt_id: str) -> dict:
    """The recorded sha256 and source URL for one failed receipt, from
    its .source.json file. Empty when the file is missing or
    unreadable, so a fact cannot be matched against it."""
    if not receipts_dir or not receipt_id:
        return {}
    path = Path(receipts_dir) / (receipt_id + ".source.json")
    if not path.is_file():
        return {}
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    out: dict = {}
    sha = data.get("sha256")
    if isinstance(sha, str) and sha:
        out["sha256"] = sha
    url = data.get("source_url")
    if isinstance(url, str) and url:
        out["source_url"] = url
    return out


def find_dependent_facts(failed_ids: list[str], facts_path: Path | None,
                         receipts_dir: Path | None) -> list[dict]:
    """Facts whose receipt sha256 or URL matches a failed receipt's
    recorded sha256 or source URL. Returns one entry per (fact,
    receipt) pair, in facts-file order, deduped."""
    if not facts_path or not Path(facts_path).is_file():
        return []
    try:
        data = json.loads(Path(facts_path).read_text(encoding="utf-8"))
    except (OSError, ValueError):
        return []
    if not isinstance(data, dict):
        return []
    facts = data.get("facts") or []
    if not isinstance(facts, list):
        return []
    values = {rid: _receipt_file_values(receipts_dir, rid) for rid in failed_ids}
    found: list[dict] = []
    seen: set[tuple[str, str]] = set()
    for fact in facts:
        if not isinstance(fact, dict):
            continue
        fact_id = str(fact.get("id") or "").strip()
        if not fact_id:
            continue
        receipt = fact.get("receipt") or {}
        if not isinstance(receipt, dict):
            continue
        fact_sha = receipt.get("sha256")
        fact_url = receipt.get("url")
        for rid in failed_ids:
            vals = values.get(rid) or {}
            match = False
            if vals.get("sha256") and isinstance(fact_sha, str) and fact_sha == vals["sha256"]:
                match = True
            if vals.get("source_url") and isinstance(fact_url, str) and fact_url == vals["source_url"]:
                match = True
            if match:
                pair = (fact_id, rid)
                if pair in seen:
                    continue
                seen.add(pair)
                found.append({"fact_id": fact_id, "receipt_id": rid})
    return found


def compute_holds(report: dict, review_dir: Path | None = None,
                  facts_path: Path | None = None,
                  answer_keys_paths: list[Path] | None = None,
                  receipts_dir: Path | None = None) -> dict:
    """The hold record for one receipt-verification report."""
    failed = failed_receipt_ids(report)
    items = find_dependent_items(failed, review_dir, answer_keys_paths)
    facts = find_dependent_facts(failed, facts_path, receipts_dir)
    return {
        "rule": "t377u",
        "failed_receipt_ids": failed,
        "failed_receipt_count": len(failed),
        "held_items": [
            {"question_key": it["question_key"],
             "receipt_id": it["receipt_id"],
             "reason": "%s: %s" % (ITEM_REASON, it["receipt_id"])}
            for it in items
        ],
        "held_facts": [
            {"fact_id": fc["fact_id"],
             "receipt_id": fc["receipt_id"],
             "reason": "%s: %s" % (FACT_REASON, fc["receipt_id"])}
            for fc in facts
        ],
        "held_item_count": len(items),
        "held_fact_count": len(facts),
    }


def extra_held_entries(holds: dict) -> list[dict]:
    """Summary held_items entries for the receipt holds, in the
    shape _write_public_summary expects (id, reason, stage,
    fix_hint). Items first, then facts, each once."""
    out: list[dict] = []
    for it in holds.get("held_items") or []:
        out.append({
            "id": str(it.get("question_key") or ""),
            "reason": str(it.get("reason") or ""),
            "stage": "receipt_verification",
            "fix_hint": "fix or replace the receipt, then rerun",
        })
    for fc in holds.get("held_facts") or []:
        out.append({
            "id": str(fc.get("fact_id") or ""),
            "reason": str(fc.get("reason") or ""),
            "stage": "receipt_verification",
            "fix_hint": "fix or replace the receipt, then rerun",
        })
    return out


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--report", required=True, type=Path,
                    help="receipt-verification.json from verify_saved_receipts.py")
    ap.add_argument("--review-dir", type=Path,
                    help="workspace review dir with the item review records")
    ap.add_argument("--facts-file", type=Path,
                    help="facts JSON file (the same file the content gate reads)")
    ap.add_argument("--answer-keys", action="append", default=[], type=Path,
                    help="answer-keys record file; repeatable")
    ap.add_argument("--receipts-dir", type=Path,
                    help="dir with the .source.json receipt files")
    ap.add_argument("--output", required=True, type=Path)
    args = ap.parse_args(argv)
    if not args.report.is_file():
        print("receipt_holds: report not found: %s" % args.report, file=sys.stderr)
        return 2
    try:
        report = json.loads(args.report.read_text(encoding="utf-8"))
    except ValueError as exc:
        print("receipt_holds: bad report JSON: %s" % exc, file=sys.stderr)
        return 2
    if not isinstance(report, dict):
        print("receipt_holds: report is not a JSON object", file=sys.stderr)
        return 2
    holds = compute_holds(report, args.review_dir, args.facts_file,
                          args.answer_keys, args.receipts_dir)
    args.output.parent.mkdir(parents=True, exist_ok=True)
    args.output.write_text(json.dumps(holds, indent=2) + "\n", encoding="utf-8")
    print("receipt_holds: %d failed receipt(s), %d held item(s), %d held fact(s)"
          % (holds["failed_receipt_count"], holds["held_item_count"],
             holds["held_fact_count"]))
    for rid in holds["failed_receipt_ids"]:
        print("receipt_holds: failed receipt: %s" % rid)
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
