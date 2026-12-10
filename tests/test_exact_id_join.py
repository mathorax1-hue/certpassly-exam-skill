"""Exact ID join (CX-01 contract): full IDs only, no suffix inheritance.

Fixtures are synthetic small sets. No real exam content.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from exact_id_join import applied_shipped_count, is_bare, resolve_ids


def test_full_id_resolves_exactly():
    resolved, quarantined, unknown = resolve_ids(
        ["CISSP-q004"], {"CISSP-q004", "CISSP-q110"})
    assert resolved == ["CISSP-q004"]
    assert quarantined == []
    assert unknown == []


def test_full_ids_with_same_bare_suffix_stay_distinct():
    # "CISSP-q004" and "OTHER-q004" share the bare suffix "q004"
    # but are different questions; each resolves only to itself.
    resolved, quarantined, unknown = resolve_ids(
        ["CISSP-q004", "OTHER-q004"],
        {"CISSP-q004", "OTHER-q004"})
    assert resolved == ["CISSP-q004", "OTHER-q004"]
    assert quarantined == []
    assert unknown == []


def test_bare_id_with_one_explicit_alias_resolves():
    resolved, quarantined, unknown = resolve_ids(
        ["q110"], {"CISSP-q110"}, aliases={"q110": "CISSP-q110"})
    assert resolved == ["CISSP-q110"]
    assert quarantined == []
    assert unknown == []


def test_bare_id_without_alias_is_quarantined():
    # No suffix inheritance: "q004" does not match "CISSP-q004"
    # or "OTHER-q004" without an explicit alias.
    resolved, quarantined, unknown = resolve_ids(
        ["q004"], {"CISSP-q004", "OTHER-q004"})
    assert resolved == []
    assert quarantined == ["q004"]
    assert unknown == []


def test_bare_id_with_ambiguous_alias_is_quarantined():
    resolved, quarantined, unknown = resolve_ids(
        ["q004"], {"CISSP-q004", "OTHER-q004"},
        aliases={"q004": ["CISSP-q004", "OTHER-q004"]})
    assert resolved == []
    assert quarantined == ["q004"]
    assert unknown == []


def test_bare_id_with_alias_to_unknown_target_is_unknown():
    # One explicit alias resolves the bare ID to that full ID.
    # If the full ID is not in the trusted set, the key is
    # simply not shipped (unknown), not quarantined: quarantine
    # is only for a bare ID with no alias or with more than one
    # alias target.
    resolved, quarantined, unknown = resolve_ids(
        ["q110"], {"CISSP-q004"}, aliases={"q110": "CISSP-q110"})
    assert resolved == []
    assert quarantined == []
    assert unknown == ["CISSP-q110"]


def test_full_id_not_in_trusted_set_is_unknown_not_quarantined():
    # An applied key whose question is not in the site file is
    # simply not shipped; it is not an error by itself.
    resolved, quarantined, unknown = resolve_ids(
        ["SAA-C03-q164"], {"SAA-C03-q001", "SAA-C03-q002"})
    assert resolved == []
    assert quarantined == []
    assert unknown == ["SAA-C03-q164"]


def test_repeated_rows_are_kept():
    resolved, quarantined, unknown = resolve_ids(
        ["CISSP-q004", "CISSP-q004", "CISSP-q110"],
        {"CISSP-q004", "CISSP-q110"})
    assert resolved == ["CISSP-q004", "CISSP-q004", "CISSP-q110"]


def test_equal_counts_with_wrong_ids_are_detected():
    # Two applied IDs and two site IDs, but the wrong two: the
    # count matches and the membership does not.
    resolved, quarantined, unknown = resolve_ids(
        ["CISSP-q004", "CISSP-q999"],
        {"CISSP-q004", "CISSP-q110"})
    assert resolved == ["CISSP-q004"]
    assert unknown == ["CISSP-q999"]


def test_is_bare():
    assert is_bare("q110") is True
    assert is_bare("CISSP-q110") is False
    assert is_bare("SAA-C03-q164") is False


def test_applied_shipped_count():
    # Two applied keys in the site file, one held back, one bare
    # without an alias (quarantined, not counted).
    count, quarantined = applied_shipped_count(
        ["Q-q001", "Q-q002", "Q-q009", "q077"],
        {"Q-q001", "Q-q002", "Q-q003"})
    assert count == 2
    assert quarantined == ["q077"]


def test_resolve_to_full():
    # Full IDs pass through; a bare ID with one alias resolves to
    # its full ID; a bare ID with no alias or with two alias
    # targets is quarantined. Membership is not checked here.
    from exact_id_join import resolve_to_full
    full, quarantined = resolve_to_full(
        ["Q-q001", "q002", "q009"],
        aliases={"q002": "Q-q002", "q009": ["Q-q009", "R-q009"]})
    assert full == ["Q-q001", "Q-q002"]
    assert quarantined == ["q009"]


def test_resolve_to_full_alias_to_held_question_is_not_quarantined():
    # A bare ID whose single alias names a question outside the
    # trusted set is unknown there, not quarantined; resolve_to_full
    # still returns its full form.
    from exact_id_join import resolve_to_full
    full, quarantined = resolve_to_full(
        ["q110"], aliases={"q110": "CISSP-q110"})
    assert full == ["CISSP-q110"]
    assert quarantined == []


def test_bare_id_with_alias_and_multiple_candidates_is_quarantined():
    # CX-01 spec: multiple candidates leave the row quarantined,
    # even when an explicit alias names one of them. The alias
    # must not silently pick one side of a suffix collision.
    resolved, quarantined, unknown = resolve_ids(
        ["q004"], {"CISSP-q004", "OTHER-q004"},
        aliases={"q004": "CISSP-q004"})
    assert resolved == []
    assert quarantined == ["q004"]
    assert unknown == []


def test_bare_id_with_foreign_prefix_alias_is_quarantined():
    # CX-01 spec: a foreign prefix leaves the row quarantined.
    # The alias must name the exam's own full ID.
    resolved, quarantined, unknown = resolve_ids(
        ["q004"], {"OTHER-q004"},
        aliases={"q004": "OTHER-q004"}, exam="CISSP")
    assert resolved == []
    assert quarantined == ["q004"]
    assert unknown == []


def test_bare_id_with_exam_scoped_alias_resolves():
    resolved, quarantined, unknown = resolve_ids(
        ["q004"], {"CISSP-q004"},
        aliases={"q004": "CISSP-q004"}, exam="CISSP")
    assert resolved == ["CISSP-q004"]
    assert quarantined == []
    assert unknown == []


def test_bare_id_with_alias_to_wrong_candidate_is_quarantined():
    # The alias names a full ID that is not the unique candidate
    # for the bare suffix: the alias contradicts the trusted set.
    resolved, quarantined, unknown = resolve_ids(
        ["q004"], {"CISSP-q004"},
        aliases={"q004": "OTHER-q004"})
    assert resolved == []
    assert quarantined == ["q004"]
    assert unknown == []


def test_bare_only_trusted_id_is_exact():
    # CX-01 spec: a bare-only trusted ID can match itself.
    resolved, quarantined, unknown = resolve_ids(["q160"], {"q160"})
    assert resolved == ["q160"]
    assert quarantined == []
    assert unknown == []


def test_malformed_id_is_not_bare():
    # Only q[0-9]+ counts as a bare ID. A malformed ID takes the
    # full-ID path: unknown unless it is in the trusted set.
    assert is_bare("q004a") is False
    assert is_bare("foo") is False
    assert is_bare("Q004") is False
    resolved, quarantined, unknown = resolve_ids(
        ["q004a"], {"CISSP-q004"})
    assert resolved == []
    assert quarantined == []
    assert unknown == ["q004a"]


def test_resolve_to_full_with_trusted_enforces_single_candidate():
    # With the trusted set given, resolve_to_full quarantines a
    # bare ID whose alias picks one side of a suffix collision.
    from exact_id_join import resolve_to_full
    full, quarantined = resolve_to_full(
        ["q004"], aliases={"q004": "CISSP-q004"},
        trusted_ids={"CISSP-q004", "OTHER-q004"})
    assert full == []
    assert quarantined == ["q004"]


def test_resolve_to_full_with_trusted_and_exam_scoped_alias_resolves():
    from exact_id_join import resolve_to_full
    full, quarantined = resolve_to_full(
        ["q004"], aliases={"q004": "CISSP-q004"},
        trusted_ids={"CISSP-q004"}, exam="CISSP")
    assert full == ["CISSP-q004"]
    assert quarantined == []


# t114 CX-01 two-prefix fixture (ChatGPT section 6, Codex
# section 5, Dot section 5): TEST-SHIP-q004 is shipped and
# TEST-SHIP-ALT-q004 is held. The bare ID q004 has two
# candidates in the full universe, so it is quarantined even
# when a single-target alias names the shipped one.
_TWO_PREFIX_SHIPPED = {"TEST-SHIP-q004"}
_TWO_PREFIX_UNIVERSE = {"TEST-SHIP-q004", "TEST-SHIP-ALT-q004"}
_TWO_PREFIX_ALIAS = {"q004": "TEST-SHIP-q004"}


def test_two_prefix_bare_q004_quarantined_even_with_single_target_alias():
    resolved, quarantined, unknown = resolve_ids(
        ["q004"], _TWO_PREFIX_SHIPPED, aliases=_TWO_PREFIX_ALIAS,
        full_universe=_TWO_PREFIX_UNIVERSE)
    assert resolved == []
    assert quarantined == ["q004"]
    assert unknown == []


def test_two_prefix_exact_full_ids_keep_their_dispositions():
    # The shipped full ID resolves; the held full ID is unknown
    # to the shipped set (not shipped), never silently shipped.
    resolved, quarantined, unknown = resolve_ids(
        ["TEST-SHIP-q004", "TEST-SHIP-ALT-q004"],
        _TWO_PREFIX_SHIPPED, full_universe=_TWO_PREFIX_UNIVERSE)
    assert resolved == ["TEST-SHIP-q004"]
    assert quarantined == []
    assert unknown == ["TEST-SHIP-ALT-q004"]


def test_two_prefix_unique_approved_alias_resolves():
    # One candidate in the whole universe: the explicit alias
    # names it, so the bare ID resolves.
    resolved, quarantined, unknown = resolve_ids(
        ["q004"], {"TEST-SHIP-q004"}, aliases=_TWO_PREFIX_ALIAS,
        full_universe={"TEST-SHIP-q004"})
    assert resolved == ["TEST-SHIP-q004"]
    assert quarantined == []
    assert unknown == []


def test_two_prefix_resolve_to_full_quarantines():
    from exact_id_join import resolve_to_full
    full, quarantined = resolve_to_full(
        ["q004"], aliases=_TWO_PREFIX_ALIAS,
        trusted_ids=_TWO_PREFIX_SHIPPED,
        full_universe=_TWO_PREFIX_UNIVERSE)
    assert full == []
    assert quarantined == ["q004"]


def test_two_prefix_applied_count_quarantines():
    # The bare key does not count as applied shipped when the
    # universe holds a second candidate.
    count, quarantined = applied_shipped_count(
        ["q004"], _TWO_PREFIX_SHIPPED, aliases=_TWO_PREFIX_ALIAS,
        full_universe=_TWO_PREFIX_UNIVERSE)
    assert count == 0
    assert quarantined == ["q004"]


def test_bare_id_alias_to_unique_held_candidate_is_unknown_not_shipped():
    # The alias names the unique candidate in the universe, but
    # that candidate is held, not shipped: the key is unknown to
    # the shipped set, never counted as shipped.
    resolved, quarantined, unknown = resolve_ids(
        ["q004"], {"TEST-SHIP-q004"},
        aliases={"q004": "TEST-SHIP-ALT-q004"},
        full_universe={"TEST-SHIP-ALT-q004"})
    assert resolved == []
    assert quarantined == []
    assert unknown == ["TEST-SHIP-ALT-q004"]


def test_bare_id_alias_to_held_side_of_two_candidates_is_quarantined():
    # Naming the held side does not help when the universe holds
    # two candidates: the bare ID stays quarantined.
    resolved, quarantined, unknown = resolve_ids(
        ["q004"], {"TEST-SHIP-q004"},
        aliases={"q004": "TEST-SHIP-ALT-q004"},
        full_universe=_TWO_PREFIX_UNIVERSE)
    assert resolved == []
    assert quarantined == ["q004"]
    assert unknown == []
