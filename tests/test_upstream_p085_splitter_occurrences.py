"""Tests for t131 p085: the splitter preserves every occurrence.

The bug: split_items keyed its output by source question number
alone. Numbering restarts across PDF sections, so the same number
starts several different questions and every earlier occurrence was
silently overwritten, last wins. Track A deferred batches 1 to 3
processed only 1,426 of 3,011 dispatched questions, every missing
one in a Microsoft exam.

The fix: the first occurrence keeps the plain qNNN key, repeat
occurrences get a deterministic occurrence suffix in source order
(qNNNo2, qNNNo3, ...), each record carries source_number,
occurrence_index and occurrence_count, a key collision raises
instead of overwriting, and the export reader keeps the suffix
when stripping an exam prefix so occurrences cannot collapse back
together downstream. The builder bare-key helpers keep it too.

All fixtures are synthetic; no real exam text, keys or counts.
Skipped unless a patched upstream checkout is available
(CERTPASSLY_UPSTREAM or skill/vendor/certpassly-exam-pipeline).
"""
import os
import sys
import unittest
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
BTE = _load("build_technical_export") if UP is not None else None

LAYOUT = {"start": "Question n", "answer": "Correct Answer:",
          "profile": "question_n_correct_answer"}


def _deny():
    cfg = UP / "config" / "pipeline.example.yaml"
    settings = SS.load(explicit=str(cfg))
    return EOP.compile_deny(settings)


def _el(text, page=1):
    return {"k": "txt", "t": text, "page": page, "top": 0, "left": 0}


def _block(number, tag, page=1):
    return [
        _el("Question %d" % number, page),
        _el("Synthetic stem %s?" % tag, page),
        _el("A. First option", page),
        _el("B. Second option", page),
        _el("C. Third option", page),
        _el("D. Fourth option", page),
        _el("Correct Answer: B", page),
    ]


def _restart_fixture():
    """Numbering restarts 1..3 three times: 9 starts, 9 questions."""
    els = []
    for section in range(3):
        for number in (1, 2, 3):
            els.extend(_block(number, "s%dq%d" % (section + 1, number),
                              section + 1))
    return els


