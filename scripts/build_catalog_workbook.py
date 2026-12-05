#!/usr/bin/env python3
"""Build the CertPassly catalog workbook, fact cells only.

The plan (FULL-PLAN.md, page coverage table) names the workbook sheets:
Vendors, Certifications, Cert Exam Links, Exams, Exam Versions, Domains,
Topics, Sources, Page Copy. The plan names no columns for them, and the
staging contract it cites (docs/publication-import/STAGING_IMPORT_CONTRACT.json)
is not in this repo, so this script defines minimal columns (listed in
SHEETS below) and documents them here. Each sheet carries the receipt
columns receipt_url, receipt_sha256, receipt_date_karachi and receipt_quote
next to every fact, except Sources, which is the receipt registry itself.

Format choice: one CSV file per sheet plus a manifest.json, not a real
.xlsx. Three reasons. First, the plan itself calls the workbook "16 CSV
sheets", so CSV files match the import contract's sheet model. Second,
openpyxl is not installed in the skill venv and this round must not add a
dependency; a hand-built .xlsx (zipfile plus XML) would be opaque to review
and hard for an admin to verify cell by cell. Third, CSV files diff cleanly
in git, which is how every other staged artifact in this repo is reviewed.
Standard library only.

Contract-driven mode (G75, G76, G81, FULL-PLAN section 23): the
workbook is built from the real STAGING_IMPORT_CONTRACT.json from
the site repo (read only, never copied into the skill repo). The
contract names the 16 sheets and their exact headers; this script
writes exactly those sheets and headers, and nothing the contract
does not name. Receipt columns are NOT written: the site does not
know them, so the receipt proof lives in manifest.json and in the
Sources sheet (when the contract names its fields), never as extra
columns. Without a contract the builder writes NO CSVs and returns
a held manifest with reason workbook_contract_unavailable; that is
a held status, not a script fault. The contract shape is
{"sheets": {"Vendors": {"key_field": ..., "fields": [...]}, ...}}
or {"sheets": [{"name": ..., "key_field": ..., "fields": [...]}, ...]};
any other shape fails loudly with workbook_contract_unreadable.
key_field is one field name or a list of field names; when it is
absent, the first contract field is the row key. The 16 sheets the
gates file names are Vendors, Certifications, Cert Exam Links,
Exams, Exam Versions, Domains, Topics, Sources, Page Copy,
Questions, Answer Options, Explanations, Question Sources,
Reviews, Products and Launch Checklist; the contract is the
authority for their headers, and a contract that names fewer
sheets builds only the sheets it names.

Input: a receipts JSON file:

    {
      "facts": [
        {"sheet": "Exams",
         "row": {"exam_code": "SYN-100"},
         "field": "official_duration_minutes",
         "value": "90",
         "receipt": {"url": "https://learn.vendor-official.example/syn-100",
                     "sha256": "<64 hex>",
                     "date_karachi": "2026-12-01T10:00:00+05:00",
                     "quote": "verbatim official quote",
                     "official_host": "learn.vendor-official.example"}}
      ],
      "pages": [{"page_type": "exam", "exam_code": "SYN-100"}]
    }

Rules:
- A fact is filled only from a complete receipt: https URL, 64-hex sha256,
  Asia/Karachi date (ISO datetime with a +05:00 offset, the string
  "YYYY-MM-DD Asia/Karachi", or {"date": "YYYY-MM-DD",
  "timezone": "Asia/Karachi"}), and a non-empty verbatim quote. The URL
  host must equal the receipt's official_host exactly; a suffix match is
  not enough (notmicrosoft.com must not pass as microsoft.com), and a
  missing official_host means the host cannot be verified, so the fact is
  rejected. The same receipt rules are used by check_content_gate.py.
- A fact with no receipt is left blank and listed in the manifest as
  missing. A fact with an incomplete receipt or a non-official host is
  left blank and listed as rejected, with the reason.
- Page prose is never written by this script. The Page Copy sheet always
  has an empty prose column; a human writes page text from receipts. The
  pages are vendor, certification, exam, objectives, topics, study guide,
  FAQ and updates; only pages listed in the input "pages" get a row, and
  the script invents no page. The practice test and the simulator have no
  separate page text: they use the question bank and the exam facts, so
  their Page Copy rows are emitted with empty prose and a source_note
  saying so.
- The workbook is staging only. It does not create live rows; exam facts,
  domain rows and topic rows are set by an admin from the official source
  or by Template v1. This script writes no prose, no template page text,
  no question text and no answer keys.

Output: <output-dir>/<Sheet name>.csv for each of the nine sheets, plus
manifest.json with filled, missing and rejected facts. Exit 0 when the
files are written (missing or rejected facts are reported, not fatal);
exit 2 on an unreadable input or an unknown sheet or field.
"""
from __future__ import annotations

