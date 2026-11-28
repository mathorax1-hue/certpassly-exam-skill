#!/usr/bin/env python3
"""Page range split tests (FULL-PLAN section 12, step 8, skill 0.2.32).

Covers: no question split across shards, deterministic output,
the shard size rule, a 1054-image fake giving 5 shards, and a
single question over the max getting its own shard with a warning.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import split_page_ranges as SPR


def make_split(n_questions: int, images_per_question: int = 2, pages_per_question: int = 2) -> dict:
    split = {}
    page = 100
    for i in range(n_questions):
        key = "q%03d" % (i + 1)
        pages = list(range(page, page + pages_per_question))
        page += pages_per_question
        split[key] = {
            "question_key": key,
            "source_number": i + 1,
            "pages": pages,
            "stem": "",
            "options": {},
            "question_images": ["p-%d_1.jpg" % pages[0]] * (images_per_question // 2 + 1),
            "answer_images": ["p-%d_2.jpg" % pages[-1]] * (images_per_question // 2),
        }
    return split


class SplitTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def write_split(self, split: dict) -> Path:
        path = self.root / "split.json"
        path.write_text(json.dumps(split, indent=2) + "\n", encoding="utf-8")
        return path

    def test_no_question_split_across_shards(self):
        split_path = self.write_split(make_split(20, images_per_question=2))
        result = SPR.split_ranges(split_path, None, 10, "TEST-EXAM")
        all_q = []
        for shard in result["shards"]:
            all_q.extend(shard["question_ids"])
        self.assertEqual(len(all_q), 20)
        self.assertEqual(len(set(all_q)), 20)
        # Shard page ranges are contiguous and in order.
        starts = [s["page_start"] for s in result["shards"]]
        self.assertEqual(starts, sorted(starts))

    def test_deterministic(self):
        split_path = self.write_split(make_split(30, images_per_question=3))
        first = SPR.split_ranges(split_path, None, 15, "TEST-EXAM")
        second = SPR.split_ranges(split_path, None, 15, "TEST-EXAM")
        self.assertEqual(first, second)

    def test_shard_size_rule(self):
        split_path = self.write_split(make_split(20, images_per_question=2))
        result = SPR.split_ranges(split_path, None, 10, "TEST-EXAM")
        for shard in result["shards"]:
            self.assertLessEqual(shard["image_count"], 10)
        self.assertEqual(result["total_questions"], 20)

    def test_1054_images_give_5_shards(self):
        # AZ-900 scale: 222 questions, 1054 src images, max 250.
        # Build a fake media dir with 1054 images across the pages.
        media = self.root / "media"
        media.mkdir()
        split = {}
        page = 288
        image_count = 0
        for i in range(222):
            key = "q%03d" % (i + 1)
            pages = [page, page + 1]
            page += 2
            split[key] = {
                "question_key": key,
                "source_number": i + 1,
                "pages": pages,
                "stem": "",
                "options": {},
                "question_images": [],
                "answer_images": [],
            }
        # 1054 images: 3 on even pages, 2 on odd pages, across the pages.
        pages = sorted({p for q in split.values() for p in q["pages"]})
        for idx, p in enumerate(pages):
            count = 3 if idx % 2 == 0 else 2
            for j in range(1, count + 1):
                (media / ("p-%d_%d.jpg" % (p, j))).write_bytes(b"fake")
                image_count += 1
                if image_count >= 1054:
                    break
            if image_count >= 1054:
                break
        self.assertEqual(image_count, 1054)
        split_path = self.write_split(split)
        result = SPR.split_ranges(split_path, media, 250, "AZ-900")
        self.assertEqual(result["shard_count"], 5)
        self.assertEqual(result["total_images"], 1054)
        self.assertEqual(result["total_questions"], 222)
        for shard in result["shards"]:
            self.assertLessEqual(shard["image_count"], 250)
        all_q = []
        for shard in result["shards"]:
            all_q.extend(shard["question_ids"])
        self.assertEqual(len(set(all_q)), 222)

    def test_single_question_over_max_gets_its_own_shard(self):
        split = {
            "q001": {
                "question_key": "q001", "source_number": 1, "pages": [100, 101],
                "stem": "", "options": {},
                "question_images": ["p-100_1.jpg", "p-100_2.jpg", "p-100_3.jpg",
                                    "p-101_1.jpg", "p-101_2.jpg"],
                "answer_images": ["p-101_3.jpg"],
            },
            "q002": {
                "question_key": "q002", "source_number": 2, "pages": [102],
                "stem": "x", "options": {"A": "y"},
                "question_images": ["p-102_1.jpg"],
                "answer_images": [],
            },
        }
        split_path = self.write_split(split)
        result = SPR.split_ranges(split_path, None, 5, "TEST-EXAM")
        self.assertEqual(len(result["warnings"]), 1)
        self.assertIn("q001", result["warnings"][0])
        # q001 is alone in its shard.
        shard0 = result["shards"][0]
        self.assertEqual(shard0["question_ids"], ["q001"])
        shard1 = result["shards"][1]
        self.assertEqual(shard1["question_ids"], ["q002"])

    def test_media_dir_missing_fails_loudly(self):
        # Item 3: --media-dir given but the dir does not exist.
        # Never a silent fallback to the split.json question images.
        split_path = self.write_split(make_split(2))
        missing = self.root / "no-such-media"
        with self.assertRaises(ValueError) as ctx:
            SPR.split_ranges(split_path, missing, 10, "TEST-EXAM")
        self.assertIn("media dir not found", str(ctx.exception))
        # The CLI returns exit 2.
        out = self.root / "shards.json"
        rc = SPR.main(["--split", str(split_path), "--media-dir", str(missing),
                       "--exam", "TEST-EXAM", "--output", str(out)])
        self.assertEqual(rc, 2)
        self.assertFalse(out.is_file())

    def test_media_dir_no_matching_files_fails_loudly(self):
        # Item 3: the dir exists but holds no p-<page>_<n> images.
        media = self.root / "media"
        media.mkdir()
        (media / "notes.txt").write_text("not an image\n", encoding="utf-8")
        (media / "crop-q001.png").write_bytes(b"fake")
        split_path = self.write_split(make_split(2))
        with self.assertRaises(ValueError) as ctx:
            SPR.split_ranges(split_path, media, 10, "TEST-EXAM")
        self.assertIn("no p-<page>_<n> images", str(ctx.exception))

    def test_media_dir_reports_media_file_count(self):
        # Item 3: the split prints and returns the media file count.
        media = self.root / "media"
        media.mkdir()
        for name in ("p-100_1.jpg", "p-100_2.jpg", "p-101_1.jpg"):
            (media / name).write_bytes(b"fake")
        split = {
            "q001": {"question_key": "q001", "source_number": 1, "pages": [100, 101],
                     "stem": "", "options": {}, "question_images": [], "answer_images": []},
        }
        split_path = self.write_split(split)
        result = SPR.split_ranges(split_path, media, 250, "TEST-EXAM")
        self.assertEqual(result["media_files"], 3)
        self.assertEqual(result["image_source"], "media_dir")
        self.assertEqual(result["total_images"], 3)

    def test_no_page_question_then_paged_question(self):
        # Item 4: a question with no pages meets a paged one. The
        # old code raised TypeError in min(None, page).
        media = self.root / "media"
        media.mkdir()
        for name in ("p-100_1.jpg", "p-101_1.jpg"):
            (media / name).write_bytes(b"fake")
        split = {
            "q001": {"question_key": "q001", "source_number": 1, "pages": [],
                     "stem": "", "options": {}, "question_images": [], "answer_images": []},
            "q002": {"question_key": "q002", "source_number": 2, "pages": [100, 101],
                     "stem": "", "options": {}, "question_images": [], "answer_images": []},
        }
        split_path = self.write_split(split)
        result = SPR.split_ranges(split_path, media, 250, "TEST-EXAM")
        self.assertEqual(result["total_questions"], 2)
        self.assertEqual(result["shard_count"], 1)
        shard = result["shards"][0]
        self.assertEqual(shard["question_ids"], ["q001", "q002"])
        self.assertEqual(shard["page_start"], 100)
        self.assertEqual(shard["page_end"], 101)
        self.assertEqual(shard["image_count"], 2)


if __name__ == "__main__":
    unittest.main()
