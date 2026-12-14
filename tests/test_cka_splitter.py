"""Tests for ORDER-027 item 5, patch p063: the CKA splitter falls back
to Answer markers.

The bug: batch 1 CKA on 0.2.77 found 6 question starts against 67
Answer markers, so the start-based split silently dropped 63 blocks.
With p063 the splitter falls back to the Answer markers as delimiters
when markers outnumber starts, holds the blocks it cannot confidently
split with a reason, and reports the mismatch (question starts found,
Answer markers found, blocks held) in extracted/split_report.json,
which the runner carries into the public run summary as codes and
counts only. Lab or performance blocks get suggested_type lab_task,
or an explicit cannot-convert hold when they cannot be converted.
No block is silently dropped.

All fixtures are synthetic Acme Cloud / ACM-100 style; no real exam
text, keys, receipts or secrets are used. Skipped unless a patched
upstream checkout is available (CERTPASSLY_UPSTREAM or
skill/vendor/certpassly-exam-pipeline).
"""
import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "extract_owner_pdf.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "extract_owner_pdf.py").is_file():
        return vend
    return None


UP = _upstream_dir()


def _load(name):
    sys.path.insert(0, str(UP / "scripts"))
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        name, UP / "scripts" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


EOP = _load("extract_owner_pdf") if UP is not None else None
SS = _load("site_settings") if UP is not None else None

LAYOUT = {"start": "Question n", "answer": "Correct Answer:",
          "profile": "question_n_correct_answer"}


def _deny():
    cfg = UP / "config" / "pipeline.example.yaml"
    settings = SS.load(explicit=str(cfg))
    return EOP.compile_deny(settings)


def _el(text, page=1):
    return {"k": "txt", "t": text, "page": page, "top": 0, "left": 0}


def _choice_block(stem, key, page=1):
    """A synthetic four-option block with an Answer marker."""
    return [
        _el(stem, page),
        _el("A. First option", page),
        _el("B. Second option", page),
        _el("C. Third option", page),
        _el("D. Fourth option", page),
        _el("Correct Answer: " + key, page),
    ]


def _cka_fixture():
    """2 question starts, 8 Answer markers, 1 lab block, 1 empty
    block and 1 trailing fragment. The old split keeps 2 items and
    drops the rest; the fallback keeps 7 items and holds 2 blocks.
    """
    els = [_el("Acme Cloud Practice Test", 1)]
    els.append(_el("Question 1", 1))
    els.extend(_choice_block(
        "Which Acme Cloud service stores practice files?", "B", 1))
    els.extend(_choice_block(
        "Which Acme Cloud region hosts the practice data?", "C", 2))
    els.extend(_choice_block(
        "Which Acme Cloud role may read the practice files?", "A", 2))
    els.extend([
        _el("Complete the lab task: create a practice bucket in the "
            "lab and store one file in it.", 3),
        _el("Correct Answer:", 3),
    ])
    els.extend(_choice_block(
        "Which Acme Cloud setting limits practice file size?", "D", 3))
    els.append(_el("Question 6", 4))
    els.extend(_choice_block(
        "Which Acme Cloud log shows practice file access?", "A", 4))
    els.extend(_choice_block(
        "Which Acme Cloud key rotates the practice credentials?", "B", 4))
    els.append(_el("Correct Answer:", 5))
    els.append(_el("Appendix notes for the practice set.", 5))
    return els


def _counts(els):
    start_rx = dict(EOP.START_PATTERNS)[LAYOUT["start"]]
    ans_rx = dict(EOP.ANSWER_PATTERNS)[LAYOUT["answer"]]
    starts = sum(1 for e in els
                 if EOP.match_start(e["t"].strip(), start_rx))
    markers = sum(1 for e in els if ans_rx.match(e["t"].strip()))
    return starts, markers


