#!/usr/bin/env python3
"""Tests for scripts/derive_domain_weights.py (P21, ORDER-023 addendum A2).

All fixtures are synthetic; no real exam text, no real guide and no
answer keys. The counting unit is leaf_objective: a numbered item
counts as one testable objective when it is marked testable and it
has no numbered sub-items; a parent counts through its children;
an item the guide marks not testable counts 0, as do its children.
Rounding is largest_remainder and the weights always sum to 100.
"""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "derive_domain_weights.py"
CONFIG = ROOT / "config" / "domain_weights.yaml"

spec = importlib.util.spec_from_file_location("derive_domain_weights", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

GUIDE_URL = "https://learn.synthetic.example/guide"
RECEIPT = "synthetic-guide-20261206"
DERIVED_NOTE = "Derived from official objective counts; not an official weight."


def objective(number, text="Synthetic objective.", testable=True,
              subs=None):
    entry = {"number": number, "text": text}
    if not testable:
        entry["testable"] = False
    if subs:
        entry["sub_objectives"] = subs
    return entry


def domains_fixture(weights=None, zero_section=True):
    """Synthetic research domains file.

    Counts: Alpha 4, Beta 2, Gamma 0, Delta 1, total 7, so the
    derived weights are 57, 29, 0, 14. Beta objective 2.2 is not
    testable and carries two testable-looking sub-objectives,
    which must still count 0. Gamma has only a not-testable
    objective, so it gets 0.
    """
    if weights is None:
        weights = [None, None, None, None]
    return {
        "exam": "SYN-D1",
        "guide": {"source_url": GUIDE_URL, "receipt_id": RECEIPT,
                  "version": "REV. 1/2026"},
        "domains": [
            {"domain_key": "D1", "domain_name": "Alpha Domain",
             "weight": weights[0],
             "objectives": [
                 objective("1.1"),
                 objective("1.2", subs=[objective("1.2.1"),
                                        objective("1.2.2")]),
                 objective("1.3")]},
            {"domain_key": "D2", "domain_name": "Beta Domain",
             "weight": weights[1],
             "objectives": [
                 objective("2.1", subs=[objective("2.1.1"),
                                        objective("2.1.2")]),
                 objective("2.2", "Not included in the exam.",
                           testable=False,
                           subs=[objective("2.2.1"),
                                 objective("2.2.2")])]},
            {"domain_key": "D3", "domain_name": "Gamma Domain",
             "weight": weights[2],
             "objectives": [
                 objective("3.1", "Not included in the exam.",
                           testable=False)]},
            {"domain_key": "D4", "domain_name": "Delta Domain",
             "weight": weights[3],
             "objectives": [objective("4.1")]},
        ],
    }


def config_text():
    return CONFIG.read_text(encoding="utf-8")


class TestConfig(unittest.TestCase):
    def test_repo_config_loads(self):
        config = tool.load_config(CONFIG)
        self.assertEqual(config["counting_unit"], "leaf_objective")
        self.assertEqual(config["rounding"], "largest_remainder")
        self.assertEqual(config["derived_note"], DERIVED_NOTE)
        self.assertEqual(sorted(config["weight_sources"]),
                         ["derived_objective_count", "none", "official"])

    def test_bad_counting_unit_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "domain_weights.yaml"
            path.write_text(config_text().replace(
                "counting_unit: leaf_objective",
                "counting_unit: section"), encoding="utf-8")
            with self.assertRaises(ValueError):
                tool.load_config(path)

    def test_bad_derived_note_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "domain_weights.yaml"
            path.write_text(config_text().replace(
                DERIVED_NOTE, "A made-up note."), encoding="utf-8")
            with self.assertRaises(ValueError):
                tool.load_config(path)


class TestCounting(unittest.TestCase):
    def test_leaf_count_parent_counts_through_children(self):
        objectives = [
            objective("1.1"),
            objective("1.2", subs=[objective("1.2.1"),
                                   objective("1.2.2")]),
            objective("1.3"),
        ]
        self.assertEqual(tool.count_testable_leaves(objectives), 4)

    def test_leaf_count_non_testable_parent_counts_zero(self):
        objectives = [
            objective("2.1", subs=[objective("2.1.1")]),
            objective("2.2", "Not included in the exam.",
                      testable=False,
                      subs=[objective("2.2.1"), objective("2.2.2")]),
        ]
        self.assertEqual(tool.count_testable_leaves(objectives), 1)

    def test_leaf_count_non_testable_leaf_counts_zero(self):
        objectives = [objective("3.1", "Not included in the exam.",
                                testable=False)]
        self.assertEqual(tool.count_testable_leaves(objectives), 0)

    def test_largest_remainder_pilot_counts(self):
        counts = [(1, "Alpha", 35), (2, "Beta", 4), (3, "Gamma", 0),
                  (4, "Delta", 38), (5, "Epsilon", 15), (6, "Zeta", 3),
                  (7, "Eta", 21)]
        weights = tool.largest_remainder_weights(counts)
        self.assertEqual(weights, {"Alpha": 30, "Beta": 3, "Gamma": 0,
                                   "Delta": 33, "Epsilon": 13,
                                   "Zeta": 3, "Eta": 18})
        self.assertEqual(sum(weights.values()), 100)

    def test_largest_remainder_tie_goes_to_lower_section(self):
        counts = [(1, "Alpha", 1), (2, "Beta", 1), (3, "Gamma", 1)]
        weights = tool.largest_remainder_weights(counts)
        self.assertEqual(weights, {"Alpha": 34, "Beta": 33,
                                   "Gamma": 33})
        self.assertEqual(sum(weights.values()), 100)

    def test_largest_remainder_zero_total_fails(self):
        with self.assertRaises(ValueError):
            tool.largest_remainder_weights(
                [(1, "Alpha", 0), (2, "Beta", 0)])


class TestDerive(unittest.TestCase):
    def setUp(self):
        self.config = tool.load_config(CONFIG)

    def test_derived_weights_with_zero_section(self):
        doc = tool.derive_weights(domains_fixture(), self.config)
        self.assertEqual(doc["exam"], "SYN-D1")
        self.assertEqual(doc["total_testable_objectives"], 7)
        self.assertEqual(doc["source_url"], GUIDE_URL)
        self.assertEqual(doc["receipt_id"], RECEIPT)
        weights = doc["weights"]
        self.assertEqual(
            {name: entry["weight_percentage"]
             for name, entry in weights.items()},
            {"Alpha Domain": 57, "Beta Domain": 29,
             "Gamma Domain": 0, "Delta Domain": 14})
        self.assertEqual(sum(entry["weight_percentage"]
                             for entry in weights.values()), 100)
        for entry in weights.values():
            self.assertEqual(entry["weight_source"],
                             "derived_objective_count")
            self.assertEqual(entry["note"], DERIVED_NOTE)
            self.assertEqual(entry["source_url"], GUIDE_URL)
            self.assertEqual(entry["receipt_id"], RECEIPT)
        self.assertEqual(weights["Alpha Domain"]["objective_count"], 4)
        self.assertEqual(weights["Beta Domain"]["objective_count"], 2)
        self.assertEqual(weights["Gamma Domain"]["objective_count"], 0)
        self.assertEqual(weights["Delta Domain"]["objective_count"], 1)

    def test_official_weights_pass_through(self):
        doc = tool.derive_weights(
            domains_fixture(weights=[50, 30, 0, 20]), self.config)
        weights = doc["weights"]
        self.assertEqual(
            {name: entry["weight_percentage"]
             for name, entry in weights.items()},
            {"Alpha Domain": 50, "Beta Domain": 30,
             "Gamma Domain": 0, "Delta Domain": 20})
        for entry in weights.values():
            self.assertEqual(entry["weight_source"], "official")
            self.assertIsNone(entry.get("objective_count"))
            self.assertEqual(entry["source_url"], GUIDE_URL)
            self.assertEqual(entry["receipt_id"], RECEIPT)
        self.assertIsNone(doc["total_testable_objectives"])

    def test_mixed_official_and_derived_fails(self):
        with self.assertRaises(ValueError):
            tool.derive_weights(
                domains_fixture(weights=[50, None, None, None]),
                self.config)

    def test_official_weights_not_summing_to_100_fail(self):
        with self.assertRaises(ValueError):
            tool.derive_weights(
                domains_fixture(weights=[50, 30, 0, 10]), self.config)

    def test_no_testable_objectives_fails(self):
        data = domains_fixture()
        for row in data["domains"]:
            for obj in row["objectives"]:
                obj["testable"] = False
                for sub in obj.get("sub_objectives", []):
                    sub["testable"] = False
        with self.assertRaises(ValueError):
            tool.derive_weights(data, self.config)

    def test_missing_receipt_fails(self):
        data = domains_fixture()
        del data["guide"]["receipt_id"]
        with self.assertRaises(ValueError):
            tool.derive_weights(data, self.config)

    def test_missing_guide_source_fails(self):
        data = domains_fixture()
        data["guide"]["source_url"] = "http://not-https.example/guide"
        with self.assertRaises(ValueError):
            tool.derive_weights(data, self.config)

    def test_missing_objectives_fails(self):
        data = domains_fixture()
        del data["domains"][0]["objectives"]
        with self.assertRaises(ValueError):
            tool.derive_weights(data, self.config)


class TestCli(unittest.TestCase):
    def test_cli_writes_derived_weights(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            domains_path = base / "domains.json"
            domains_path.write_text(
                json.dumps(domains_fixture(), indent=2),
                encoding="utf-8")
            out_path = base / "derived-weights.json"
            rc = tool.main(["--domains", str(domains_path),
                            "--output", str(out_path)])
            self.assertEqual(rc, 0)
            doc = json.loads(out_path.read_text(encoding="utf-8"))
            self.assertEqual(
                {name: entry["weight_percentage"]
                 for name, entry in doc["weights"].items()},
                {"Alpha Domain": 57, "Beta Domain": 29,
                 "Gamma Domain": 0, "Delta Domain": 14})

    def test_cli_no_testable_objectives_exits_1(self):
        data = domains_fixture()
        for row in data["domains"]:
            for obj in row["objectives"]:
                obj["testable"] = False
                for sub in obj.get("sub_objectives", []):
                    sub["testable"] = False
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            domains_path = base / "domains.json"
            domains_path.write_text(json.dumps(data), encoding="utf-8")
            rc = tool.main(["--domains", str(domains_path),
                            "--output", str(base / "out.json")])
            self.assertEqual(rc, 1)
            self.assertFalse((base / "out.json").exists())

    def test_cli_missing_domains_file_exits_1(self):
        with tempfile.TemporaryDirectory() as tmp:
            rc = tool.main(["--domains", str(Path(tmp) / "nope.json"),
                            "--output", str(Path(tmp) / "out.json")])
            self.assertEqual(rc, 1)


if __name__ == "__main__":
    unittest.main()
