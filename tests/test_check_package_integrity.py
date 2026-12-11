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


def test_manifest_bare_ids_normalize_when_one_prefix():
    # t60u P2-6: the CISSP package manifest lists its 38 held items
    # bare ("q110") while the run index lists them full
    # ("CISSP-q110"). With one shared index prefix the bare form
    # normalizes and the package passes.
    index = {
        "exported": {"CISSP-q001", "CISSP-q002", "CISSP-q003",
                     "CISSP-q004"},
        "held": {"CISSP-q110", "CISSP-q1166"},
        "incoming": 6,
    }
    manifest = {
        "held_items": ["q110", "q1166"],
        "pending_items": ["CISSP-q004"],
        "pending_reasons": {"q004": "no official source settles the key"},
    }
    failures = check_package(
        index,
        ["CISSP-q001", "CISSP-q002", "CISSP-q003", "CISSP-q004"],
        manifest,
        {"CISSP-q001", "CISSP-q002", "CISSP-q003"},
        {"CISSP-q004": ["domain_unmapped"]},
    )
    assert failures == []


def test_manifest_bare_id_does_not_match_across_prefixes():
    # t60u P2-6: when index IDs carry mixed prefixes a bare ID is
    # ambiguous, so it must fail rather than silently match the
    # wrong question.
    index = {
        "exported": {"CISSP-q004"},
        "held": {"OTHER-q004"},
        "incoming": 2,
    }
    manifest = {
        "held_items": ["q004"],
        "pending_items": [],
        "pending_reasons": {},
    }
    failures = check_package(index, ["CISSP-q004"], manifest,
                             {"CISSP-q004"}, None)
    assert any("manifest omits held questions: OTHER-q004" in f
               for f in failures)
    assert any("manifest holds exported questions: q004" in f
               for f in failures)


def test_full_ids_with_same_bare_suffix_stay_distinct():
    # t60u P2-6: "CISSP-q004" and "OTHER-q004" share the bare
    # suffix "q004" but are different questions; full IDs keep
    # them distinct.
    index = {
        "exported": {"CISSP-q004"},
        "held": {"OTHER-q004"},
        "incoming": 2,
    }
    manifest = {
        "held_items": ["OTHER-q004"],
        "pending_items": [],
        "pending_reasons": {},
    }
    failures = check_package(index, ["CISSP-q004"], manifest,
                             {"CISSP-q004"}, None)
    assert failures == []


def _duplicate_shape(flags):
    # Pilot shape with a synthetic prefix: TEST-q076 is a removed
    # exact duplicate of the exported TEST-q032, so it is in
    # neither the exported nor the held set. The index incoming
    # count covers index rows only, as in the stored pilot index.
    index = {
        "exported": {"TEST-q001", "TEST-q032"},
        "held": {"TEST-q006"},
        "incoming": 3,
    }
    manifest = {
        "held_items": ["TEST-q006"],
        "pending_items": [],
        "pending_reasons": {},
    }
    return check_package(
        index,
        ["TEST-q001", "TEST-q032"],
        manifest,
        {"TEST-q001", "TEST-q032"},
        flags,
    )


def test_typed_duplicate_of_hold_evidence_on_removed_duplicate_passes():
    # t124 item 1: the ledger records the removed duplicate as a
    # typed hold_evidence entry; the class is consumed and the
    # retained exported target proves the allowance.
    failures = _duplicate_shape({
        "TEST-q076": [{
            "name": "duplicate_of_q032",
            "class": "hold_evidence",
            "reason": "duplicate_of",
        }],
    })
    assert failures == []


def test_typed_duplicate_of_with_disposition_only_passes():
    # An entry-level disposition is accepted when no class is
    # given: removed_duplicate implies hold_evidence.
    failures = _duplicate_shape({
        "TEST-q076": [{
            "name": "duplicate_of_q032",
            "disposition": "removed_duplicate",
            "reason": "duplicate_of",
        }],
    })
    assert failures == []


def test_typed_duplicate_of_with_explicit_retained_id_passes():
    failures = _duplicate_shape({
        "TEST-q076": [{
            "name": "exact_duplicate",
            "class": "hold_evidence",
            "reason": "duplicate_of",
            "retained_id": "TEST-q032",
        }],
    })
    assert failures == []


def test_legacy_duplicate_of_string_on_removed_duplicate_fails():
    # The class must be consumed, not guessed from the name: an
    # untyped duplicate_of_* string gains no allowance.
    failures = _duplicate_shape({"TEST-q076": ["duplicate_of_q032"]})
    assert any(
        "flags refer to unknown questions: TEST-q076" in f for f in failures
    )


def test_typed_duplicate_of_retained_target_not_exported_fails():
    failures = _duplicate_shape({
        "TEST-q076": [{
            "name": "duplicate_of_q999",
            "class": "hold_evidence",
            "reason": "duplicate_of",
        }],
    })
    assert any(
        "retained question TEST-q999 is not exported" in f for f in failures
    )


def test_typed_duplicate_of_without_reason_fails():
    failures = _duplicate_shape({
        "TEST-q076": [{
            "name": "duplicate_of_q032",
            "class": "hold_evidence",
        }],
    })
    assert any("has no reason" in f for f in failures)


def test_shipped_typed_flag_on_held_question_fails():
    failures = _duplicate_shape({
        "TEST-q006": [{"name": "domain_unmapped", "class": "shipped"}],
    })
    assert any(
        "shipped flags refer to held questions: TEST-q006" in f
        for f in failures
    )


def test_shipped_typed_flag_on_unknown_question_fails():
    failures = _duplicate_shape({
        "TEST-q076": [{"name": "domain_unmapped", "class": "shipped"}],
    })
    assert any(
        "shipped flags refer to questions that are not in the index: "
        "TEST-q076" in f
        for f in failures
    )


def test_hold_evidence_typed_flag_on_exported_question_fails():
    failures = _duplicate_shape({
        "TEST-q001": [{"name": "held_no_source", "class": "hold_evidence"}],
    })
    assert any(
        "hold_evidence flags refer to exported questions: TEST-q001" in f
        for f in failures
    )


def test_hold_evidence_typed_flag_on_held_question_passes():
    failures = _duplicate_shape({
        "TEST-q006": [{"name": "held_no_source", "class": "hold_evidence"}],
        "TEST-q001": [{"name": "domain_unmapped", "class": "shipped"}],
    })
    assert failures == []


def test_pending_typed_flag_must_refer_to_exported_question():
    ok = _duplicate_shape({
        "TEST-q001": [{"name": "held_no_explanation", "class": "pending"}],
    })
    assert ok == []
    failures = _duplicate_shape({
        "TEST-q006": [{"name": "held_no_explanation", "class": "pending"}],
    })
    assert any(
        "pending flags refer to questions that are not exported: TEST-q006"
        in f
        for f in failures
    )


def test_malformed_or_unknown_class_flag_entry_fails():
    bad_entries = [
        42,
        {},
        {"class": "shipped"},
        {"name": "domain_unmapped"},
        {"name": "domain_unmapped", "class": "bogus"},
        {"name": "domain_unmapped", "class": "shipped",
         "disposition": "held"},
        {"name": "domain_unmapped", "disposition": "bogus"},
    ]
    for entry in bad_entries:
        failures = _duplicate_shape({"TEST-q001": [entry]})
        assert failures, entry
