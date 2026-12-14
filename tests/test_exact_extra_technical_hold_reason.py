"""Specific diagnostics for three fixed technical export producer patterns."""
import pytest
from scripts import run_three_phase as rtp

MATCHES = [
    ("text cloze item also has lettered options; no type rule matched", "cloze_lettered_options_conflict"),
    ("type rules not unique: true_false, multiple_select; answer letters do not map to existing choice ids", "type_rule_conflict_unmapped_answer"),
    ("ordering needs at least two lettered steps", "ordering_steps_missing"),
]

@pytest.mark.parametrize("producer,code", MATCHES)
def test_exact_producer_hold_preserves_occurrence_and_keeps_tail_private(producer, code):
    raw = producer + "; opaque-source-fixture-payload"
    rows, unmapped, out_of_scope = rtp._collect_held_items(
        [{"question_key": "SYNTH-q002o2", "reason": raw}], {}, []
    )
    assert (unmapped, out_of_scope) == (0, 0)
    assert rows[0]["id"] == "SYNTH-q002o2"
    assert rows[0]["stage"] == "export"
    assert rows[0]["reason"] == code
    assert "keep held" in rows[0]["fix_hint"]
    assert "opaque-source-fixture-payload" not in str(rows)

@pytest.mark.parametrize("raw", [
    "text cloze item also has lettered options; another reason",
    "type rules not unique: multiple_select, true_false; answer letters do not map to existing choice ids",
    "type rules not unique: true_false, multiple_select; answer letters do map to existing choice ids",
    "ordering needs at least two lettered steps but they exist",
    "unrelated output; ordering needs at least two lettered steps",
    "'ordering needs at least two lettered steps'; source payload",
])
def test_near_matches_do_not_become_a_proven_new_reason(raw):
    assert rtp._public_reason(raw) not in {code for _, code in MATCHES}

def test_ordering_reports_remain_distinct():
    assert rtp._public_reason("ordering answer does not use every step exactly once (the site ordering type has no unused steps)") == "ordering_answer_not_permutation"
