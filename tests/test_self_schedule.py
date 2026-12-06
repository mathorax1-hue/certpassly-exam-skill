"""P26 self-schedule tests (ORDER-026, FULL-PLAN 21.16).

The generator renders SELF-SCHEDULE.md from the rules config. The
doc contains the schedules and the fixed wake order. Synthetic
fixtures only. No network.
"""

from __future__ import annotations

import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
SCRIPTS = ROOT / "scripts"

sys.path.insert(0, str(SCRIPTS))
import generate_self_schedule as gen  # noqa: E402

WAKE_ORDER = [
    "Fetch fresh",
    "RULES-CHANGELOG.md",
    "own state file",
    "combined queue",
    "claims",
    "owner corrections",
]


class TestSelfSchedule(unittest.TestCase):
    def test_generator_renders_from_rules_config(self):
        tmp = Path(tempfile.mkdtemp(prefix="schedule-root-"))
        (tmp / "config").mkdir()
        shutil.copy(ROOT / "config" / "rules_version.json",
                    tmp / "config" / "rules_version.json")
        shutil.copy(ROOT / "config" / "self_schedule_template.md",
                    tmp / "config" / "self_schedule_template.md")
        shutil.copytree(ROOT / "config" / "worker_rules",
                        tmp / "config" / "worker_rules")
        shutil.copytree(ROOT / "config" / "supervisor_rules",
                        tmp / "config" / "supervisor_rules")
        out = tmp / "SELF-SCHEDULE.md"
        text = gen.render(tmp)
        out.write_text(text, encoding="utf-8")
        self.assertIn("Rules version 1", text)
        for rule_id in ("W-RES-01", "W-HOLD-01", "W-CLAIM-01",
                        "W-STYLE-01", "S-APPROVE-01", "S-VERIFY-01"):
            self.assertIn(rule_id, text)
        self.assertNotIn("{{RULES_VERSION}}", text)
        self.assertNotIn("{{RULES_LIST}}", text)

    def test_generated_doc_contains_schedules_and_wake_order(self):
        text = (ROOT / "docs" / "SELF-SCHEDULE.md").read_text(
            encoding="utf-8")
        self.assertIn("every 10 minutes", text)
        self.assertIn("every 5 minutes", text)
        self.assertIn("weekly retired-exam watch", text)
        self.assertIn("daily self-check", text)
        self.assertIn("doctor_fresh_start.py --check", text)
        positions = [text.index(step) for step in WAKE_ORDER]
        self.assertEqual(positions, sorted(positions),
                         "wake order is not in the fixed order")
        self.assertIn("2 hours without a heartbeat", text)
        self.assertIn("do nothing and write nothing", text)
        self.assertIn("same failure twice", text)
        self.assertIn("real change", text)

    def test_regeneration_matches_the_checked_in_doc(self):
        self.assertEqual(gen.render(ROOT),
                         (ROOT / "docs" / "SELF-SCHEDULE.md").read_text(
                             encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
