#!/usr/bin/env python3
"""Spot-check sampling tests (FULL-PLAN section 8 item 8, skill 0.2.30).

Covers: the sample size rule (small and large exams), the same seed
gives the same sample, a different run id gives a different sample,
the error rate above zero expands the sample and marks the exam not
ready, and a zero error rate keeps the exam ready. The 0.2.65 tests
cover the image fix: the sample reads the page and the image from
the run split and media dir, marks image_status not_available when
the media dir is absent, and never calls a sample with nothing
checked ready.
"""
from __future__ import annotations

import hashlib
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import spot_check_sample as SC


def make_index(n: int) -> dict:
    return {"questions": [
        {"id": "q%03d" % i, "page": i + 1, "image_sha256": "sha%03d" % i}
        for i in range(n)
    ]}


class SpotCheckTests(unittest.TestCase):
    def test_sample_size_rule_small_exam(self):
        # 100 exported: 2 percent is 2, so the floor of 20 applies.
        self.assertEqual(SC.sample_size(100), 20)
        self.assertEqual(SC.sample_size(500), 20)
        self.assertEqual(SC.sample_size(1000), 20)

    def test_sample_size_rule_large_exam(self):
        # 2000 exported: 2 percent is 40.
        self.assertEqual(SC.sample_size(2000), 40)
        # 1500 exported: 2 percent is 30.
        self.assertEqual(SC.sample_size(1500), 30)
        # 1050 exported: 2 percent is 21.
        self.assertEqual(SC.sample_size(1050), 21)

    def test_same_seed_gives_same_sample(self):
        index = make_index(200)
        first = SC.sample(index, "SAA-C03", "46168518690")
        second = SC.sample(index, "SAA-C03", "46168518690")
        self.assertEqual([i["id"] for i in first["items"]], [i["id"] for i in second["items"]])
        self.assertEqual(first["seed"], second["seed"])
        self.assertEqual(first["sample_size"], 20)

    def test_different_run_id_gives_different_sample(self):
        index = make_index(200)
        first = SC.sample(index, "SAA-C03", "46168518690")
        second = SC.sample(index, "SAA-C03", "46168518691")
        self.assertNotEqual([i["id"] for i in first["items"]], [i["id"] for i in second["items"]])

    def test_sample_items_carry_empty_results(self):
        index = make_index(50)
        result = SC.sample(index, "AZ-900", "run-1")
        self.assertEqual(result["exported"], 50)
        for item in result["items"]:
            self.assertIn("id", item)
            self.assertIn("page", item)
            self.assertIn("image_sha256", item)
            self.assertEqual(item["result"], {"key_ok": None, "answer_area_ok": None, "words_ok": None, "note": ""})

    def test_zero_errors_keeps_exam_ready(self):
        check = SC.sample(make_index(50), "AZ-900", "run-1")
        for item in check["items"]:
            item["result"] = {"key_ok": True, "answer_area_ok": True, "words_ok": True, "note": ""}
        result = SC.score(check)
        self.assertEqual(result["errors"], 0)
        self.assertEqual(result["error_rate"], 0.0)
        self.assertTrue(result["ready"])

    def test_error_rate_above_zero_marks_not_ready(self):
        check = SC.sample(make_index(50), "AZ-900", "run-1")
        for item in check["items"]:
            item["result"] = {"key_ok": True, "answer_area_ok": True, "words_ok": True, "note": ""}
        check["items"][0]["result"]["key_ok"] = False
        check["items"][3]["result"]["words_ok"] = False
        result = SC.score(check)
        self.assertEqual(result["errors"], 2)
        self.assertEqual(result["checked"], 20)
        self.assertEqual(result["error_rate"], 0.1)
        self.assertFalse(result["ready"])
        self.assertEqual(result["error_ids"], [check["items"][0]["id"], check["items"][3]["id"]])

    def test_unfilled_items_do_not_count(self):
        check = SC.sample(make_index(50), "AZ-900", "run-1")
        # Only one item filled, and it is wrong.
        check["items"][0]["result"] = {"key_ok": False, "answer_area_ok": None, "words_ok": None, "note": "key wrong"}
        result = SC.score(check)
        self.assertEqual(result["checked"], 1)
        self.assertEqual(result["errors"], 1)
        self.assertEqual(result["error_rate"], 1.0)

    def test_expanded_sample_is_double_size_new_seed(self):
        index = make_index(500)
        check = SC.sample(index, "SAA-C03", "46168518690")
        check["items"][0]["result"] = {"key_ok": False, "answer_area_ok": True, "words_ok": True, "note": ""}
        expanded = SC.sample(index, "SAA-C03", "46168518690-expanded", size=40)
        self.assertEqual(expanded["sample_size"], 40)
        self.assertNotEqual(expanded["seed"], check["seed"])
        self.assertNotEqual([i["id"] for i in expanded["items"]], [i["id"] for i in check["items"]])


