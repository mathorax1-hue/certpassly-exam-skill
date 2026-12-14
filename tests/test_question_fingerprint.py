#!/usr/bin/env python3
"""Fingerprint and update-diff tests. Fixtures are synthetic and labelled TEST-UPDATE-B."""
from __future__ import annotations

import json
import tempfile
import unittest
from pathlib import Path
import sys

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import question_fingerprint as Q

# Synthetic stems only. Never owner or production exam text.
STEM_A = "TEST-UPDATE-B fixture stem alpha one"
STEM_B = "TEST-UPDATE-B fixture stem bravo two"
STEM_C = "TEST-UPDATE-B fixture stem charlie three"
STEM_D = "TEST-UPDATE-B fixture stem delta four"
CHOICE_1 = "TEST-UPDATE-B choice one label"
CHOICE_2 = "TEST-UPDATE-B choice two label"
CHOICE_3 = "TEST-UPDATE-B choice three label"
CHOICE_2B = "TEST-UPDATE-B choice two revised"


def site_question(key, stem, choices, answer_key, qtype="single_choice"):
    return {
        "question_key": key,
        "type": qtype,
        "learner": {
            "stem": [{"type": "paragraph", "content": [{"text": stem}]}],
            "choices": [[{"type": "paragraph", "content": [{"text": c}]}] for c in choices],
        },
        "answer": {"answer_key": answer_key},
    }


def write_site(path: Path, questions: list) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({"questions": questions}, indent=2) + "\n", encoding="utf-8")


class FingerprintTests(unittest.TestCase):
    def test_normalize_collapses_case_and_space(self):
        self.assertEqual(Q.normalize_text("  Foo\nBAR  "), "foo bar")

    def test_same_payload_same_hash(self):
        p1 = Q.fingerprint_payload(STEM_A, [CHOICE_1, CHOICE_2], ["0"], "single_choice")
        p2 = Q.fingerprint_payload("  " + STEM_A.upper() + "  ", [CHOICE_1, CHOICE_2], ["0"], "single_choice")
        self.assertEqual(Q.fingerprints_from_payload(p1)[0], Q.fingerprints_from_payload(p2)[0])

    def test_choice_or_answer_change_changes_full_not_stem(self):
        a = Q.fingerprint_payload(STEM_A, [CHOICE_1, CHOICE_2], ["0"], "single_choice")
        b = Q.fingerprint_payload(STEM_A, [CHOICE_1, CHOICE_2B], ["1"], "single_choice")
        fa, sa = Q.fingerprints_from_payload(a)
        fb, sb = Q.fingerprints_from_payload(b)
        self.assertEqual(sa, sb)
        self.assertNotEqual(fa, fb)

    def test_choice_reorder_is_changed(self):
        a = Q.fingerprint_payload(STEM_A, [CHOICE_1, CHOICE_2], ["0"], "single_choice")
        b = Q.fingerprint_payload(STEM_A, [CHOICE_2, CHOICE_1], ["1"], "single_choice")
        self.assertNotEqual(Q.fingerprints_from_payload(a)[0], Q.fingerprints_from_payload(b)[0])