import argparse
import csv
import ipaddress
import json
import re
import sys
from datetime import date, datetime
from pathlib import Path
from urllib.parse import urlsplit

RECEIPT_COLUMNS = (
    "receipt_url", "receipt_sha256", "receipt_date_karachi", "receipt_quote",
)

# Sheet name -> (key columns, value columns). Receipt columns are added to
# every sheet except Sources, which is the receipt registry.
SHEETS: dict[str, tuple[list[str], list[str]]] = {
    "Vendors": (["vendor"], ["official_name"]),
    "Certifications": (["certification", "vendor"],
                       ["official_name", "exam_code"]),
    "Cert Exam Links": (["certification", "exam_code"], ["exam_name"]),
    "Exams": (["exam_code"],
              ["official_name", "vendor", "official_duration_minutes",
               "official_passing_score", "question_count", "languages"]),
    "Exam Versions": (["exam_code", "version"], ["version_date"]),
    "Domains": (["exam_code", "domain_name"], ["weight"]),
    "Topics": (["exam_code", "domain_name", "topic_name"], []),
    "Sources": (["source_url", "sha256"],
                ["date_karachi", "quote", "vendor", "exam_code"]),
    "Page Copy": (["page_type", "exam_code", "fact"],
                  ["prose", "value", "source_note"]),
}

PAGE_TYPES = ("vendor", "certification", "exam", "objectives", "topics",
              "study guide", "FAQ", "updates")
NO_PROSE_PAGES = ("practice test", "simulator")
NO_PROSE_NOTE = "uses question bank and exam facts; no separate page text"

SHA_RE = re.compile(r"^[0-9a-fA-F]{64}$")
KARACHI_DATETIME_RE = re.compile(
    r"^\d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?(\.\d+)?\+05:00$")
KARACHI_DATE_RE = re.compile(r"^(\d{4}-\d{2}-\d{2}) Asia/Karachi$")
DATE_ONLY_RE = re.compile(r"^\d{4}-\d{2}-\d{2}$")


def _valid_karachi_date(value: object) -> bool:
    if isinstance(value, dict):
        if value.get("timezone") != "Asia/Karachi":
            return False
        raw = value.get("date")
        if not isinstance(raw, str) or not DATE_ONLY_RE.match(raw):
            return False
        try:
            date.fromisoformat(raw)
        except ValueError:
            return False
        return True
    if not isinstance(value, str):
        return False
    if KARACHI_DATETIME_RE.match(value):
        try:
            datetime.fromisoformat(value)
        except ValueError:
            return False
        return True
    match = KARACHI_DATE_RE.match(value)
    if match:
        try:
            date.fromisoformat(match.group(1))
        except ValueError:
            return False
        return True
    return False


def _receipt_problems(receipt: object) -> list[str]:
    """Missing or invalid parts of a fact receipt, empty when complete."""
    if not isinstance(receipt, dict):
        return ["receipt"]
    problems = []
    url = receipt.get("url")
    host = ""
    if isinstance(url, str):
        try:
            parts = urlsplit(url)
            host = (parts.hostname or "").lower().rstrip(".")
        except ValueError:
            host = ""
    if (not isinstance(url, str) or not url.startswith("https://")
            or not host or urlsplit(url).username or urlsplit(url).password
            or urlsplit(url).port not in (None, 443)):
        problems.append("url")
    else:
        try:
            ipaddress.ip_address(host)
        except ValueError:
            pass
        else:
            problems.append("url")
        official = receipt.get("official_host")
        if not isinstance(official, str) or not official.strip():
            problems.append("official_host")
        elif host != official.strip().lower().rstrip("."):
            problems.append("non_official_host")
    sha = receipt.get("sha256")
    if not isinstance(sha, str) or not SHA_RE.fullmatch(sha):
        problems.append("sha256")
    if not _valid_karachi_date(receipt.get("date_karachi")):
        problems.append("date_karachi")
    quote = receipt.get("quote")
    if not isinstance(quote, str) or not quote.strip():
        problems.append("quote")
    return problems


