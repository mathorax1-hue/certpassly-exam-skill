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
