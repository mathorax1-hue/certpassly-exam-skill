#!/usr/bin/env python3
"""Vendor watch tests (FULL-PLAN section 18.6, skill 0.2.29). All fixtures are synthetic HTML.

Covers: the same page with different script tags, nonces, timestamps
and tracking params gives the same hash; a real text change in main
gives a different hash and a flag; old state migration gives
"baseline reset" and no flag; selector_hint wins over main; an
unchanged page opens no entry; a fetch failure is an error, not a
change. Runs entirely in --offline mode with fixture HTML, no network.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import vendor_watch as VW

EXAM_A_URL = "https://example.invalid/vendor/exam-a"
EXAM_B_URL = "https://example.invalid/vendor/exam-b"


def page_a(version: str = "one", nonce: str = "abc123", stamp: str = "2026-11-28T10:00:00Z") -> str:
    return """<!DOCTYPE html><html><head>
<title>Exam A</title>
<script src="/track.js?nonce=%s"></script>
<style>.ad { color: red; }</style>
</head><body>
<header>Site header, updated %s</header>
<nav>Home | Exams | About</nav>
<main>
<h1>Exam A certification</h1>
<p>Demonstrate foundational knowledge of cloud concepts.</p>
<p>Version %s of the official page.</p>
<p>Last updated %s</p>
</main>
<footer>Footer, token 9f8e7d6c5b4a39281706f5e4d3c2b1a09f8e7d</footer>
<script>var token = "a1b2c3d4e5f6a7b8c9d0e1f2a3b4c5d6e7f8";</script>
</body></html>""" % (nonce, stamp, version, stamp)


def write_config(path: Path, exams: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"exams": exams}, indent=2) + "\n", encoding="utf-8")


def write_fixtures(path: Path, mapping: dict) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(mapping, indent=2) + "\n", encoding="utf-8")


class VendorWatchTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.config = self.root / "vendor-watch.json"
        self.state = self.root / "state.json"
        self.report = self.root / "report.md"
        self.fixtures = self.root / "fixtures.json"

    def tearDown(self):
        self.tmp.cleanup()

    def run_watch(self):
        return VW.run(self.config, self.state, self.report, offline=True, fixture_file=self.fixtures)

    def test_first_seen_is_baseline_no_report_entry(self):
        write_config(self.config, [{"exam": "EXAM-A", "url": EXAM_A_URL, "objectives_url": ""}])
        write_fixtures(self.fixtures, {EXAM_A_URL: page_a()})
        result = self.run_watch()
        self.assertEqual(result["checked"], 1)
        self.assertEqual(result["changed"], 0)
        self.assertEqual(result["baseline_resets"], 0)
        self.assertFalse(self.report.is_file())
        state = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertTrue(state["exams"]["EXAM-A"]["url_text_sha256"])
        self.assertTrue(state["exams"]["EXAM-A"]["url_text_len"] > 0)

    def test_noise_gives_same_hash(self):
        # Same page, different script tags, nonces, timestamps and
        # tracking params: the normalized main text is identical.
        write_config(self.config, [{"exam": "EXAM-A", "url": EXAM_A_URL, "objectives_url": ""}])
        write_fixtures(self.fixtures, {EXAM_A_URL: page_a("one", "abc123", "2026-11-28T10:00:00Z")})
        first = self.run_watch()
        write_fixtures(self.fixtures, {EXAM_A_URL: page_a("one", "zzz999", "2026-11-28T10:07:00Z")})
        second = self.run_watch()
        self.assertEqual(first["changed"], 0)
        self.assertEqual(second["changed"], 0)
        self.assertFalse(self.report.is_file())
        state = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertEqual(
            state["exams"]["EXAM-A"]["url_text_sha256"],
            VW.sha256_text("\n".join(VW.extract_main_text(page_a("one", "abc123", "2026-11-28T10:00:00Z")))),
        )

    def test_real_text_change_is_flagged_with_diff_summary(self):
        write_config(self.config, [{"exam": "EXAM-A", "url": EXAM_A_URL, "objectives_url": ""}])
        write_fixtures(self.fixtures, {EXAM_A_URL: page_a("one")})
        self.run_watch()
        write_fixtures(self.fixtures, {EXAM_A_URL: page_a("two")})
        result = self.run_watch()
        self.assertEqual(result["changed"], 1)
        self.assertEqual(result["changed_exams"], ["EXAM-A"])
        self.assertTrue(self.report.is_file())
        text = self.report.read_text(encoding="utf-8")
        self.assertIn("EXAM-A", text)
        self.assertIn("words added", text)
        self.assertIn("words removed", text)
        self.assertIn("two", text)

    def test_old_state_migration_gives_baseline_reset_no_flag(self):
        # A state file from 0.2.28 holds only the raw url_sha256. The
        # first run with the new code re-baselines and flags nothing.
        write_config(self.config, [{"exam": "EXAM-A", "url": EXAM_A_URL, "objectives_url": ""}])
        old_state = {"exams": {"EXAM-A": {
            "exam": "EXAM-A", "url": EXAM_A_URL, "objectives_url": "",
            "url_sha256": "deadbeef" * 8, "checked_at": "2026-11-28T00:00:00Z",
        }}, "updated_at": "2026-11-28T00:00:00Z"}
        self.state.write_text(json.dumps(old_state, indent=2) + "\n", encoding="utf-8")
        write_fixtures(self.fixtures, {EXAM_A_URL: page_a("one")})
        result = self.run_watch()
        self.assertEqual(result["changed"], 0)
        self.assertEqual(result["baseline_resets"], 1)
        self.assertEqual(result["reset_exams"], ["EXAM-A"])
        self.assertTrue(self.report.is_file())
        self.assertIn("Baseline reset", self.report.read_text(encoding="utf-8"))
        state = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertTrue(state["exams"]["EXAM-A"]["url_text_sha256"])
        self.assertTrue(state["exams"]["EXAM-A"].get("baseline_reset_at"))
        # A second run with the same page flags nothing either.
        result2 = self.run_watch()
        self.assertEqual(result2["changed"], 0)
        self.assertEqual(result2["baseline_resets"], 0)

    def test_selector_hint_wins_over_main(self):
        html = """<!DOCTYPE html><html><body>
