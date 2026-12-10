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


def _cli_inputs(tmp_path, manifest=None, with_flags=True, with_receipts=True,
                with_pinned=True, researched=None, site_ids=None,
                index=None, explanations=None, declare_hash=True):
    """Write a good CLI input set; return the argv list.

    The manifest declares the staged site SHA-256 and Git blob
    computed from the written site file, and --pinned-site-blob
    and --pinned-site-sha256 name the same values, so the good
    set passes. Each caller overrides one piece to build a
    failure fixture. declare_hash=False leaves site_file out of
    the manifest entirely.
    """
    import json
    import hashlib
    base_index, base_site, base_manifest, base_expl, base_flags = _good()
    index = base_index if index is None else index
    site_ids = base_site if site_ids is None else site_ids
    manifest = dict(base_manifest if manifest is None else manifest)
    explanations = base_expl if explanations is None else explanations
    site_data = {"questions": [{"question_key": q} for q in site_ids]}
    site_bytes = json.dumps(site_data).encode("utf-8")
    (tmp_path / "site.json").write_bytes(site_bytes)
    blob = hashlib.sha1(b"blob %d\0" % len(site_bytes) + site_bytes).hexdigest()
    sha256 = hashlib.sha256(site_bytes).hexdigest()
    if declare_hash:
        manifest.setdefault("site_file", {"sha256": sha256, "git_blob": blob})
    (tmp_path / "index.json").write_text(json.dumps({
        "exported": sorted(index["exported"]),
        "held": sorted(index["held"]),
        "incoming": index.get("incoming")}), encoding="utf-8")
    (tmp_path / "manifest.json").write_text(json.dumps(manifest), encoding="utf-8")
    (tmp_path / "explanations.json").write_text(
        json.dumps(sorted(explanations)), encoding="utf-8")
    argv = ["--index", str(tmp_path / "index.json"),
            "--site", str(tmp_path / "site.json"),
            "--manifest", str(tmp_path / "manifest.json"),
            "--explanations", str(tmp_path / "explanations.json")]
    if with_flags:
        (tmp_path / "flags.json").write_text(json.dumps(base_flags), encoding="utf-8")
        argv += ["--flags", str(tmp_path / "flags.json")]
    if with_receipts:
        (tmp_path / "receipts.json").write_text(json.dumps({
            "manifest_count": 2, "manifest_files": ["r1.txt", "r2.txt"],
            "actual_files": ["r1.txt", "r2.txt"]}), encoding="utf-8")
        argv += ["--receipts", str(tmp_path / "receipts.json")]
    if with_pinned:
        argv += ["--pinned-site-blob", blob,
                 "--pinned-site-sha256", sha256]
    if researched is not None:
        (tmp_path / "researched-keys.json").write_text(
            json.dumps(researched), encoding="utf-8")
        argv += ["--researched-keys", str(tmp_path / "researched-keys.json")]
    return argv


def test_cli_pass_and_fail(tmp_path):
    # The CLI reads JSON files, computes the staged site blob and
    # SHA-256 itself, and exits 0 on PASS, 1 on FAIL. Flags,
    # receipts and the pinned site blob are mandatory inputs.
    import json
    from check_package_integrity import main
    argv = _cli_inputs(tmp_path)
    assert main(argv) == 0
    # A reformatted site file (same IDs, different bytes) fails on
    # the blob and hash checks when the pinned values are given.
    index, site_ids, manifest, explanations, flags = _good()
    site_data = {"questions": [{"question_key": q} for q in site_ids]}
    (tmp_path / "site.json").write_text(json.dumps(site_data, indent=2),
                                        encoding="utf-8")
    assert main(argv) == 1


def test_empty_package_input_fails():
    index = {"exported": set(), "held": set(), "incoming": 0}
    manifest = {"held_items": [], "pending_items": [], "pending_reasons": {}}
    failures = check_package(index, [], manifest, set())
    assert any("empty package input" in f for f in failures)


def test_declared_sha256_mismatch_fails():
    index, site_ids, manifest, explanations, flags = _good()
    failures = check_package(index, site_ids, manifest, explanations, flags,
                             declared_site_sha256="0" * 64,
                             staged_site_sha256="1" * 64)
    assert any("declared site SHA-256" in f for f in failures)


def test_declared_blob_mismatch_fails():
    index, site_ids, manifest, explanations, flags = _good()
    failures = check_package(index, site_ids, manifest, explanations, flags,
                             declared_site_blob="a" * 40,
                             staged_site_blob="b" * 40)
    assert any("declared site Git blob" in f for f in failures)


def test_applied_shipped_mismatch_fails():
    index, site_ids, manifest, explanations, flags = _good()
    researched = {"keys": [{"question_id": "Q-q001"},
                           {"question_id": "Q-q009"}]}
    failures = check_package(index, site_ids, manifest, explanations, flags,
                             researched_keys=researched,
                             declared_applied_shipped=99)
    assert any("declared applied_shipped 99 does not match the applied keys "
               "in the site file (1)" in f for f in failures)


