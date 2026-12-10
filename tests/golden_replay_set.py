"""Golden replay set (t60u step 4): pinned runs and expected outcomes.

One entry per run. Each entry pins the stored run, the input
references in raw-exam, the verified stored counts, and the
expected outcome of an offline replay on a builder candidate.
A replay that changes any pinned count, ID or validation outcome
fails, unless the change is recorded here with the exact IDs,
the reason, and the reviewer who approved it.

What "verified" means per entry: "measured" was checked from the
stored files in this session (or in the t60u step 3 session, with
the run and file named); "run record" is the count the run report
itself states and was not re-measured. No entry invents a
question, a key, or an ID: held IDs are listed only where the
stored files name them.

The seven runs: SLACK original and ALT (p081 pair holds),
CKA (p081/p076 lab emission), AIGP (p076 case-study recovery),
AP-204 (P2-6 export-held flag), CPQ (P2-6 export-held flag),
CISSP (P2-6 shipped flag stays flagged, bare manifest IDs).
"""

GOLDEN_REPLAY_SET = [
    {
        "exam": "SLACK-ADMN-201",
        "run_id": "47697620837",
        "skill": "0.2.80",
        "inputs": {
            "site_file": "exams/SLACK-ADMN-201/runs/47697620837/"
                         "SLACK-ADMN-201.site-format.v2.json",
        },
        "stored": {"site_questions": 177, "header_count": 177,
                   "exported": 177, "held": 27, "incoming": 204,
                   "verified": "measured (site file 177, validator "
                   "holds exactly the pair); exported/held/incoming "
                   "per the run record"},
        "expected": {"site_questions": 175, "exported": 175,
                     "held": 29, "flagged": 0,
                     "validate_site": "pass",
                     "validator_holds": ["SLACK-ADMN-201-q012",
                                         "SLACK-ADMN-201-q151"],
                     "hold_reason": "held_validate_site",
                     "note": "held 29 is the 27 stored duplicates "
                     "plus the conflicting pair; the pair's keys "
                     "conflict (q012 [0], q151 [1])"},
    },
    {
        "exam": "SLACK-ADMN-201-ALT-QNUTQSS",
        "run_id": "47697665378",
        "skill": "0.2.80",
        "inputs": {
            "site_file": "exams/SLACK-ADMN-201-ALT-QNUTQSS/runs/"
                         "47697665378/SLACK-ADMN-201-ALT-QNUTQSS."
                         "site-format.v2.json",
        },
        "stored": {"site_questions": 177, "header_count": 177,
                   "exported": 177, "held": 27, "incoming": 204,
                   "verified": "measured (site file 177, validator "
                   "holds exactly the pair); exported/held/incoming "
                   "per the run record"},
        "expected": {"site_questions": 175, "exported": 175,
                     "held": 29, "flagged": 0,
                     "validate_site": "pass",
                     "validator_holds": [
                         "SLACK-ADMN-201-ALT-QNUTQSS-q012",
                         "SLACK-ADMN-201-ALT-QNUTQSS-q151"],
                     "hold_reason": "held_validate_site"},
    },
    {
        "exam": "CKA",
        "run_id": "47709112304",
        "skill": "0.2.80",
        "inputs": {
            "fidelity": "exams/CKA/runs/47709112304/export/fidelity.json",
            "site_file": "exams/CKA/runs/47709112304/"
                         "CKA.site-format.v2.json",
        },
        "stored": {"site_questions": 0, "header_count": 0,
                   "exported": 0, "held": 73, "incoming": 73,
                   "cannot_convert": 40, "empty_key_multiple_select": 8,
                   "flagged_lab_tasks": 25,
                   "verified": "measured (fidelity total 73, "
                   "exported 0, held 73; site file 0 questions); "
                   "cannot-convert 40, empty-key 8, flagged labs 25 "
                   "per the run record"},
        "expected": {"site_questions": 25, "exported": 25,
                     "held": 48, "flagged": 0,
                     "validate_site": "pass",
                     "emitted_lab_ids": ["CKA-q023"]
                     + ["CKA-q%03d" % n for n in range(30, 54)],
                     "hold_reason": "lab_task_reviewer_graded",
                     "note": "48 held is 40 cannot-convert plus 8 "
                     "empty-key multiple_select; the 25 labs ship "
                     "reviewer-graded and stay out of ready-exams"},
    },
    {
        "exam": "AIGP",
        "run_id": "47699433499",
        "skill": "0.2.80",
        "inputs": {
            "split": "exams/AIGP/runs/47699433499/extracted/split.json",
            "ocr": "exams/AIGP/runs/47699433499/extracted/ocr.json",
            "site_file": "exams/AIGP/runs/47699433499/"
                         "AIGP.site-format.v2.json",
            "validate_site_held": "exams/AIGP/runs/47699433499/"
                                  "validate-site-held.json",
        },
        "stored": {"site_questions": 179, "header_count": 218,
                   "exported": 218, "held": 1, "incoming": 219,
                   "validate_site_held": 39,
                   "verified": "measured (replay with the real "
                   "export on the stored split/ocr: 218 questions, "
                   "all 39 case-study items with child_type "
                   "single_choice, validator 0 holds)"},
        "expected": {"site_questions": 218, "header_count": 218,
                     "exported": 218, "held": 1,
                     "validate_site": "pass",
                     "validate_site_held": 0,
                     "case_study_groups": 39,
                     "fidelity_held_ids": ["AIGP-q063"],
                     "note": "q063 stays held (extra words: case, "
                     "study); the 39 case-study items split into 11 "
                     "cases by full case-text hash"},
    },
    {
        "exam": "AP-204",
        "run_id": "48280509511",
        "skill": "0.2.80",
        "inputs": {
            "index": "exams/AP-204/runs/48280509511/questions-index.json",
            "cannot_convert": "exams/AP-204/runs/48280509511/export/"
                              "cannot-convert.json",
            "summary": "exams/AP-204/runs/48280509511/phase-reports/"
                       "public-summary.json",
        },
        "stored": {"site_questions": 65, "header_count": 65,
                   "exported": 65, "held": 8, "incoming": 73,
                   "summary_held": 7, "summary_flagged": 66,
                   "verified": "measured (index 73/65/8, "
                   "cannot-convert 8, summary held 7 flagged 66)"},
        "expected": {"summary_held": 8, "summary_flagged": 65,
                     "held_ids": ["AP-204-q022", "AP-204-q042",
                                  "AP-204-q056", "AP-204-q032",
                                  "AP-204-q033", "AP-204-q061",
                                  "AP-204-q064", "AP-204-q073"],
                     "flagged_absent_ids": ["AP-204-q022"],
                     "note": "held 8 is 3 index rows (q022, q042, "
                     "q056) plus 5 bare duplicates (q032 of q002, "
                     "q033 of q001, q061 of q039, q064 of q059, q073 "
                     "of q060); the stored summary holds 7 and flags "
                     "66 because q022 is flagged but absent from the "
                     "site file; corrected: held 8, flagged 65"},
    },
    {
        "exam": "SF-SALESFORCE-INDUSTRIES-CPQ-I2G1A5U",
        "run_id": "48307435693",
        "skill": "0.2.80",
        "inputs": {
            "index": "exams/SF-SALESFORCE-INDUSTRIES-CPQ-I2G1A5U/"
                     "runs/48307435693/questions-index.json",
            "cannot_convert": "exams/SF-SALESFORCE-INDUSTRIES-"
                              "CPQ-I2G1A5U/runs/48307435693/export/"
                              "cannot-convert.json",
            "summary": "exams/SF-SALESFORCE-INDUSTRIES-CPQ-I2G1A5U/"
                       "runs/48307435693/phase-reports/public-summary.json",
        },
        "stored": {"site_questions": 80, "header_count": 80,
                   "exported": 80, "held": 4, "incoming": 84,
                   "summary_held": 3, "summary_flagged": 81,
                   "verified": "measured (index 84/80/4, site 80, "
                   "summary held 3 flagged 81, cannot-convert 4)"},
        "expected": {"summary_held": 4, "summary_flagged": 80,
                     "held_ids": [
                         "SF-SALESFORCE-INDUSTRIES-CPQ-I2G1A5U-q014",
                         "SF-SALESFORCE-INDUSTRIES-CPQ-I2G1A5U-q021",
                         "SF-SALESFORCE-INDUSTRIES-CPQ-I2G1A5U-q029",
                         "SF-SALESFORCE-INDUSTRIES-CPQ-I2G1A5U-q049"],
                     "held_reasons": {
                         "SF-SALESFORCE-INDUSTRIES-CPQ-I2G1A5U-q014":
                             "ocr_low",
                         "SF-SALESFORCE-INDUSTRIES-CPQ-I2G1A5U-q021":
                             "held",
                         "SF-SALESFORCE-INDUSTRIES-CPQ-I2G1A5U-q029":
                             "ocr_low",
                         "SF-SALESFORCE-INDUSTRIES-CPQ-I2G1A5U-q049":
                             "ocr_low"},
                     "flagged_absent_ids": [
                         "SF-SALESFORCE-INDUSTRIES-CPQ-I2G1A5U-q029"],
                     "note": "q029 is flagged ocr_below_threshold "
                     "(confidence 88, second_read_agree) but held at "
                     "export (OCR 91.1 below 95); the stored summary "
                     "counts it flagged, not held"},
    },
    {
        "exam": "CISSP",
        "run_id": "47709058619",
        "skill": "0.2.80",
        "inputs": {
            "index": "exams/CISSP/runs/47709058619/questions-index.json",
            "manifest": "CISSP/manifest.json",
        },
        "stored": {"exported": 1449, "held": 38, "incoming": 1487,
                   "manifest_held": 38,
                   "verified": "measured (index 1487/1449/38; "
                   "publish-ready 1449, worklist held 38, "
                   "cannot-convert 38, manifest held 38 bare, "
                   "identical after normalization)"},
        "expected": {"exported": 1449, "held": 38,
                     "shipped_flagged_ids": ["CISSP-q004"],
                     "note": "q004 is exported and flagged "
                     "domain_unmapped and stays flagged; the manifest "
                     "lists its 38 held items bare (q110 for "
                     "CISSP-q110), which normalize under the single "
                     "CISSP prefix; the earlier track-b held count of "
                     "37 was Dot's count, corrected to 38"},
    },
]
