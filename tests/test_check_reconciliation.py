"""Reconciliation gate (t60u step 4): every record accounted for once.

Fixtures are synthetic small sets in the shape of the verified runs
(SLACK 177/2 held pair, AIGP 218/1, CPQ 80/4, CISSP 1449/38):
an incoming set, index exported and held sets, a dedupe list, a
site file, a public summary and a hold-reason table. No real exam
content.
"""

import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))

from check_reconciliation import check_reconciliation, generic_reasons
from check_reconciliation import hold_reason_rollup

EXAM = "TEST-REC"


def _ids(*nums):
    return {EXAM + "-q%03d" % n for n in nums}


def _good():
    """10 incoming: 7 exported, 2 held rows, 1 removed duplicate."""
    incoming = _ids(1, 2, 3, 4, 5, 6, 7, 8, 9, 10)
    exported = _ids(1, 2, 3, 4, 5, 6, 7)
    held = _ids(8, 9)
    duplicates = [{"removed_id": EXAM + "-q010",
                   "kept_id": EXAM + "-q001",
                   "reason": "duplicate_of " + EXAM + "-q001"}]
    site = sorted(exported)
    summary_held = sorted(held | {EXAM + "-q010"})
    summary_flagged = [EXAM + "-q001"]
    reasons = {
        EXAM + "-q008": {"reason": "ocr_low", "stage": "export"},
        EXAM + "-q009": {"reason": "held_validate_site",
                         "stage": "validate_site"},
        EXAM + "-q010": {"reason": "duplicate_of " + EXAM + "-q001",
                         "stage": "export"},
    }
    return (incoming, exported, held, duplicates, site,
            summary_held, summary_flagged, reasons)


def _check(*args):
    return check_reconciliation(*args)


def test_clean_run_passes():
    assert _check(*_good()) == []


def test_totals_balance_but_ids_wrong_fails_and_names_ids():
    # Counts still balance (7 exported, 2 held, 1 duplicate, 10
    # incoming) but the exported set names q011 instead of q005.
    (incoming, exported, held, duplicates, site,
     summary_held, summary_flagged, reasons) = _good()
    exported = (exported - {EXAM + "-q005"}) | {EXAM + "-q011"}
    failures = _check(incoming, exported, held, duplicates,
                      sorted(exported), summary_held, summary_flagged,
                      reasons)
    assert failures, "counts balance but the IDs are wrong"
    text = " ".join(failures)
    assert EXAM + "-q005" in text, failures
    assert EXAM + "-q011" in text, failures


def test_question_counted_twice_fails():
    (incoming, exported, held, duplicates, site,
     summary_held, summary_flagged, reasons) = _good()
    held = held | {EXAM + "-q003"}
    failures = _check(incoming, exported, held, duplicates, site,
                      summary_held, summary_flagged, reasons)
    assert failures
    assert any(EXAM + "-q003" in f and "more than one" in f
               for f in failures), failures


def test_incoming_record_with_no_disposition_fails():
    (incoming, exported, held, duplicates, site,
     summary_held, summary_flagged, reasons) = _good()
    incoming = incoming | {EXAM + "-q012"}
    failures = _check(incoming, exported, held, duplicates, site,
                      summary_held, summary_flagged, reasons)
    assert failures
    assert any(EXAM + "-q012" in f and "no disposition" in f
               for f in failures), failures


def test_duplicate_without_retained_record_fails():
    (incoming, exported, held, duplicates, site,
     summary_held, summary_flagged, reasons) = _good()
    duplicates = [{"removed_id": EXAM + "-q010",
                   "kept_id": EXAM + "-q099",
                   "reason": "duplicate_of " + EXAM + "-q099"}]
    failures = _check(incoming, exported, held, duplicates, site,
                      summary_held, summary_flagged, reasons)
    assert failures
    assert any(EXAM + "-q099" in f for f in failures), failures


def test_duplicate_without_reason_fails():
    (incoming, exported, held, duplicates, site,
     summary_held, summary_flagged, reasons) = _good()
    duplicates = [{"removed_id": EXAM + "-q010",
                   "kept_id": EXAM + "-q001", "reason": ""}]
    failures = _check(incoming, exported, held, duplicates, site,
                      summary_held, summary_flagged, reasons)
    assert failures
    assert any("no reason" in f for f in failures), failures