class DiffTests(unittest.TestCase):
    def setUp(self):
        qa = Q.item_from_site_question(site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0]))
        qb = Q.item_from_site_question(site_question("q002", STEM_B, [CHOICE_1, CHOICE_2], [1]))
        qc = Q.item_from_site_question(site_question("q003", STEM_C, [CHOICE_1, CHOICE_2], [0]))
        self.prev = [qa, qb, qc]

    def test_changed_new_retired_and_same(self):
        # Keep A same, change B (same stem, revised choice), replace C's
        # content under the same ID (changed, not retired), add E (new),
        # drop D (retire). ORDER-004: a matching question ID means the same
        # question, so a content change under that ID is "changed".
        qd = Q.item_from_site_question(site_question("q004", STEM_D, [CHOICE_1, CHOICE_3], [0]))
        prev = self.prev + [qd]
        incoming = [
            Q.item_from_site_question(site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0])),
            Q.item_from_site_question(site_question("q002", STEM_B, [CHOICE_1, CHOICE_2B], [1])),
            Q.item_from_site_question(site_question("q003", STEM_D, [CHOICE_2, CHOICE_3], [1])),
            Q.item_from_site_question(site_question("q005", STEM_A, [CHOICE_1, CHOICE_2], [1])),
        ]
        result = Q.diff_items(prev, incoming)
        by_id = {r["question_id"]: r for r in result["items"]}
        self.assertEqual(result["counts"]["same"], 1)
        self.assertEqual(result["counts"]["changed"], 2)
        self.assertEqual(result["counts"]["new"], 1)
        self.assertEqual(result["counts"]["retired"], 1)
        self.assertEqual(by_id["q001"]["status"], "same")
        self.assertEqual(by_id["q002"]["status"], "changed")
        self.assertEqual(by_id["q003"]["status"], "changed")
        self.assertEqual(by_id["q004"]["status"], "retired")
        new_rows = [r for r in result["items"] if r["status"] == "new"]
        self.assertEqual(len(new_rows), 1)
        self.assertEqual(new_rows[0]["question_id"], "q005")
        self.assertNotEqual(new_rows[0]["question_id"], "q003")

    def test_does_not_reuse_retired_id(self):
        retired = dict(self.prev[2])
        retired["status"] = "retired"
        previous = [self.prev[0], self.prev[1], retired]
        incoming = [
            Q.item_from_site_question(site_question("q010", STEM_D, [CHOICE_1, CHOICE_3], [0])),
            Q.item_from_site_question(site_question("q011", STEM_A, [CHOICE_1, CHOICE_2], [0])),
        ]
        result = Q.diff_items(previous, incoming)
        new_rows = [r for r in result["items"] if r["status"] == "new"]
        self.assertEqual(new_rows[0]["question_id"], "q010")
        self.assertTrue(any(r["question_id"] == "q003" and r["status"] == "retired" for r in result["items"]))
        self.assertNotEqual(new_rows[0]["question_id"], "q003")

    def test_duplicate_fingerprint_kept_once(self):
        item = Q.item_from_site_question(site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0]))
        dup = Q.item_from_site_question(site_question("q099", STEM_A, [CHOICE_1, CHOICE_2], [0]))
        result = Q.diff_items([], [item, dup])
        self.assertEqual(result["counts"]["new"], 1)
        self.assertEqual(result["counts"]["duplicate"], 1)
        self.assertEqual(len([r for r in result["items"] if r["status"] == "new"]), 1)

    def test_changed_keeps_old_id(self):
        incoming = [Q.item_from_site_question(site_question("tmp7", STEM_A, [CHOICE_1, CHOICE_2B], [1]))]
        result = Q.diff_items([self.prev[0]], incoming)
        self.assertEqual(result["items"][0]["question_id"], "q001")
        self.assertEqual(result["items"][0]["incoming_id"], "tmp7")
        self.assertEqual(result["items"][0]["status"], "changed")

    def test_old_short_index_plus_new_scoped_export_is_same(self):
        # ORDER-004 Phase 1: an old index with short keys (q001) plus a new
        # export with exam-scoped keys must report everything as same.
        code = "TEST-UPDATE-B"
        prev = [
            Q.item_from_site_question(site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0])),
            Q.item_from_site_question(site_question("q002", STEM_B, [CHOICE_1, CHOICE_2], [1])),
            Q.item_from_site_question(site_question("q003", STEM_C, [CHOICE_1, CHOICE_2], [0])),
        ]
        incoming = [
            Q.item_from_site_question(site_question("TEST-UPDATE-B-q001", STEM_A, [CHOICE_1, CHOICE_2], [0])),
            Q.item_from_site_question(site_question("TEST-UPDATE-B-q002", STEM_B, [CHOICE_1, CHOICE_2], [1])),
            Q.item_from_site_question(site_question("TEST-UPDATE-B-q003", STEM_C, [CHOICE_1, CHOICE_2], [0])),
        ]
        result = Q.diff_items(prev, incoming, code)
        self.assertEqual(result["counts"]["same"], 3)
        self.assertEqual(result["counts"]["new"], 0)
        self.assertEqual(result["counts"]["duplicate"], 0)
        self.assertEqual(result["counts"]["retired"], 0)
        self.assertEqual(
            {r["question_id"] for r in result["items"]},
            {"TEST-UPDATE-B-q001", "TEST-UPDATE-B-q002", "TEST-UPDATE-B-q003"},
        )

    def test_degenerate_fingerprint_is_not_duplicate(self):
        # Dropdown and matrix items read from page images share one generic
        # extracted stem with no options and no answer. They are different
        # questions, not duplicates.
        generic = "TEST-UPDATE-B hotspot generic stem"
        a = Q.item_from_extracted({"question_key": "q004", "stem": generic, "options": {}, "answer_raw": ""})
        b = Q.item_from_extracted({"question_key": "q005", "stem": generic, "options": {}, "answer_raw": ""})
        self.assertEqual(a["fingerprint"], b["fingerprint"])
        result = Q.diff_items([], [a, b])
        self.assertEqual(result["counts"]["duplicate"], 0)
        self.assertEqual(result["counts"]["new"], 2)

    def test_new_id_is_scoped(self):
        item = Q.item_from_site_question(site_question("q009", STEM_D, [CHOICE_1, CHOICE_3], [0]))
        result = Q.diff_items([], [item], "TEST-UPDATE-B")
        self.assertEqual(result["items"][0]["question_id"], "TEST-UPDATE-B-q009")
        self.assertEqual(result["items"][0]["status"], "new")


