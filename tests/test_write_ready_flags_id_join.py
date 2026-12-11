"""t114 CX-01: the researched-key joins use the full-universe rule.

A bare suffix resolves only when it names exactly one key in
the mapping: two keys sharing the suffix quarantine (None)
instead of the first match winning silently. The legacy carrier
still works: a full site id finds a bare overlay key, because
the overlay is keyed by bare split keys. Synthetic fixtures
only; no real exam content.
"""
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

import write_ready_flags as wrf


def _row(key):
    return {"question_key": key,
            "status": "researched, not owner-confirmed",
            "key": ["A"], "type": "single_choice",
            "sources": [{"url": "https://example.com/docs",
                         "quote": "the official text"}]}


class ResolveMappingKeyTests(unittest.TestCase):
    def test_exact_match_wins(self):
        mapping = {"TEST-q001": "first", "TEST-ALT-q001": "second"}
        self.assertEqual(
            wrf._resolve_mapping_key(mapping, "TEST-ALT-q001"), "second")

    def test_unique_suffix_resolves(self):
        mapping = {"TEST-q001": "first", "TEST-q002": "second"}
        self.assertEqual(
            wrf._resolve_mapping_key(mapping, "q001"), "first")

    def test_shared_suffix_quarantines(self):
        mapping = {"TEST-q001": "first", "TEST-ALT-q001": "second"}
        self.assertIsNone(wrf._resolve_mapping_key(mapping, "q001"))

    def test_full_id_finds_bare_overlay_key(self):
        # The legacy carrier: the overlay is keyed by bare split
        # keys, so a full site id still finds its row.
        mapping = {"q001": "row"}
        self.assertEqual(
            wrf._resolve_mapping_key(mapping, "TEST-q001"), "row")

    def test_alias_resolves_unique_candidate(self):
        mapping = {"TEST-q001": "first"}
        self.assertEqual(
            wrf._resolve_mapping_key(
                mapping, "q001", aliases={"q001": "TEST-q001"}), "first")

    def test_alias_does_not_pick_one_side_of_collision(self):
        mapping = {"TEST-q001": "first", "TEST-ALT-q001": "second"}
        self.assertIsNone(
            wrf._resolve_mapping_key(
                mapping, "q001", aliases={"q001": "TEST-q001"}))


class FlagForKeyTests(unittest.TestCase):
    def test_flag_for_key_unique_suffix(self):
        sidecar = {"TEST-q001": {"flags": ["domain_unmapped"]}}
        self.assertEqual(wrf.flag_for_key(sidecar, "q001"),
                         {"flags": ["domain_unmapped"]})

    def test_flag_for_key_shared_suffix_is_none(self):
        sidecar = {"TEST-q001": {"flags": ["a"]},
                   "TEST-ALT-q001": {"flags": ["b"]}}
        self.assertIsNone(wrf.flag_for_key(sidecar, "q001"))


class EvidenceForTests(unittest.TestCase):
    def test_evidence_unique_suffix(self):
        evidence = {"TEST-q001": {"verified": True}}
        self.assertEqual(wrf._evidence_for(evidence, "q001"),
                         {"verified": True})

    def test_evidence_shared_suffix_is_empty(self):
        evidence = {"TEST-q001": {"verified": True},
                    "TEST-ALT-q001": {"verified": False}}
        self.assertEqual(wrf._evidence_for(evidence, "q001"), {})


class LookupKeyTests(unittest.TestCase):
    def test_lookup_key_unique_suffix(self):
        self.assertEqual(
            wrf._lookup_key({"TEST-q001": 7}, "q001"), 7)

    def test_lookup_key_shared_suffix_is_none(self):
        self.assertIsNone(
            wrf._lookup_key({"TEST-q001": 7, "TEST-ALT-q001": 8},
                            "q001"))


class ResearchedLookupTests(unittest.TestCase):
    def test_bare_entry_only_for_unique_suffix(self):
        overlay = {"keys": [_row("TEST-q001"), _row("TEST-q002")]}
        lookup = wrf._researched_lookup(overlay)
        self.assertIs(lookup["q001"], lookup["TEST-q001"])
        self.assertIs(lookup["q002"], lookup["TEST-q002"])

    def test_shared_suffix_gets_no_bare_entry(self):
        overlay = {"keys": [_row("TEST-q001"), _row("TEST-ALT-q001")]}
        lookup = wrf._researched_lookup(overlay)
        self.assertNotIn("q001", lookup)
        self.assertIn("TEST-q001", lookup)
        self.assertIn("TEST-ALT-q001", lookup)


if __name__ == "__main__":
    unittest.main()