def load_contract(path: Path) -> dict:
    """Load a staging import contract and normalize it to
    {sheet name: {"key_field": str|list|None, "fields": [...]}}.

    Accepts {"sheets": {name: {"key_field": ..., "fields": [...]}}}
    or {"sheets": [{"name": ..., "key_field": ..., "fields": [...]}, ...]}.
    Any other shape raises ValueError with workbook_contract_unreadable.
    """
    data = json.loads(path.read_text(encoding="utf-8"))
    return _normalize_contract(data)


def _normalize_contract(data: object) -> dict:
    if not isinstance(data, dict) or not isinstance(data.get("sheets"),
                                                    (dict, list)):
        raise ValueError("workbook_contract_unreadable: contract must be "
                         "an object with a sheets object or list")
    raw = data["sheets"]
    entries: dict = raw if isinstance(raw, dict) else {}
    if isinstance(raw, list):
        entries = {}
        for item in raw:
            if not isinstance(item, dict) \
                    or not isinstance(item.get("name"), str) \
                    or not item["name"].strip():
                raise ValueError("workbook_contract_unreadable: each "
                                 "sheet entry needs a name")
            entries[item["name"]] = item
    spec: dict[str, dict] = {}
    for name, item in entries.items():
        if not isinstance(item, dict) \
                or not isinstance(item.get("fields"), list) \
                or not item["fields"] \
                or not all(isinstance(f, str) and f.strip()
                           for f in item["fields"]):
            raise ValueError(
                "workbook_contract_unreadable: sheet "
                f"{name} needs a non-empty fields list")
        key_field = item.get("key_field")
        if key_field is not None \
                and not (isinstance(key_field, str)
                         or (isinstance(key_field, list)
                             and all(isinstance(k, str)
                                     for k in key_field))):
            raise ValueError(
                "workbook_contract_unreadable: sheet "
                f"{name} key_field must be a field name or a list of "
                "field names")
        spec[name] = {
            "key_field": key_field,
            "fields": [str(f) for f in item["fields"]],
        }
    if not spec:
        raise ValueError("workbook_contract_unreadable: contract names "
                         "no sheets")
    return spec


def _key_fields(sheet: str, spec: dict) -> list[str]:
    key_field = spec[sheet].get("key_field")
    if isinstance(key_field, str) and key_field:
        return [key_field]
    if isinstance(key_field, list) and key_field:
        return [str(k) for k in key_field]
    if sheet in SHEETS:
        return list(SHEETS[sheet][0])
    return [spec[sheet]["fields"][0]]


def _set(row: dict, columns: list[str], key: str, value: str) -> None:
    """Set a cell only when the contract names the column."""
    if key in columns:
        row[key] = value


def _columns(sheet: str, spec: dict | None = None) -> list[str]:
    if spec is not None:
        return list(spec[sheet]["fields"])
    keys, values = SHEETS[sheet]
    if sheet == "Sources":
        return keys + values
    if sheet == "Page Copy":
        return keys + values + list(RECEIPT_COLUMNS)
    return keys + values + list(RECEIPT_COLUMNS)


def _date_text(value: object) -> str:
    if isinstance(value, dict):
        return str(value.get("date") or "")
    return str(value or "")