class ProcessRunTests(unittest.TestCase):
    def test_process_run_writes_leak_safe_report_and_index(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        run_dir = root / "run"
        raw = root / "TEST-UPDATE-B"
        raw.mkdir()
        # Prior index: A, B, C
        prev_items = [
            Q.item_from_site_question(site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0])),
            Q.item_from_site_question(site_question("q002", STEM_B, [CHOICE_1, CHOICE_2], [1])),
            Q.item_from_site_question(site_question("q003", STEM_C, [CHOICE_1, CHOICE_2], [0])),
        ]
        Q.write_index(raw / "questions-index.json", "TEST-UPDATE-B", {"items": [
            {**it, "status": "same"} for it in prev_items
        ]})
        # Modified copy of the site file: A same, B changed, C dropped, D new, plus a duplicate of A.
        write_site(run_dir / "TEST-UPDATE-B.site-format.v2.json", [
            site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0]),
            site_question("q002", STEM_B, [CHOICE_1, CHOICE_2B], [1]),
            site_question("q003", STEM_D, [CHOICE_1, CHOICE_3], [0]),
            site_question("q004", STEM_A, [CHOICE_1, CHOICE_2], [0]),
        ])
        result = Q.process_run("TEST-UPDATE-B", run_dir, raw, run_dir / "phase-reports")
        self.assertEqual(result["counts"]["same"], 1)
        self.assertEqual(result["counts"]["changed"], 2)
        self.assertEqual(result["counts"]["new"], 0)
        self.assertEqual(result["counts"]["retired"], 0)
        self.assertEqual(result["counts"]["duplicate"], 1)
        report = json.loads((run_dir / "phase-reports" / "change-report.json").read_text(encoding="utf-8"))
        md = (run_dir / "phase-reports" / "change-report.md").read_text(encoding="utf-8")
        blob = json.dumps(report) + md
        for text in (STEM_A, STEM_B, STEM_C, STEM_D, CHOICE_1, CHOICE_2, CHOICE_2B, CHOICE_3):
            self.assertNotIn(text, blob)
        statuses = {row["question_id"]: row["status"] for row in report["items"]}
        # IDs are stored in exam-scoped form (ORDER-004 Phase 1). The q003
        # site item has new content under the same ID, so it is "changed",
        # not a retirement plus a new question. The q004 site item repeats
        # q001's content, so it is a duplicate.
        self.assertEqual(statuses["TEST-UPDATE-B-q001"], "same")
        self.assertEqual(statuses["TEST-UPDATE-B-q002"], "changed")
        self.assertEqual(statuses["TEST-UPDATE-B-q003"], "changed")
        self.assertEqual([d["incoming_id"] for d in report["duplicates"]], ["q004"])



