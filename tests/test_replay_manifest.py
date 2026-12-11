"""MM-05: validate the offline replay evidence manifest.

The manifest ties one fully executed replay result set to one
inspectable integration tree. Every check here reads only ids, counts,
reasons and hashes from replay-manifest.json and the replay output
files in tests/golden_replay_outputs/. No question text, stems, options
or answer keys are involved.
"""
import hashlib
import json
import re
from pathlib import Path

HERE = Path(__file__).parent
GOLDEN = HERE / "golden_replay_outputs"

EXPECTED_SCENARIOS = {
    "slack-original",
    "slack-alt",
    "aigp",
    "cpq",
    "ap-204",
    "cissp",
    "cisa",
}
EXPECTED_STATUSES = {"full", "partial", "reconstructed", "blocked"}
# Integration tree the fresh replays in this manifest ran against.
INTEGRATION_SHA = "9d6eebfa445fe7f322f63cbed7eb0db71ed896ef"
HEX64 = re.compile(r"^[0-9a-f]{64}$")
HEX40 = re.compile(r"^[0-9a-f]{40}$")


def load_manifest():
    with open(GOLDEN / "replay-manifest.json", encoding="utf-8") as f:
        return json.load(f)


def load_replay(name):
    with open(GOLDEN / name, encoding="utf-8") as f:
        return json.load(f)


def sha256_file(path):
    h = hashlib.sha256()
    with open(path, "rb") as f:
        for chunk in iter(lambda: f.read(1 << 20), b""):
            h.update(chunk)
    return h.hexdigest()


def test_manifest_shape():
    manifest = load_manifest()
    assert manifest["item"] == "MM-05"
    assert manifest["integration"]["sha"] == INTEGRATION_SHA
    assert HEX40.match(manifest["integration"]["sha"])
    assert set(manifest["scenarios"]) == EXPECTED_SCENARIOS
    for name, sc in manifest["scenarios"].items():
        assert sc["status"] in EXPECTED_STATUSES, name
        assert sc["run_id"], name
        assert isinstance(sc["run_id"], str), name
        assert sc["command"], name
        assert sc["dispositions"], name
        assert sc["inputs"], name
        for entry in sc["inputs"]:
            assert entry["path"], name
            assert HEX64.match(entry["sha256"]), (name, entry["path"])
        assert sc["outputs"], name
        for entry in sc["outputs"]:
            assert entry["path"], name
            assert HEX64.match(entry["sha256"]), (name, entry["path"])
        out_path = GOLDEN / Path(entry["path"]).name
        assert out_path.is_file(), (name, entry["path"])
        assert sha256_file(out_path) == entry["sha256"], name


def test_slack_pair_held_in_both_snapshots():
    manifest = load_manifest()
    for name, prefix in [
        ("slack-original", "SLACK-ADMN-201"),
        ("slack-alt", "SLACK-ADMN-201-ALT-QNUTQSS"),
    ]:
        sc = manifest["scenarios"][name]
        assert sc["status"] == "full"
        assert sc["dispositions"]["validator_result"] == "PASS"
        assert sc["dispositions"]["questions"] == 177
        assert sc["dispositions"]["holds"] == 2
        assert sc["dispositions"]["held_ids"] == [
            prefix + "-q012",
            prefix + "-q151",
        ]
        assert sc["dispositions"]["held_reasons"] == {
            prefix + "-q012": "held_validate_site",
            prefix + "-q151": "held_validate_site",
        }
        # Each held item's error names its partner, so each held item
        # carries its own reason.
        errors = sc["dispositions"]["errors"]
        assert len(errors) == 2
        assert prefix + "-q151" in errors[0]
        assert prefix + "-q012" in errors[1]
        replay = load_replay(
            "slack-original-replay.json" if name == "slack-original"
            else "slack-alt-replay.json")
        assert replay["held_ids"] == sc["dispositions"]["held_ids"]


