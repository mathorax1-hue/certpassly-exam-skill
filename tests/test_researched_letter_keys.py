"""Tests for ORDER-014B item 6 (p046): researched keys for letter types.

The loader (vendor researched_keys.py and skill scripts/researched_keys.py)
used to accept only yes_no_matrix rows with yes/no values, so a researched
key for a choice question never loaded. The fix accepts the types the
export applier can carry, with a per-type key shape: yes/no values for
yes_no_matrix, one option letter for single_choice, true_false and
image_based_choice, at least two option letters for multiple_select.
The export applier carries a letter key through answer_raw (the path
build_answer_key reads), so the key reaches the site file marked
researched, never owner_key, and the fidelity gate still holds the item
on any other ground.

All fixtures here are synthetic; no real exam text or key is used. The
7-row overlay fixture mirrors the shape of the real 2V0-21.23 overlay
(7 rows, all image_based_choice, High confidence, 1 to 3 sources each)
with synthetic question ids and letters, and the 14-row fixture mirrors
the AZ-900 overlay shape (14 yes_no_matrix rows) the same way.
"""
import copy
import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPTS = ROOT / "vendor" / "certpassly-exam-pipeline" / "scripts"


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "build_technical_export.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "build_technical_export.py").is_file():
        return vend
    return None


UP = _upstream_dir()


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


RK_SKILL = _load("researched_keys_skill_p046",
                 ROOT / "scripts" / "researched_keys.py")
RK_VENDOR = _load("researched_keys_vendor_p046",
                  SCRIPTS / "researched_keys.py") if UP is not None else None


def _row(qid, key, typ, sources=None):
    if sources is None:
        sources = [{"statement": 1,
                    "url": "https://learn.example.com/docs/page",
                    "quote": "The official page states the answer."}]
    return {"question_key": qid, "key": key, "type": typ,
            "status": "researched, not owner-confirmed",
            "sources": sources, "confidence": "High"}


def _overlay_rows():
    # Same shape as the real 2V0-21.23 overlay: 7 rows, all
    # image_based_choice, High, 1 to 3 sources each. Synthetic ids
    # and letters; the real overlay is never copied here.
    letters = ["b", "a", "d", "c", "b", "a", "d"]
    counts = [3, 1, 1, 2, 3, 2, 3]
    rows = []
    for i, (letter, n) in enumerate(zip(letters, counts)):
        srcs = [{"statement": j + 1,
                 "url": "https://learn.example.com/docs/page-%d" % (j + 1),
                 "quote": "The official page states the answer."}
                for j in range(n)]
        rows.append(_row("TEST-q%03d" % (101 + i), [letter],
                         "image_based_choice", sources=srcs))
    return rows


def _az900_shape_rows():
    # Same shape as the AZ-900 overlay: 14 yes_no_matrix rows.
    patterns = [["yes", "no", "yes"], ["no", "no", "yes"],
                ["yes", "yes", "no"], ["no", "yes", "no"]]
    rows = []
    for i in range(14):
        rows.append(_row("TEST-q%03d" % (201 + i),
                         list(patterns[i % len(patterns)]),
                         "yes_no_matrix"))
    return rows


