#!/usr/bin/env python3
"""Build the references sidecar for a site v2 file (ORDER-014 G5).

The 04ff site rejects the whole file when answer.references holds a
host that is not on SITE_FORMAT_LINK_DOMAINS (EXAM-008). Official
vendor links therefore live in a sidecar file next to the site file,
not in the v2 file, until Ori allows the domains. The sidecar is a
question-key to reference-list mapping:

  <CODE>.references.sidecar.json
  {
    "schema_version": 1,
    "exam_code": "<CODE>",
    "references": {
      "q001": ["https://learn.microsoft.com/synthetic-guide"]
    }
  }

Inputs:
  --site-file: the v2 site file. Supplies the exam_code (used for
    the sidecar file name) and the question keys. Only keys in this
    file appear in the sidecar.
  --references-input: where the vendor links come from. Either a
    pipeline bank questions.json (a "questions" list whose items
    carry "sources" and "source_url", the same fields the exporter
    reads in references_and_evidence), or a plain mapping from
    question key to a list of https URLs.

Only https URLs are kept, in first-seen order, duplicates removed.
A vendor link still present in the site file's answer.references is
reported in the summary as site_file_vendor_links; it does not stop
the sidecar being written. The gate that fails such a file is the
link-domain check in scripts/verify_site_schemas.py.

Usage:
  python scripts/build_references_sidecar.py --site-file <file.json>
      --references-input <bank.json | mapping.json>
      [--out <sidecar.json>]
Exit codes: 0 ok, 2 usage error.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path
from urllib.parse import urlparse

# Hosts the site accepts inside answer.references. Every other host
# is a vendor link and belongs in the sidecar. Matches
# count_external_references in the vendored exporter, whose default
# site_hosts is ('certpassly.com',).
SITE_HOSTS = ("certpassly.com",)


def _is_site_host(url: str) -> bool:
    host = (urlparse(url).hostname or "").lower()
    if not host:
        return False
    return any(host == h or host.endswith("." + h) for h in SITE_HOSTS)


def _clean_refs(urls) -> list[str]:
    """Keep https URLs only, in first-seen order, duplicates removed."""
    out: list[str] = []
    seen: set[str] = set()
    for url in urls or []:
        if not isinstance(url, str):
            continue
        url = url.strip()
        if not url.startswith("https://"):
            continue
        if url not in seen:
            seen.add(url)
            out.append(url)
    return out


def refs_from_bank_item(item: dict) -> list[str]:
    """Reference URLs for one bank item, the same rule the exporter
    uses in references_and_evidence: every https URL in sources,
    plus a top-level source_url."""
    urls: list[str] = []
    for source in item.get("sources") or []:
        if not isinstance(source, dict):
            continue
        url = source.get("url") or source.get("source_url") or ""
        if isinstance(url, str):
            urls.append(url)
    top = item.get("source_url") or ""
    if isinstance(top, str):
        urls.append(top)
    return _clean_refs(urls)


def refs_from_input(data) -> dict[str, list[str]]:
    """Map question key to reference list from either accepted input
    shape: a bank {"questions": [...]} or a plain {key: [urls]} map."""
    refs: dict[str, list[str]] = {}
    if isinstance(data, dict) and isinstance(data.get("questions"), list):
        for item in data["questions"]:
            if not isinstance(item, dict):
                continue
            key = item.get("question_key")
            if not isinstance(key, str) or not key:
                continue
            found = refs_from_bank_item(item)
            if found:
                refs[key] = found
        return refs
    if isinstance(data, dict):
        for key, urls in data.items():
            if not isinstance(key, str) or not key:
                continue
            found = _clean_refs(urls if isinstance(urls, list) else [])
            if found:
                refs[key] = found
        return refs
    raise ValueError("references input must be a bank object with a "
                     "'questions' list or a question-key to URL-list "
                     "mapping")


def site_file_vendor_links(site: dict) -> list[str]:
    """Vendor-host URLs still present in answer.references of a
    site file. Empty when the file is clean."""
    out: list[str] = []
    for question in site.get("questions") or []:
        if not isinstance(question, dict):
            continue
        for url in (question.get("answer") or {}).get("references") or []:
            if isinstance(url, str) and not _is_site_host(url):
                out.append(url)
    return out


def build_sidecar(site_file: Path, references_input: Path,
                  out: Path | None = None) -> dict:
    """Write the sidecar next to the site file. Returns the summary."""
    site = json.loads(site_file.read_text(encoding="utf-8"))
    if not isinstance(site, dict):
        raise ValueError("site file is not a JSON object")
    exam = site.get("exam") or {}
    exam_code = str(exam.get("exam_code") or "")
    if not exam_code:
        raise ValueError("site file has no exam.exam_code")
    questions = site.get("questions")
    if not isinstance(questions, list):
        raise ValueError("site file has no questions list")
    site_keys = []
    for question in questions:
        if isinstance(question, dict) and question.get("question_key"):
            site_keys.append(str(question["question_key"]))
    data = json.loads(references_input.read_text(encoding="utf-8"))
    all_refs = refs_from_input(data)
    references: dict[str, list[str]] = {}
    skipped: list[str] = []
    for key, urls in all_refs.items():
        if key in site_keys:
            references[key] = urls
        else:
            skipped.append(key)
    if out is None:
        out = site_file.parent / ("%s.references.sidecar.json" % exam_code)
    else:
        out = Path(out)
    sidecar = {
        "schema_version": 1,
        "exam_code": exam_code,
        "references": references,
    }
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(sidecar, indent=2, ensure_ascii=False) + "\n",
                   encoding="utf-8")
    vendor_links = site_file_vendor_links(site)
    return {
        "exam_code": exam_code,
        "output": str(out),
        "question_count": len(site_keys),
        "reference_count": sum(len(urls) for urls in references.values()),
        "questions_with_references": len(references),
        "skipped_keys_not_in_site_file": sorted(skipped),
        "site_file_vendor_links": len(vendor_links),
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--site-file", type=Path, required=True,
                    help="v2 site file (supplies exam_code and keys)")
    ap.add_argument("--references-input", type=Path, required=True,
                    help="bank questions.json or question-key to URL-list "
                         "mapping")
    ap.add_argument("--out", type=Path, default=None,
                    help="sidecar path (default: <CODE>.references.sidecar"
                         ".json next to the site file)")
    args = ap.parse_args(argv)
    if not args.site_file.is_file():
        print("ERROR: site file not found: %s" % args.site_file,
              file=sys.stderr)
        return 2
    if not args.references_input.is_file():
        print("ERROR: references input not found: %s"
              % args.references_input, file=sys.stderr)
        return 2
    try:
        summary = build_sidecar(args.site_file, args.references_input,
                                args.out)
    except (OSError, ValueError) as exc:
        print("ERROR: %s" % exc, file=sys.stderr)
        return 2
    print(json.dumps(summary, indent=2))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
