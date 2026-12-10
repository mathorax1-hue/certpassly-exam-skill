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
    assert any("explanations staged for questions that are not in the index: Q-q999"
               in f for f in failures)


def test_flag_on_unknown_question_fails():
    index, site_ids, manifest, explanations, flags = _good()
    flags["Q-q999"] = ["domain_unmapped"]
    failures = check_package(index, site_ids, manifest, explanations, flags)
    assert any("shipped flags refer to questions that are not in the index: Q-q999"
               in f for f in failures)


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


# --- t69u verifier extensions: duplicates, hold evidence, receipts ---


def test_nse4_current_manifest_held_list_fails():
    # t69u package check: NSE4 run 47709169927, incoming 84, exported
    # 38, index held 46, but the manifest held list names 4 exported
    # questions (q031, q037, q041, q046) and omits all 46 true holds.
    index = {
        "exported": {"NSE4-q%03d" % i for i in range(1, 39)},
        "held": {"NSE4-q%03d" % i for i in range(39, 85)},
        "incoming": 84,
    }
    manifest = {
        "held_items": ["NSE4-q031", "NSE4-q037", "NSE4-q041", "NSE4-q046"],
        "pending_items": ["NSE4-q031", "NSE4-q037", "NSE4-q041", "NSE4-q046"],
        "pending_reasons": {q: "explanation missing" for q in
                            ["NSE4-q031", "NSE4-q037", "NSE4-q041", "NSE4-q046"]},
    }
    failures = check_package(
        index,
        sorted(index["exported"]),
        manifest,
        set(index["exported"]) - {"NSE4-q031", "NSE4-q037", "NSE4-q041", "NSE4-q046"},
        None,
    )
    assert any("manifest holds exported questions" in f for f in failures)
    assert any("manifest omits held questions" in f for f in failures)


def test_sc900_current_manifest_held_list_fails():
    # t69u package check: SC-900 run 47708127765, incoming 253,
    # exported 185, index held 68, but the manifest held list names
    # 6 exported questions and omits all 68 true holds.
    index = {
        "exported": {"SC-q%03d" % i for i in range(1, 186)},
        "held": {"SC-q%03d" % i for i in range(186, 254)},
        "incoming": 253,
    }
    manifest = {
        "held_items": ["SC-q092", "SC-q112", "SC-q142", "SC-q186", "SC-q222", "SC-q228"],
        "pending_items": ["SC-q092", "SC-q112", "SC-q142", "SC-q186", "SC-q222", "SC-q228"],
        "pending_reasons": {q: "explanation missing" for q in
                            ["SC-q092", "SC-q112", "SC-q142", "SC-q186", "SC-q222", "SC-q228"]},
    }
    failures = check_package(
        index,
        sorted(index["exported"]),
        manifest,
        set(index["exported"]) - {"SC-q092", "SC-q112", "SC-q142", "SC-q186", "SC-q222", "SC-q228"},
        None,
    )
    assert any("manifest holds exported questions" in f for f in failures)
    assert any("manifest omits held questions" in f for f in failures)


def test_pilot_duplicate_q076_passes_as_hold_evidence():
    # t69u package check: pilot 2V0-21.23, incoming 109 rows, exported
    # 107, held rows q022 and q077, plus removed exact duplicate q076
    # of q032. The manifest held list names all three. The source has
    # 110 records: 109 index rows (all numbers 1..110 except the
    # duplicate 76) plus the removed duplicate.
    index = {
        "exported": {"P-q%03d" % i for i in range(1, 111)
                     if i not in (22, 76, 77)},
        "held": {"P-q022", "P-q077"},
        "incoming": 109,
    }
    site_ids = sorted(index["exported"])
    manifest = {
        "held_items": ["P-q022", "P-q076", "P-q077"],
        "pending_items": [],
        "pending_reasons": {},
    }
    duplicates = {"P-q076": {"retained": "P-q032", "reason": "exact duplicate of P-q032"}}
    failures = check_package(index, site_ids, manifest, set(site_ids),
                             None, duplicates=duplicates)
    assert failures == []


def test_adv_admin_duplicates_pass():
    # t69u package check: ADV-ADMIN, incoming 319 rows, exported 318,
    # held row q287, plus removed exact duplicates q181 of q179 and
    # q182 of q180. Manifest held list names all three. The source has
    # 321 records: 319 index rows (all numbers 1..321 except the two
    # duplicates) plus the removed duplicates.
    index = {
        "exported": {"A-q%03d" % i for i in range(1, 322)
                     if i not in (181, 182, 287)},
        "held": {"A-q287"},
        "incoming": 319,
    }
    site_ids = sorted(index["exported"])
    manifest = {
        "held_items": ["A-q287", "A-q181", "A-q182"],
        "pending_items": [],
        "pending_reasons": {},
    }
    duplicates = {
        "A-q181": {"retained": "A-q179", "reason": "exact duplicate of A-q179"},
        "A-q182": {"retained": "A-q180", "reason": "exact duplicate of A-q180"},
    }
    failures = check_package(index, site_ids, manifest, set(site_ids),
                             None, duplicates=duplicates)
    assert failures == []


def test_duplicate_without_retained_row_or_reason_fails():
    index, site_ids, manifest, explanations, flags = _good()
    manifest["held_items"] = ["Q-q006", "Q-q007", "Q-q008"]
    duplicates = {"Q-q008": {"retained": "Q-q999", "reason": ""}}
    failures = check_package(index, site_ids, manifest, explanations, flags,
                             duplicates=duplicates)
    assert any("removed duplicate Q-q008 does not link to an indexed question"
               in f for f in failures)
    assert any("removed duplicate Q-q008 has no reason" in f for f in failures)


