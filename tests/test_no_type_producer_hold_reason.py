"""Reason-only regression for the p064 no-type producer."""
import pytest

from scripts import run_three_phase as coordinator


FIRST = "cannot_convert: no type rule matched the stem, options or layout"
SECOND = "type was not guessed"
EXACT = f"{FIRST}; {SECOND}"


@pytest.mark.parametrize("reason", [EXACT, EXACT + "; private vocabulary here", " " + EXACT + " "])
def test_exact_producer_emits_actionable_hold_code(reason):
    assert coordinator._public_reason(reason) == "no_type_rule_matched"


@pytest.mark.parametrize("reason", [
    FIRST, FIRST + "; type was guessed", FIRST + "; type was not guessed in a different way",
    "cannot_convert: a different failure; " + EXACT,
])
def test_unknown_conversion_causes_are_not_inferred(reason):
    assert coordinator._public_reason(reason) == "cannot_convert"


def test_collector_preserves_one_held_id_and_keeps_tail_private():
    records, unmapped, out_of_scope = coordinator._collect_held_items(
        [{"question_key": "FIXTURE-q001", "reason": EXACT + "; SECRET-FIXTURE"}],
        {}, [],
    )
    assert (unmapped, out_of_scope) == (0, 0)
    assert len(records) == 1
    assert records[0]["id"] == "FIXTURE-q001"
    assert records[0]["stage"] == "export"
    assert records[0]["reason"] == "no_type_rule_matched"
    assert "keep held" in records[0]["fix_hint"]
    assert "SECRET-FIXTURE" not in str(records)


@pytest.mark.parametrize("reason", ["multiple_select key is empty", "multiple_select key is empty; secret fixture"])
def test_empty_multiple_select_is_kept_separate(reason):
    assert coordinator._public_reason(reason) == "multiple_select_empty_key"


@pytest.mark.parametrize("reason", [
    "multiple_select key is empty only on a different field",
    "multiple_select key has an index that is not a valid choice",
])
def test_other_multiple_select_failures_are_not_labeled_empty(reason):
    assert coordinator._public_reason(reason) == "multiple_select"