class LoaderLetterTypeTests(unittest.TestCase):
    def _load_rows(self, rk, rows):
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "researched-keys.json"
            path.write_text(json.dumps({"exam": "TEST", "keys": rows}),
                            encoding="utf-8")
            return rk.load_researched_keys(None, "TEST",
                                           explicit=str(path))

    def test_overlay_shape_rows_load_on_skill_loader(self):
        out = self._load_rows(RK_SKILL, _overlay_rows())
        self.assertEqual(len(out), 7)
        self.assertEqual(sorted(out), ["q%03d" % (101 + i) for i in range(7)])
        for rec in out.values():
            self.assertEqual(rec["type"], "image_based_choice")
            self.assertEqual(rec["status"],
                             "researched, not owner-confirmed")

    @unittest.skipUnless(RK_VENDOR is not None, "no upstream checkout")
    def test_overlay_shape_rows_load_on_vendor_loader(self):
        out = self._load_rows(RK_VENDOR, _overlay_rows())
        self.assertEqual(len(out), 7)

    def test_single_choice_and_true_false_letters_load(self):
        for typ in ("single_choice", "true_false"):
            out = self._load_rows(RK_SKILL, [_row("TEST-q001", ["c"], typ)])
            self.assertEqual(sorted(out), ["q001"], typ)

    def test_multiple_select_needs_two_letters(self):
        out = self._load_rows(
            RK_SKILL, [_row("TEST-q001", ["a", "c"], "multiple_select")])
        self.assertEqual(sorted(out), ["q001"])
        out = self._load_rows(
            RK_SKILL, [_row("TEST-q001", ["a"], "multiple_select")])
        self.assertEqual(out, {})

    def test_letter_types_reject_wrong_key_shapes(self):
        bad = [
            _row("TEST-q001", ["a", "c"], "single_choice"),
            _row("TEST-q001", ["a", "c"], "image_based_choice"),
            _row("TEST-q001", ["yes"], "single_choice"),
            _row("TEST-q001", ["ab"], "single_choice"),
            _row("TEST-q001", ["i"], "single_choice"),
            _row("TEST-q001", [""], "single_choice"),
            _row("TEST-q001", ["a", "yes"], "multiple_select"),
        ]
        for row in bad:
            self.assertEqual(self._load_rows(RK_SKILL, [row]), {}, row)

    def test_yes_no_matrix_rows_still_load(self):
        out = self._load_rows(RK_SKILL, _az900_shape_rows())
        self.assertEqual(len(out), 14)

    def test_other_types_are_still_skipped(self):
        for typ, key in (
                ("single_choice_matrix", ["a"]),
                ("multi_select_matrix", ["a", "b"]),
                ("hotspot_single", ["r1"]),
                ("hotspot_multi", ["r1", "r2"]),
                ("drag_drop", ["a"]),
                ("ordering", ["a", "b"]),
                ("matching", ["a"]),
                ("categorization", ["a"]),
                ("inline_dropdown", ["a"]),
                ("text_cloze", ["answer"]),
                ("short_text", ["answer"]),
                ("numeric", ["42"]),
                ("scenario_standalone", ["a"]),
                ("case_study_group", ["a"])):
            out = self._load_rows(RK_SKILL, [_row("TEST-q001", key, typ)])
            self.assertEqual(out, {}, typ)

    def test_is_complete_per_type(self):
        self.assertTrue(RK_SKILL.is_complete(
            _row("TEST-q001", ["d"], "image_based_choice")))
        self.assertTrue(RK_SKILL.is_complete(
            _row("TEST-q001", ["yes", "no"], "yes_no_matrix")))
        self.assertFalse(RK_SKILL.is_complete(
            _row("TEST-q001", ["yes", "no"], "single_choice")))


BTE = None
if UP is not None:
    os.environ["CERTPASSLY_SKILL_ROOT"] = str(UP)
    sys.path.insert(0, str(UP / "scripts"))
    BTE = _load("build_technical_export_p046",
                UP / "scripts" / "build_technical_export.py")

EXAM = "TEST-P046"
STEM = ("Refer to the exhibit. Which color is the sky on a clear day "
        "in the test town?")
OPTIONS = {"a": "Blue", "b": "Green", "c": "Red", "d": "Yellow"}
WORDS = (STEM + " Blue Green Red Yellow").split()


def _split():
    return {"q001": {"question_key": "q001", "source_number": 1,
                     "stem": STEM, "options": dict(OPTIONS),
                     "question_images": ["p-1.png"], "answer_images": [],
                     "answer_raw": "", "pages": [1]}}


def _ocr(words, conf=97.0):
    return {"tesseract": "5.5", "items": {"q001": {
        "images": [{"file": "p-1.png",
                    "words": [{"text": w, "conf": conf} for w in words],
                    "lines": [{"t": " ".join(words)}],
                    "text": " ".join(words)}],
        "confidence": conf, "min_confidence": conf, "agree": True}}}