def test_duplicate_that_is_also_exported_fails():
    index, site_ids, manifest, explanations, flags = _good()
    manifest["held_items"] = ["Q-q006", "Q-q007", "Q-q002"]
    duplicates = {"Q-q002": {"retained": "Q-q001", "reason": "exact duplicate"}}
    failures = check_package(index, site_ids, manifest, explanations, flags,
                             duplicates=duplicates)
    assert any("removed duplicate Q-q002 is also an index row" in f for f in failures)
    assert any("removed duplicate Q-q002 is also in the site file" in f for f in failures)


def test_saa_c03_hold_evidence_flags_pass():
    # t69u SAA-C03 T03: 12 held_no_explanation flags name held
    # questions absent from the site file. They are hold evidence,
    # not shipped flags, so the package passes the flag check.
    index, site_ids, manifest, explanations, flags = _good()
    flags = {
        "Q-q001": ["domain_unmapped"],
        "Q-q005": ["held_no_explanation"],
        "Q-q006": ["held_no_explanation"],
        "Q-q007": ["held_no_explanation"],
    }
    failures = check_package(index, site_ids, manifest, explanations, flags)
    assert failures == []


def test_shipped_flag_on_held_question_fails():
    # A shipped flag (domain_unmapped) naming a held question counts
    # that question as shipped while it is held.
    index, site_ids, manifest, explanations, flags = _good()
    flags["Q-q006"] = ["domain_unmapped"]
    failures = check_package(index, site_ids, manifest, explanations, flags)
    assert any("shipped flags refer to held questions: Q-q006" in f for f in failures)


def test_hold_evidence_flag_on_unknown_question_fails():
    index, site_ids, manifest, explanations, flags = _good()
    flags["Q-q999"] = ["held_no_explanation"]
    failures = check_package(index, site_ids, manifest, explanations, flags)
    assert any("hold-evidence flags refer to questions that are not in the index: Q-q999"
               in f for f in failures)


def test_pending_held_question_fails_as_held_not_unknown():
    index, site_ids, manifest, explanations, flags = _good()
    manifest["pending_items"] = ["Q-q006"]
    manifest["pending_reasons"] = {"Q-q006": "explanation missing"}
    failures = check_package(index, site_ids, manifest, explanations, flags)
    assert any("manifest pending lists held questions: Q-q006" in f for f in failures)


def test_site_file_with_held_question_fails_as_held():
    index, site_ids, manifest, explanations, flags = _good()
    failures = check_package(index, site_ids + ["Q-q006"], manifest,
                             explanations, flags)
    assert any("site file has held questions: Q-q006" in f for f in failures)


def test_site_file_with_unknown_question_fails_as_unknown():
    index, site_ids, manifest, explanations, flags = _good()
    failures = check_package(index, site_ids + ["Q-q999"], manifest,
                             explanations, flags)
    assert any("site file has questions that are not in the index: Q-q999"
               in f for f in failures)


def test_receipt_count_mismatch_fails():
    index, site_ids, manifest, explanations, flags = _good()
    receipts = {"manifest_count": 784, "actual_files": ["r1.txt", "r2.txt"]}
    failures = check_package(index, site_ids, manifest, explanations, flags,
                             receipts=receipts)
    assert any("receipt inventory count differs: manifest claims 784 receipt files, found 2"
               in f for f in failures)


def test_receipt_inventory_match_passes():
    index, site_ids, manifest, explanations, flags = _good()
    receipts = {"manifest_count": 2, "manifest_files": ["r1.txt", "r2.txt"],
                "actual_files": ["r1.txt", "r2.txt"]}
    failures = check_package(index, site_ids, manifest, explanations, flags,
                             receipts=receipts)
    assert failures == []


def test_receipt_file_claimed_but_missing_fails():
    index, site_ids, manifest, explanations, flags = _good()
    receipts = {"manifest_files": ["r1.txt", "r2.txt", "r3.txt"],
                "actual_files": ["r1.txt", "r2.txt"]}
    failures = check_package(index, site_ids, manifest, explanations, flags,
                             receipts=receipts)
    assert any("receipt files claimed in the manifest are missing: r3.txt"
               in f for f in failures)


def test_cli_pass_and_fail(tmp_path):
    # The CLI reads JSON files, computes the staged site blob itself,
    # and exits 0 on PASS, 1 on FAIL.
    import json
    from check_package_integrity import main
    index, site_ids, manifest, explanations, flags = _good()
    site_data = {"questions": [{"question_key": q} for q in site_ids]}
    files = {
        "index.json": {"exported": sorted(index["exported"]),
                       "held": sorted(index["held"]),
                       "incoming": index["incoming"]},
        "site.json": site_data,
        "manifest.json": manifest,
        "explanations.json": sorted(explanations),
        "flags.json": flags,
    }
    for name, data in files.items():
        (tmp_path / name).write_text(json.dumps(data), encoding="utf-8")
    argv = ["--index", str(tmp_path / "index.json"),
            "--site", str(tmp_path / "site.json"),
            "--manifest", str(tmp_path / "manifest.json"),
            "--explanations", str(tmp_path / "explanations.json"),
            "--flags", str(tmp_path / "flags.json")]
    assert main(argv) == 0
    # A reformatted site file (same IDs, different bytes) fails on
    # the blob check when the pinned blob is given.
    import hashlib
    site_bytes = (tmp_path / "site.json").read_bytes()
    pinned = hashlib.sha1(b"blob %d\0" % len(site_bytes) + site_bytes).hexdigest()
    (tmp_path / "site.json").write_text(json.dumps(site_data, indent=2),
                                        encoding="utf-8")
    assert main(argv + ["--pinned-site-blob", pinned]) == 1
