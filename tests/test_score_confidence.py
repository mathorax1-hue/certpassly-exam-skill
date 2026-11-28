#!/usr/bin/env python3
"""Confidence writer tests (FULL-PLAN section 4, skill 0.2.31).

Covers: the writer writes a confidence object per question into
questions-index.json only; the hard check refuses a site-format
file and leaves it byte-identical; hold_bar above 0 holds low
scores and bar 0 holds nothing; config weights and hold_bar are
loaded (a custom weight changes the score); the defaults apply
when the config section is missing.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import ocr_ensemble as OE
import score_confidence as SC


def make_index(n: int = 3) -> dict:
    return {
        "exam_code": "TEST-EXAM",
        "counts": {"total": n},
        "questions": [
            {"question_id": "TEST-EXAM-q%03d" % i, "status": "active"}
            for i in range(n)
        ],
    }


def make_config(tmp: Path, weights: dict | None = None, hold_bar: float = 0.0,
                source_values: dict | None = None, include_confidence: bool = True) -> Path:
    data: dict = {"ensemble": {"agreement_threshold": 0.95}}
    if include_confidence:
        data["confidence"] = {
            "weights": weights or {"agreement": 30, "margin": 20, "model_confidence": 15,
                                   "fidelity_gate": 20, "source": 10, "dedupe": 5},
            "source_values": source_values or {"text_layer": 1.0, "ocr": 0.7, "musi_read": 0.5},
            "hold_bar": hold_bar,
        }
    path = tmp / "ensemble.json"
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")
    return path


class ScoreConfidenceTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write_index(self, index: dict) -> Path:
        path = self.root / "questions-index.json"
        path.write_text(json.dumps(index, indent=2) + "\n", encoding="utf-8")
        return path

    def test_writer_writes_confidence_into_the_index(self):
        index_path = self.write_index(make_index(3))
        signals_path = self.root / "signals.json"
        signals_path.write_text(json.dumps({
            "TEST-EXAM-q000": {"tier1_agreement": 1.0, "tier2_margin": 1.0,
                               "model_confidence": 100.0, "fidelity_gate": "pass",
                               "source": "text_layer", "dedupe": "ok"},
            "TEST-EXAM-q001": {"tier1_agreement": 0.9, "tier2_margin": 0.5,
                               "model_confidence": 80.0, "fidelity_gate": "pass",
                               "source": "ocr", "dedupe": "ok"},
        }), encoding="utf-8")
        config_path = make_config(self.root)
        result = SC.score_index(index_path, None, None, signals_path, None, None, config_path, None)
        self.assertEqual(result["scored"], 3)
        self.assertEqual(result["held_low_confidence"], 0)
        index = json.loads(index_path.read_text(encoding="utf-8"))
        q0 = index["questions"][0]
        self.assertEqual(q0["confidence"]["score"], 100.0)
        self.assertEqual(q0["confidence"]["version"], SC.VERSION)
        self.assertEqual(q0["confidence"]["inputs"]["source"], "text_layer")
        q1 = index["questions"][1]
        self.assertEqual(q1["confidence"]["score"], 81.0)
        # The third question has no signals: only the source input is
        # present (text_layer, inferred), so it scores 100.
        q2 = index["questions"][2]
        self.assertEqual(q2["confidence"]["score"], 100.0)

    def test_hard_check_refuses_a_site_format_file(self):
        site = {
            "exam": {"exam_code": "TEST-EXAM", "duration_minutes": 60},
            "questions": [{"id": "q001", "type": "single_choice"}],
        }
        site_path = self.root / "site.json"
        site_path.write_text(json.dumps(site, indent=2) + "\n", encoding="utf-8")
        before = site_path.read_bytes()
        config_path = make_config(self.root)
        with self.assertRaises(ValueError):
            SC.score_index(site_path, None, None, None, None, None, config_path, None)
        self.assertEqual(site_path.read_bytes(), before)

    def test_website_index_is_not_refused(self):
        # The filename check matches the real site-format name
        # pattern, not the substring "site", so website-index.json
        # is a normal write target.
        index_path = self.root / "website-index.json"
        index_path.write_text(json.dumps(make_index(1), indent=2) + "\n", encoding="utf-8")
        config_path = make_config(self.root)
        result = SC.score_index(index_path, None, None, None, None, None, config_path, None)
        self.assertEqual(result["scored"], 1)
        index = json.loads(index_path.read_text(encoding="utf-8"))
        self.assertIn("confidence", index["questions"][0])

    def test_site_format_filename_is_refused(self):
        # The real site file is named <EXAM>.site-format.v2.json.
        site_path = self.root / "TEST-EXAM.site-format.v2.json"
        site_path.write_text(json.dumps(make_index(1), indent=2) + "\n", encoding="utf-8")
        config_path = make_config(self.root)
        with self.assertRaises(ValueError):
            SC.score_index(site_path, None, None, None, None, None, config_path, None)

    def test_normal_write_leaves_separate_site_file_byte_identical(self):
        # A normal write with a separate --site-file proves the site
        # file is untouched.
        index_path = self.write_index(make_index(2))
        site = {
            "exam": {"exam_code": "TEST-EXAM", "duration_minutes": 60},
            "questions": [{"id": "q001", "type": "single_choice"}],
        }
        site_path = self.root / "TEST-EXAM.site-format.v2.json"
        site_path.write_text(json.dumps(site, indent=2) + "\n", encoding="utf-8")
        before = site_path.read_bytes()
        signals_path = self.root / "signals.json"
        signals_path.write_text(json.dumps({
            "TEST-EXAM-q000": {"tier1_agreement": 1.0, "tier2_margin": 1.0,
                               "fidelity_gate": "pass", "source": "text_layer", "dedupe": "ok"},
        }), encoding="utf-8")
        config_path = make_config(self.root)
        result = SC.score_index(index_path, None, None, signals_path, None, None, config_path, site_path)
        self.assertEqual(result["scored"], 2)
        self.assertEqual(site_path.read_bytes(), before)

    def test_hard_check_refuses_when_index_is_the_site_file(self):
        # The index path and the site file path point to the SAME file.
        index_path = self.write_index(make_index(1))
        config_path = make_config(self.root)
        with self.assertRaises(ValueError):
            SC.score_index(index_path, None, None, None, None, None, config_path, index_path)
        # The index is untouched.
        index = json.loads(index_path.read_text(encoding="utf-8"))
        self.assertNotIn("confidence", index["questions"][0])

    def test_hold_bar_above_zero_holds_low_scores(self):
        index_path = self.write_index(make_index(2))
        signals_path = self.root / "signals.json"
        signals_path.write_text(json.dumps({
            "TEST-EXAM-q000": {"tier1_agreement": 1.0, "tier2_margin": 1.0,
                               "fidelity_gate": "pass", "source": "text_layer", "dedupe": "ok"},
            "TEST-EXAM-q001": {"tier1_agreement": 0.5, "tier2_margin": 0.0,
                               "fidelity_gate": "fail", "source": "ocr", "dedupe": "ok"},
        }), encoding="utf-8")
        config_path = make_config(self.root, hold_bar=80.0)
        result = SC.score_index(index_path, None, None, signals_path, None, None, config_path, None)
        self.assertEqual(result["held_low_confidence"], 1)
        index = json.loads(index_path.read_text(encoding="utf-8"))
        self.assertFalse(index["questions"][0].get("held"))
        self.assertTrue(index["questions"][1].get("held"))
        self.assertEqual(index["questions"][1].get("hold_reason"), "low_confidence")

    def test_hold_bar_zero_holds_nothing(self):
        index_path = self.write_index(make_index(1))
        signals_path = self.root / "signals.json"
        signals_path.write_text(json.dumps({
            "TEST-EXAM-q000": {"tier1_agreement": 0.0, "tier2_margin": 0.0,
                               "fidelity_gate": "fail", "source": "ocr", "dedupe": "held_duplicate"},
        }), encoding="utf-8")
        config_path = make_config(self.root, hold_bar=0.0)
        result = SC.score_index(index_path, None, None, signals_path, None, None, config_path, None)
        self.assertEqual(result["held_low_confidence"], 0)
        index = json.loads(index_path.read_text(encoding="utf-8"))
        self.assertFalse(index["questions"][0].get("held"))

    def test_config_weights_are_loaded(self):
        # A custom weight set changes the score. With agreement weight
        # 100 and every other weight 0, a perfect agreement scores 100
        # and a 0.5 agreement scores 50, whatever the other inputs are.
        index_path = self.write_index(make_index(1))
        signals_path = self.root / "signals.json"
        signals_path.write_text(json.dumps({
            "TEST-EXAM-q000": {"tier1_agreement": 0.5, "tier2_margin": 1.0,
                               "model_confidence": 100.0, "fidelity_gate": "pass",
                               "source": "text_layer", "dedupe": "ok"},
        }), encoding="utf-8")
        config_path = make_config(self.root, weights={
            "agreement": 100, "margin": 0, "model_confidence": 0,
            "fidelity_gate": 0, "source": 0, "dedupe": 0,
        })
        SC.score_index(index_path, None, None, signals_path, None, None, config_path, None)
        index = json.loads(index_path.read_text(encoding="utf-8"))
        self.assertEqual(index["questions"][0]["confidence"]["score"], 50.0)

    def test_defaults_apply_when_the_config_section_is_missing(self):
        index_path = self.write_index(make_index(1))
        signals_path = self.root / "signals.json"
        signals_path.write_text(json.dumps({
            "TEST-EXAM-q000": {"tier1_agreement": 0.9, "tier2_margin": 0.5,
                               "model_confidence": 80.0, "fidelity_gate": "pass",
                               "source": "ocr", "dedupe": "ok"},
        }), encoding="utf-8")
        config_path = make_config(self.root, include_confidence=False)
        SC.score_index(index_path, None, None, signals_path, None, None, config_path, None)
        index = json.loads(index_path.read_text(encoding="utf-8"))
        # The default weights give the same 81.0 as the default config.
        self.assertEqual(index["questions"][0]["confidence"]["score"], 81.0)

    def test_ensemble_report_joins_through_items_dir(self):
        index_path = self.write_index(make_index(1))
        items_dir = self.root / "items"
        items_dir.mkdir()
        (items_dir / "TEST-EXAM-q000.json").write_text(json.dumps({
            "question_id": "TEST-EXAM-q000", "image_sha256": "abc123",
        }), encoding="utf-8")
        ensemble_path = self.root / "ensemble-report.json"
        ensemble_path.write_text(json.dumps({"results": [{
            "image": "page-1.png", "image_sha256": "abc123",
            "tier1_agreement": 0.99, "tier2_margin": 1.0, "model_confidence": 95.0,
        }]}), encoding="utf-8")
        config_path = make_config(self.root)
        result = SC.score_index(index_path, ensemble_path, items_dir, None, None, None, config_path, None)
        self.assertEqual(result["scored"], 1)
        index = json.loads(index_path.read_text(encoding="utf-8"))
        conf = index["questions"][0]["confidence"]
        self.assertEqual(conf["inputs"]["tier1_agreement"], 0.99)
        self.assertEqual(conf["inputs"]["source"], "ocr")


if __name__ == "__main__":
    unittest.main()
