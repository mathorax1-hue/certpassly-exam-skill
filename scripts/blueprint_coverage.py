#!/usr/bin/env python3
"""P33 blueprint coverage (ORDER-026 item 13, FULL-PLAN 22.7).

A script compares the count of questions in each domain against that
domain's weight (official or derived). A domain with far fewer
questions than its weight allows is flagged as thin, with the counts
and the gap. Thin is a flag only: it never blocks a build and never
invents questions.

Domains fixture (JSON):
  {"exam": "ACM-100", "total_questions": 100,
   "domains": [{"id": "net", "name": "Networks", "weight": 0.4,
                "source": "official"},
               {"id": "sec", "name": "Security", "weight": 0.6,
                "source": "derived"}]}

Counts fixture (JSON): {"net": 40, "sec": 60} or {"domains": {...}}.
A domain counts as thin when its actual count is below
--thin-ratio (default 0.5) of its expected count, where expected is
weight times total questions. The report lists every domain with its
weight, expected count, actual count, gap and thin flag, plus
blocks_build false. Exit 0 always when the inputs read: a thin flag
never stops a build. Exit 2 on a real error (missing file, bad JSON,
weights that do not add to 1, a negative count).

No question text, no answer keys, no real receipts and no secrets in
this script or its tests. Standard library only. No network. No AI.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

DEFAULT_THIN_RATIO = 0.5


def _load_json(path: Path, what: str) -> dict:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except OSError as exc:
        raise ValueError(f"cannot read {what}: {exc}") from exc
    except ValueError as exc:
        raise ValueError(f"bad JSON in {what}: {exc}") from exc
    if not isinstance(data, dict):
        raise ValueError(f"{what} must hold one JSON object")
    return data


def _counts_map(data: dict) -> dict[str, int]:
    raw = data.get("domains", data)
    if not isinstance(raw, dict):
        raise ValueError("counts must hold a domain id to count map")
    counts: dict[str, int] = {}
    for key, value in raw.items():
        if not isinstance(value, int) or isinstance(value, bool):
            raise ValueError(f"count for domain {key} must be an integer")
        if value < 0:
            raise ValueError(f"count for domain {key} must not be negative")
        counts[str(key)] = value
    return counts


def check(domains_data: dict, counts: dict[str, int],
          thin_ratio: float) -> dict:
    """Compare per-domain counts with weights. Returns the report."""
    exam = str(domains_data.get("exam") or "").strip()
    total = domains_data.get("total_questions")
    if not isinstance(total, int) or isinstance(total, bool) or total <= 0:
        raise ValueError("domains total_questions must be a positive integer")
    domains = domains_data.get("domains")
    if not isinstance(domains, list) or not domains:
        raise ValueError("domains must hold a non-empty domains list")
    weight_sum = 0.0
    rows = []
    for entry in domains:
        if not isinstance(entry, dict):
            raise ValueError("each domain entry must be an object")
        domain_id = str(entry.get("id") or "").strip()
        if not domain_id:
            raise ValueError("each domain entry needs an id")
        weight = entry.get("weight")
        if not isinstance(weight, (int, float)) or isinstance(weight, bool):
            raise ValueError(f"domain {domain_id} weight must be a number")
        if weight < 0 or weight > 1:
            raise ValueError(f"domain {domain_id} weight must be 0 to 1")
        weight_sum += float(weight)
        if domain_id not in counts:
            raise ValueError(f"no count given for domain {domain_id}")
        actual = counts[domain_id]
        expected = float(weight) * total
        gap = expected - actual
        thin = actual < thin_ratio * expected
        rows.append({
            "id": domain_id,
            "name": str(entry.get("name") or domain_id),
            "source": str(entry.get("source") or "unknown"),
            "weight": float(weight),
            "expected_count": expected,
            "actual_count": actual,
            "gap": gap,
            "thin": thin,
        })
    if not math.isclose(weight_sum, 1.0, rel_tol=0.0, abs_tol=0.01):
        raise ValueError(f"domain weights add to {weight_sum}, not 1")
    thin_rows = [r for r in rows if r["thin"]]
    return {
        "rule": "p33",
        "exam": exam,
        "total_questions": total,
        "thin_ratio": thin_ratio,
        "domains": rows,
        "thin_count": len(thin_rows),
        "thin_domains": [r["id"] for r in thin_rows],
        "blocks_build": False,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--domains", type=Path, required=True,
                    help="domains JSON with weights")
    ap.add_argument("--counts", type=Path, required=True,
                    help="per-domain question counts JSON")
    ap.add_argument("--out", type=Path, required=True,
                    help="where to write the coverage report JSON")
    ap.add_argument("--thin-ratio", type=float, default=DEFAULT_THIN_RATIO,
                    help="a domain is thin below this share of its "
                    "expected count (default 0.5)")
    args = ap.parse_args(argv)
    if not args.domains.is_file():
        print(f"ERROR: domains not found: {args.domains}", file=sys.stderr)
        return 2
    if not args.counts.is_file():
        print(f"ERROR: counts not found: {args.counts}", file=sys.stderr)
        return 2
    if not 0 < args.thin_ratio <= 1:
        print("ERROR: --thin-ratio must be above 0 and at most 1",
              file=sys.stderr)
        return 2
    try:
        domains_data = _load_json(args.domains, "domains")
        counts = _counts_map(_load_json(args.counts, "counts"))
        report = check(domains_data, counts, args.thin_ratio)
    except ValueError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 2
    args.out.parent.mkdir(parents=True, exist_ok=True)
    args.out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    if report["thin_domains"]:
        print("thin domains: " + ", ".join(
            f"{r['id']} (expected {r['expected_count']:.0f}, "
            f"actual {r['actual_count']}, gap {r['gap']:.0f})"
            for r in report["domains"] if r["thin"]))
    else:
        print("no thin domains")
    print("flag only: this never blocks a build")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
