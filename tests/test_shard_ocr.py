#!/usr/bin/env python3
"""Shard OCR job and merge tests (FULL-PLAN section 12, step 8, skill 0.2.32).

Covers: the time guard holds unread images with ocr_time_budget
and still writes outputs; a missing shard fails the merge; a
duplicate question id fails the merge; a clean merge equals the
single-job output on a small fixture.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import merge_ocr_shards as MOS
import ocr_ensemble as OE
import run_ocr_shard as ROS

TEXT = "What is the capital of France? Paris is the capital city."


class SlowAdapter(OE.ModelAdapter):
    """A fake adapter that takes a fixed time per read, so the time
    guard can be tested without real models."""

    def __init__(self, name, delay=0.0):
        self.name = name
        self.version = "1"
        self._delay = delay

    def read(self, image_path: Path) -> OE.ModelResult:
        import time
        if self._delay:
            time.sleep(self._delay)
        return OE.ModelResult(text=TEXT, confidence=95.0)


class MixedAdapter(OE.ModelAdapter):
    """Fast for cache-hit images, slow for the rest. The fast reads
    have near-zero model time, so a guard built on model timings
    would say the budget is fine while the slow reads eat it."""

    def __init__(self, name, fast_names, delay=0.5):
        self.name = name
        self.version = "1"
        self._fast = set(fast_names)
        self._delay = delay

    def read(self, image_path: Path) -> OE.ModelResult:
        import time
        if image_path.name not in self._fast and self._delay:
            time.sleep(self._delay)
        return OE.ModelResult(text=TEXT, confidence=95.0)


def make_shards_file(root: Path, n_shards: int = 2) -> Path:
    shards = {
        "exam_code": "TEST-EXAM",
        "max_images_per_shard": 2,
        "total_questions": 4,
        "total_images": 4,
        "shard_count": n_shards,
        "shards": [
            {
                "shard_index": 0,
                "question_ids": ["q001", "q002"],
                "page_start": 100,
                "page_end": 101,
                "image_count": 2,
                "images": [
                    {"file": "p-100_1.jpg", "sha256": "aa01", "page": 100},
                    {"file": "p-101_1.jpg", "sha256": "aa02", "page": 101},
                ],
            },
            {
                "shard_index": 1,
                "question_ids": ["q003", "q004"],
                "page_start": 102,
                "page_end": 103,
                "image_count": 2,
                "images": [
                    {"file": "p-102_1.jpg", "sha256": "aa03", "page": 102},
                    {"file": "p-103_1.jpg", "sha256": "aa04", "page": 103},
                ],
            },
        ][:n_shards],
    }
    path = root / "shards.json"
    path.write_text(json.dumps(shards, indent=2) + "\n", encoding="utf-8")
    return path


def make_images_dir(root: Path) -> Path:
    images_dir = root / "images"
    images_dir.mkdir()
    for name in ("p-100_1.jpg", "p-101_1.jpg", "p-102_1.jpg", "p-103_1.jpg"):
        (images_dir / name).write_bytes(b"\x89PNG fake image")
    return images_dir


class ShardJobTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.images_dir = make_images_dir(self.root)

    def tearDown(self):
        self.tmp.cleanup()

    def test_time_guard_holds_unread_images_and_still_writes_outputs(self):
        shards_path = make_shards_file(self.root)
        out_dir = self.root / "out"
        # Each read takes 0.3 s; the budget is 0.01 minutes (0.6 s),
        # so only the first image is read and the second is held.
        adapters = {name: SlowAdapter(name, delay=0.3) for name in
                    ("paddleocr", "doctr", "rapidocr", "tesseract", "smoldocling")}
        result = ROS.run_shard(shards_path, 0, self.images_dir, out_dir,
                               time_budget_minutes=0.01, adapters=adapters)
        self.assertTrue(result["time_budget_hit"])
        self.assertEqual(result["held_time_budget"], 1)
        self.assertEqual(result["read"], 1)
        shard_dir = out_dir / "shard-0"
        self.assertTrue((shard_dir / "ensemble.json").is_file())
        self.assertTrue((shard_dir / "timing.json").is_file())
        report = json.loads((shard_dir / "ensemble.json").read_text(encoding="utf-8"))
        self.assertEqual(report["images"], 2)
        self.assertEqual(report["held"], 1)
        held = [r for r in report["results"] if r["held"]]
        self.assertEqual(len(held), 1)
        self.assertEqual(held[0]["hold_reason"], "ocr_time_budget")
        self.assertEqual(held[0]["text"], "")

    def test_time_guard_wall_time_fast_cache_then_slow_reads(self):
        # Item 5: fast cache hits then slow reads. The guard is on
        # wall time, not model timings, so the near-zero cache hits
        # do not hide the slow reads. The run must stop before the
        # budget and hold the rest with ocr_time_budget.
        n_images = 13
        names = ["p-%03d_1.jpg" % i for i in range(100, 100 + n_images)]
        fast_names = set(names[:3])
        images_dir = self.root / "images13"
        images_dir.mkdir()
        for name in names:
            (images_dir / name).write_bytes(b"\x89PNG fake image")
        shards = {
            "exam_code": "TEST-EXAM",
            "shard_count": 1,
            "shards": [{
                "shard_index": 0,
                "question_ids": ["q%03d" % i for i in range(1, n_images + 1)],
                "page_start": 100,
                "page_end": 100 + n_images - 1,
                "image_count": n_images,
                "images": [{"file": n, "sha256": "s%02d" % i, "page": 100 + i}
                           for i, n in enumerate(names)],
            }],
        }
        shards_path = self.root / "shards13.json"
        shards_path.write_text(json.dumps(shards, indent=2) + "\n", encoding="utf-8")
        out_dir = self.root / "out13"
        # Each slow read costs 0.6 s per Tier 1 adapter, so 1.2 s
        # per image. Budget 0.25 minutes (15 s). After 3 fast reads
        # and 5 slow reads the wall time is about 6 s, remaining
        # about 9 s, under the 10 s estimate plus safety, so the
        # guard stops and holds the last 5 images.
        adapters = {name: MixedAdapter(name, fast_names, delay=0.6) for name in
                    ("paddleocr", "doctr", "rapidocr", "tesseract", "smoldocling")}
        result = ROS.run_shard(shards_path, 0, images_dir, out_dir,
                               time_budget_minutes=0.25, adapters=adapters)
        self.assertTrue(result["time_budget_hit"])
        self.assertEqual(result["read"], 8)
        self.assertEqual(result["held_time_budget"], 5)
        # Wall time stays well under the 15 s budget.
        self.assertLess(result["wall_seconds"], 15.0)
        report = json.loads((out_dir / "shard-0" / "ensemble.json").read_text(encoding="utf-8"))
        held = [r for r in report["results"] if r["held"]]
        self.assertEqual(len(held), 5)
        self.assertTrue(all(r["hold_reason"] == "ocr_time_budget" for r in held))

    def test_shard_job_without_time_pressure_reads_all(self):
        shards_path = make_shards_file(self.root)
        out_dir = self.root / "out"
        adapters = {name: SlowAdapter(name) for name in
                    ("paddleocr", "doctr", "rapidocr", "tesseract", "smoldocling")}
        result = ROS.run_shard(shards_path, 0, self.images_dir, out_dir,
                               time_budget_minutes=80, adapters=adapters)
        self.assertFalse(result["time_budget_hit"])
        self.assertEqual(result["read"], 2)
        self.assertEqual(result["held"], 0)

    def test_shard_index_out_of_range_is_an_error(self):
        shards_path = make_shards_file(self.root)
        out_dir = self.root / "out"
        adapters = {name: SlowAdapter(name) for name in
                    ("paddleocr", "doctr", "rapidocr", "tesseract", "smoldocling")}
        with self.assertRaises(ValueError):
            ROS.run_shard(shards_path, 5, self.images_dir, out_dir,
                          time_budget_minutes=80, adapters=adapters)


class MergeTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.images_dir = make_images_dir(self.root)
        self.adapters = {name: SlowAdapter(name) for name in
                         ("paddleocr", "doctr", "rapidocr", "tesseract", "smoldocling")}

    def tearDown(self):
        self.tmp.cleanup()

    def run_both_shards(self, out_dir: Path):
        shards_path = make_shards_file(self.root)
        for index in (0, 1):
            ROS.run_shard(shards_path, index, self.images_dir, out_dir,
                          time_budget_minutes=80, adapters=self.adapters)
        return shards_path

    def test_clean_merge_equals_single_job_output(self):
        out_dir = self.root / "out"
        shards_path = self.run_both_shards(out_dir)
        merged_path = out_dir / "ensemble.json"
        result = MOS.merge_shards(shards_path, out_dir, merged_path)
        self.assertEqual(result["images"], 4)
        self.assertEqual(result["held"], 0)
        self.assertEqual(result["questions"], 4)
        merged = json.loads(merged_path.read_text(encoding="utf-8"))
        # Same shape as the single-job report.
        self.assertIn("results", merged)
        self.assertIn("tier1_agree", merged)
        self.assertEqual(merged["tier1_agree"], 4)
        texts = {r["image"]: r["text"] for r in merged["results"]}
        self.assertEqual(set(texts), {"p-100_1.jpg", "p-101_1.jpg", "p-102_1.jpg", "p-103_1.jpg"})
        self.assertTrue(all(t == TEXT for t in texts.values()))

    def test_missing_shard_fails(self):
        out_dir = self.root / "out"
        shards_path = make_shards_file(self.root)
        # Only run shard 0; shard 1 is missing.
        ROS.run_shard(shards_path, 0, self.images_dir, out_dir,
                      time_budget_minutes=80, adapters=self.adapters)
        with self.assertRaises(ValueError):
            MOS.merge_shards(shards_path, out_dir, out_dir / "ensemble.json")

    def test_duplicate_question_id_fails(self):
        out_dir = self.root / "out"
        shards_path = make_shards_file(self.root)
        shards = json.loads(shards_path.read_text(encoding="utf-8"))
        shards["shards"][1]["question_ids"] = ["q002", "q004"]
        shards_path.write_text(json.dumps(shards, indent=2) + "\n", encoding="utf-8")
        # Run the shards against the modified shards file (do not
        # overwrite it with make_shards_file again).
        for index in (0, 1):
            ROS.run_shard(shards_path, index, self.images_dir, out_dir,
                          time_budget_minutes=80, adapters=self.adapters)
        with self.assertRaises(ValueError):
            MOS.merge_shards(shards_path, out_dir, out_dir / "ensemble.json")

    def test_missing_image_in_shard_fails(self):
        out_dir = self.root / "out"
        shards_path = self.run_both_shards(out_dir)
        # Remove one image from shard 1's results.
        report_path = out_dir / "shard-1" / "ensemble.json"
        report = json.loads(report_path.read_text(encoding="utf-8"))
        report["results"] = report["results"][:1]
        report_path.write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
        with self.assertRaises(ValueError):
            MOS.merge_shards(shards_path, out_dir, out_dir / "ensemble.json")


if __name__ == "__main__":
    unittest.main()
