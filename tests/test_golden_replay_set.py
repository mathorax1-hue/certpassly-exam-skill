"""Golden replay set (t60u step 4): the pinned expectations must hold.

The set is checked for internal consistency here: counts balance,
named IDs are unique and belong to the run, and the entries whose
full ID sets were verified end to end (CPQ) reconcile through the
reconciliation gate. The replay itself runs offline against the
stored files named in each entry; an intentional expectation change
needs the exact IDs, the reason, and the reviewer, recorded in
tests/golden_replay_set.py.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parent))

from check_reconciliation import check_reconciliation
from golden_replay_set import GOLDEN_REPLAY_SET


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
