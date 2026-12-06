"""Synthetic tests for scripts/blueprint_coverage.py (P33).

All content is invented. No real exam content, no real answer keys.
The fictional vendor is Acme Cloud, exam ACM-100.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "blueprint_coverage.py"
spec = importlib.util.spec_from_file_location("blueprint_coverage", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

DOMAINS = {
    "exam": "ACM-100",
    "total_questions": 100,
    "domains": [
        {"id": "net", "name": "Networks", "weight": 0.4, "source": "official"},
        {"id": "sec", "name": "Security", "weight": 0.6, "source": "derived"},
    ],
}


def _write(path: Path, data: dict) -> Path:
    path.write_text(json.dumps(data), encoding="utf-8")
    return path


class BlueprintCoverageTests(unittest.TestCase):
    def test_even_spread_is_not_flagged(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            domains = _write(root / "domains.json", DOMAINS)
            counts = _write(root / "counts.json", {"net": 40, "sec": 60})
            out = root / "report.json"
            code = tool.main(["--domains", str(domains),
                              "--counts", str(counts),
                              "--out", str(out)])
            self.assertEqual(code, 0)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["thin_count"], 0)
            self.assertEqual(report["thin_domains"], [])
            self.assertEqual(report["blocks_build"], False)
            by_id = {d["id"]: d for d in report["domains"]}
            self.assertEqual(by_id["net"]["expected_count"], 40.0)
            self.assertEqual(by_id["net"]["actual_count"], 40)
            self.assertEqual(by_id["net"]["gap"], 0.0)
            self.assertFalse(by_id["net"]["thin"])

    def test_one_thin_domain_is_flagged_with_counts(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            domains = _write(root / "domains.json", DOMAINS)
            counts = _write(root / "counts.json", {"net": 40, "sec": 12})
            out = root / "report.json"
            code = tool.main(["--domains", str(domains),
                              "--counts", str(counts),
                              "--out", str(out)])
            self.assertEqual(code, 0)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["thin_count"], 1)
            self.assertEqual(report["thin_domains"], ["sec"])
            by_id = {d["id"]: d for d in report["domains"]}
            self.assertEqual(by_id["sec"]["expected_count"], 60.0)
            self.assertEqual(by_id["sec"]["actual_count"], 12)
            self.assertEqual(by_id["sec"]["gap"], 48.0)
            self.assertTrue(by_id["sec"]["thin"])
            self.assertFalse(by_id["net"]["thin"])

    def test_thin_flag_never_stops_a_build(self):
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            domains = _write(root / "domains.json", DOMAINS)
            counts = _write(root / "counts.json", {"net": 2, "sec": 1})
            out = root / "report.json"
            code = tool.main(["--domains", str(domains),
                              "--counts", str(counts),
                              "--out", str(out)])
            self.assertEqual(code, 0)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["thin_count"], 2)
            self.assertEqual(report["blocks_build"], False)

    def test_weights_must_add_to_one(self):
        bad = {"exam": "ACM-100", "total_questions": 100,
               "domains": [{"id": "net", "weight": 0.4},
                           {"id": "sec", "weight": 0.4}]}
        with tempfile.TemporaryDirectory() as t:
            root = Path(t)
            domains = _write(root / "domains.json", bad)
            counts = _write(root / "counts.json", {"net": 40, "sec": 40})
            out = root / "report.json"
            code = tool.main(["--domains", str(domains),
                              "--counts", str(counts),
                              "--out", str(out)])
            self.assertEqual(code, 2)
            self.assertFalse(out.is_file())


if __name__ == "__main__":
    unittest.main()
