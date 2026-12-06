"""Tests for ORDER-027 t436u (skill 0.2.78), RELEASE + SUMMARY group.

Covers scripts/check_release.py, scripts/batch_summary.py and
scripts/build_review_pack.py: a flagged ready item is counted
separately from clean ready items and from held items, is never
counted as clean and never counted as held, and is never marked
unflagged. The flag, reason and confidence come from the
ready-flags sidecar only; a missing sidecar, or a sidecar that
does not name an item, means that item is unflagged.

Synthetic fixtures only: Acme Cloud / ACM-100. No real exam text,
no real keys, no receipts, no secrets.
"""
from __future__ import annotations

import importlib.util
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import batch_summary  # noqa: E402
import build_review_pack as brp  # noqa: E402
import check_release as release  # noqa: E402

HELPERS = Path(__file__).resolve().parent / "_gates_helpers.py"
spec = importlib.util.spec_from_file_location("_gates_helpers", HELPERS)
h = importlib.util.module_from_spec(spec)
spec.loader.exec_module(h)
release = h.load_script("check_release")

TCR = Path(__file__).resolve().parent / "test_check_release.py"
_tcr_spec = importlib.util.spec_from_file_location("test_check_release",
                                                   TCR)
tcr = importlib.util.module_from_spec(_tcr_spec)
_tcr_spec.loader.exec_module(tcr)


def write_json(path: Path, data) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def flag_entry(key, flags, reason, pct, source="z7",
               status="researched_unverified"):
    return {"question_key": key, "flags": flags, "flag_reason": reason,
            "confidence_pct": pct, "confidence_source": source,
            "reviewer_needed": True, "answer_status": status}


