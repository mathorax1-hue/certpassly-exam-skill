"""Regression: keep source-option mismatch holds specific without exposing text."""
import importlib.util
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[1] / "scripts" / "run_three_phase.py"
SPEC = importlib.util.spec_from_file_location("unmatched_option_runner", RUNNER)
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)


def test_export_hold_retains_reason_without_exposing_the_letter_or_ocr_text():
    rows = [{"question_key": "DEMO-q001", "reason":
             "key must be a single index; answer letter C has no matching option "
             "(option text may sit in the stem); OCR words below 90: SECRET_FRAGMENT (49"}]
    before = [dict(row) for row in rows]
    held, unmapped, out_of_scope = runner._collect_held_items(rows, {}, [])
    assert [(row["id"], row["stage"], row["reason"]) for row in held] == [
        ("DEMO-q001", "export", "answer_option_not_found")]
    assert not unmapped and not out_of_scope
    assert rows == before
    assert "SECRET_FRAGMENT" not in str(held)
    assert "answer letter" not in str(held)


def test_case_and_other_native_hold_are_preserved():
    assert runner._public_reason(
        "KEY MUST BE A SINGLE INDEX; ANSWER LETTER A HAS NO MATCHING OPTION"
    ) == "answer_option_not_found"
    assert runner._public_reason(
        "key must be a single index; no text key and no pixel marks"
    ) == "answer_key_not_detected"


def test_lookalikes_remain_unspecified():
    for reason in (
        "key must be a single index; conflicting owner key",
        "key must be a single index; answer letter C has a matching option",
        "key must be a single index; answer letter C has no matching option extra",
        "key must be a single index; answer letter CC has no matching option",
        'key must be a single index; "answer letter C has no matching option"',
    ):
        assert runner._public_reason(reason) == "held"
