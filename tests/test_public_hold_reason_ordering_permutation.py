"""Exact producer normalization for a held non-permutation ordering key."""
from pathlib import Path
import sys
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
from run_three_phase import _public_reason


CLAUSE = (
    "ordering answer does not use every step exactly once "
    "(the site ordering type has no unused steps)"
)


class PublicOrderingPermutationHoldTests(unittest.TestCase):
    def test_bare_producer_clause_maps_to_exact_machine_code(self):
        self.assertEqual(_public_reason(CLAUSE), "ordering_answer_not_permutation")

    def test_composite_diagnostics_do_not_expose_tail(self):
        full = CLAUSE + "; answer key is not certain; missing words: SyntheticPrivatePayload"
        out = _public_reason(full)
        self.assertEqual(out, "ordering_answer_not_permutation")
        self.assertNotIn("SyntheticPrivatePayload", out)

    def test_near_match_and_untrusted_reordering_stay_generic(self):
        for reason in (
            CLAUSE.replace("exactly once", "exactly twice"),
            "unknown provider failure; " + CLAUSE,
            "'" + CLAUSE + "'; generic metadata",
            CLAUSE + " diagnostic not part of the producer",
        ):
            with self.subTest(reason=reason):
                self.assertEqual(_public_reason(reason), "held")
