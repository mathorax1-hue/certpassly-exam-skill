"""Reconciliation CLI over canonical inputs (t183 Builder).

Reads one JSON file with incoming_ids, index_exported, index_held,
duplicates, site_question_ids, summary_held, summary_flagged,
held_reasons. Prints {"pass", "failures", "counts"} JSON.
Exit 0 pass, 1 reconciliation failure, 2 malformed input.
"""
from __future__ import annotations

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from canonical_package import strict_loads
from check_reconciliation import check_reconciliation

FIELDS = ("incoming_ids", "index_exported", "index_held", "duplicates",
          "site_question_ids", "summary_held", "summary_flagged",
          "held_reasons")


def main(argv):
    if len(argv) != 2:
        print(json.dumps({"pass": False,
                          "failures": ["usage: reconcile_package.py INPUT"]}))
        return 2
    try:
        data = strict_loads(Path(argv[1]).read_text(encoding="utf-8"))
        missing = [f for f in FIELDS if f not in data or data[f] is None]
        if missing:
            raise ValueError("missing or null fields: %s" % ", ".join(missing))
        failures = check_reconciliation(
            set(data["incoming_ids"]), set(data["index_exported"]),
            set(data["index_held"]), data["duplicates"],
            list(data["site_question_ids"]), list(data["summary_held"]),
            list(data["summary_flagged"]), data["held_reasons"])
    except Exception as exc:
        print(json.dumps({"pass": False, "failures": [str(exc)]}))
        return 2
    counts = {"incoming": len(data["incoming_ids"]),
              "exported": len(data["index_exported"]),
              "held": len(data["index_held"]),
              "duplicates": len(data["duplicates"])}
    print(json.dumps({"pass": not failures, "failures": failures,
                      "counts": counts}, sort_keys=True))
    return 0 if not failures else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv))