def test_duplicate_that_is_also_an_index_row_fails():
    (incoming, exported, held, duplicates, site,
     summary_held, summary_flagged, reasons) = _good()
    duplicates = [{"removed_id": EXAM + "-q008",
                   "kept_id": EXAM + "-q001",
                   "reason": "duplicate_of " + EXAM + "-q001"}]
    failures = _check(incoming, exported, held, duplicates, site,
                      summary_held, summary_flagged, reasons)
    assert failures
    assert any(EXAM + "-q008" in f and "more than one" in f
               for f in failures), failures


def test_duplicate_recorded_twice_fails():
    (incoming, exported, held, duplicates, site,
     summary_held, summary_flagged, reasons) = _good()
    duplicates = duplicates + [dict(duplicates[0])]
    failures = _check(incoming, exported, held, duplicates, site,
                      summary_held, summary_flagged, reasons)
    assert failures
    assert any("recorded twice" in f for f in failures), failures


def test_site_file_missing_exported_question_fails():
    (incoming, exported, held, duplicates, site,
     summary_held, summary_flagged, reasons) = _good()
    failures = _check(incoming, exported, held, duplicates,
                      site[:-1], summary_held, summary_flagged, reasons)
    assert failures
    assert any("missing from the site file" in f for f in failures), failures


def test_site_file_with_duplicate_question_fails():
    (incoming, exported, held, duplicates, site,
     summary_held, summary_flagged, reasons) = _good()
    failures = _check(incoming, exported, held, duplicates,
                      site + [site[0]], summary_held, summary_flagged,
                      reasons)
    assert failures
    assert any("duplicate questions" in f for f in failures), failures


def test_summary_held_missing_removed_duplicate_fails():
    # The held total counts held rows plus removed duplicates
    # (t60u convention): a summary that lists only the rows fails.
    (incoming, exported, held, duplicates, site,
     summary_held, summary_flagged, reasons) = _good()
    failures = _check(incoming, exported, held, duplicates, site,
                      sorted(held), summary_flagged, reasons)
    assert failures
    assert any(EXAM + "-q010" in f and "omits held" in f
               for f in failures), failures


def test_summary_held_holding_an_exported_question_fails():
    (incoming, exported, held, duplicates, site,
     summary_held, summary_flagged, reasons) = _good()
    failures = _check(incoming, exported, held, duplicates, site,
                      summary_held + [EXAM + "-q001"],
                      summary_flagged, reasons)
    assert failures
    assert any("not held" in f for f in failures), failures


def test_summary_flagging_absent_question_fails():
    (incoming, exported, held, duplicates, site,
     summary_held, summary_flagged, reasons) = _good()
    failures = _check(incoming, exported, held, duplicates, site,
                      summary_held, summary_flagged + [EXAM + "-q010"],
                      reasons)
    assert failures
    assert any(EXAM + "-q010" in f and "absent from the site file" in f
               for f in failures), failures


def test_held_question_without_reason_code_fails():
    (incoming, exported, held, duplicates, site,
     summary_held, summary_flagged, reasons) = _good()
    reasons = dict(reasons)
    reasons[EXAM + "-q008"] = {"reason": "", "stage": "export"}
    failures = _check(incoming, exported, held, duplicates, site,
                      summary_held, summary_flagged, reasons)
    assert failures
    assert any(EXAM + "-q008" in f and "no reason code" in f
               for f in failures), failures


def test_held_question_without_stage_fails():
    (incoming, exported, held, duplicates, site,
     summary_held, summary_flagged, reasons) = _good()
    reasons = dict(reasons)
    reasons[EXAM + "-q009"] = {"reason": "held_validate_site",
                               "stage": ""}
    failures = _check(incoming, exported, held, duplicates, site,
                      summary_held, summary_flagged, reasons)
    assert failures
    assert any(EXAM + "-q009" in f and "no stage" in f
               for f in failures), failures


def test_generic_held_reason_is_reported_not_failed():
    (incoming, exported, held, duplicates, site,
     summary_held, summary_flagged, reasons) = _good()
    reasons = dict(reasons)
    reasons[EXAM + "-q008"] = {"reason": "held", "stage": "export"}
    assert _check(incoming, exported, held, duplicates, site,
                  summary_held, summary_flagged, reasons) == []
    assert generic_reasons(reasons) == [EXAM + "-q008"]


