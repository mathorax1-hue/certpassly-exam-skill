"""Preserve known SC-900 hold classes without publishing source text."""
from pathlib import Path
import runpy
normalize = runpy.run_path(str(Path(__file__).resolve().parents[1] /
    "scripts" / "run_three_phase.py"))["_public_reason"]

def test_fixed_producer_clauses_do_not_expose_details():
    cases = {"answer key is not certain":"answer_key_uncertain","drop-down marker is present but blanks were not read reliably":"dropdown_blanks_unreadable","drag drop marker is present but pairs were not read reliably":"drag_drop_pairs_unreadable","yes/no marker is present but matrix rows were not read reliably":"yes_no_rows_unreadable"}
    for clause, code in cases.items():
        assert normalize(clause + "; PRIVATE_FRAGMENT") == code
    assert normalize("missing words: PRIVATE_FRAGMENT") == "fidelity_missing_words"

def test_unknown_clauses_do_not_become_specific():
    for text in ("missing words:", "checked missing words: fragment",
                 "answer key is not certain maybe",
                 '"answer key is not certain"; other details',
                 "drag drop marker is present but pairs were read reliably"):
        assert normalize(text) == "held"

def test_prior_fidelity_reason_is_unchanged():
    assert normalize("extra words: PRIVATE_FRAGMENT") == "fidelity_extra_words"