class SidecarLoaderTests(unittest.TestCase):
    def test_missing_file_means_no_flags(self):
        self.assertEqual(
            release._load_ready_flags_file(Path("/nonexistent/x.json"),
                                           "ACM-100"), {})
        self.assertEqual(brp._find_ready_flags(Path("/tmp"), "ACM-100"),
                         {})

    def test_list_shape_and_bare_key_match(self):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "ready-flags-ACM-100.json"
            write_json(path, [flag_entry(
                "ACM-100-q002", ["domain_unmapped"],
                "Domain is not mapped to an official domain.", 62)])
            flags = release._load_ready_flags_file(path, "ACM-100")
            self.assertEqual(set(flags), {"q002"})
            self.assertEqual(flags["q002"]["flags"], ["domain_unmapped"])
            self.assertEqual(flags["q002"]["confidence_pct"], 62)

    def test_items_dict_shape(self):
        data = {"exam_code": "ACM-100",
                "items": [flag_entry("q003", ["out_of_scope"],
                                     "Topic is outside the guide.", 71)]}
        flags = release._ready_flags_from_value(data, "ACM-100")
        self.assertEqual(set(flags), {"q003"})

    def test_entry_without_flags_is_skipped_not_invented(self):
        data = [{"question_key": "ACM-100-q004",
                 "flags": [], "flag_reason": "", "confidence_pct": 62},
                {"question_key": "", "flags": ["domain_unmapped"],
                 "flag_reason": "x", "confidence_pct": 62},
                flag_entry("ACM-100-q005", ["key_not_certain"],
                           "Key is not certain.", 55)]
        flags = release._ready_flags_from_value(data, "ACM-100")
        self.assertEqual(set(flags), {"q005"})

    def test_bad_confidence_is_dropped_not_guessed(self):
        data = [flag_entry("ACM-100-q006", ["low_confidence"],
                           "Score is below the bar.", 150)]
        flags = release._ready_flags_from_value(data, "ACM-100")
        self.assertIsNone(flags["q006"]["confidence_pct"])
        self.assertEqual(flags["q006"]["flags"], ["low_confidence"])

    def test_batch_summary_finds_sidecar_in_exam_dir(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = root / "exams" / "ACM-100" / "runs" / "run1"
            run_dir.mkdir(parents=True)
            write_json(root / "exams" / "ACM-100" / "review"
                       / "ready-flags-ACM-100.json",
                       [flag_entry("ACM-100-q007", ["no_topic"],
                                   "No topic could be resolved.", 64)])
            flags = batch_summary._find_ready_flags(run_dir, "ACM-100")
            self.assertEqual(set(flags), {"q007"})


class ReleaseVerdictTests(unittest.TestCase):
    def _report(self, gates):
        return {"exam_code": "ACM-100", "gates": gates}

    def _gate(self, gate, status, item, reason):
        return {"gate": gate, "family": "synthetic", "status": status,
                "item": item, "reason": reason}

    def _flags(self):
        return {"q001": flag_entry(
            "ACM-100-q001", ["domain_unmapped"],
            "Domain is not mapped to an official domain.", 62)}

    def test_flagged_hold_gate_is_not_a_blocker(self):
        report = self._report([
            self._gate("G10", "hold", "ACM-100-q001", "domain_unmapped"),
            self._gate("G01", "pass", "", ""),
        ])
        counts = {"flagged_ready": 1, "clean_ready": 4,
                  "flagged_items": [self._flags()["q001"]]}
        verdict = release.compute_verdict(
            report, [], {"exam_v2": True, "defects_open": []},
            self._flags(), counts)
        self.assertTrue(verdict["publish_ready"])
        self.assertEqual(verdict["blockers"], [])
        self.assertEqual(verdict["flagged_ready_count"], 1)
        self.assertEqual(verdict["clean_ready_count"], 4)
        self.assertEqual(len(verdict["flagged_items"]), 1)
        item = verdict["flagged_items"][0]
        self.assertEqual(item["flags"], ["domain_unmapped"])
        self.assertEqual(item["confidence_pct"], 62)
        self.assertEqual(item["gates"], ["G10"])

    def test_flagged_uncertain_gate_is_not_a_blocker(self):
        report = self._report([
            self._gate("G20", "uncertain", "ACM-100-q001",
                       "rule not checked"),
            self._gate("G01", "pass", "", ""),
        ])
        counts = {"flagged_ready": 1, "clean_ready": 4,
                  "flagged_items": [self._flags()["q001"]]}
        verdict = release.compute_verdict(
            report, [], {"exam_v2": True, "defects_open": []},
            self._flags(), counts)
        self.assertTrue(verdict["publish_ready"])
        self.assertEqual(verdict["flagged_items"][0]["gates"], ["G20"])

    def test_unflagged_hold_gate_still_blocks(self):
        report = self._report([
            self._gate("G10", "hold", "ACM-100-q001", "domain_unmapped"),
            self._gate("G48", "hold", "ACM-100-q002",
                       "type_not_publishable: long_answer"),
            self._gate("G01", "pass", "", ""),
        ])
        counts = {"flagged_ready": 1, "clean_ready": 4,
                  "flagged_items": [self._flags()["q001"]]}
        verdict = release.compute_verdict(
            report, [], {"exam_v2": True, "defects_open": []},
            self._flags(), counts)
        self.assertFalse(verdict["publish_ready"])
        self.assertEqual(len(verdict["blockers"]), 1)
        self.assertIn("G48", verdict["blockers"][0])
        self.assertNotIn("G10", verdict["blockers"][0])

    def test_fail_gate_on_flagged_item_still_blocks(self):
        report = self._report([
            self._gate("G30", "fail", "ACM-100-q001", "hard failure"),
            self._gate("G01", "pass", "", ""),
        ])
        counts = {"flagged_ready": 1, "clean_ready": 4,
                  "flagged_items": [self._flags()["q001"]]}
        verdict = release.compute_verdict(
            report, [], {"exam_v2": True, "defects_open": []},
            self._flags(), counts)
        self.assertFalse(verdict["publish_ready"])
        self.assertTrue(any("G30" in b for b in verdict["blockers"]))
        self.assertEqual(verdict["flagged_items"][0]["gates"], [])

    def test_no_sidecar_means_no_flagged_items(self):
        report = self._report([
            self._gate("G10", "hold", "ACM-100-q001", "domain_unmapped"),
        ])
        verdict = release.compute_verdict(
            report, [], {"exam_v2": True, "defects_open": []})
        self.assertFalse(verdict["publish_ready"])
        self.assertEqual(verdict["flagged_items"], [])
        self.assertEqual(verdict["flagged_ready_count"], 0)

    def test_ready_counts_split_flagged_from_clean(self):
        v2 = {"questions": [
            {"question_key": "ACM-100-q001"},
            {"question_key": "ACM-100-q002"},
            {"question_key": "ACM-100-q003"},
        ]}
        counts = release._ready_counts(v2, self._flags(), "ACM-100")
        self.assertEqual(counts["flagged_ready"], 1)
        self.assertEqual(counts["clean_ready"], 2)
        self.assertEqual(counts["ready_total"], 3)

    def test_sidecar_item_outside_v2_is_not_flagged_ready(self):
        v2 = {"questions": [{"question_key": "ACM-100-q002"}]}
        counts = release._ready_counts(v2, self._flags(), "ACM-100")
        self.assertEqual(counts["flagged_ready"], 0)
        self.assertEqual(counts["clean_ready"], 1)
        self.assertEqual(len(counts["flagged_not_in_ready"]), 1)

    def test_run_release_check_reports_flagged_counts(self):
        inputs = tcr._full_inputs()
        inputs["ready_flags"] = {"q001": flag_entry(
            "SYN-100-q001", ["domain_unmapped"],
            "Domain is not mapped to an official domain.", 62)}
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "release"
            report = release.run_release_check("SYN-100", inputs, out,
                                               run_id="t436u-test")
            self.assertEqual(report["flagged_ready"], 1)
            self.assertEqual(report["clean_ready"], 0)
            self.assertEqual(len(report["flagged_items"]), 1)
            self.assertEqual(report["flagged_items"][0]["flags"],
                             ["domain_unmapped"])
            self.assertEqual(report["flagged_items"][0]["confidence_pct"],
                             62)
            markdown = (out / "release-report.md").read_text(
                encoding="utf-8")
            self.assertIn("Flagged ready items", markdown)
            self.assertIn("domain_unmapped", markdown)
            self.assertIn("flagged_ready: 1", markdown)
            self.assertIn("clean_ready: 0", markdown)


def _site_file(code, count):
    return {"exam_code": code,
            "questions": [{"question_key": "q%03d" % (i + 1)}
                          for i in range(count)]}


class BatchSummaryTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.out = self.root / "summary.json"
        self.table = self.root / "summary.md"

    def tearDown(self):
        self.tmp.cleanup()

    def make_run(self, code, run_id, exported, held, flags=None):
        exam_dir = self.root / "exams" / code
        run_dir = exam_dir / "runs" / run_id
        summary = {"exam_code": code, "run_id": run_id,
                   "exported": exported, "source": "runner",
                   "status": "complete", "validate_site": "pass",
                   "gate_results": {"pass": 10, "hold": 1,
                                    "uncertain": 0, "fail": 0}}
        write_json(run_dir / "summary.json", summary)
        write_json(run_dir / ("%s.site-format.v2.json" % code),
                   _site_file(code, exported))
        write_json(run_dir / "export" / "cannot-convert.json",
                   [{"question_key": h["id"], "reason": h["reason"]}
                    for h in held])
        if flags is not None:
            write_json(exam_dir / "review"
                       / ("ready-flags-%s.json" % code), flags)
        return run_dir

    def test_held_item_named_in_sidecar_is_flagged_not_held(self):
        run = self.make_run(
            "ACM-100", "run1", 5,
            [{"id": "q002", "reason": "domain_unmapped"},
             {"id": "q003", "reason": "held_source_image"}],
            flags=[flag_entry("ACM-100-q002", ["domain_unmapped"],
                              "Domain is not mapped.", 62)])
        code = batch_summary.main(
            ["--run-dirs", str(run), "--out", str(self.out),
             "--table-out", str(self.table)])
        self.assertEqual(code, 0)
        exam = json.loads(self.out.read_text(encoding="utf-8"))["exams"][0]
        self.assertEqual(exam["held"],
                         [{"id": "q003", "reason": "held_source_image"}])
        self.assertEqual(exam["flagged"], [{
            "id": "ACM-100-q002", "flags": ["domain_unmapped"],
            "flag_reason": "Domain is not mapped.",
            "confidence_pct": 62, "confidence_source": "z7",
            "answer_status": "researched_unverified"}])
        self.assertEqual(exam["flagged_ready"], 1)
        self.assertEqual(exam["clean_ready"], 4)
        self.assertEqual(exam["ready_total"], 5)
        self.assertEqual(exam["exported"], 5)
        table = self.table.read_text(encoding="utf-8")
        self.assertIn("domain_unmapped", table)
        self.assertIn("Flagged ready items", table)

    def test_flagged_held_item_outside_v2_still_counts_as_ready(self):
        run = self.make_run(
            "ACM-100", "run1", 5,
            [{"id": "q009", "reason": "held_out_of_scope"}],
            flags=[flag_entry("ACM-100-q009", ["out_of_scope"],
                              "Topic is outside the guide.", 71)])
        code = batch_summary.main(["--run-dirs", str(run),
                                   "--out", str(self.out)])
        self.assertEqual(code, 0)
        exam = json.loads(self.out.read_text(encoding="utf-8"))["exams"][0]
        self.assertEqual(exam["held"], [])
        self.assertEqual(exam["flagged_ready"], 1)
        self.assertEqual(exam["clean_ready"], 5)
        self.assertEqual(exam["ready_total"], 6)

    def test_sidecar_entry_matching_nothing_is_not_counted(self):
        run = self.make_run(
            "ACM-100", "run1", 5, [],
            flags=[flag_entry("ACM-100-q099", ["domain_unmapped"],
                              "Domain is not mapped.", 62)])
        code = batch_summary.main(["--run-dirs", str(run),
                                   "--out", str(self.out)])
        self.assertEqual(code, 0)
        exam = json.loads(self.out.read_text(encoding="utf-8"))["exams"][0]
        self.assertEqual(exam["flagged_ready"], 0)
        self.assertEqual(exam["clean_ready"], 5)
        self.assertEqual(exam["flagged_not_in_ready"], ["ACM-100-q099"])

    def test_no_sidecar_means_no_flagged_items(self):
        run = self.make_run(
            "ACM-100", "run1", 5,
            [{"id": "q002", "reason": "held_source_image"}])
        code = batch_summary.main(["--run-dirs", str(run),
                                   "--out", str(self.out)])
        self.assertEqual(code, 0)
        exam = json.loads(self.out.read_text(encoding="utf-8"))["exams"][0]
        self.assertEqual(exam["held"],
                         [{"id": "q002", "reason": "held_source_image"}])
        self.assertEqual(exam["flagged"], [])
        self.assertEqual(exam["flagged_ready"], 0)
        self.assertEqual(exam["clean_ready"], 5)


def _make_image(path, width, height):
    from PIL import Image
    im = Image.new("RGB", (width, height), color=(200, 200, 200))
    im.save(path, "PNG")


def _split_item(qid, stem, options, answer_raw, pages, images):
    return {"question_key": qid, "pages": pages, "stem": stem,
            "options": options, "answer_raw": answer_raw,
            "question_images": images[:1], "answer_images": images[1:],
            "ocr_table": [["Answer Options", "Answer Area", ""]]}


def _fidelity_row(qid, reason, status="held", key_source="",
                  researched=False):
    return {"question_key": qid, "status": status, "reason": reason,
            "key_source": key_source, "researched": researched}


class ReviewPackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.exam_dir = self.root / "exams" / "ACM-100"
        self.run_dir = self.exam_dir / "runs" / "run1"
        (self.run_dir / "extracted").mkdir(parents=True)
        (self.run_dir / "export").mkdir(parents=True)
        self.media = self.run_dir / "media" / "src"
        self.media.mkdir(parents=True)
        _make_image(self.media / "p-1_1.png", 800, 300)
        split = {
            "q001": _split_item(
                "q001", "Which Acme service stores keys?",
                {"a": "Vault", "b": "Notes"}, "A", [1], ["p-1_1.png"]),
            "q002": _split_item(
                "q002", "Which Acme service queues work?",
                {"a": "Queue", "b": "Store"}, "", [2], ["p-1_1.png"]),
            "q003": _split_item(
                "q003", "Pick the right Acme region word.",
                {"a": "hot", "b": "cool"}, "", [3], ["p-1_1.png"]),
            "q004": _split_item(
                "q004", "Which Acme key is marked?",
                {"a": "Alpha", "b": "Beta"}, "A", [4], ["p-1_1.png"]),
        }
        with open(self.run_dir / "extracted" / "split.json", "w",
                  encoding="utf-8") as fh:
            json.dump(split, fh)
        fidelity = {"items": [
            _fidelity_row("ACM-100-q001", "domain_unmapped",
                          key_source="text"),
            _fidelity_row("ACM-100-q002", "held_out_of_scope",
                          key_source="text"),
            _fidelity_row("ACM-100-q003", "answer key is not certain",
                          key_source="pixel_disagree"),
            _fidelity_row("ACM-100-q004", "", status="exported",
                          key_source="text", researched=True),
        ]}
        with open(self.run_dir / "export" / "fidelity.json", "w",
                  encoding="utf-8") as fh:
            json.dump(fidelity, fh)
        site = {"exam": {"exam_code": "ACM-100",
                         "name": "Acme Cloud Associate"},
                "questions": [{
                    "question_key": "ACM-100-q004",
                    "type": "single_choice",
                    "answer": {"answer_key": {"a": "Alpha"},
                               "status": "researched_unverified"}}]}
        with open(self.run_dir / "ACM-100.site-format.v2.json", "w",
                  encoding="utf-8") as fh:
            json.dump(site, fh)
        visual = {"q004": {"rows": [{"id": "a", "text": "Alpha"},
                                     {"id": "b", "text": "Beta"}]}}
        with open(self.run_dir / "extracted" / "visual_draft.json",
                  "w", encoding="utf-8") as fh:
            json.dump(visual, fh)
        self.out = self.root / "review" / "run1"

    def tearDown(self):
        self.tmp.cleanup()

    def write_sidecar(self, entries):
        write_json(self.exam_dir / "review"
                   / "ready-flags-ACM-100.json", entries)

    def build(self, **kwargs):
        return brp.build_pack(self.run_dir, "ACM-100", "run1",
                              self.out, **kwargs)

    def item(self, qid):
        return json.loads(
            (self.out / "items" / (qid + ".json")).read_text(
                encoding="utf-8"))

    def test_flagged_held_item_gets_flagged_ready_queue(self):
        self.write_sidecar([flag_entry(
            "ACM-100-q001", ["domain_unmapped"],
            "Domain is not mapped to an official domain.", 62)])
        manifest = self.build()
        self.assertEqual(manifest["flagged_ready"], 1)
        self.assertEqual(manifest["held"], 2)
        self.assertEqual(manifest["owner_queue"], 0)
        self.assertEqual(manifest["research_queue"], 2)
        item = self.item("ACM-100-q001")
        self.assertEqual(item["queue"], brp.QUEUE_FLAGGED_READY)
        self.assertTrue(item["ready_flagged"])
        self.assertEqual(item["flags"], ["domain_unmapped"])
        self.assertEqual(item["flag_reason"],
                         "Domain is not mapped to an official domain.")
        self.assertEqual(item["confidence_pct"], 62)
        self.assertEqual(item["confidence_source"], "z7")
        entry = [m for m in manifest["items"]
                 if m["qid"] == "ACM-100-q001"][0]
        self.assertEqual(entry["queue"], brp.QUEUE_FLAGGED_READY)
        self.assertEqual(entry["flags"], ["domain_unmapped"])
        self.assertEqual(manifest["flagged_items"], [{
            "qid": "ACM-100-q001", "flags": ["domain_unmapped"],
            "flag_reason": "Domain is not mapped to an official domain.",
            "confidence_pct": 62}])

    def test_flagged_out_of_scope_item_leaves_research_queue(self):
        self.write_sidecar([flag_entry(
            "ACM-100-q002", ["out_of_scope"],
            "Topic is excluded by the current official guide.", 71)])
        manifest = self.build()
        self.assertEqual(manifest["flagged_ready"], 1)
        self.assertEqual(manifest["research_queue"], 1)
        item = self.item("ACM-100-q002")
        self.assertEqual(item["queue"], brp.QUEUE_FLAGGED_READY)
        self.assertEqual(item["flags"], ["out_of_scope"])

    def test_unflagged_held_item_keeps_old_routing(self):
        self.write_sidecar([flag_entry(
            "ACM-100-q001", ["domain_unmapped"],
            "Domain is not mapped to an official domain.", 62)])
        manifest = self.build()
        self.assertEqual(manifest["held"], 2)
        item = self.item("ACM-100-q003")
        self.assertEqual(item["queue"], "research")
        self.assertNotIn("ready_flagged", item)
        self.assertNotIn("flags", item)

    def test_no_sidecar_means_no_flagged_items(self):
        manifest = self.build()
        self.assertEqual(manifest["flagged_ready"], 0)
        self.assertEqual(manifest["flagged_items"], [])
        self.assertEqual(manifest["held"], 3)
        item = self.item("ACM-100-q001")
        self.assertEqual(item["queue"], "owner")
        self.assertNotIn("flags", item)

    def test_confirm_item_named_in_sidecar_carries_its_flag(self):
        self.write_sidecar([flag_entry(
            "ACM-100-q004", ["researched_unverified"],
            "The researched key is not verified.", 55)])
        manifest = self.build()
        self.assertEqual(manifest["confirm_queue"], 1)
        item = self.item("ACM-100-q004")
        self.assertEqual(item["queue"], "confirm")
        self.assertTrue(item["ready_flagged"])
        self.assertEqual(item["flags"], ["researched_unverified"])
        self.assertEqual(item["confidence_pct"], 55)

    def test_explicit_ready_flags_path_is_used(self):
        path = self.root / "flags.json"
        write_json(path, [flag_entry(
            "ACM-100-q001", ["domain_unmapped"],
            "Domain is not mapped to an official domain.", 62)])
        manifest = self.build(ready_flags_path=str(path))
        self.assertEqual(manifest["flagged_ready"], 1)
        self.assertEqual(
            self.item("ACM-100-q001")["queue"],
            brp.QUEUE_FLAGGED_READY)


if __name__ == "__main__":
    unittest.main()