def _write_workspace(root, words, conf=97.0):
    out = root / "out" / EXAM
    (out / "extracted").mkdir(parents=True)
    (root / "docs" / "musi" / "researched-keys").mkdir(parents=True)
    (root / "catalog.csv").write_text(
        "exam_code,vendor,certification,exam_name,sheet_label\n"
        "TEST-P046,Microsoft,Synthetic Cert,Synthetic,TEST-P046\n",
        encoding="utf-8")
    (out / "extracted" / "split.json").write_text(
        json.dumps(_split()), encoding="utf-8")
    (out / "extracted" / "visual_draft.json").write_text(
        json.dumps({"q001": {}}), encoding="utf-8")
    (out / "extracted" / "ocr.json").write_text(
        json.dumps(_ocr(words, conf)), encoding="utf-8")
    row = _row("TEST-P046-q001", ["c"], "image_based_choice")
    (root / "docs" / "musi" / "researched-keys" / "TEST-P046.json").write_text(
        json.dumps({"exam": "TEST-P046", "keys": [row]}), encoding="utf-8")
    return out


@unittest.skipUnless(BTE is not None, "needs a patched upstream checkout")
class ResearchedLetterKeyExportTests(unittest.TestCase):
    """The researched letter key flows to the export as researched,
    never owner_key, and never overrides a fidelity hold."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root = self.base / "root"
        # The export holds every question as domain_unmapped while
        # the domain is Unassigned, so the fixture domain is a
        # synthetic mapped name through the rules table.
        self._orig_load_rules = BTE.qtypes.load_rules
        orig = self._orig_load_rules()
        rules = copy.deepcopy(orig)
        rules["default_domain"] = "Synthetic Domain"
        BTE.qtypes.load_rules = lambda path=None: rules
        # The OCR retry would re-read with no PDF on disk; keep the
        # original evaluation, as the retry-no-degrade tests do.
        self._orig_retry = BTE.ocr_retry.retry_item
        self._orig_region = BTE.ocr_retry.retry_page_region

        def _no_retry(item, ocr_item, out_dir, pdf, cfg=None):
            return ocr_item, {"item": item.get("question_key"),
                              "outcome": "still_held"}

        BTE.ocr_retry.retry_item = _no_retry
        BTE.ocr_retry.retry_page_region = _no_retry

    def tearDown(self):
        BTE.qtypes.load_rules = self._orig_load_rules
        BTE.ocr_retry.retry_item = self._orig_retry
        BTE.ocr_retry.retry_page_region = self._orig_region
        self.tmp.cleanup()

    def _run(self, out):
        return BTE.main(["--exam", EXAM, "--out-dir", str(out),
                         "--root", str(self.root)])

    def _site_questions(self, out):
        path = out / ("%s.site-format.v2.json" % EXAM)
        if not path.is_file():
            return []
        return json.loads(path.read_text(encoding="utf-8")).get(
            "questions") or []

    def test_researched_letter_key_exports_as_researched(self):
        out = _write_workspace(self.root, WORDS)
        self.assertEqual(self._run(out), 0)
        questions = self._site_questions(out)
        self.assertEqual(len(questions), 1)
        q = questions[0]
        self.assertEqual(q["type"], "image_based_choice")
        self.assertEqual(q["answer"]["answer_key"], [2])
        self.assertEqual(q["answer"]["status"], "researched_unverified")
        self.assertNotEqual(q["answer"]["status"], "owner_key")

    def test_researched_key_does_not_override_fidelity_hold(self):
        # The OCR read is at confidence 92, below the fidelity
        # gate's 95 bar, so the gate holds the item. The researched
        # key is applied, but the item stays held and out of the
        # site file: a researched key settles the key, never the gate.
        out = _write_workspace(self.root, WORDS, conf=92.0)
        self.assertEqual(self._run(out), 0)
        self.assertEqual(self._site_questions(out), [])
        bank = json.loads((out / "questions.json").read_text(
            encoding="utf-8"))
        held = [h for h in bank.get("cannot_convert") or []
                if h.get("question_key") == "q001"]
        self.assertEqual(len(held), 1)
        self.assertNotIn("domain_unmapped", held[0].get("reason") or "")


if __name__ == "__main__":
    unittest.main()