def build(receipts_path: Path, output_dir: Path,
          contract: dict | None = None,
          contract_name: str = "") -> dict:
    data = json.loads(receipts_path.read_text(encoding="utf-8"))
    if not isinstance(data, dict) or not isinstance(data.get("facts"), list):
        raise ValueError("receipts file must be an object with a facts list")
    facts = data["facts"]
    pages = data.get("pages") or []
    if not isinstance(pages, list):
        raise ValueError("pages must be a list")

    if contract is None:
        # G75: no contract, no workbook. The site does not know the
        # old minimal columns, so nothing is written.
        manifest = {
            "schema_version": 1,
            "status": "held",
            "reason": "workbook_contract_unavailable",
            "sheets": {},
            "filled_cells": 0,
            "filled": [],
            "missing_count": len(facts),
            "missing": [{"fact": f"{f.get('sheet')}/{f.get('field')} "
                                 f"{f.get('row')}",
                         "reason": "no contract"}
                        for f in facts if isinstance(f, dict)],
            "rejected_count": 0,
            "rejected": [],
            "note": "No workbook was written: the staging import "
                    "contract was not supplied. The workbook is held "
                    "with workbook_contract_unavailable, not built "
                    "from guessed headers.",
        }
        output_dir.mkdir(parents=True, exist_ok=True)
        (output_dir / "manifest.json").write_text(
            json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
        return manifest
    spec = _normalize_contract({"sheets": contract})
    sheet_names = list(spec)

    rows: dict[str, dict[tuple, dict]] = {name: {} for name in sheet_names}
    sources: dict[tuple, dict] = {}
    filled: list[dict] = []
    missing: list[dict] = []
    rejected: list[dict] = []

    for fact in facts:
        if not isinstance(fact, dict):
            rejected.append({"fact": fact, "reason": "fact is not an object"})
            continue
        sheet = fact.get("sheet")
        row_keys = fact.get("row") or {}
        field = fact.get("field")
        value = fact.get("value")
        label = f"{sheet}/{field} {row_keys}"
        if sheet not in spec:
            rejected.append({"fact": label, "reason": "unknown sheet"})
            continue
        if sheet == "Sources":
            rejected.append({"fact": label,
                             "reason": "Sources is derived, not filled"})
            continue
        columns = _columns(sheet, spec)
        keys = _key_fields(sheet, spec)
        if sheet == "Page Copy":
            # The fact name becomes the row key; prose stays empty.
            if not isinstance(row_keys, dict) or "page_type" not in row_keys \
                    or "exam_code" not in row_keys:
                rejected.append({"fact": label,
                                 "reason": "Page Copy row needs page_type "
                                           "and exam_code"})
                continue
            key = (str(row_keys["page_type"]), str(row_keys["exam_code"]),
                   str(field))
            target_field = "value"
        else:
            if (not isinstance(row_keys, dict)
                    or any(k not in row_keys for k in keys)):
                rejected.append({"fact": label,
                                 "reason": "row is missing a key column"})
                continue
            if field not in columns:
                rejected.append({"fact": label,
                                 "reason": "unknown field for sheet"})
                continue
            key = tuple(str(row_keys[k]) for k in keys)
            target_field = str(field)
        receipt = fact.get("receipt")
        if receipt is None:
            missing.append({"fact": label, "reason": "no receipt"})
            continue
        problems = _receipt_problems(receipt)
        if problems:
            rejected.append({"fact": label,
                             "reason": "receipt incomplete or non-official: "
                                       + ", ".join(problems)})
            continue
        row = rows[sheet].setdefault(
            key, {c: "" for c in columns})
        if sheet == "Page Copy":
            _set(row, columns, "page_type", str(row_keys["page_type"]))
            _set(row, columns, "exam_code", str(row_keys["exam_code"]))
            _set(row, columns, "fact", str(field))
            _set(row, columns, "prose", "")
        else:
            for k in keys:
                _set(row, columns, k, str(row_keys[k]))
        _set(row, columns, target_field,
             "" if value is None else str(value))
        filled.append({"fact": label})
        source_key = (str(receipt["url"]), str(receipt["sha256"]))
        if source_key not in sources:
            source = {c: "" for c in _columns("Sources", spec)}
            _set(source, _columns("Sources", spec),
                 "source_url", str(receipt["url"]))
            _set(source, _columns("Sources", spec),
                 "sha256", str(receipt["sha256"]))
            _set(source, _columns("Sources", spec),
                 "date_karachi", _date_text(receipt["date_karachi"]))
            _set(source, _columns("Sources", spec),
                 "quote", str(receipt["quote"]))
            _set(source, _columns("Sources", spec),
                 "vendor", str(row_keys.get("vendor", "")))
            _set(source, _columns("Sources", spec),
                 "exam_code", str(row_keys.get("exam_code", "")))
            sources[source_key] = source

    # Page Copy rows for listed pages: prose always empty, never written.
    exam_codes: list[str] = []
    for page in pages:
        if not isinstance(page, dict):
            continue
        page_type = str(page.get("page_type") or "")
        exam_code = str(page.get("exam_code") or "")
        if page_type not in PAGE_TYPES or not exam_code:
            rejected.append({"fact": f"Page Copy/{page_type} {exam_code}",
                             "reason": "unknown page type or missing exam"})
            continue
        key = (page_type, exam_code, "")
        columns = _columns("Page Copy", spec)
        rows["Page Copy"].setdefault(
            key, {c: "" for c in columns})
        rows["Page Copy"][key].update({
            k: v for k, v in
            {"page_type": page_type, "exam_code": exam_code, "fact": "",
             "prose": "", "value": "", "source_note": ""}.items()
            if k in columns})
        if exam_code not in exam_codes:
            exam_codes.append(exam_code)
    for exam_code in exam_codes:
        for page_type in NO_PROSE_PAGES:
            key = (page_type, exam_code, "")
            columns = _columns("Page Copy", spec)
            rows["Page Copy"].setdefault(
                key, {c: "" for c in columns})
            rows["Page Copy"][key].update({
                k: v for k, v in
                {"page_type": page_type, "exam_code": exam_code, "fact": "",
                 "prose": "", "value": "",
                 "source_note": NO_PROSE_NOTE}.items()
                if k in columns})

    if "Sources" in rows:
        rows["Sources"] = {k: v for k, v in sources.items()}

    output_dir.mkdir(parents=True, exist_ok=True)
    written: dict[str, int] = {}
    for sheet in sheet_names:
        path = output_dir / f"{sheet}.csv"
        with path.open("w", encoding="utf-8", newline="") as handle:
            writer = csv.DictWriter(handle,
                                    fieldnames=_columns(sheet, spec))
            writer.writeheader()
            for key in sorted(rows[sheet]):
                writer.writerow(rows[sheet][key])
        written[sheet] = len(rows[sheet])
    manifest = {
        "schema_version": 1,
        "status": "built",
        "contract": contract_name or "inline",
        "contract_sheets": sheet_names,
        "sheets": written,
        "filled_cells": len(filled),
        "filled": filled,
        "missing_count": len(missing),
        "missing": missing,
        "rejected_count": len(rejected),
        "rejected": rejected,
        "note": "Fact cells only. Page Copy prose is always empty; a human "
                "writes page text from receipts. The workbook is staging "
                "only and creates no live rows. Headers come from the "
                "staging import contract, never from guessed columns.",
    }
    (output_dir / "manifest.json").write_text(
        json.dumps(manifest, indent=2) + "\n", encoding="utf-8")
    return manifest


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--receipts", required=True, type=Path)
    ap.add_argument("--output-dir", required=True, type=Path)
    ap.add_argument("--contract", type=Path, default=None,
                    help="STAGING_IMPORT_CONTRACT.json from the site "
                    "repo (read only). Without it the workbook is "
                    "held with workbook_contract_unavailable and no "
                    "CSVs are written (G75).")
    args = ap.parse_args(argv)
    if not args.receipts.is_file():
        print(f"ERROR: receipts file not found: {args.receipts}",
              file=sys.stderr)
        return 2
    contract = None
    if args.contract is not None:
        if not args.contract.is_file():
            print(f"ERROR: contract file not found: {args.contract}",
                  file=sys.stderr)
            return 2
        try:
            contract = load_contract(args.contract)
        except (ValueError, json.JSONDecodeError, OSError) as exc:
            print(f"ERROR: {exc}", file=sys.stderr)
            return 2
    try:
        manifest = build(args.receipts, args.output_dir, contract,
                         contract_name=(str(args.contract)
                                        if args.contract else ""))
    except (ValueError, json.JSONDecodeError, OSError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    print(json.dumps({
        "output_dir": str(args.output_dir),
        "status": manifest.get("status"),
        "reason": manifest.get("reason"),
        "sheets": manifest["sheets"],
        "filled_cells": manifest["filled_cells"],
        "missing_count": manifest["missing_count"],
        "rejected_count": manifest["rejected_count"],
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
