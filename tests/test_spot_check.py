#!/usr/bin/env python3
"""Spot-check sampling tests (FULL-PLAN section 8 item 8, skill 0.2.30).

Covers: the sample size rule (small and large exams), the same seed
gives the same sample, a different run id gives a different sample,
the error rate above zero expands the sample and marks the exam not
ready, and a zero error rate keeps the exam ready.
"""
from __future__ import annotations

import sys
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


if __name__ == "__main__":
    unittest.main()
