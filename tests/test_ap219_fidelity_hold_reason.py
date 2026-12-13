"""The fidelity hold reason survives normalization without content leakage."""
from pathlib import Path
import runpy

normalize = runpy.run_path(str(Path(__file__).resolve().parents[1] /
    "scripts" / "run_three_phase.py"))["_public_reason"]


def test_extra_words_hold_is_a_public_safe_code():
    assert normalize("extra words: PRIVATE_FRAGMENT") == "fidelity_extra_words"
    assert normalize("Extra words: secret text; OCR words below 90: hidden") == "fidelity_extra_words"


def test_unknown_or_empty_clauses_are_not_upgraded():
    for reason in ("extra words:", "extra words: ", "reported extra words: fragment",
                   '"extra words: quote"', "other problem; extra words: fragment"):
        assert normalize(reason) == "held"


def test_existing_export_reason_is_preserved():
    assert normalize("key must be a single index; answer letter C has no matching option") == "answer_option_not_found"
