#!/usr/bin/env python3
"""Usage alert tests (P36). Synthetic fixtures only."""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import usage_alerts as U

REPO = Path(__file__).resolve().parents[1]
CONFIG = REPO / "config" / "usage_alerts.yaml"

THRESHOLDS = {"musi_usage_pct": 80, "actions_minutes_pct": 80,
              "lfs_bandwidth_pct": 80}


class UsageAlertsTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, usage: dict) -> tuple[int, dict]:
        usage_path = self.dir / "usage.json"
        usage_path.write_text(json.dumps(usage), encoding="utf-8")
        out = self.dir / "report.json"
        code = U.main(["--usage", str(usage_path), "--out", str(out),
                       "--config", str(CONFIG)])
        report = json.loads(out.read_text(encoding="utf-8"))
        return code, report

    def test_fixture_above_threshold_warns(self):
        code, report = self._run({"musi_usage_pct": 90,
                                  "actions_minutes_pct": 40,
                                  "lfs_bandwidth_pct": 10})
        self.assertEqual(code, 0)
        self.assertTrue(report["warned"])
        self.assertEqual(len(report["warnings"]), 1)
        self.assertIn("musi_usage_pct", report["warnings"][0])

    def test_fixture_below_threshold_does_not_warn(self):
        code, report = self._run({"musi_usage_pct": 42,
                                  "actions_minutes_pct": 30,
                                  "lfs_bandwidth_pct": 10})
        self.assertEqual(code, 0)
        self.assertFalse(report["warned"])
        self.assertEqual(report["warnings"], [])

    def test_each_usage_checked(self):
        for field in ("musi_usage_pct", "actions_minutes_pct",
                      "lfs_bandwidth_pct"):
            with self.subTest(field=field):
                usage = {"musi_usage_pct": 10, "actions_minutes_pct": 10,
                         "lfs_bandwidth_pct": 10}
                usage[field] = 95
                _code, report = self._run(usage)
                self.assertTrue(report["warned"])
                warned = [row["field"] for row in report["checked"]
                          if row["warned"]]
                self.assertEqual(warned, [field])
                self.assertEqual(len(report["checked"]), 3)

    def test_thresholds_come_from_config(self):
        thresholds = U._load_thresholds(CONFIG)
        self.assertEqual(thresholds, THRESHOLDS)
        _code, report = self._run({"musi_usage_pct": 80,
                                   "actions_minutes_pct": 79,
                                   "lfs_bandwidth_pct": 79})
        warned = [row["field"] for row in report["checked"]
                  if row["warned"]]
        self.assertEqual(warned, ["musi_usage_pct"])

    def test_alert_never_stops_a_build(self):
        code, report = self._run({"musi_usage_pct": 99,
                                  "actions_minutes_pct": 99,
                                  "lfs_bandwidth_pct": 99})
        self.assertEqual(code, 0)
        self.assertTrue(report["warned"])
        self.assertEqual(len(report["warnings"]), 3)
        self.assertIn("never stops a build", report["note"])

    def test_missing_field_listed(self):
        code, report = self._run({"musi_usage_pct": 10})
        self.assertEqual(code, 0)
        self.assertEqual(report["missing"],
                         ["actions_minutes_pct", "lfs_bandwidth_pct"])
        self.assertFalse(report["warned"])


if __name__ == "__main__":
    unittest.main()
