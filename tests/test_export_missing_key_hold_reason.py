"""Synthetic coverage for redacting the exporter's missing-key hold."""
import importlib.util
from pathlib import Path

RUNNER = Path(__file__).resolve().parents[1] / "scripts" / "run_three_phase.py"
SPEC = importlib.util.spec_from_file_location("missing_key_runner", RUNNER)
runner = importlib.util.module_from_spec(SPEC)
SPEC.loader.exec_module(runner)

MISSING_KEY = "key must be a single index; no text key and no pixel marks"


def test_missing_key_gets_stable_code_without_changing_hold_membership():
    rows = [
        {"question_key": "DEMO-q001", "reason": MISSING_KEY},
        {"question_key": "DEMO-q002", "reason": MISSING_KEY.upper()},
        {"question_key": "DEMO-q003", "reason": MISSING_KEY},
        {"question_key": "DEMO-q003", "reason": MISSING_KEY},
    ]
    held, unmapped, out_of_scope = runner._collect_held_items(rows, {}, [])
    assert [(r["id"], r["stage"], r["reason"]) for r in held] == [
        (f"DEMO-q{i:03}", "export", "answer_key_not_detected") for i in range(1, 4)
    ]
    assert not unmapped and not out_of_scope
    assert all(MISSING_KEY not in str(r) for r in held)


def test_similar_private_reasons_are_not_reclassified_or_copied():
    assert runner._public_reason("key must be a single index; conflicting owner key") == "held"
    assert runner._public_reason("arbitrary private answer evidence") == "held"
    assert runner._public_reason("answer not found") == "answer_not_found"
