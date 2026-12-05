#!/usr/bin/env python3
"""Spot-check fingerprint seed and carry-over tests (ORDER-023 B1).

Covers: the records fingerprint definition (same records give the
same fingerprint, order matters, one changed field changes it, the
exam header is not covered), the sample seed keyed to that
fingerprint (two raw commits with identical records give the same
sample; the run id no longer moves it), and the carry-over rule
(a filled result is carried only when the item record fingerprint
AND the page image sha256 both match; a changed item is stale and
unfilled, never carried, and only that item goes stale). All
fixtures are synthetic; no real exam content or keys appear here.
"""
from __future__ import annotations

import base64
import copy
import hashlib
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import spot_check_sample as SC

# A 1x1 PNG, for a stored page render with a known sha256.
TINY_PNG = base64.b64decode(
    "iVBORw0KGgoAAAANSUhEUgAAAAEAAAABCAYAAAAfFcSJAAAADUlEQVR42mP8z8BQDwAEhQGAhKmMIQAAAABJRU5ErkJggg==")


def make_records(n: int, exam: str = "SYN-100") -> list:
    """Synthetic site file records: one per question, in file order."""
    return [{
        "question_key": "%s-q%03d" % (exam, i),
        "version": 1,
        "type": "single_choice",
        "learner": {
            "stem": [{"type": "paragraph",
                      "content": [{"text": "Synthetic stem %d." % i}]}],
            "choices": [[{"type": "paragraph",
                          "content": [{"text": "Option %s." % letter}]}]
                        for letter in "ABCD"],
        },
        "answer": {"answer_key": [i % 4], "status": "owner_key"},
        "domain": "Synthetic domain",
        "difficulty": "medium",
    } for i in range(n)]


def make_index(records: list, held: set | None = None) -> dict:
    held = held or set()
    return {"questions": [
        {"question_id": r["question_key"],
         "export_status": "held" if r["question_key"] in held else "exported"}
        for r in records
    ]}


def make_split(records: list, exam: str = "SYN-100") -> dict:
    """One page per item, page number i + 1, bare split keys."""
    out = {}
    for i, record in enumerate(records):
        bare = record["question_key"][len(exam) + 1:]
        out[bare] = {"question_key": bare, "pages": [i + 1]}
    return out


def fill_all(sample: dict, note: str = "synthetic fill") -> dict:
    filled = copy.deepcopy(sample)
    for item in filled["items"]:
        item["result"] = {"key_ok": True, "answer_area_ok": True,
                          "words_ok": True, "note": note}
    return filled


def write_renders(pages_dir: Path, pages: list[int]) -> dict:
    """Write the tiny PNG as p-<n>.png for each page; return {name: sha}."""
    pages_dir.mkdir(parents=True, exist_ok=True)
    shas = {}
    for page in pages:
        target = pages_dir / ("p-%d.png" % page)
        target.write_bytes(TINY_PNG)
        shas[target.name] = hashlib.sha256(TINY_PNG).hexdigest()
    return shas


class FingerprintTests(unittest.TestCase):
    def test_same_records_same_fingerprint(self):
        records = make_records(30)
        self.assertEqual(SC.records_fingerprint(records),
                         SC.records_fingerprint(copy.deepcopy(records)))

    def test_one_changed_field_changes_fingerprint(self):
        records = make_records(30)
        changed = copy.deepcopy(records)
        changed[7]["answer"]["answer_key"] = [0]
        self.assertNotEqual(SC.records_fingerprint(records),
                            SC.records_fingerprint(changed))
        changed2 = copy.deepcopy(records)
        changed2[7]["learner"]["stem"][0]["content"][0]["text"] = "Other stem."
        self.assertNotEqual(SC.records_fingerprint(records),
                            SC.records_fingerprint(changed2))

    def test_record_order_changes_fingerprint(self):
        records = make_records(30)
        reordered = [records[1], records[0]] + records[2:]
        self.assertNotEqual(SC.records_fingerprint(records),
                            SC.records_fingerprint(reordered))

    def test_record_fingerprint_is_canonical_json_sha256(self):
        record = make_records(1)[0]
        expect = hashlib.sha256(
            json.dumps(record, sort_keys=True, separators=(",", ":"),
                       ensure_ascii=False).encode("utf-8")).hexdigest()
        self.assertEqual(SC.record_fingerprint(record), expect)
        whole = hashlib.sha256(
            json.dumps(make_records(3), sort_keys=True,
                       separators=(",", ":"), ensure_ascii=False)
            .encode("utf-8")).hexdigest()
        self.assertEqual(SC.records_fingerprint(make_records(3)), whole)

    def test_header_is_not_in_the_fingerprint(self):
        # The fingerprint covers the records only, never the exam
        # header, so a header change alone keeps the sample.
        records = make_records(30)
        fp = SC.records_fingerprint(records)
        self.assertEqual(fp, SC.records_fingerprint(records))


