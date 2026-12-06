#!/usr/bin/env python3
"""Usage alerts for Musi usage, Actions minutes and LFS bandwidth (P36).

Reads a usage JSON input with the fields musi_usage_pct,
actions_minutes_pct and lfs_bandwidth_pct, and warns when any
of them passes the config threshold (config/usage_alerts.yaml,
80 percent). The warning goes to a report file and to stdout,
for REPORTS and the owner. It never stops a build by itself;
it only warns, so the owner can act before a limit is hit.

Usage JSON:
  {
    "musi_usage_pct": 42,
    "actions_minutes_pct": 81,
    "lfs_bandwidth_pct": 10
  }

Usage:
  python scripts/usage_alerts.py
    --usage <usage.json> --out <report.json>
    [--config config/usage_alerts.yaml]
Exit code 0 always: an alert is a warning, never a build failure.
Exit code 2 when the usage file or the config file cannot be read.
"""
from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

USAGE_FIELDS = ("musi_usage_pct", "actions_minutes_pct", "lfs_bandwidth_pct")
DEFAULT_CONFIG = Path(__file__).resolve().parents[1] / "config" / "usage_alerts.yaml"


def _load_thresholds(config_path: Path) -> dict:
    import yaml

    with config_path.open(encoding="utf-8") as handle:
        data = yaml.safe_load(handle)
    thresholds = data["thresholds"]
    out = {}
    for field in USAGE_FIELDS:
        out[field] = thresholds[field]
    return out


def check_usage(usage: dict, thresholds: dict) -> dict:
    checked: list[dict] = []
    warnings: list[str] = []
    missing: list[str] = []
    for field in USAGE_FIELDS:
        threshold = thresholds[field]
        if field not in usage or usage[field] is None:
            missing.append(field)
            checked.append({"field": field, "value": None,
                            "threshold": threshold, "warned": False})
            continue
        value = usage[field]
        warned = value >= threshold
        checked.append({"field": field, "value": value,
                        "threshold": threshold, "warned": warned})
        if warned:
            warnings.append(
                "%s is %s percent, at or above the %s percent threshold"
                % (field, value, threshold)
            )
    return {
        "warned": bool(warnings),
        "warnings": warnings,
        "checked": checked,
        "missing": missing,
        "note": "Warning only. This alert never stops a build by itself.",
    }


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--usage", required=True,
                        help="Usage JSON with musi_usage_pct, "
                             "actions_minutes_pct, lfs_bandwidth_pct")
    parser.add_argument("--out", required=True, help="Report JSON to write")
    parser.add_argument("--config", default=str(DEFAULT_CONFIG),
                        help="Threshold config (config/usage_alerts.yaml)")
    args = parser.parse_args(argv)
    usage_path = Path(args.usage)
    config_path = Path(args.config)
    if not usage_path.is_file():
        print("usage_alerts: usage file does not exist: %s" % usage_path,
              file=sys.stderr)
        return 2
    if not config_path.is_file():
        print("usage_alerts: config file does not exist: %s" % config_path,
              file=sys.stderr)
        return 2
    try:
        thresholds = _load_thresholds(config_path)
    except (KeyError, TypeError, ValueError) as exc:
        print("usage_alerts: bad threshold config: %s" % exc, file=sys.stderr)
        return 2
    usage = json.loads(usage_path.read_text(encoding="utf-8"))
    report = check_usage(usage, thresholds)
    out = Path(args.out)
    out.parent.mkdir(parents=True, exist_ok=True)
    out.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    for row in report["checked"]:
        print("usage_alerts %s=%s threshold=%s warned=%s"
              % (row["field"], row["value"], row["threshold"], row["warned"]))
    if report["warnings"]:
        for warning in report["warnings"]:
            print("usage_alerts WARNING: %s" % warning)
    else:
        print("usage_alerts: no usage is at or above its threshold")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