def test_aigp_case_study_links_and_counts():
    manifest = load_manifest()
    sc = manifest["scenarios"]["aigp"]
    assert sc["status"] == "full"
    disp = sc["dispositions"]
    assert disp["export_exit"] == 0
    assert disp["detected"] == 218
    assert disp["held"] == 4
    assert disp["types"] == {
        "single_choice": 168,
        "case_study_group": 39,
        "multiple_select": 11,
    }
    assert disp["case_study_group"] == 39
    assert disp["distinct_cases"] == 11
    assert disp["case_sizes_sorted"] == [1, 2, 2, 3, 3, 3, 4, 5, 5, 5, 6]
    assert disp["fidelity"] == {
        "total": 219, "exported": 218, "held": 1, "held_ids": ["AIGP-q063"],
    }
    assert disp["validator_result"] == "PASS"
    assert disp["validator_questions"] == 218
    assert disp["validator_holds"] == 0

    replay = load_replay("aigp-replay.json")
    case = replay["case_study"]
    assert case["count"] == 39
    assert case["cases"] == 11
    assert case["all_child_type_single_choice"] is True
    assert case["all_have_case_study_block"] is True
    # Children link to their parent case: every case-study child id sits
    # in exactly one case group, and the groups cover all 39 children.
    groups = case["groups"]
    assert len(groups) == 11
    grouped = [qid for g in groups for qid in g["question_ids"]]
    assert len(grouped) == 39
    assert len(set(grouped)) == 39
    assert sorted(grouped) == sorted(case["ids"])
    assert sorted(len(g["question_ids"]) for g in groups) == [
        1, 2, 2, 3, 3, 3, 4, 5, 5, 5, 6,
    ]
    # Each group is one parent case, identified only by its hash.
    assert len({g["case_sha256"] for g in groups}) == 11
    for g in groups:
        assert HEX64.match(g["case_sha256"])
    # All 39 previously held ids are present in the replay site file.
    assert case["previously_held_count"] == 39
    assert case["previously_held_present"] is True


def test_cpq_reconciliation():
    manifest = load_manifest()
    sc = manifest["scenarios"]["cpq"]
    assert sc["status"] == "full"
    disp = sc["dispositions"]
    assert disp["held_count"] == 4
    assert disp["flagged_count"] == 80
    assert disp["held_ids"] == [
        "SF-SALESFORCE-INDUSTRIES-CPQ-I2G1A5U-q014",
        "SF-SALESFORCE-INDUSTRIES-CPQ-I2G1A5U-q021",
        "SF-SALESFORCE-INDUSTRIES-CPQ-I2G1A5U-q029",
        "SF-SALESFORCE-INDUSTRIES-CPQ-I2G1A5U-q049",
    ]
    focus = disp["focus_held"]
    assert focus["id"] == "SF-SALESFORCE-INDUSTRIES-CPQ-I2G1A5U-q029"
    assert focus["reason"] == "ocr_low"
    assert focus["stage"] == "export"


def test_ap204_reconciliation():
    manifest = load_manifest()
    sc = manifest["scenarios"]["ap-204"]
    assert sc["status"] == "full"
    disp = sc["dispositions"]
    assert disp["held_count"] == 8
    assert disp["flagged_count"] == 65
    assert "AP-204-q022" in disp["held_ids"]
    focus = disp["focus_held"]
    assert focus["id"] == "AP-204-q022"
    assert focus["reason"] == "answer_count_mismatch"
    assert focus["stage"] == "export"


def test_cissp_reconciliation():
    manifest = load_manifest()
    sc = manifest["scenarios"]["cissp"]
    assert sc["status"] == "partial"
    disp = sc["dispositions"]
    assert disp["held_count"] == 38
    assert disp["flagged_count"] == 1449
    assert len(disp["held_ids"]) == 38
    assert "CISSP-q904" in disp["held_ids"]
    assert "CISSP-q004" not in disp["held_ids"]
    focus = disp["focus_held"]
    assert focus["id"] == "CISSP-q904"
    assert focus["reason"] == "held"
    shipped = disp["focus_shipped"]
    assert shipped["id"] == "CISSP-q004"
    assert shipped["in_flagged"] is True
    assert shipped["in_held"] is False


def test_cisa_reconciliation():
    manifest = load_manifest()
    sc = manifest["scenarios"]["cisa"]
    assert sc["status"] == "reconstructed"
    disp = sc["dispositions"]
    assert disp["held_count"] == 622
    assert disp["flagged_count"] == 974
    assert len(disp["held_ids"]) == 622
    assert "CISA-q1439" in disp["held_ids"]
    focus = disp["focus_held"]
    assert focus["id"] == "CISA-q1439"
    assert focus["reason"] == "answer_count_mismatch"
    assert focus["stage"] == "export"
    assert disp["held_equals_index_held"] is True
    assert disp["flagged_equals_index_exported"] is True


def test_blocked_scenarios_carry_no_pass():
    manifest = load_manifest()
    for name, sc in manifest["scenarios"].items():
        if sc["status"] == "blocked":
            assert sc["replay_pass"] is False, name
            assert sc["proven"] is False, name
            assert sc["dispositions"].get("proven") is False, name
            assert "held_ids" not in sc["dispositions"], name


def test_manifest_sha256():
    with open(GOLDEN / "replay-manifest.json", encoding="utf-8") as f:
        text = f.read()
    data = json.loads(text)
    claimed = data.pop("manifest_sha256")
    assert HEX64.match(claimed)
    body = json.dumps(data, sort_keys=True, indent=2, ensure_ascii=False) + "\n"
    assert hashlib.sha256(body.encode("utf-8")).hexdigest() == claimed