@unittest.skipUnless(UP is not None, "upstream checkout not available")
class CkaFallbackTests(unittest.TestCase):
    def test_fixture_counts_mirror_batch_1_shape(self):
        starts, markers = _counts(_cka_fixture())
        self.assertEqual(starts, 2)
        self.assertEqual(markers, 8)

    def test_fallback_keeps_every_answer_block(self):
        split, _, unparsed = EOP.split_items(
            _cka_fixture(), dict(LAYOUT), _deny())
        self.assertEqual(len(split), 7, split.keys())
        self.assertEqual(sorted(split), ["q%03d" % i for i in range(1, 8)])
        for i in range(1, 8):
            self.assertEqual(split["q%03d" % i]["split_mode"],
                             "answer_marker_fallback")
        self.assertEqual(split["q001"]["answer_raw"], "B")
        self.assertEqual(split["q002"]["answer_raw"], "C")
        self.assertEqual(split["q003"]["answer_raw"], "A")
        self.assertEqual(split["q005"]["answer_raw"], "D")
        self.assertEqual(split["q006"]["answer_raw"], "A")
        self.assertEqual(split["q007"]["answer_raw"], "B")
        self.assertEqual(split["q006"]["question_start_number"], 6)
        self.assertEqual(split["q001"]["question_start_number"], 1)

    def test_unmatched_blocks_are_held_with_a_reason(self):
        _, _, unparsed = EOP.split_items(
            _cka_fixture(), dict(LAYOUT), _deny())
        reasons = sorted(u["reason"] for u in unparsed
                         if u["reason"] in EOP.SPLIT_HOLD_REASONS)
        self.assertEqual(reasons, ["split_mismatch_empty_block",
                                   "split_mismatch_no_answer_marker"])

    def test_lab_block_gets_its_own_type(self):
        split, _, _ = EOP.split_items(
            _cka_fixture(), dict(LAYOUT), _deny())
        lab = split["q004"]
        self.assertEqual(lab.get("suggested_type"), "lab_task")
        self.assertIn("lab task", lab["stem"])
        self.assertEqual(lab["options"], {})
        self.assertEqual(lab["answer_raw"], "")

    def test_mismatch_report_carries_codes_and_counts_only(self):
        els = _cka_fixture()
        layout = dict(LAYOUT)
        split, _, unparsed = EOP.split_items(els, layout, _deny())
        report = EOP.build_split_report(layout, split, unparsed)
        self.assertEqual(report, {
            "question_starts_found": 2,
            "answer_markers_found": 8,
            "split_mode": "answer_marker_fallback",
            "items": 7,
            "fallback_items": 7,
            "lab_items": 1,
            "repeated_occurrence_items": 0,
            "blocks_held": 2,
            "held_reasons": {"split_mismatch_empty_block": 1,
                             "split_mismatch_no_answer_marker": 1},
            "mismatch": True,
        })
        dumped = json.dumps(report)
        for word in ("Acme", "bucket", "region", "Appendix"):
            self.assertNotIn(word, dumped)

    def test_no_starts_at_all_still_splits_on_markers(self):
        els = [_el("Acme Cloud Practice Test", 1)]
        els.extend(_choice_block(
            "Which Acme Cloud service stores practice files?", "B", 1))
        els.extend(_choice_block(
            "Which Acme Cloud region hosts the practice data?", "C", 2))
        starts, markers = _counts(els)
        self.assertEqual((starts, markers), (0, 2))
        split, _, unparsed = EOP.split_items(els, dict(LAYOUT), _deny())
        self.assertEqual(len(split), 2)
        self.assertEqual(split["q001"]["answer_raw"], "B")
        self.assertEqual(split["q002"]["answer_raw"], "C")
        # No start anchors the cover, so the title stays in the first
        # stem instead of dropping the first block as cover.
        self.assertIn("Acme Cloud Practice Test", split["q001"]["stem"])
        self.assertEqual(
            [u["reason"] for u in unparsed
             if u["reason"] in EOP.SPLIT_HOLD_REASONS], [])

    def test_trailing_lab_fragment_gets_cannot_convert_hold(self):
        els = [_el("Acme Cloud Practice Test", 1)]
        els.extend(_choice_block(
            "Which Acme Cloud service stores practice files?", "B", 1))
        els.append(_el("Complete the lab task in the practice lab.", 2))
        split, _, unparsed = EOP.split_items(els, dict(LAYOUT), _deny())
        self.assertEqual(len(split), 1)
        reasons = [u["reason"] for u in unparsed
                   if u["reason"] in EOP.SPLIT_HOLD_REASONS]
        self.assertEqual(reasons, ["cannot_convert_lab_task"])

    def test_answer_tail_lines_stay_with_their_marker(self):
        els = [_el("Acme Cloud Practice Test", 1)]
        els.extend([
            _el("Which Acme Cloud service stores practice files?", 1),
            _el("A. First option", 1),
            _el("B. Second option", 1),
            _el("Correct Answer: A", 1),
            _el("A, B", 1),
        ])
        els.extend(_choice_block(
            "Which Acme Cloud region hosts the practice data?", "C", 2))
        split, _, _ = EOP.split_items(els, dict(LAYOUT), _deny())
        self.assertEqual(len(split), 2)
        self.assertEqual(split["q001"]["answer_raw"], "A A, B")
        self.assertNotIn("A, B", split["q002"]["stem"])


