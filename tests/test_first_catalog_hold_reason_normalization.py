"""Synthetic copies of producer diagnostic shapes, never exam content."""
import json
from pathlib import Path
import runpy

import pytest


runner = runpy.run_path(str(Path(__file__).resolve().parents[1] /
                            "scripts" / "run_three_phase.py"))
normalize = runner["_public_reason"]
collect = runner["_collect_held_items"]
rollup = runner["hold_reason_rollup"]


@pytest.mark.parametrize(("diagnostic", "expected"), [
    ("HOTSPOT marker is present but regions were not read reliably",
     "hotspot_regions_unreadable"),
    ("HOTSPOT marker is present but regions were not read reliably;"
     " missing words: PRIVATE_FRAGMENT",
     "hotspot_regions_unreadable"),
    ("case study: case study block has no identifiable question sentence;"
     " additional diagnosis",
     "case_study_context_unresolved"),
    ("case study: case study 'PRIVATE_FRAGMENT' text differs from the copy in"
     " q012o2; missing words: PRIVATE_FRAGMENT",
     "case_study_context_conflict"),
    ('case study: case study "PRIVATE_FRAGMENT\'s; heading" text differs'
     " from the copy in q012; other diagnosis",
     "case_study_context_conflict"),
    ("key must be a single index; no text key and no pixel marks;"
     " missing words: PRIVATE_FRAGMENT",
     "answer_key_not_detected"),
    ("key must be a single index; no text key and no pixel marks",
     "answer_key_not_detected"),
    ("key must be a single index; answer letter Z has no matching option;"
     " missing words: PRIVATE_FRAGMENT",
     "answer_option_not_found"),
])
def test_verified_producer_reasons_remain_held(diagnostic, expected):
    prior = [{"question_key": "TEST-PRODUCER-q001", "reason": diagnostic}]
    items, _, _ = collect(prior, {}, [])
    assert [e["id"] for e in items] == ["TEST-PRODUCER-q001"]
    assert [e["stage"] for e in items] == ["export"]
    assert [e["reason"] for e in items] == [expected]
    assert "PRIVATE_FRAGMENT" not in json.dumps(items)
    assert prior[0]["reason"] == diagnostic
    reasons = rollup([{"run_id": "test-run", "question_id": items[0]["id"],
                       "stage": "export", "reason": expected}])
    assert reasons["total"] == 1
    assert reasons["diagnostics"]["generic_only"] == []


@pytest.mark.parametrize("diagnostic", [
    "case study: unrelated PRIVATE_FRAGMENT",
    "case study: case study 'PRIVATE_FRAGMENT' text differs from the copy in"
    " PRIVATE_FRAGMENTS",
    "case study: case study 'PRIVATE_FRAGMENT' text differs from the copy in"
    " q021 unproved trailing words",
    '"HOTSPOT marker is present but regions were not read reliably"; other',
    "HOTSPOT marker is present but regions were not read reliably maybe",
    "key must be a single index; no text key and no pixel marks maybe",
    "key must be a single index; reviewed later; no text key and no pixel marks",
])
def test_unknown_or_malformed_diagnostic_stays_blocked(diagnostic):
    assert normalize(diagnostic) == "held"
    flags = rollup([{"run_id": "test-run", "question_id": "TEST-PRODUCER-q002",
                     "stage": "export", "reason": normalize(diagnostic)}])
    assert flags["diagnostics"]["generic_only"] == [["test-run", "TEST-PRODUCER-q002"]]
