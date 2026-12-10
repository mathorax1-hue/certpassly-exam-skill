"""Golden replay set (t60u step 4): the pinned expectations must hold.

The set is checked for internal consistency here: counts balance,
named IDs are unique and belong to the run, and the entries whose
full ID sets were verified end to end (CPQ) reconcile through the
reconciliation gate. The replay itself runs offline against the
stored files named in each entry; an intentional expectation change
needs the exact IDs, the reason, and the reviewer, recorded in
tests/golden_replay_set.py.

t73u: the SLACK and AIGP replays are no longer prose-only. Their
measured outputs are committed under tests/golden_replay_outputs/
(ids, counts and input blob SHAs only, no question text), and the
two tests below assert the pinned expectations equal those
committed outputs, so a pin can be recounted from the artifact.
"""

import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_reconciliation import check_reconciliation
from golden_replay_set import GOLDEN_REPLAY_SET

OUTPUTS = Path(__file__).resolve().parent / "golden_replay_outputs"


def _load_output(name):
    with open(OUTPUTS / name, encoding="utf-8") as fh:
        return json.load(fh)


def test_seven_runs_pinned():
    assert len(GOLDEN_REPLAY_SET) == 7
    assert [e["exam"] for e in GOLDEN_REPLAY_SET] == [
        "SLACK-ADMN-201", "SLACK-ADMN-201-ALT-QNUTQSS", "CKA", "AIGP",
        "AP-204", "SF-SALESFORCE-INDUSTRIES-CPQ-I2G1A5U", "CISSP",
    ]


def test_counts_balance_in_every_entry():
    for entry in GOLDEN_REPLAY_SET:
        stored = entry["stored"]
        if "incoming" in stored and "exported" in stored and "held" in stored:
            assert stored["exported"] + stored["held"] == stored["incoming"], entry["exam"]
        expected = entry["expected"]
        if "incoming" in stored and "exported" in expected and "held" in expected:
            assert expected["exported"] + expected["held"] == stored["incoming"], entry["exam"]


def test_named_ids_are_unique_and_prefixed():
    for entry in GOLDEN_REPLAY_SET:
        for key in ("validator_holds", "emitted_lab_ids", "held_ids",
                    "flagged_absent_ids", "shipped_flagged_ids",
                    "fidelity_held_ids"):
            ids = entry["expected"].get(key) or []
            assert len(ids) == len(set(ids)), (entry["exam"], key)
            for qid in ids:
                assert qid.startswith(entry["exam"].split("-ALT-")[0] + "-") or \
                    qid.startswith("CKA-") or qid.startswith("AIGP-") or \
                    qid.startswith("AP-204-") or qid.startswith("CISSP-") or \
                    qid.startswith("SF-SALESFORCE-INDUSTRIES-CPQ-I2G1A5U-"), \
                    (entry["exam"], qid)


def test_cka_lab_ids_are_twenty_five():
    cka = [e for e in GOLDEN_REPLAY_SET if e["exam"] == "CKA"][0]
    assert len(cka["expected"]["emitted_lab_ids"]) == 25
    assert cka["expected"]["emitted_lab_ids"][0] == "CKA-q023"
    assert cka["expected"]["emitted_lab_ids"][-1] == "CKA-q053"


def test_cpq_reconciles_through_the_gate():
    # Full ID sets verified this session: incoming q001-q084,
    # exported all but the four held, site 80, summary held 3
    # (stored) and flagged 81 (stored). The gate must pass the
    # stored record as-is except for the known summary defect:
    # the stored summary omits q029 from held and flags it.
    cpq = [e for e in GOLDEN_REPLAY_SET
           if e["exam"] == "SF-SALESFORCE-INDUSTRIES-CPQ-I2G1A5U"][0]
    prefix = cpq["exam"] + "-"
    incoming = {prefix + "q%03d" % n for n in range(1, 85)}
    held_ids = set(cpq["expected"]["held_ids"])
    exported = incoming - held_ids
    site = sorted(exported)
    stored_held = sorted(held_ids - {prefix + "q029"})
    stored_flagged = site + [prefix + "q029"]
    reasons = {qid: {"reason": code, "stage": "export"}
               for qid, code in cpq["expected"]["held_reasons"].items()}
    failures = check_reconciliation(incoming, exported, held_ids, [],
                                    site, stored_held, stored_flagged,
                                    reasons)
    assert failures, "the stored CPQ summary defect must fail the gate"
    assert any("q029" in f and "omits held" in f for f in failures), failures
    assert any("q029" in f and "absent from the site file" in f
               for f in failures), failures
    # The corrected summary (held 4, flagged 80) passes clean.
    corrected_held = sorted(held_ids)
    corrected_flagged = site
    assert check_reconciliation(incoming, exported, held_ids, [],
                                site, corrected_held, corrected_flagged,
                                reasons) == []