def test_applied_shipped_match_passes():
    index, site_ids, manifest, explanations, flags = _good()
    researched = {"keys": [{"question_id": "Q-q001"},
                           {"question_id": "Q-q002"}],
                  "not_applied_ids": ["Q-q009"]}
    failures = check_package(index, site_ids, manifest, explanations, flags,
                             researched_keys=researched,
                             declared_applied_shipped=2)
    assert failures == []


def test_applied_not_applied_bare_vs_full():
    # CISSP shape: the overlay carries decided keys bare while the
    # manifest lists not_applied_ids full. The not_applied keys
    # must still be excluded: decided q001, q002, q009; q009 not
    # applied; q001 and q002 in the site file, so computed is 2.
    index, site_ids, manifest, explanations, flags = _good()
    manifest = dict(manifest)
    manifest["researched_keys"] = {"not_applied_ids": ["Q-q009"]}
    researched = {"keys": [{"question_id": "q001"},
                           {"question_id": "q002"},
                           {"question_id": "q009"}]}
    failures = check_package(
        index, site_ids, manifest, explanations, flags,
        researched_keys=researched, declared_applied_shipped=2,
        aliases={"q001": "Q-q001", "q002": "Q-q002", "q009": "Q-q009"})
    assert failures == []
    failures = check_package(
        index, site_ids, manifest, explanations, flags,
        researched_keys=researched, declared_applied_shipped=3,
        aliases={"q001": "Q-q001", "q002": "Q-q002", "q009": "Q-q009"})
    assert any("declared applied_shipped 3 does not match the applied keys "
               "in the site file (2)" in f for f in failures)


def test_applied_bare_id_without_alias_fails():
    index, site_ids, manifest, explanations, flags = _good()
    researched = {"keys": [{"question_id": "q001"}]}
    failures = check_package(index, site_ids, manifest, explanations, flags,
                             researched_keys=researched,
                             declared_applied_shipped=0)
    assert any("quarantined" in f for f in failures)


def test_pending_items_as_dicts_with_inline_reasons_pass():
    # The corrected manifests list pending items as dicts with
    # question_id and reason, and carry no pending_reasons map.
    index, site_ids, manifest, explanations, flags = _good()
    manifest = dict(manifest)
    manifest["pending_items"] = [
        {"question_id": "Q-q005",
         "reason": "no official source settles the key"}]
    manifest["pending_reasons"] = {}
    failures = check_package(index, site_ids, manifest, explanations, flags)
    assert failures == []


def test_cli_empty_input_fails(tmp_path):
    # The verdict probe shape: empty site/index/explanations, a
    # deliberately wrong declared SHA-256, applied_shipped 99, no
    # pinned flags or receipts. Before the fix it returned PASS.
    from check_package_integrity import run_cli
    empty_index = {"exported": set(), "held": set(), "incoming": 0}
    manifest = {"held_items": [], "pending_items": [], "pending_reasons": {},
                "site_file": {"sha256": "f" * 64, "git_blob": "f" * 40},
                "researched_keys": {"applied_shipped": 99}}
    argv = _cli_inputs(tmp_path, manifest=manifest, index=empty_index,
                       site_ids=[], explanations=set(),
                       with_flags=False, with_receipts=False,
                       with_pinned=False)
    result = run_cli(argv)
    assert result["exit_code"] == 1
    joined = "\n".join(result["failures"])
    assert "empty package input" in joined
    assert "declared site SHA-256" in joined
    assert "declared site Git blob" in joined
    assert "declared applied_shipped 99" in joined
    assert "flags input missing" in joined
    assert "receipts input missing" in joined
    assert "pinned site blob missing" in joined
    assert "researched keys input missing" in joined


def test_cli_zero_files_fails(tmp_path):
    # Zero questions, zero index rows, zero explanations: the
    # package fails even when the declared hash matches the empty
    # staged file, because an empty package is not a pass.
    from check_package_integrity import run_cli
    empty_index = {"exported": set(), "held": set(), "incoming": 0}
    argv = _cli_inputs(tmp_path, index=empty_index, site_ids=[],
                       explanations=set())
    result = run_cli(argv)
    assert result["exit_code"] == 1
    assert any("empty package input" in f for f in result["failures"])


def test_cli_wrong_declared_sha256_fails(tmp_path):
    from check_package_integrity import run_cli
    index, site_ids, manifest, explanations, flags = _good()
    manifest = dict(manifest)
    manifest["site_file"] = {"sha256": "0" * 64, "git_blob": "0" * 40}
    result = run_cli(_cli_inputs(tmp_path, manifest=manifest))
    assert result["exit_code"] == 1
    assert any("declared site SHA-256" in f for f in result["failures"])
    assert any("declared site Git blob" in f for f in result["failures"])


def test_cli_missing_declared_hash_fails(tmp_path):
    # No site_file at all in the manifest: the declared hash is
    # mandatory, so the package fails.
    from check_package_integrity import run_cli
    result = run_cli(_cli_inputs(tmp_path, declare_hash=False))
    assert result["exit_code"] == 1
    assert any("manifest declares no site SHA-256" in f for f in result["failures"])
    assert any("manifest declares no site Git blob" in f for f in result["failures"])


