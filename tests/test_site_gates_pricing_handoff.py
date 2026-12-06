"""Synthetic tests for the pricing handoff gates G107 and G108.

The builder never sets a price. G107 is a handoff when no product
is in the builder files, and a hold when a product or price is found
in them. All fixtures are invented for these tests.
"""
from __future__ import annotations

import importlib.util
import unittest
from pathlib import Path

HELPERS = Path(__file__).resolve().parent / "_gates_helpers.py"
spec = importlib.util.spec_from_file_location("_gates_helpers", HELPERS)
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)


class PricingHandoffTest(unittest.TestCase):
    def test_g107_handoff_no_price_in_builder(self):
        row = h.gate({}, "G107")
        self.assertEqual(row["status"], "handoff")
        self.assertEqual(row["owner"], "owner or Head team")

    def test_g107_hold_price_in_builder_files(self):
        row = h.gate({"products": [{"name": "Synthetic Product",
                                    "price": 99}]}, "G107")
        self.assertEqual(row["status"], "hold")
        self.assertIn("price_in_builder_files", row["reason"])

    def test_g108_handoff_sellability(self):
        row = h.gate({}, "G108")
        self.assertEqual(row["status"], "handoff")
        self.assertEqual(row["owner"], "Head team")


if __name__ == "__main__":
    unittest.main()
