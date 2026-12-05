#!/usr/bin/env python3
"""Derive Template v1 domain weights from an official exam guide (P21).

ORDER-023 addendum A2 (FULL-PLAN 21.11): when an official guide
states no weight percentages, compute weights by script from the
official objective counts in the research domains file
(exams/<CODE>/research/domains.json). Never invent a weight or a
domain.

Counting unit (config/domain_weights.yaml, counting_unit
leaf_objective): a numbered item counts as one testable objective
when it is marked testable in the guide and it has no numbered
sub-items. A numbered item with sub-items counts through its
sub-items, not itself, so no item is counted twice. An item the
guide marks not testable (for example "Not included in the exam")
counts 0, as do its sub-items.

Rounding (config/domain_weights.yaml, rounding largest_remainder):
each section's share is its testable leaf count divided by the total
testable leaf count, times 100. Whole percentages are assigned by
largest remainder: every section starts at the floor of its exact
share, and the remaining points go one each to the sections with the
largest fractional remainders, ties broken by larger exact share,
then by lower section number. The percentages always sum to 100.

Weights:
- A section whose research file carries a non-null official weight
  keeps it with weight_source official, and the URL and receipt are
  kept. When any section carries an official weight, every section
  must carry one and the official weights must sum to 100; mixing
  official and derived weights in one file would misrepresent the
  guide, so a mixed file fails loudly instead of being guessed.
- Otherwise every section is derived with weight_source
  derived_objective_count, and the counts, the receipt and the note
  "Derived from official objective counts; not an official weight."
  are kept.
- A section with no testable objectives gets 0.

Output: a weights file in the shape scripts/build_template_v1.py
reads for --weights ({"weights": {domain: {weight_percentage,
weight_source, objective_count, note, source_url, receipt_id}}}),
plus the counting unit, the rounding rule, the total testable count
and the guide source URL and receipt id. Template v1 may use these
weights only with the weight_source label kept in the weights file
metadata and in the run report.

Standard library only. No network. Exit codes: 0 the weights file
was written; 1 the input is missing or invalid; 2 usage error.
"""
from __future__ import annotations

import argparse
import json
import math
import sys
from pathlib import Path

DERIVED_NOTE = ("Derived from official objective counts; "
                "not an official weight.")
WEIGHT_SOURCES = ("official", "derived_objective_count", "none")


def _load_json(path: Path):
    with open(path, encoding="utf-8") as fh:
        return json.load(fh)


def _parse_scalar(text: str):
    """One YAML scalar: quoted string, int, or bare string."""
    text = text.strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        return json.loads(text)
    if len(text) >= 2 and text[0] == "'" and text[-1] == "'":
        return text[1:-1].replace("''", "'")
    try:
        return int(text)
    except ValueError:
        pass
    return text


def load_config(path: Path) -> dict:
    """Load config/domain_weights.yaml.

    A small strict parser for the flat subset of YAML this config
    uses: top-level scalar values, quoted strings and flow lists,
    and full-line comments. Anything else fails loudly instead of
    being misread. No third-party YAML library is needed, so the
    script runs on a bare install (the same subset
    scripts/calc_review_confidence.py uses).
    """
    text = Path(path).read_text(encoding="utf-8")
    config: dict = {}
    for raw_line in text.splitlines():
        if not raw_line.strip() or raw_line.strip().startswith("#"):
            continue
        if ":" not in raw_line:
            raise ValueError(
                "config %s: no key on line %r" % (path, raw_line))
        key, _, value = raw_line.partition(":")
        key = key.strip()
        value = value.strip()
        if not key:
            raise ValueError(
                "config %s: empty key on line %r" % (path, raw_line))
        if value.startswith("["):
            if not value.endswith("]"):
                raise ValueError(
                    "config %s: bad flow list on line %r" % (path, raw_line))
            inner = value[1:-1].strip()
            config[key] = ([_parse_scalar(part) for part in inner.split(",")]
                           if inner else [])
        else:
            config[key] = _parse_scalar(value)
    for required in ("counting_unit", "counting_rule", "rounding",
                     "rounding_rule", "weight_sources", "derived_note"):
        if required not in config:
            raise ValueError(
                "config %s: %s missing" % (path, required))
    if config["counting_unit"] != "leaf_objective":
        raise ValueError(
            "config %s: counting_unit must be leaf_objective" % path)
    if config["rounding"] != "largest_remainder":
        raise ValueError(
            "config %s: rounding must be largest_remainder" % path)
    if sorted(config["weight_sources"]) != sorted(WEIGHT_SOURCES):
        raise ValueError(
            "config %s: weight_sources must be %s"
            % (path, list(WEIGHT_SOURCES)))
    if config["derived_note"] != DERIVED_NOTE:
        raise ValueError(
            "config %s: derived_note must be %r" % (path, DERIVED_NOTE))
    return config