def test_bare_summary_ids_normalize_under_one_prefix():
    (incoming, exported, held, duplicates, site,
     summary_held, summary_flagged, reasons) = _good()
    bare_held = ["q008", "q009", "q010"]
    bare_flagged = ["q001"]
    assert _check(incoming, exported, held, duplicates, site,
                  bare_held, bare_flagged, reasons) == []


def test_bare_summary_ids_fail_across_mixed_prefixes():
    (incoming, exported, held, duplicates, site,
     summary_held, summary_flagged, reasons) = _good()
    incoming = incoming | {"OTHER-q011"}
    exported = exported | {"OTHER-q011"}
    site = site + ["OTHER-q011"]
    failures = _check(incoming, exported, held, duplicates, site,
                      ["q008", "q009", "q010"], ["q001"], reasons)
    assert failures
    assert any("omits held" in f for f in failures), failures


def _record(run, qid, reason, stage="export", provenance="public-summary"):
    return {"run_id": run, "question_id": qid, "reason": reason,
            "stage": stage, "provenance": provenance}


def test_rollup_counts_overlapping_labels_once():
    # t114 M2-13: the same hold under a generic label ("held")
    # and a specific one ("ocr_low") counts once, in the
    # specific category; the generic label stays as a diagnostic.
    records = [
        _record("RUN-1", EXAM + "-q008", "held"),
        _record("RUN-1", EXAM + "-q008", "ocr_low",
                provenance="cannot-convert"),
        _record("RUN-1", EXAM + "-q009", "domain_unmapped; detail"),
        _record("RUN-1", EXAM + "-q010", "duplicate_of " + EXAM + "-q001",
                provenance="dedupe-report"),
    ]
    rollup = hold_reason_rollup(records)
    assert rollup["total"] == 3, rollup
    assert rollup["categories"] == {
        "ocr_low": 1, "domain_unmapped": 1, "duplicate_of": 1,
    }, rollup
    assert sum(rollup["categories"].values()) == rollup["total"]
    assert rollup["diagnostics"]["overlapping"] == [
        ["RUN-1", EXAM + "-q008"]], rollup
    assert rollup["diagnostics"]["generic_only"] == []
    by_id = {h["question_id"]: h for h in rollup["holds"]}
    assert by_id[EXAM + "-q008"]["category"] == "ocr_low"
    assert by_id[EXAM + "-q008"]["labels"] == ["held", "ocr_low"]
    assert by_id[EXAM + "-q008"]["provenance"] == "cannot-convert"
    assert by_id[EXAM + "-q009"]["category"] == "domain_unmapped"
    assert by_id[EXAM + "-q010"]["category"] == "duplicate_of"


def test_rollup_generic_only_hold_stays_generic():
    records = [_record("RUN-1", EXAM + "-q008", "held")]
    rollup = hold_reason_rollup(records)
    assert rollup["total"] == 1
    assert rollup["categories"] == {"held": 1}
    assert rollup["diagnostics"]["generic_only"] == [
        ["RUN-1", EXAM + "-q008"]]
    assert rollup["diagnostics"]["overlapping"] == []


def test_rollup_keys_by_run_id():
    # The same question held in two runs counts twice, once per
    # run; recorded twice in one run it counts once.
    records = [
        _record("RUN-1", EXAM + "-q008", "ocr_low"),
        _record("RUN-1", EXAM + "-q008", "ocr_low"),
        _record("RUN-2", EXAM + "-q008", "ocr_low"),
    ]
    rollup = hold_reason_rollup(records)
    assert rollup["total"] == 2
    assert rollup["categories"] == {"ocr_low": 2}
    assert sum(rollup["categories"].values()) == rollup["total"]


def test_rollup_empty_input_is_empty():
    rollup = hold_reason_rollup([])
    assert rollup["total"] == 0
    assert rollup["categories"] == {}
    assert rollup["holds"] == []


def test_removed_duplicate_target_must_be_exported():
    incoming, exported, held, duplicates, site, summary, flags, reasons = _good()
    duplicates[0]["kept_id"] = EXAM + "-q008"
    duplicates[0]["reason"] = "duplicate_of " + EXAM + "-q008"
    reasons[EXAM + "-q010"]["reason"] = duplicates[0]["reason"]
    assert any("not exported" in error and EXAM + "-q008" in error
               for error in _check(incoming, exported, held, duplicates,
                                   site, summary, flags, reasons))