def test_cli_applied_shipped_99_fails(tmp_path):
    # Three decided keys, none in the site file, declared 99.
    from check_package_integrity import run_cli
    researched = {"keys": [{"question_id": "Q-q101"},
                           {"question_id": "Q-q102"},
                           {"question_id": "Q-q103"}],
                  "not_applied_ids": []}
    index, site_ids, manifest, explanations, flags = _good()
    manifest = dict(manifest)
    manifest["researched_keys"] = {"applied_shipped": 99}
    result = run_cli(_cli_inputs(tmp_path, manifest=manifest,
                                 researched=researched))
    assert result["exit_code"] == 1
    assert any("declared applied_shipped 99 does not match the applied keys "
               "in the site file (0)" in f for f in result["failures"])


def test_cli_applied_shipped_match_passes(tmp_path):
    # Two decided keys, both in the site file, declared 2.
    from check_package_integrity import run_cli
    researched = {"keys": [{"question_id": "Q-q001"},
                           {"question_id": "Q-q002"}]}
    index, site_ids, manifest, explanations, flags = _good()
    manifest = dict(manifest)
    manifest["researched_keys"] = {"applied_shipped": 2}
    result = run_cli(_cli_inputs(tmp_path, manifest=manifest,
                                 researched=researched))
    assert result["exit_code"] == 0, result["failures"]


def test_cli_missing_flags_fails(tmp_path):
    from check_package_integrity import run_cli
    result = run_cli(_cli_inputs(tmp_path, with_flags=False))
    assert result["exit_code"] == 1
    assert any("flags input missing" in f for f in result["failures"])


def test_cli_missing_receipts_fails(tmp_path):
    from check_package_integrity import run_cli
    result = run_cli(_cli_inputs(tmp_path, with_receipts=False))
    assert result["exit_code"] == 1
    assert any("receipts input missing" in f for f in result["failures"])


def test_cli_missing_pinned_blob_fails(tmp_path):
    from check_package_integrity import run_cli
    result = run_cli(_cli_inputs(tmp_path, with_pinned=False))
    assert result["exit_code"] == 1
    assert any("pinned site blob missing" in f for f in result["failures"])


def test_cli_blob_sha_spelling_passes(tmp_path):
    # The pilot manifest declares the blob under "blob_sha"
    # instead of "git_blob"; both spellings are accepted.
    from check_package_integrity import run_cli
    index, site_ids, manifest, explanations, flags = _good()
    manifest = dict(manifest)
    import json
    import hashlib
    site_data = {"questions": [{"question_key": q} for q in site_ids]}
    site_bytes = json.dumps(site_data).encode("utf-8")
    blob = hashlib.sha1(b"blob %d\0" % len(site_bytes) + site_bytes).hexdigest()
    sha256 = hashlib.sha256(site_bytes).hexdigest()
    manifest["site_file"] = {"sha256": sha256, "blob_sha": blob}
    result = run_cli(_cli_inputs(tmp_path, manifest=manifest,
                                 declare_hash=False))
    assert result["exit_code"] == 0, result["failures"]


def test_flag_named_held_is_hold_evidence():
    # The pilot flags file records a removed duplicate with
    # status "held"; the bare name "held" is hold evidence, not a
    # shipped flag.
    from check_package_integrity import flag_split
    shipped, hold, _, _ = flag_split(
        {"Q-q076": ["held"]}, {"Q-q001"}, {"Q-q076"}, prefix="Q-")
    assert hold == {"Q-q076"}
    assert shipped == set()


def test_hold_evidence_flag_on_removed_duplicate_passes():
    # The pilot q076 is a removed duplicate with a "held" flag.
    # The flag is hold evidence for the duplicate, not a flag on
    # an unknown question.
    index, site_ids, manifest, explanations, flags = _good()
    manifest = dict(manifest,
                    held_items=["Q-q006", "Q-q007", "Q-q008"])
    duplicates = {"Q-q008": {"retained": "Q-q001", "reason": "exact duplicate"}}
    flags = dict(flags)
    flags["Q-q008"] = ["held"]
    failures = check_package(index, site_ids, manifest, explanations, flags,
                             duplicates=duplicates)
    assert failures == []


def test_incoming_reconciles_with_removed_duplicates():
    # "incoming" is the index row count: exported + held. A removed
    # duplicate is not an index row, so it is not added here; it
    # is named in the manifest held list instead (see the pilot
    # and ADV-ADMIN duplicate tests). The manifest in_count is a
    # separate number (rows + duplicates) the driver checks.
    index, site_ids, manifest, explanations, flags = _good()
    duplicates = {"Q-q008": {"retained": "Q-q001", "reason": "exact duplicate"}}
    manifest = dict(manifest,
                    held_items=["Q-q006", "Q-q007", "Q-q008"])
    failures = check_package(index, site_ids, manifest, explanations, flags,
                             duplicates=duplicates)
    assert failures == []
    index = dict(index, incoming=8)
    failures = check_package(index, site_ids, manifest, explanations, flags,
                             duplicates=duplicates)
    assert any("index does not reconcile" in f for f in failures)