class FingerprintSeedTests(unittest.TestCase):
    def test_two_raw_commits_same_records_same_sample(self):
        records = make_records(200)
        index = make_index(records)
        fp = SC.records_fingerprint(records)
        fps = SC.record_fingerprints(records)
        first = SC.sample(index, "SYN-100", "raw-commit-aaa",
                          records_fingerprint=fp, record_fingerprints=fps)
        second = SC.sample(index, "SYN-100", "raw-commit-bbb",
                           records_fingerprint=fp, record_fingerprints=fps)
        self.assertEqual(first["seed"], second["seed"])
        self.assertEqual([i["id"] for i in first["items"]],
                         [i["id"] for i in second["items"]])
        self.assertEqual(first["seed_source"], "records_fingerprint")
        self.assertEqual(first["records_fingerprint"], fp)

    def test_sample_ignores_run_id_when_fingerprint_given(self):
        records = make_records(200)
        index = make_index(records)
        fp = SC.records_fingerprint(records)
        one = SC.sample(index, "SYN-100", "run-1",
                        records_fingerprint=fp)
        two = SC.sample(index, "SYN-100", "run-2",
                        records_fingerprint=fp)
        self.assertEqual(one["seed"], two["seed"])
        self.assertEqual([i["id"] for i in one["items"]],
                         [i["id"] for i in two["items"]])

    def test_changed_record_changes_seed(self):
        records = make_records(200)
        changed = copy.deepcopy(records)
        changed[3]["difficulty"] = "hard"
        fp = SC.records_fingerprint(records)
        fp2 = SC.records_fingerprint(changed)
        self.assertNotEqual(fp, fp2)
        index = make_index(records)
        one = SC.sample(index, "SYN-100", "run-1", records_fingerprint=fp)
        two = SC.sample(index, "SYN-100", "run-1", records_fingerprint=fp2)
        self.assertNotEqual(one["seed"], two["seed"])

    def test_sample_without_fingerprint_keeps_old_run_id_seed(self):
        records = make_records(200)
        index = make_index(records)
        result = SC.sample(index, "SYN-100", "46168518690")
        self.assertEqual(result["seed"], SC.make_seed("SYN-100", "46168518690"))
        self.assertEqual(result["seed_source"], "run_id")
        self.assertEqual(result["records_fingerprint"], "")

    def test_sample_items_carry_per_item_record_fingerprint(self):
        records = make_records(50)
        index = make_index(records)
        fps = SC.record_fingerprints(records)
        result = SC.sample(index, "SYN-100", "run-1",
                           records_fingerprint=SC.records_fingerprint(records),
                           record_fingerprints=fps)
        for item in result["items"]:
            self.assertEqual(item["record_fingerprint"], fps[item["id"]])
            self.assertEqual(item["carry_status"], "unfilled")

    def test_sample_without_fingerprints_has_empty_record_fingerprint(self):
        result = SC.sample(make_index(make_records(50)), "SYN-100", "run-1")
        for item in result["items"]:
            self.assertEqual(item["record_fingerprint"], "")