def _make_split(n: int, with_images: bool = False) -> dict:
    split = {}
    for i in range(n):
        item = {"question_key": "q%03d" % i, "pages": [i + 1],
                "stem": "Stem %d" % i, "options": {"a": "A", "b": "B"},
                "answer_raw": "A", "question_images": [],
                "answer_images": []}
        if with_images:
            item["question_images"] = ["p-%d_1.png" % (i + 1)]
        split["q%03d" % i] = item
    return split


def _make_media(folder: Path, split: dict) -> dict:
    """Write one small PNG per split image name; return {name: sha256}."""
    from PIL import Image
    folder.mkdir(parents=True, exist_ok=True)
    shas = {}
    for item in split.values():
        for name in item.get("question_images") or []:
            path = folder / name
            Image.new("RGB", (100, 50), color=(200, 200, 200)).save(path, "PNG")
            shas[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return shas


class SpotCheckImageTests(unittest.TestCase):
    """0.2.65: the sample reads page images from the run media dir."""

    def test_sample_fills_page_and_image_from_split_and_media(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "media" / "src"
            split = _make_split(50, with_images=True)
            shas = _make_media(media, split)
            index = {"questions": [{"id": "q%03d" % i} for i in range(50)]}
            result = SC.sample(index, "SYN-100", "run-1", split=split,
                               media_dir=media)
            self.assertEqual(result["sample_size"], 20)
            for item in result["items"]:
                bare = item["id"]
                num = int(bare[1:])
                self.assertEqual(item["page"], num + 1)
                self.assertEqual(item["image_status"], "available")
                self.assertEqual(item["image_files"],
                                 ["p-%d_1.png" % (num + 1)])
                self.assertEqual(item["image_sha256"],
                                 shas["p-%d_1.png" % (num + 1)])
                self.assertEqual(item["result"],
                                 {"key_ok": None, "answer_area_ok": None,
                                  "words_ok": None, "note": ""})

    def test_sample_without_media_marks_image_not_available(self):
        index = {"questions": [{"id": "q%03d" % i} for i in range(50)]}
        split = _make_split(50, with_images=True)
        result = SC.sample(index, "SYN-100", "run-1", split=split,
                           media_dir=None)
        for item in result["items"]:
            num = int(item["id"][1:])
            self.assertEqual(item["page"], num + 1)
            self.assertEqual(item["image_status"], "not_available")
            self.assertEqual(item["image_files"], [])
            self.assertEqual(item["image_sha256"], "")

    def test_sample_without_media_dir_path_marks_not_available(self):
        index = {"questions": [{"id": "q%03d" % i} for i in range(50)]}
        split = _make_split(50, with_images=True)
        result = SC.sample(index, "SYN-100", "run-1", split=split,
                           media_dir=Path("/nonexistent/media/src"))
        for item in result["items"]:
            self.assertEqual(item["image_status"], "not_available")

    def test_sample_ids_unchanged_by_split_and_media(self):
        index = {"questions": [{"id": "q%03d" % i} for i in range(50)]}
        split = _make_split(50, with_images=True)
        plain = SC.sample(index, "SYN-100", "run-1")
        enriched = SC.sample(index, "SYN-100", "run-1", split=split,
                             media_dir=None)
        self.assertEqual([i["id"] for i in plain["items"]],
                         [i["id"] for i in enriched["items"]])

    def test_resolve_attaches_page_and_image_without_touching_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "media" / "src"
            split = _make_split(50, with_images=True)
            shas = _make_media(media, split)
            index = {"questions": [{"id": "q%03d" % i} for i in range(50)]}
            check = SC.sample(index, "SYN-100", "run-1")
            filled = {"key_ok": True, "answer_area_ok": True,
                      "words_ok": True, "note": "checked against page"}
            check["items"][0]["result"] = dict(filled)
            resolved = SC.resolve(check, split, media_dir=media)
            self.assertEqual(resolved["items"][0]["result"], filled)
            first = resolved["items"][0]
            num = int(first["id"][1:])
            self.assertEqual(first["page"], num + 1)
            self.assertEqual(first["image_status"], "available")
            self.assertEqual(first["image_sha256"],
                             shas["p-%d_1.png" % (num + 1)])
            # The input dict is not mutated.
            self.assertEqual(check["items"][0].get("image_status"),
                             "not_available")
            self.assertEqual(check["items"][0]["page"], "")

    def test_score_nothing_checked_is_not_ready(self):
        check = SC.sample(make_index(50), "AZ-900", "run-1")
        result = SC.score(check)
        self.assertEqual(result["checked"], 0)
        self.assertEqual(result["unfilled"], 20)
        self.assertEqual(result["errors"], 0)
        self.assertEqual(result["error_rate"], 0.0)
        self.assertFalse(result["ready"])
        self.assertFalse(result["fully_checked"])

    def test_score_counts_image_not_available(self):
        index = {"questions": [{"id": "q%03d" % i} for i in range(50)]}
        split = _make_split(50, with_images=True)
        check = SC.sample(index, "SYN-100", "run-1", split=split,
                          media_dir=None)
        result = SC.score(check)
        self.assertEqual(result["image_not_available"], 20)
        self.assertEqual(result["unfilled"], 20)
        self.assertFalse(result["ready"])

    def test_score_partial_fill_with_no_errors_is_ready_but_not_full(self):
        check = SC.sample(make_index(50), "AZ-900", "run-1")
        check["items"][0]["result"] = {"key_ok": True, "answer_area_ok": True,
                                       "words_ok": True, "note": ""}
        result = SC.score(check)
        self.assertEqual(result["checked"], 1)
        self.assertEqual(result["errors"], 0)
        self.assertTrue(result["ready"])
        self.assertFalse(result["fully_checked"])
        self.assertEqual(result["unfilled"], 19)


class SpotCheckStrictTests(unittest.TestCase):
    """ORDER-020 W2: strict mode fails loudly instead of not_available.

    The runner has the images (media/src crops, split.json), so when
    the run passes a media dir, a split-named image that is not in
    it is a builder fault, not a state to record. A text question
    names no image, so strict mode never fails on it. Without
    --strict the old behaviour stays: not_available, exit 0.
    """

    def test_strict_sample_with_named_image_present_is_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "media" / "src"
            split = _make_split(50, with_images=True)
            _make_media(media, split)
            index = {"questions": [{"id": "q%03d" % i} for i in range(50)]}
            result = SC.sample(index, "SYN-100", "run-1", split=split,
                               media_dir=media, strict=True)
            for item in result["items"]:
                self.assertEqual(item["image_status"], "available")
                self.assertTrue(item["image_files"])

    def test_strict_sample_with_named_image_missing_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "media" / "src"
            media.mkdir(parents=True)
            split = _make_split(50, with_images=True)
            index = {"questions": [{"id": "q%03d" % i} for i in range(50)]}
            with self.assertRaises(SC.StrictResolveError) as caught:
                SC.sample(index, "SYN-100", "run-1", split=split,
                          media_dir=media, strict=True)
            message = str(caught.exception)
            self.assertIn("q0", message)
            self.assertIn("p-", message)
            self.assertIn(str(media), message)

    def test_strict_sample_with_missing_media_dir_raises(self):
        index = {"questions": [{"id": "q%03d" % i} for i in range(50)]}
        split = _make_split(50, with_images=True)
        with self.assertRaises(SC.StrictResolveError) as caught:
            SC.sample(index, "SYN-100", "run-1", split=split,
                      media_dir=Path("/nonexistent/media/src"), strict=True)
        self.assertIn("/nonexistent/media/src", str(caught.exception))

    def test_strict_sample_without_media_dir_raises(self):
        index = {"questions": [{"id": "q%03d" % i} for i in range(50)]}
        split = _make_split(50, with_images=True)
        with self.assertRaises(SC.StrictResolveError):
            SC.sample(index, "SYN-100", "run-1", split=split,
                      media_dir=None, strict=True)

    def test_strict_sample_text_question_stays_not_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "media" / "src"
            media.mkdir(parents=True)
            split = _make_split(50, with_images=False)
            index = {"questions": [{"id": "q%03d" % i} for i in range(50)]}
            result = SC.sample(index, "SYN-100", "run-1", split=split,
                               media_dir=media, strict=True)
            for item in result["items"]:
                self.assertEqual(item["image_status"], "not_available")
                self.assertEqual(item["image_files"], [])

    def test_strict_resolve_missing_image_raises(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "media" / "src"
            media.mkdir(parents=True)
            split = _make_split(50, with_images=True)
            check = SC.sample(make_index(50), "SYN-100", "run-1")
            with self.assertRaises(SC.StrictResolveError):
                SC.resolve(check, split, media_dir=media, strict=True)


class SpotCheckRunnerLikeTests(unittest.TestCase):
    """ORDER-020 W2: the spot-check runs from a runner-like tree.

    The script alone, copied into a temp dir with no vendor/ and no
    local cache, runs against a minimal fake run dir (index +
    split + media/src) and resolves the items to the images.
    """

    def _run_dir(self, base: Path, with_images: bool, write_media: bool):
        script_dir = base / "bin"
        script_dir.mkdir(parents=True)
        shutil.copy2(Path(__file__).resolve().parents[1] / "scripts"
                     / "spot_check_sample.py",
                     script_dir / "spot_check_sample.py")
        run = base / "run"
        media = run / "media" / "src"
        media.mkdir(parents=True, exist_ok=True)
        split = _make_split(50, with_images=with_images)
        if write_media:
            _make_media(media, split)
        (run / "extracted").mkdir(parents=True, exist_ok=True)
        (run / "extracted" / "split.json").write_text(
            json.dumps(split), encoding="utf-8")
        index = {"questions": [{"id": "q%03d" % i} for i in range(50)]}
        (run / "questions-index.json").write_text(
            json.dumps(index), encoding="utf-8")
        return script_dir / "spot_check_sample.py", run, media

    def test_runner_like_cli_strict_sample_resolves_images(self):
        with tempfile.TemporaryDirectory() as tmp:
            script, run, media = self._run_dir(
                Path(tmp), with_images=True, write_media=True)
            out = Path(tmp) / "spot-check.json"
            result = subprocess.run(
                [sys.executable, str(script), "sample", "--exam", "SYN-100",
                 "--run-id", "run-1", "--index",
                 str(run / "questions-index.json"), "--split",
                 str(run / "extracted" / "split.json"), "--media-dir",
                 str(media), "--strict", "--output", str(out)],
                capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stderr)
            check = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(check["sample_size"], 20)
            for item in check["items"]:
                self.assertEqual(item["image_status"], "available")
                self.assertTrue(item["image_files"])
                self.assertNotEqual(item["page"], "")

    def test_runner_like_cli_strict_sample_missing_image_exits_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            script, run, media = self._run_dir(
                Path(tmp), with_images=True, write_media=False)
            out = Path(tmp) / "spot-check.json"
            result = subprocess.run(
                [sys.executable, str(script), "sample", "--exam", "SYN-100",
                 "--run-id", "run-1", "--index",
                 str(run / "questions-index.json"), "--split",
                 str(run / "extracted" / "split.json"), "--media-dir",
                 str(media), "--strict", "--output", str(out)],
                capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 2)
            self.assertIn("ERROR", result.stderr)
            self.assertIn("q0", result.stderr)
            self.assertFalse(out.exists())


if __name__ == "__main__":
    unittest.main()