class IdentityStabilityTests(unittest.TestCase):
    def test_letter_answer_matches_zero_based_index(self):
        letter = Q.fingerprint_payload(STEM_A, [CHOICE_1, CHOICE_2], Q.normalize_answer("A"))
        index = Q.fingerprint_payload(STEM_A, [CHOICE_1, CHOICE_2], Q.normalize_answer([0]))
        self.assertEqual(Q.fingerprints_from_payload(letter)[0], Q.fingerprints_from_payload(index)[0])
        self.assertEqual(Q.canonical_answer_token("D"), "3")
        self.assertEqual(Q.canonical_answer_token("d"), "3")

    def test_empty_index_keeps_incoming_ids_including_held_gap(self):
        # Site keys skip q002 (held). If the held extracted item is loaded last,
        # its incoming ID must stay q002, not be appended as q003.
        # ORDER-022 Z4: a held item is no longer counted as new, so new is
        # 2 and held is 1. The ids kept and the held export status are unchanged.
        incoming = [
            Q.item_from_site_question(site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0])),
            Q.item_from_site_question(site_question("q003", STEM_C, [CHOICE_1, CHOICE_2], [0])),
        ]
        held = Q.item_from_site_question(site_question("q002", STEM_B, [CHOICE_1, CHOICE_2], [1]))
        held["export_status"] = "held"
        incoming[0]["export_status"] = "exported"
        incoming[1]["export_status"] = "exported"
        incoming.append(held)
        result = Q.diff_items([], incoming)
        by_in = {r["incoming_id"]: r for r in result["items"]}
        self.assertEqual(by_in["q001"]["question_id"], "q001")
        self.assertEqual(by_in["q002"]["question_id"], "q002")
        self.assertEqual(by_in["q003"]["question_id"], "q003")
        self.assertEqual(by_in["q002"]["export_status"], "held")
        self.assertEqual(by_in["q002"]["status"], "held")
        self.assertEqual(result["counts"]["new"], 2)
        self.assertEqual(result["counts"]["held"], 1)
        self.assertEqual(result["counts"]["retired"], 0)

    def test_held_to_exported_same_content_is_same(self):
        prev = Q.item_from_site_question(site_question("q048", STEM_A, [CHOICE_1, CHOICE_2], ["A"]))
        prev["export_status"] = "held"
        incoming = Q.item_from_site_question(site_question("q048", STEM_A, [CHOICE_1, CHOICE_2], [0]))
        incoming["export_status"] = "exported"
        result = Q.diff_items([prev], [incoming])
        self.assertEqual(result["counts"]["same"], 1)
        self.assertEqual(result["counts"]["changed"], 0)
        self.assertEqual(result["counts"]["new"], 0)
        self.assertEqual(result["counts"]["retired"], 0)
        self.assertEqual(result["counts"]["export_status_changed"], 1)
        row = result["items"][0]
        self.assertEqual(row["question_id"], "q048")
        self.assertEqual(row["status"], "same")
        self.assertEqual(row["export_status"], "exported")
        self.assertEqual(row["previous_export_status"], "held")

    def test_extracted_loader_ignores_site_stem_and_remapped_key(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        run = Path(tmp.name)
        # Extracted PDF content for q048. The JSON key was wrongly remapped to q080.
        extracted = run / "extracted" / "items"
        extracted.mkdir(parents=True)
        (extracted / "q048.json").write_text(json.dumps({
            "question_key": "q080",
            "stem": STEM_A,
            "options": {"a": CHOICE_1, "b": CHOICE_2},
            "answer_raw": "A",
        }), encoding="utf-8")
        # Site export has a type-builder stem and numeric answer for a different wrapping.
        site = {
            "questions": [
                site_question("q048", "TEST-UPDATE-B scenario wrapper only", [CHOICE_1, CHOICE_2], [0], "scenario_standalone"),
            ]
        }
        (run / "TEST-UPDATE-B.site-format.v2.json").write_text(json.dumps(site), encoding="utf-8")
        (run / "export").mkdir(parents=True)
        (run / "export" / "cannot-convert.json").write_text("[]", encoding="utf-8")
        items = Q.load_items_from_run(run, "TEST-UPDATE-B")
        self.assertEqual(len(items), 1)
        self.assertEqual(items[0]["question_id"], "q048")
        self.assertEqual(items[0]["export_status"], "exported")
        # Identity comes from the extracted stem, not the site wrapper.
        extracted_item = Q.item_from_extracted({
            "question_key": "q048",
            "stem": STEM_A,
            "options": {"a": CHOICE_1, "b": CHOICE_2},
            "answer_raw": "A",
        })
        self.assertEqual(items[0]["fingerprint"], extracted_item["fingerprint"])
        self.assertNotEqual(items[0]["stem_fingerprint"], Q.item_from_site_question(site["questions"][0])["stem_fingerprint"])


    def test_export_status_prefers_file_stem_over_remapped_held_key(self):
        # After a bad remap, file q048.json may contain question_key q080 while
        # cannot-convert lists q080. The file stem is the identity.
        held = {"q080"}
        site = {"q001", "q048"}
        self.assertEqual(Q.export_status_for("q048", "q080", held, site), "exported")
        self.assertEqual(Q.export_status_for("q080", "q079", held, site), "held")
        self.assertEqual(Q.export_status_for("q263", "q262", set(), {"q262", "q264"}), "exported")

    def test_export_status_scoped_site_key_matches_short_file_stem(self):
        # ORDER-004 Phase 1: the site file uses scoped keys (AB-730-q001)
        # while extracted file stems are short (q001). Exported must not
        # read as held.
        self.assertEqual(
            Q.export_status_for("q048", "q048", set(), {"TEST-UPDATE-B-q048"}, "TEST-UPDATE-B"),
            "exported",
        )
        self.assertEqual(
            Q.export_status_for("q048", "q048", {"TEST-UPDATE-B-q048"}, set(), "TEST-UPDATE-B"),
            "held",
        )

    def test_fallback_path_scoped_site_key_matches_bare_held_key(self):
        # ORDER-008 Phase B (4A0-AI1): the fallback path in
        # load_items_from_run (no extracted/items/) compared the scoped
        # site question id against bare held keys, so a held item present
        # in the site file read as "exported" while the items/ path
        # correctly read it as "held". Both paths must agree.
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        run = Path(tmp.name)
        site = {
            "questions": [
                site_question("TEST-UPDATE-B-q048", STEM_A, [CHOICE_1, CHOICE_2], [0]),
                site_question("TEST-UPDATE-B-q049", STEM_B, [CHOICE_1, CHOICE_2], [0]),
            ]
        }
        (run / "TEST-UPDATE-B.site-format.v2.json").write_text(json.dumps(site), encoding="utf-8")
        (run / "export").mkdir(parents=True)
        (run / "export" / "cannot-convert.json").write_text(
            json.dumps([{"question_key": "q048", "reason": "TEST-UPDATE-B fixture hold"}]),
            encoding="utf-8",
        )
        items = Q.load_items_from_run(run, "TEST-UPDATE-B")
        self.assertEqual(len(items), 2)
        by_id = {it["question_id"]: it["export_status"] for it in items}
        self.assertEqual(by_id["TEST-UPDATE-B-q048"], "held")
        self.assertEqual(by_id["TEST-UPDATE-B-q049"], "exported")

    def test_normalize_question_id(self):
        self.assertEqual(Q.normalize_question_id("q001", "AB-730"), "AB-730-q001")
        self.assertEqual(Q.normalize_question_id("AB-730-q001", "AB-730"), "AB-730-q001")
        self.assertEqual(Q.normalize_question_id("q001", ""), "q001")
        self.assertEqual(Q.normalize_question_id("KCNA-q001", "AB-730"), "KCNA-q001")

    def test_site_type_change_does_not_retire_when_extracted_matches(self):
        prev = Q.item_from_extracted({
            "question_key": "q264",
            "stem": STEM_D,
            "options": {"a": CHOICE_1, "b": CHOICE_2, "c": CHOICE_3, "d": CHOICE_2B},
            "answer_raw": "A",
        })
        prev["export_status"] = "exported"
        incoming = Q.item_from_extracted({
            "question_key": "q264",
            "stem": STEM_D,
            "options": {"a": CHOICE_1, "b": CHOICE_2, "c": CHOICE_3, "d": CHOICE_2B},
            "answer_raw": "A",
            "type": "scenario_standalone",
        })
        incoming["export_status"] = "exported"
        result = Q.diff_items([prev], [incoming])
        self.assertEqual(result["counts"]["same"], 1)
        self.assertEqual(result["counts"]["new"], 0)
        self.assertEqual(result["counts"]["retired"], 0)
        self.assertEqual(result["items"][0]["question_id"], "q264")



if __name__ == "__main__":
    unittest.main()


def test_intake_source_sha_fills_index_and_report(tmp_path):
    source = "5" * 64
    run = tmp_path / "run"
    intake = run / "intake"
    intake.mkdir(parents=True)
    raw = tmp_path / "TEST-UPDATE-B"
    raw.mkdir()
    write_site(run / "TEST-UPDATE-B.site-format.v2.json",
               [site_question("q001", STEM_A, [CHOICE_1, CHOICE_2], [0])])
    receipt = intake / "files.json"
    receipt.write_text(json.dumps({"files": [
        {"name": "synthetic.pdf", "use": "extracted", "sha256": source},
        {"name": "support.png", "use": "reference", "sha256": "4" * 64},
    ]}), encoding="utf-8")
    Q.process_run("TEST-UPDATE-B", run, raw)
    for p in (run / "questions-index.json", raw / "questions-index.json",
              run / "phase-reports" / "change-report.json"):
        assert json.loads(p.read_text())["source_sha256"] == source
    # An alternate extracted PDF makes a single source digest ambiguous.
    data = json.loads(receipt.read_text())
    data["files"].append(
        {"name": "alternate.pdf", "use": "extracted", "sha256": "6" * 64})
    receipt.write_text(json.dumps(data), encoding="utf-8")
    Q.process_run("TEST-UPDATE-B", run, raw)
    assert json.loads((run / "questions-index.json").read_text())["source_sha256"] == ""