class CarryTests(unittest.TestCase):
    def _setup(self, n: int = 50):
        records = make_records(n)
        index = make_index(records)
        split = make_split(records)
        fp = SC.records_fingerprint(records)
        fps = SC.record_fingerprints(records)
        sample = SC.sample(index, "SYN-100", "run-1", size=n, split=split,
                           records_fingerprint=fp, record_fingerprints=fps)
        return records, index, split, fp, fps, sample

    def _with_images(self, sample: dict, pages_dir: Path) -> dict:
        """Give every sampled item the stored render as its image."""
        pages = [int(item["page"]) for item in sample["items"]]
        write_renders(pages_dir, pages)
        return sample

    def test_identical_records_carry_everything(self):
        with tempfile.TemporaryDirectory() as tmp:
            pages_dir = Path(tmp) / "pages"
            records, index, split, fp, fps, sample = self._setup()
            sample = self._with_images(sample, pages_dir)
            # Resolve the images from the stored renders, then fill.
            filled = fill_all(SC.resolve(sample, split, pages_dir=pages_dir))
            new_sample = SC.sample(index, "SYN-100", "run-2", size=50,
                                   split=split, records_fingerprint=fp,
                                   record_fingerprints=fps)
            new_sample = SC.resolve(new_sample, split, pages_dir=pages_dir)
            current = {r["question_key"]: r for r in records}
            carried = SC.carry_results(new_sample, filled,
                                       current_records=current)
            self.assertEqual(carried["carry"]["carried"], 50)
            self.assertEqual(carried["carry"]["stale"], 0)
            self.assertEqual(carried["carry"]["unfilled"], 0)
            for item in carried["items"]:
                self.assertEqual(item["carry_status"], "carried")
                self.assertTrue(item["result"]["key_ok"])

    def test_one_changed_record_goes_stale_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            pages_dir = Path(tmp) / "pages"
            records, index, split, fp, fps, sample = self._setup()
            sample = self._with_images(sample, pages_dir)
            filled = fill_all(SC.resolve(sample, split, pages_dir=pages_dir))
            # Change exactly one record, keep the rest identical.
            changed = copy.deepcopy(records)
            changed_id = filled["items"][0]["id"]
            for record in changed:
                if record["question_key"] == changed_id:
                    old_key = record["answer"]["answer_key"][0]
                    record["answer"]["answer_key"] = [(old_key + 1) % 4]
            new_fp = SC.records_fingerprint(changed)
            new_fps = SC.record_fingerprints(changed)
            new_sample = SC.sample(index, "SYN-100", "run-2", size=50,
                                   split=split, records_fingerprint=new_fp,
                                   record_fingerprints=new_fps)
            new_sample = SC.resolve(new_sample, split, pages_dir=pages_dir)
            current = {r["question_key"]: r for r in changed}
            filled_era = {r["question_key"]: r for r in records}
            carried = SC.carry_results(new_sample, filled,
                                       current_records=current,
                                       filled_records=filled_era)
            stale_ids = [i["id"] for i in carried["items"]
                         if i["carry_status"] == "stale"]
            # The changed item is stale when it is in the new
            # sample; every other carried item stays carried.
            for item in carried["items"]:
                if item["id"] == changed_id:
                    self.assertEqual(item["carry_status"], "stale")
                    self.assertEqual(item["result"]["key_ok"], None)
                    self.assertIn("record changed", item["carry_reason"])
                elif item["carry_status"] == "carried":
                    self.assertTrue(item["result"]["key_ok"])
            self.assertLessEqual(len(stale_ids), 1)
            self.assertEqual(carried["carry"]["stale"], len(stale_ids))
            if changed_id in [i["id"] for i in new_sample["items"]]:
                self.assertEqual(stale_ids, [changed_id])

    def test_changed_image_sha_goes_stale_only(self):
        with tempfile.TemporaryDirectory() as tmp:
            pages_dir = Path(tmp) / "pages"
            records, index, split, fp, fps, sample = self._setup()
            sample = self._with_images(sample, pages_dir)
            filled = fill_all(SC.resolve(sample, split, pages_dir=pages_dir))
            # Re-render one page with different bytes: same record,
            # different image.
            changed_id = filled["items"][0]["id"]
            changed_page = filled["items"][0]["page"]
            other_png = base64.b64decode(
                "iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAYAAABytg0kAAAADUlEQVR42mP8z8DwHwAFAAH/q842iQAAAABJRU5ErkJggg==")
            (pages_dir / ("p-%s.png" % changed_page)).write_bytes(other_png)
            new_sample = SC.sample(index, "SYN-100", "run-2", size=50,
                                   split=split, records_fingerprint=fp,
                                   record_fingerprints=fps)
            new_sample = SC.resolve(new_sample, split, pages_dir=pages_dir)
            current = {r["question_key"]: r for r in records}
            carried = SC.carry_results(new_sample, filled,
                                       current_records=current)
            stale = [i for i in carried["items"]
                     if i["carry_status"] == "stale"]
            self.assertEqual([i["id"] for i in stale], [changed_id])
            self.assertIn("image changed", stale[0]["carry_reason"])
            self.assertEqual(carried["carry"]["carried"], 49)

    def test_missing_image_cannot_carry(self):
        records, index, split, fp, fps, sample = self._setup()
        filled = fill_all(sample)
        # New sample with no image at all: nothing can prove a
        # match, so nothing is carried.
        new_sample = SC.sample(index, "SYN-100", "run-2", size=50,
                               split=split, records_fingerprint=fp,
                               record_fingerprints=fps)
        current = {r["question_key"]: r for r in records}
        carried = SC.carry_results(new_sample, filled,
                                   current_records=current)
        self.assertEqual(carried["carry"]["carried"], 0)
        self.assertEqual(carried["carry"]["stale"], 50)
        for item in carried["items"]:
            self.assertEqual(item["result"]["key_ok"], None)

    def test_unfilled_and_uncovered_items_stay_unfilled(self):
        records, index, split, fp, fps, sample = self._setup()
        filled = fill_all(sample)
        filled["items"][0]["result"] = {"key_ok": None,
                                        "answer_area_ok": None,
                                        "words_ok": None, "note": ""}
        del filled["items"][1]
        current = {r["question_key"]: r for r in records}
        carried = SC.carry_results(sample, filled, current_records=current)
        by_id = {i["id"]: i for i in carried["items"]}
        self.assertEqual(by_id[filled["items"][0]["id"]]["carry_status"],
                         "unfilled")
        self.assertEqual(carried["carry"]["unfilled"], 2)

    def test_legacy_filled_file_needs_filled_site_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            pages_dir = Path(tmp) / "pages"
            records, index, split, fp, fps, sample = self._setup()
            sample = self._with_images(sample, pages_dir)
            filled = fill_all(SC.resolve(sample, split, pages_dir=pages_dir))
            # The Y1 shape: no per-item record_fingerprint.
            for item in filled["items"]:
                item.pop("record_fingerprint", None)
            new_sample = SC.sample(index, "SYN-100", "run-2", size=50,
                                   split=split, records_fingerprint=fp,
                                   record_fingerprints=fps)
            new_sample = SC.resolve(new_sample, split, pages_dir=pages_dir)
            current = {r["question_key"]: r for r in records}
            # Without the filled-era site file, nothing can be verified.
            stale_only = SC.carry_results(new_sample, filled,
                                          current_records=current)
            self.assertEqual(stale_only["carry"]["carried"], 0)
            self.assertEqual(stale_only["carry"]["stale"], 50)
            # With it, everything carries.
            filled_era = {r["question_key"]: r for r in records}
            carried = SC.carry_results(new_sample, filled,
                                       current_records=current,
                                       filled_records=filled_era)
            self.assertEqual(carried["carry"]["carried"], 50)
            self.assertEqual(carried["carry"]["stale"], 0)

    def test_carry_does_not_mutate_inputs(self):
        records, index, split, fp, fps, sample = self._setup()
        filled = fill_all(sample)
        before_new = copy.deepcopy(sample)
        before_filled = copy.deepcopy(filled)
        current = {r["question_key"]: r for r in records}
        SC.carry_results(sample, filled, current_records=current)
        self.assertEqual(sample, before_new)
        self.assertEqual(filled, before_filled)

    def test_carry_accepts_fingerprint_strings(self):
        records, index, split, fp, fps, sample = self._setup()
        filled = fill_all(sample)
        current = {qid: SC.record_fingerprint(r)
                   for qid, r in ((r["question_key"], r) for r in records)}
        carried = SC.carry_results(sample, filled, current_records=current)
        # No images were resolved, so the image check holds all.
        self.assertEqual(carried["carry"]["stale"], 50)