def _flatten_objectives(objectives) -> list[dict]:
    """Every numbered item in an objectives tree, flat.

    Each entry is {"number", "text", "testable"}. Sub-objectives
    are nested under their parent objective as "sub_objectives".
    A missing testable flag reads as testable: the research file
    marks non-testable items explicitly, and an unmarked item is a
    guide objective like any other.
    """
    out: list[dict] = []
    if not isinstance(objectives, list):
        raise ValueError("objectives must be a list")
    for entry in objectives:
        if not isinstance(entry, dict):
            raise ValueError("objective is not an object")
        number = entry.get("number")
        if not isinstance(number, str) or not number.strip():
            raise ValueError("objective has no number")
        out.append({"number": number.strip(),
                    "text": entry.get("text"),
                    "testable": entry.get("testable", True) is not False})
        subs = entry.get("sub_objectives") or []
        out.extend(_flatten_objectives(subs))
    return out


def count_testable_leaves(objectives) -> int:
    """Testable leaf count for one section's objectives tree.

    A leaf is a testable item with no numbered sub-item. A parent
    item counts through its children, never itself. A non-testable
    item counts 0, and so do its children (they are not testable
    objectives either when the parent is excluded by the guide).
    """
    flat = _flatten_objectives(objectives)
    numbers = {item["number"] for item in flat}
    non_testable_parents = {
        item["number"] for item in flat if not item["testable"]}
    count = 0
    for item in flat:
        if not item["testable"]:
            continue
        number = item["number"]
        if any(parent != number
               and number.startswith(parent + ".")
               for parent in non_testable_parents):
            continue
        if any(other != number
               and other.startswith(number + ".")
               for other in numbers):
            continue
        count += 1
    return count


def largest_remainder_weights(counts: list[tuple]) -> dict[str, int]:
    """Whole percentages from counts, summing to 100.

    counts is a list of (section_number, domain_name, count) in
    section order. A section with count 0 gets 0. The remaining
    points go one each to the largest fractional remainders, ties
    broken by larger exact share, then by lower section number.
    """
    total = sum(count for _, _, count in counts)
    if total <= 0:
        raise ValueError("no testable objectives to derive weights from")
    exact = {}
    for number, name, count in counts:
        exact[name] = (count * 100.0 / total) if count else 0.0
    weights = {name: math.floor(exact[name]) for _, name, _ in counts}
    remaining = 100 - sum(weights.values())
    order = sorted(counts,
                   key=lambda row: (-(exact[row[1]] - weights[row[1]]),
                                    -exact[row[1]], row[0]))
    for _, name, _ in order[:remaining]:
        weights[name] += 1
    if sum(weights.values()) != 100:
        raise ValueError("derived weights do not sum to 100")
    return weights