@unittest.skipUnless(UP is not None, "upstream checkout not available")
class NormalSplitUnchangedTests(unittest.TestCase):
    def test_equal_counts_use_question_starts(self):
        els = [_el("Acme Cloud Practice Test", 1)]
        els.append(_el("Question 1", 1))
        els.extend(_choice_block(
            "Which Acme Cloud service stores practice files?", "B", 1))
        els.append(_el("Question 2", 2))
        els.extend(_choice_block(
            "Which Acme Cloud region hosts the practice data?", "C", 2))
        layout = dict(LAYOUT)
        split, _, unparsed = EOP.split_items(els, layout, _deny())
        self.assertEqual(sorted(split), ["q001", "q002"])
        self.assertEqual(split["q001"]["marker"], "Question n 1")
        self.assertNotIn("split_mode", split["q001"])
        report = EOP.build_split_report(layout, split, unparsed)
        self.assertEqual(report["split_mode"], "question_starts")
        self.assertFalse(report["mismatch"])
        self.assertEqual(report["blocks_held"], 0)

    def test_lab_tag_applies_in_normal_mode_too(self):
        els = [_el("Acme Cloud Practice Test", 1)]
        els.append(_el("Question 1", 1))
        els.extend([
            _el("Complete the lab task: create a practice bucket in the "
                "lab and store one file in it.", 1),
            _el("Correct Answer:", 1),
        ])
        split, _, _ = EOP.split_items(els, dict(LAYOUT), _deny())
        self.assertEqual(split["q001"].get("suggested_type"), "lab_task")


@unittest.skipUnless(UP is not None, "upstream checkout not available")
class SplitReportMainTests(unittest.TestCase):
    @unittest.skipUnless(__import__("shutil").which("pdftohtml"),
                         "pdftohtml not installed")
    def test_main_writes_split_report(self):
        import fitz
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "syn.pdf"
            doc = fitz.open()
            page = doc.new_page()
            page.insert_text((72, 72), "Acme Cloud Practice Test")
            doc.save(str(pdf))
            doc.close()
            out = Path(tmp) / "out"
            buf = io.StringIO()
            with redirect_stdout(buf):
                rc = EOP.main(["extract_owner_pdf.py", str(pdf), str(out)])
            self.assertEqual(rc, 0, buf.getvalue())
            report = json.loads(
                (out / "extracted" / "split_report.json")
                .read_text(encoding="utf-8"))
            self.assertEqual(report["question_starts_found"], 0)
            self.assertEqual(report["answer_markers_found"], 0)
            self.assertFalse(report["mismatch"])
            self.assertEqual(report["items"], 0)


class PublicSummarySplitTests(unittest.TestCase):
    def test_summary_carries_split_mismatch(self):
        import run_three_phase as r3p
        with tempfile.TemporaryDirectory() as tmp:
            run = Path(tmp) / "ACM-100"
            reports = run / "phase-reports"
            (run / "extracted").mkdir(parents=True)
            (run / "extracted" / "split_report.json").write_text(
                json.dumps({
                    "question_starts_found": 2,
                    "answer_markers_found": 8,
                    "split_mode": "answer_marker_fallback",
                    "items": 7,
                    "fallback_items": 7,
                    "lab_items": 1,
                    "repeated_occurrence_items": 0,
                    "blocks_held": 2,
                    "held_reasons": {
                        "split_mismatch_empty_block": 1,
                        "split_mismatch_no_answer_marker": 1},
                    "mismatch": True,
                }), encoding="utf-8")
            buf = io.StringIO()
            with redirect_stdout(buf):
                r3p._write_public_summary(reports, "ACM-100", {},
                                          "passed", 0, None)
            summary = json.loads(
                (reports / "public-summary.json").read_text(
                    encoding="utf-8"))
            self.assertEqual(summary["split_mismatch"], {
                "question_starts_found": 2,
                "answer_markers_found": 8,
                "split_mode": "answer_marker_fallback",
                "items": 7,
                "fallback_items": 7,
                "lab_items": 1,
                "repeated_occurrence_items": 0,
                "blocks_held": 2,
                "held_reasons": {"split_mismatch_empty_block": 1,
                                 "split_mismatch_no_answer_marker": 1},
                "mismatch": True,
            })

    def test_summary_without_split_report_has_no_mismatch(self):
        import run_three_phase as r3p
        with tempfile.TemporaryDirectory() as tmp:
            reports = Path(tmp) / "ACM-100" / "phase-reports"
            buf = io.StringIO()
            with redirect_stdout(buf):
                r3p._write_public_summary(reports, "ACM-100", {},
                                          "passed", 0, None)
            summary = json.loads(
                (reports / "public-summary.json").read_text(
                    encoding="utf-8"))
            self.assertIsNone(summary["split_mismatch"])


if __name__ == "__main__":
    unittest.main()