@unittest.skipUnless(UP is not None, "upstream checkout not available")
class SplitterOccurrenceTests(unittest.TestCase):
    def test_numbering_restart_loses_no_question(self):
        layout = dict(LAYOUT)
        split, _, _ = EOP.split_items(_restart_fixture(), layout, _deny())
        self.assertEqual(len(split), 9)
        self.assertEqual(
            list(split),
            ["q001", "q002", "q003",
             "q001o2", "q002o2", "q003o2",
             "q001o3", "q002o3", "q003o3"])
        stems = [rec["stem"] for rec in split.values()]
        self.assertEqual(
            stems,
            ["Synthetic stem s%dq%d?" % (s, n)
             for s in (1, 2, 3) for n in (1, 2, 3)])

    def test_occurrence_provenance_recorded(self):
        split, _, _ = EOP.split_items(_restart_fixture(), dict(LAYOUT),
                                      _deny())
        first = split["q002"]
        self.assertEqual(first["source_number"], 2)
        self.assertEqual(first["occurrence_index"], 1)
        self.assertEqual(first["occurrence_count"], 3)
        third = split["q002o3"]
        self.assertEqual(third["question_key"], "q002o3")
        self.assertEqual(third["source_number"], 2)
        self.assertEqual(third["occurrence_index"], 3)
        self.assertEqual(third["occurrence_count"], 3)

    def test_mixed_repeats_all_preserved(self):
        els = []
        for i, number in enumerate((5, 5, 6, 6, 6)):
            els.extend(_block(number, "m%d" % i))
        split, _, _ = EOP.split_items(els, dict(LAYOUT), _deny())
        self.assertEqual(len(split), 5)
        self.assertEqual(list(split),
                         ["q005", "q005o2", "q006", "q006o2", "q006o3"])
        self.assertEqual(split["q006o3"]["occurrence_index"], 3)
        self.assertEqual(split["q005"]["occurrence_count"], 2)

    def test_no_repeat_keys_unchanged(self):
        els = []
        for number in (1, 2, 3):
            els.extend(_block(number, "u%d" % number))
        split, _, _ = EOP.split_items(els, dict(LAYOUT), _deny())
        self.assertEqual(list(split), ["q001", "q002", "q003"])
        for rec in split.values():
            self.assertEqual(rec["occurrence_index"], 1)
            self.assertEqual(rec["occurrence_count"], 1)

    def test_starts_reconcile_with_items(self):
        layout = dict(LAYOUT)
        split, _, unparsed = EOP.split_items(_restart_fixture(), layout,
                                             _deny())
        report = EOP.build_split_report(layout, split, unparsed)
        self.assertEqual(report["question_starts_found"], 9)
        self.assertEqual(report["items"], 9)
        self.assertEqual(report["question_starts_found"],
                         report["items"])
        self.assertEqual(report["repeated_occurrence_items"], 6)

    def test_downstream_keying_does_not_recollapse(self):
        # The export reader strips the exam prefix; the occurrence
        # suffix must survive or q005 and q005o2 become one question.
        self.assertEqual(BTE._short_question_key("ACM-100-q005"), "q005")
        self.assertEqual(BTE._short_question_key("ACM-100-q005o2"),
                         "q005o2")
        self.assertEqual(BTE._short_question_key("q005o2"), "q005o2")
        self.assertNotEqual(
            BTE._short_question_key("ACM-100-q005"),
            BTE._short_question_key("ACM-100-q005o2"))
        # Exam-scoped site keys keep occurrences distinct too.
        self.assertEqual(BTE.site_question_key("ACM-100", "q005o2"),
                         "ACM-100-q005o2")

    def test_builder_bare_key_keeps_occurrence_suffix(self):
        import build_template_v1
        import check_publish_ready
        for mod in (build_template_v1, check_publish_ready):
            self.assertEqual(mod._bare_key("ACM-100-q005"), "q005")
            self.assertEqual(mod._bare_key("ACM-100-q005o2"), "q005o2")
            self.assertEqual(mod._bare_key("q005o2"), "q005o2")
            self.assertEqual(mod._bare_key("not-a-key"), "not-a-key")

    def test_twelve_repeats_of_one_number_all_preserved(self):
        # t183: source ordinals past nine keep counting in source
        # order; no occurrence overwrites an earlier one.
        els = []
        for i in range(12):
            els.extend(_block(7, "r%d" % i))
        split, _, _ = EOP.split_items(els, dict(LAYOUT), _deny())
        self.assertEqual(len(split), 12)
        self.assertEqual(
            list(split),
            ["q007"] + ["q007o%d" % n for n in range(2, 13)])
        self.assertEqual(split["q007o12"]["occurrence_index"], 12)
        self.assertEqual(split["q007o12"]["occurrence_count"], 12)
        self.assertEqual(
            [rec["stem"] for rec in split.values()],
            ["Synthetic stem r%d?" % i for i in range(12)])

    def test_interleaved_repeats_keep_source_order(self):
        # t183: repeats interleaved with other numbers keep the
        # exact source order and per-number occurrence counts.
        els = []
        for i, number in enumerate((1, 2, 1, 2, 1)):
            els.extend(_block(number, "i%d" % i))
        split, _, _ = EOP.split_items(els, dict(LAYOUT), _deny())
        self.assertEqual(
            list(split),
            ["q001", "q002", "q001o2", "q002o2", "q001o3"])
        self.assertEqual(split["q001"]["occurrence_count"], 3)
        self.assertEqual(split["q002"]["occurrence_count"], 2)
        self.assertEqual(
            [rec["stem"] for rec in split.values()],
            ["Synthetic stem i%d?" % i for i in range(5)])


if __name__ == "__main__":
    unittest.main()