def derive_weights(domains_data: dict, config: dict) -> dict:
    """Derive the weights document from a research domains file.

    domains_data is the parsed exams/<CODE>/research/domains.json:
    {"exam", "guide": {"source_url", "receipt_id"}, "domains":
    [{"domain_key", "domain_name", "weight", "objectives": [...]}]}.
    config is the parsed config/domain_weights.yaml. Returns the
    weights document (see the module docstring). Raises ValueError
    on any invalid input, never inventing a weight.
    """
    if not isinstance(domains_data, dict):
        raise ValueError("domains file is not a JSON object")
    exam = domains_data.get("exam")
    if not isinstance(exam, str) or not exam.strip():
        raise ValueError("domains file has no exam code")
    guide = domains_data.get("guide")
    if not isinstance(guide, dict):
        raise ValueError("domains file has no guide object")
    source_url = guide.get("source_url")
    receipt_id = guide.get("receipt_id")
    if not isinstance(source_url, str) or not source_url.startswith("https://"):
        raise ValueError("domains file guide has no source_url")
    if not isinstance(receipt_id, str) or not receipt_id.strip():
        raise ValueError("domains file guide has no receipt_id")
    rows = domains_data.get("domains")
    if not isinstance(rows, list) or not rows:
        raise ValueError("domains file has no domains list")
    sections = []
    official: dict[str, float] = {}
    for row in rows:
        if not isinstance(row, dict):
            raise ValueError("domain row is not an object")
        name = row.get("domain_name")
        key = row.get("domain_key")
        if not isinstance(name, str) or not name.strip():
            raise ValueError("domain row has no domain_name")
        name = name.strip()
        number = None
        if isinstance(key, str):
            match = key.strip().lstrip("Dd")
            if match.isdigit():
                number = int(match)
        if number is None:
            number = len(sections) + 1
        weight = row.get("weight")
        if weight is not None:
            if not isinstance(weight, (int, float)) \
                    or isinstance(weight, bool):
                raise ValueError(
                    "domain %s weight is not a number" % name)
            if not 0 <= weight <= 100:
                # G29: a domain weight is a percentage, 0 to 100.
                raise ValueError(
                    "domain %s weight %s is outside 0 to 100"
                    % (name, weight))
            official[name] = weight
        sections.append((number, name, row))
    if official:
        # An official weight anywhere means the guide states
        # weights: every section must carry one, and they must sum
        # to 100. A mixed file fails instead of being guessed.
        if len(official) != len(sections):
            raise ValueError(
                "official weights on %d of %d sections: a guide "
                "either states weights for every section or for "
                "none" % (len(official), len(sections)))
        if abs(sum(official.values()) - 100) > 1e-9:
            raise ValueError(
                "official weights sum to %s, not 100"
                % sum(official.values()))
        weights = {}
        for number, name, row in sections:
            weights[name] = {
                "weight_percentage": official[name],
                "weight_source": "official",
                "source_url": source_url,
                "receipt_id": receipt_id,
            }
        return {
            "exam": exam.strip(),
            "counting_unit": config["counting_unit"],
            "counting_rule": config["counting_rule"],
            "rounding": config["rounding"],
            "rounding_rule": config["rounding_rule"],
            "total_testable_objectives": None,
            "source_url": source_url,
            "receipt_id": receipt_id,
            "weights": weights,
        }
    counts = []
    for number, name, row in sections:
        if "objectives" not in row:
            raise ValueError(
                "domain %s has no objectives to count" % name)
        counts.append((number, name,
                       count_testable_leaves(row["objectives"])))
    total = sum(count for _, _, count in counts)
    if total <= 0:
        raise ValueError(
            "no testable objectives in any section: nothing to "
            "derive weights from")
    derived = largest_remainder_weights(counts)
    weights = {}
    for number, name, row in sections:
        count = dict((n, c) for _, n, c in counts)[name]
        weights[name] = {
            "weight_percentage": derived[name],
            "weight_source": "derived_objective_count",
            "objective_count": count,
            "note": config["derived_note"],
            "source_url": source_url,
            "receipt_id": receipt_id,
        }
    return {
        "exam": exam.strip(),
        "counting_unit": config["counting_unit"],
        "counting_rule": config["counting_rule"],
        "rounding": config["rounding"],
        "rounding_rule": config["rounding_rule"],
        "total_testable_objectives": total,
        "source_url": source_url,
        "receipt_id": receipt_id,
        "weights": weights,
    }


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(description=__doc__)
    ap.add_argument("--domains", required=True, type=Path,
                    help="research domains file JSON "
                    "(exams/<CODE>/research/domains.json)")
    ap.add_argument("--output", required=True, type=Path,
                    help="weights file JSON to write")
    ap.add_argument("--config", type=Path, default=None,
                    help="weights config YAML (default: "
                    "config/domain_weights.yaml next to the skill "
                    "root)")
    args = ap.parse_args(argv)
    if not args.domains.is_file():
        print(f"ERROR: domains file not found: {args.domains}",
              file=sys.stderr)
        return 1
    config_path = args.config
    if config_path is None:
        config_path = Path(__file__).resolve().parents[1] \
            / "config" / "domain_weights.yaml"
    try:
        config = load_config(config_path)
        data = _load_json(args.domains)
        doc = derive_weights(data, config)
    except (OSError, ValueError, json.JSONDecodeError) as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    try:
        args.output.parent.mkdir(parents=True, exist_ok=True)
        args.output.write_text(
            json.dumps(doc, indent=2) + "\n", encoding="utf-8")
    except OSError as exc:
        print(f"ERROR: {exc}", file=sys.stderr)
        return 1
    print(json.dumps({
        "output": str(args.output),
        "exam": doc["exam"],
        "total_testable_objectives": doc["total_testable_objectives"],
        "weights": {name: entry["weight_percentage"]
                    for name, entry in doc["weights"].items()},
        "weight_sources": sorted({entry["weight_source"]
                                  for entry in doc["weights"].values()}),
    }))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
