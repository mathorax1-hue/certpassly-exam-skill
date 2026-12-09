"""Package integrity checks (t60u step 1): each bad package must fail.

Fixtures are synthetic small sets in the shape of the verified
packages (SAA-C03 1005/14/1002/3, CISM 1456/17/1353/103, SF-ADM
264/85/205/59): an index with exported and held IDs, a site file,
a manifest, and an explanation set. No real exam content.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from check_package_integrity import check_package


def _good():
    index = {
        "exported": {"Q-q001", "Q-q002", "Q-q003", "Q-q004", "Q-q005"},
        "held": {"Q-q006", "Q-q007"},
        "incoming": 7,
    }
    site_ids = ["Q-q001", "Q-q002", "Q-q003", "Q-q004", "Q-q005"]
    manifest = {
        "held_items": ["Q-q006", "Q-q007"],
        "pending_items": ["Q-q005"],
        "pending_reasons": {"Q-q005": "no official source settles the key"},
    }
    explanations = {"Q-q001", "Q-q002", "Q-q003", "Q-q004"}
    flags = {"Q-q001": ["domain_unmapped"], "Q-q005": ["held_no_explanation"]}
    return index, site_ids, manifest, explanations, flags


def test_good_package_passes():
    index, site_ids, manifest, explanations, flags = _good()
    assert check_package(index, site_ids, manifest, explanations, flags) == []


def test_good_package_with_matching_blob_passes():
    index, site_ids, manifest, explanations, flags = _good()
    failures = check_package(
        index, site_ids, manifest, explanations, flags,
        pinned_site_blob="abc123", staged_site_blob="abc123",
        pinned_site_bytes=100, staged_site_bytes=100,
    )
    assert failures == []


def test_writing_pass_calls_exported_item_held_fails():
    index, site_ids, manifest, explanations, flags = _good()
    manifest["held_items"] = ["Q-q006", "Q-q007", "Q-q002"]
    failures = check_package(index, site_ids, manifest, explanations, flags)
    assert any("manifest holds exported questions: Q-q002" in f for f in failures)


def test_true_hold_omitted_from_manifest_fails():
    index, site_ids, manifest, explanations, flags = _good()
    manifest["held_items"] = ["Q-q006"]
    failures = check_package(index, site_ids, manifest, explanations, flags)
    assert any("manifest omits held questions: Q-q007" in f for f in failures)


def test_held_explanation_in_package_fails():
    index, site_ids, manifest, explanations, flags = _good()
    explanations = explanations | {"Q-q006"}
    failures = check_package(index, site_ids, manifest, explanations, flags)
    assert any("explanations staged for held questions: Q-q006" in f for f in failures)


def test_reformatted_site_file_fails_on_blob():
    index, site_ids, manifest, explanations, flags = _good()
    failures = check_package(
        index, site_ids, manifest, explanations, flags,
        pinned_site_blob="abc123", staged_site_blob="def456",
    )
    assert any("site file blob differs" in f for f in failures)


def test_reformatted_site_file_fails_on_size():
    index, site_ids, manifest, explanations, flags = _good()
    failures = check_package(
        index, site_ids, manifest, explanations, flags,
        pinned_site_bytes=400630, staged_site_bytes=300394,
    )
    assert any("site file size differs" in f for f in failures)


def test_site_file_missing_exported_question_fails():
    index, site_ids, manifest, explanations, flags = _good()
    failures = check_package(index, site_ids[:-1], manifest, explanations, flags)
    assert any("exported questions missing from the site file: Q-q005" in f for f in failures)


def test_site_file_with_duplicate_question_fails():
    index, site_ids, manifest, explanations, flags = _good()
    failures = check_package(
        index, site_ids + ["Q-q003"], manifest, explanations, flags
    )
    assert any("site file has duplicate questions: Q-q003" in f for f in failures)


def test_pending_question_without_reason_fails():
    index, site_ids, manifest, explanations, flags = _good()
    manifest["pending_reasons"] = {}
    failures = check_package(index, site_ids, manifest, explanations, flags)
    assert any("pending questions without a reason: Q-q005" in f for f in failures)


def test_explanation_for_unknown_question_fails():
    index, site_ids, manifest, explanations, flags = _good()
    explanations = explanations | {"Q-q999"}
    failures = check_package(index, site_ids, manifest, explanations, flags)
    assert any("explanations staged for unknown questions: Q-q999" in f for f in failures)


def test_flag_on_unknown_question_fails():
    index, site_ids, manifest, explanations, flags = _good()
    flags["Q-q999"] = ["domain_unmapped"]
    failures = check_package(index, site_ids, manifest, explanations, flags)
    assert any("flags refer to unknown questions: Q-q999" in f for f in failures)


def test_index_that_does_not_reconcile_fails():
    index, site_ids, manifest, explanations, flags = _good()
    index["incoming"] = 8
    failures = check_package(index, site_ids, manifest, explanations, flags)
    assert any("does not reconcile" in f for f in failures)