def test_ap204_held_ids_match_cannot_convert():
    ap204 = [e for e in GOLDEN_REPLAY_SET if e["exam"] == "AP-204"][0]
    held = ap204["expected"]["held_ids"]
    assert len(held) == 8
    assert "AP-204-q022" in held
    # 3 index rows plus 5 bare duplicates, per the stored
    # cannot-convert file (q032, q033, q061, q064, q073 bare).
    assert set(held) == {"AP-204-q022", "AP-204-q042", "AP-204-q056",
                         "AP-204-q032", "AP-204-q033", "AP-204-q061",
                         "AP-204-q064", "AP-204-q073"}


def test_slack_pair_holds_match_p081():
    for exam in ("SLACK-ADMN-201", "SLACK-ADMN-201-ALT-QNUTQSS"):
        entry = [e for e in GOLDEN_REPLAY_SET if e["exam"] == exam][0]
        assert entry["expected"]["validator_holds"] == [
            exam + "-q012", exam + "-q151"]
        assert entry["expected"]["hold_reason"] == "held_validate_site"


def test_slack_replay_output_matches_pins():
    # t73u B03: the pinned SLACK expectations must equal the
    # committed replay output, not prose. The output records
    # the validator run on the stored site files (blob SHAs),
    # the exact held ids, and each held item's own reason:
    # q012's error names q151 and q151's error names q012.
    out = _load_output("slack.json")
    assert out["inputs"]["original_site_file"]["blob_sha"] == \
        "7bdd572cd7a0380bac2ad3601d151aa98abad428"
    assert out["inputs"]["alt_site_file"]["blob_sha"] == \
        "1414b90a124c511105492178ccfc7f39526eea4a"
    for variant, exam in (("original", "SLACK-ADMN-201"),
                          ("alt", "SLACK-ADMN-201-ALT-QNUTQSS")):
        entry = [e for e in GOLDEN_REPLAY_SET if e["exam"] == exam][0]
        run = out[variant]
        assert run["validator_exit"] == 0
        assert run["held_ids"] == entry["expected"]["validator_holds"]
        assert run["summary"].endswith("questions=177 holds=2")
        # Each error names the partner that item conflicts with.
        assert run["errors"] == [
            "$.questions[11]: duplicate question text of %s-q151 "
            "(conflicting key)" % exam,
            "$.questions[140]: duplicate question text of %s-q012 "
            "(conflicting key)" % exam]
        assert out["expected_rerun"]["site_questions"] == \
            entry["expected"]["site_questions"] == 175
        assert out["expected_rerun"]["held"] == \
            entry["expected"]["held"] == 29


def test_aigp_replay_output_matches_pins():
    # t73u B04: the pinned AIGP expectations must equal the
    # committed replay output, so the 218 questions and the
    # 11 cases can be recounted from the artifact.
    out = _load_output("aigp.json")
    entry = [e for e in GOLDEN_REPLAY_SET if e["exam"] == "AIGP"][0]
    assert out["inputs"]["validate_site_held_original"]["blob_sha"] == \
        "8a5ea55bd544a75021c1a3445d2047b753110c82"
    assert out["export"]["exit"] == 0
    assert out["export"]["detected"] == 218
    assert out["export"]["held"] == 4
    assert out["export"]["types"] == {
        "single_choice": 168, "case_study_group": 39,
        "multiple_select": 11}
    assert out["site_file"]["questions"] == 218
    assert out["site_file"]["header_question_count"] == 218
    cs = out["case_study"]
    assert cs["count"] == 39 == entry["expected"]["case_study_groups"]
    assert cs["cases"] == 11
    assert cs["case_sizes_sorted"] == [1, 2, 2, 3, 3, 3, 4, 5, 5, 5, 6]
    assert cs["all_child_type_single_choice"] is True
    assert cs["all_have_case_study_block"] is True
    assert cs["ids"] == cs["previously_held_ids"]
    assert cs["all_previously_held_ids_present"] is True
    assert out["validator"]["exit"] == 0
    assert out["validator"]["summary"].endswith("questions=218 holds=0")
    assert out["fidelity"]["total"] == 219
    assert out["fidelity"]["exported"] == 218
    assert out["fidelity"]["held"] == 1
    assert out["fidelity"]["held_ids"] == \
        entry["expected"]["fidelity_held_ids"] == ["AIGP-q063"]
    assert {c["id"] for c in out["cannot_convert"]} == {
        "AIGP-q063", "AIGP-q087", "AIGP-q115", "AIGP-q171"}