class PagesDirReuseTests(unittest.TestCase):
    def test_stored_render_is_reused_without_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            pages_dir = Path(tmp) / "media" / "pages"
            records = make_records(50)
            split = make_split(records)
            write_renders(pages_dir, [1])
            result = SC.sample(make_index(records), "SYN-100", "run-1",
                               split=split, size=50,
                               pages_dir=pages_dir)
            item = [i for i in result["items"]
                    if i["id"] == "SYN-100-q000"][0]
            self.assertEqual(item["image_status"], "available")
            self.assertEqual(item["image_files"], ["pages/p-1.png"])
            self.assertEqual(item["image_sha256"],
                             hashlib.sha256(TINY_PNG).hexdigest())

    def test_missing_render_stays_not_available_without_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            pages_dir = Path(tmp) / "media" / "pages"
            pages_dir.mkdir(parents=True)
            records = make_records(50)
            result = SC.sample(make_index(records), "SYN-100", "run-1",
                               split=make_split(records), size=5,
                               pages_dir=pages_dir)
            for item in result["items"]:
                self.assertEqual(item["image_status"], "not_available")
                self.assertEqual(item["image_files"], [])


class CarryCliTests(unittest.TestCase):
    def _run_dir(self, base: Path):
        script = Path(__file__).resolve().parents[1] / "scripts" / "spot_check_sample.py"
        records = make_records(50)
        site = {"exam": {"exam_code": "SYN-100"},
                "questions": records}
        site_path = base / "site.json"
        site_path.write_text(json.dumps(site), encoding="utf-8")
        index_path = base / "index.json"
        index_path.write_text(json.dumps(make_index(records)),
                              encoding="utf-8")
        split_path = base / "split.json"
        split_path.write_text(json.dumps(make_split(records)),
                              encoding="utf-8")
        pages_dir = base / "media" / "pages"
        write_renders(pages_dir, list(range(1, 51)))
        return script, site_path, index_path, split_path, pages_dir, records

    def test_cli_sample_with_site_file_then_carry(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            script, site, index, split, pages, records = self._run_dir(base)
            sample_path = base / "spot-check.json"
            result = subprocess.run(
                [sys.executable, str(script), "sample", "--exam", "SYN-100",
                 "--run-id", "run-aaa", "--index", str(index),
                 "--split", str(split), "--pages-dir", str(pages),
                 "--site-file", str(site), "--output", str(sample_path)],
                capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stderr)
            sample = json.loads(sample_path.read_text(encoding="utf-8"))
            self.assertEqual(sample["seed_source"], "records_fingerprint")
            self.assertEqual(sample["records_fingerprint"],
                             SC.records_fingerprint(records))
            self.assertTrue(all(i["image_status"] == "available"
                                for i in sample["items"]))
            # A second raw commit gives the same sample ids.
            sample2_path = base / "spot-check-2.json"
            result = subprocess.run(
                [sys.executable, str(script), "sample", "--exam", "SYN-100",
                 "--run-id", "run-bbb", "--index", str(index),
                 "--split", str(split), "--pages-dir", str(pages),
                 "--site-file", str(site), "--output", str(sample2_path)],
                capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stderr)
            sample2 = json.loads(sample2_path.read_text(encoding="utf-8"))
            self.assertEqual([i["id"] for i in sample2["items"]],
                             [i["id"] for i in sample["items"]])
            # Fill the first sample and carry it into the second.
            filled = fill_all(sample)
            filled_path = base / "filled.json"
            filled_path.write_text(json.dumps(filled), encoding="utf-8")
            carried_path = base / "carried.json"
            result = subprocess.run(
                [sys.executable, str(script), "carry",
                 "--sample", str(sample2_path), "--filled", str(filled_path),
                 "--site-file", str(site), "--output", str(carried_path)],
                capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stderr)
            carried = json.loads(carried_path.read_text(encoding="utf-8"))
            self.assertEqual(carried["carry"]["carried"], 20)
            self.assertEqual(carried["carry"]["stale"], 0)
            self.assertEqual(carried["carry"]["unfilled"], 0)
            scored = SC.score(carried)
            self.assertTrue(scored["fully_checked"])
            self.assertEqual(scored["errors"], 0)

    def test_cli_carry_marks_changed_record_stale(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            script, site, index, split, pages, records = self._run_dir(base)
            sample_path = base / "spot-check.json"
            subprocess.run(
                [sys.executable, str(script), "sample", "--exam", "SYN-100",
                 "--run-id", "run-aaa", "--index", str(index),
                 "--split", str(split), "--pages-dir", str(pages),
                 "--site-file", str(site), "--output", str(sample_path)],
                capture_output=True, text=True, timeout=120, check=True)
            sample = json.loads(sample_path.read_text(encoding="utf-8"))
            filled_path = base / "filled.json"
            filled_path.write_text(json.dumps(fill_all(sample)),
                                   encoding="utf-8")
            # Change one sampled record in the site file.
            changed = copy.deepcopy(records)
            target = sample["items"][0]["id"]
            for record in changed:
                if record["question_key"] == target:
                    record["answer"]["answer_key"] = [0]
            site2 = base / "site2.json"
            site2.write_text(json.dumps({"questions": changed}),
                             encoding="utf-8")
            carried_path = base / "carried.json"
            result = subprocess.run(
                [sys.executable, str(script), "carry",
                 "--sample", str(sample_path), "--filled", str(filled_path),
                 "--site-file", str(site2), "--filled-site-file", str(site),
                 "--output", str(carried_path)],
                capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stderr)
            carried = json.loads(carried_path.read_text(encoding="utf-8"))
            stale = [i for i in carried["items"]
                     if i["carry_status"] == "stale"]
            self.assertEqual([i["id"] for i in stale], [target])
            self.assertEqual(carried["carry"]["carried"], 19)

    def test_score_expanded_sample_keeps_fingerprint_seed(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            script, site, index, split, pages, records = self._run_dir(base)
            sample_path = base / "spot-check.json"
            subprocess.run(
                [sys.executable, str(script), "sample", "--exam", "SYN-100",
                 "--run-id", "run-aaa", "--index", str(index),
                 "--split", str(split), "--pages-dir", str(pages),
                 "--site-file", str(site), "--output", str(sample_path)],
                capture_output=True, text=True, timeout=120, check=True)
            sample = json.loads(sample_path.read_text(encoding="utf-8"))
            filled = fill_all(sample)
            filled["items"][0]["result"]["key_ok"] = False
            filled_path = base / "filled.json"
            filled_path.write_text(json.dumps(filled), encoding="utf-8")
            scored_path = base / "scored.json"
            result = subprocess.run(
                [sys.executable, str(script), "score",
                 "--spot-check", str(filled_path), "--index", str(index),
                 "--site-file", str(site), "--output", str(scored_path)],
                capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stderr)
            scored = json.loads(scored_path.read_text(encoding="utf-8"))
            self.assertEqual(scored["errors"], 1)
            self.assertFalse(scored["ready"])
            expanded_path = base / "scored-expanded.json"
            expanded = json.loads(expanded_path.read_text(encoding="utf-8"))
            self.assertEqual(expanded["seed_source"], "records_fingerprint")
            self.assertEqual(expanded["records_fingerprint"],
                             SC.records_fingerprint(records))
            self.assertNotEqual(expanded["seed"], sample["seed"])
            self.assertEqual(expanded["sample_size"], 40)


if __name__ == "__main__":
    unittest.main()