<main><p>Main element text, not the target.</p></main>
<div id="exam-body"><p>Hinted section text, the real content.</p></div>
</body></html>"""
        lines_hint = VW.extract_main_text(html, "exam-body")
        lines_main = VW.extract_main_text(html, "")
        self.assertEqual(lines_hint, ["Hinted section text, the real content."])
        self.assertEqual(lines_main, ["Main element text, not the target."])
        # A tag name hint also wins.
        lines_tag = VW.extract_main_text(html, "div")
        self.assertEqual(lines_tag, ["Hinted section text, the real content."])

    def test_unchanged_page_opens_no_entry(self):
        write_config(self.config, [{"exam": "EXAM-A", "url": EXAM_A_URL, "objectives_url": ""}])
        write_fixtures(self.fixtures, {EXAM_A_URL: page_a("one")})
        self.run_watch()
        result = self.run_watch()
        self.assertEqual(result["changed"], 0)
        self.assertFalse(self.report.is_file())

    def test_missing_fixture_is_error_not_change(self):
        write_config(self.config, [{"exam": "EXAM-A", "url": EXAM_A_URL, "objectives_url": ""}])
        write_fixtures(self.fixtures, {})
        result = self.run_watch()
        self.assertEqual(result["changed"], 0)
        self.assertEqual(result["error_count"], 1)
        self.assertFalse(self.report.is_file())

    def test_two_exams_only_the_changed_one_reports(self):
        write_config(self.config, [
            {"exam": "EXAM-A", "url": EXAM_A_URL, "objectives_url": ""},
            {"exam": "EXAM-B", "url": EXAM_B_URL, "objectives_url": ""},
        ])
        write_fixtures(self.fixtures, {EXAM_A_URL: page_a("one"), EXAM_B_URL: page_a("one")})
        self.run_watch()
        write_fixtures(self.fixtures, {EXAM_A_URL: page_a("one"), EXAM_B_URL: page_a("two")})
        result = self.run_watch()
        self.assertEqual(result["changed"], 1)
        self.assertEqual(result["changed_exams"], ["EXAM-B"])

    def test_extract_drops_noise_and_keeps_main(self):
        lines = VW.extract_main_text(page_a("one"))
        text = "\n".join(lines)
        self.assertIn("Exam A certification", text)
        self.assertIn("Demonstrate foundational knowledge", text)
        self.assertNotIn("Site header", text)
        self.assertNotIn("Footer", text)
        self.assertNotIn("track.js", text)
        self.assertNotIn("a1b2c3d4", text)
        self.assertNotIn("Last updated", text)


if __name__ == "__main__":
    unittest.main()
