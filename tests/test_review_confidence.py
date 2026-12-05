"""Tests for the ORDER-022 Z7 review confidence rubric.

Covers scripts/calc_review_confidence.py (the rubric calculation
from config/review_confidence.yaml), the attach_ai_suggestion()
wiring in scripts/build_review_pack.py, and the suggestion display
in scripts/render_review_page.py.

All fixtures are fixed, no network, no model, no run files. The
five synthetic items (SYN101 to SYN105) lock the rubric numbers:
their per-option verdicts and receipt mapping have the same
evidence shapes as the five Z7 design items (same bands, same
deductions), and the expected percentages are 97, 64, 83, 58
and 97. The real item evidence stays in the private Z7 design
doc and REPORTS, never in this public test file: no real item
id, no real receipt id, no real stored or suggested key appears
here. Any change to a band, a start value or a deduction point
must update these numbers openly, with a reason in REPORTS.
"""
import copy
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_review_pack as brp
import calc_review_confidence as crc
import render_review_page as rrp

CONFIG = ROOT / "config" / "review_confidence.yaml"


def _option(letter, verdict, cls, receipt_id, **flags):
    return {
        "letter": letter,
        "verdict": verdict,
        "class": cls,
        "reason": "reason for %s" % letter,
        "receipt_id": receipt_id,
        "version_mismatch": flags.get("version_mismatch", False),
        "inference": flags.get("inference", False),
        "conflicting": flags.get("conflicting", False),
    }


def _receipts(*ids, version="8.0"):
    return {rid: {"version": version, "sha256": "0" * 64}
            for rid in ids}


def _evidence(options, receipts, stored_key="AB", exam_version="8.0",
              band_text=None):
    ev = {"exam_version": exam_version, "stored_key": stored_key,
          "options": options, "receipts": receipts}
    if band_text is not None:
        ev["band_text"] = band_text
    return ev


# Five synthetic items with the same evidence shapes as the
# Z7 design items (section 6): same bands, same deductions,
# same expected percentages. Option entries are permuted, so
# the keys here are synthetic and match no real item.
SYN101 = _evidence([
    _option("A", "incorrect", "direct",
            "syn-direct-a"),
    _option("B", "incorrect", "direct",
            "syn-direct-b"),
    _option("C", "correct", "direct",
            "syn-direct-b"),
    _option("D", "incorrect", "direct",
            "syn-direct-a"),
    _option("E", "correct", "direct",
            "syn-direct-a"),
], {
    "syn-direct-a": {
        "version": "8.0",
        "sha256": "0" * 64},
    "syn-direct-b": {
        "version": "8.0",
        "sha256": "0" * 64},
}, stored_key="AD",
    band_text="official current-version 8.0 page states the deciding "
              "fact directly for every option")

SYN102 = _evidence([
    _option("A", "incorrect", "direct",
            "syn-direct-d"),
    _option("B", "unsure", "partial", None),
    _option("C", "unsure", "partial", None),
    _option("D", "correct", "inference",
            "syn-inference-a", inference=True),
    _option("E", "correct", "direct",
            "syn-direct-c"),
], {
    "syn-direct-c": {
        "version": "8.0",
        "sha256": "0" * 64},
    "syn-inference-a": {
        "version": "8.0",
        "sha256": "0" * 64},
    "syn-direct-d": {
        "version": "8.0",
        "sha256": "0" * 64},
}, stored_key="AC",
    band_text="official sources partial: two options have no saved "
              "official receipt")

SYN103 = _evidence([
    _option("A", "correct", "direct",
            "syn-dns-a"),
    _option("B", "incorrect", "inference",
            "syn-dns-a", inference=True),
    _option("C", "correct", "direct",
            "syn-dns-a"),
    _option("D", "incorrect", "inference",
            "syn-dns-a", inference=True),
    _option("E", "incorrect", "inference",
            "syn-dns-a", inference=True),
], {
    "syn-dns-a": {
        "version": "8.0",
        "sha256": "0" * 64},
}, stored_key="BD",
    band_text="official docs support it but need inference")

SYN104 = _evidence([
    _option("A", "correct", "direct",
            "syn-evc-a"),
    _option("B", "correct", "inference",
            "syn-evc-a", inference=True),
    _option("C", "correct", "partial",
            "syn-evc-old", version_mismatch=True),
    _option("D", "unsure", "partial", None),
    _option("E", "incorrect", "partial",
            "syn-evc-new", version_mismatch=True),
    _option("F", "unsure", "partial", None),
], {
    "syn-evc-a": {
        "version": "8.0",
        "sha256": "0" * 64},
    "syn-evc-old": {
        "version": "7.0",
        "sha256": "0" * 64},
    "syn-evc-new": {
        "version": "9.1",
        "sha256": "0" * 64},
}, stored_key="DEF",
    band_text="official sources partial and older or newer version: "
              "one option rests on a 7.0 page, one on a 9.1 page, "
              "two options have no saved official receipt")

SYN105 = _evidence([
    _option("A", "incorrect", "direct",
            "syn-direct-e"),
    _option("B", "correct", "direct",
            "syn-direct-e"),
    _option("C", "incorrect", "direct",
            "syn-direct-e"),
    _option("D", "incorrect", "direct",
            "syn-direct-e"),
], {
    "syn-direct-e": {
        "version": "8.0",
        "sha256": "0" * 64},
}, stored_key="D",
    band_text="official current-version 8.0 page states the deciding "
              "fact directly for every option")

SYN_ITEMS = [
    ("SYN-100-item-a", SYN101, "CE", 97,
     "Band 90 to 97 (official current-version 8.0 page states the "
     "deciding fact directly for every option). No deductions."),
    ("SYN-100-item-b", SYN102, "DE", 64,
     "Band 50 to 74 (official sources partial: two options have no "
     "saved official receipt). Deductions: inference_step x1 -2; "
     "unsure_option x2 -8. Start 74 minus 10 equals 64."),
    ("SYN-100-item-c", SYN103, "AC", 83,
     "Band 75 to 89 (official docs support it but need inference). "
     "Deductions: inference_step x3 -6. Start 89 minus 6 equals 83."),
    ("SYN-100-item-d", SYN104, "ABC", 58,
     "Band 50 to 74 (official sources partial and older or newer "
     "version: one option rests on a 7.0 page, one on a 9.1 page, "
     "two options have no saved official receipt). Deductions: "
     "version_mismatch x2 -6; inference_step x1 -2; unsure_option "
     "x2 -8. Start 74 minus 16 equals 58."),
    ("SYN-100-item-e", SYN105, "B", 97,
     "Band 90 to 97 (official current-version 8.0 page states the "
     "deciding fact directly for every option). No deductions."),
]


class ConfigTests(unittest.TestCase):
    def test_config_loads_with_expected_numbers(self):
        config = crc.load_config(CONFIG)
        self.assertEqual(config["bands"]["direct"]["range"], [90, 97])
        self.assertEqual(config["bands"]["direct"]["start"], 97)
        self.assertEqual(config["bands"]["inference"]["range"], [75, 89])
        self.assertEqual(config["bands"]["inference"]["start"], 89)
        self.assertEqual(config["bands"]["partial"]["range"], [50, 74])
        self.assertEqual(config["bands"]["partial"]["start"], 74)
        self.assertEqual(config["bands"]["pdf_only"]["range"], [30, 49])
        self.assertEqual(config["bands"]["pdf_only"]["start"], 49)
        self.assertEqual(config["deductions"]["version_mismatch"],
                         {"points": 3, "cap": 9})
        self.assertEqual(config["deductions"]["inference_step"],
                         {"points": 2, "cap": 8})
        self.assertEqual(config["deductions"]["conflicting_source"],
                         {"points": 5, "cap": 10})
        self.assertEqual(config["deductions"]["unsure_option"],
                         {"points": 4, "cap": 16})
        self.assertEqual(config["hard_cap"], 97)
        self.assertEqual(config["never"], 100)

    def test_config_drives_the_numbers_not_the_code(self):
        # The same evidence set against a config with a different
        # direct start gives a different percentage, so the
        # numbers live in the config, not in the script.
        config = crc.load_config(CONFIG)
        config["bands"]["direct"]["start"] = 95
        block = crc.calculate(copy.deepcopy(SYN101), config)
        self.assertEqual(block["confidence_pct"], 95)


class RubricTests(unittest.TestCase):
    def setUp(self):
        self.config = crc.load_config(CONFIG)

    def test_1_determinism(self):
        # The same evidence set gives the same percentage 10
        # times, and two CLI runs give byte-identical output.
        pcts = {crc.calculate(copy.deepcopy(SYN102), self.config)
                ["confidence_pct"] for _ in range(10)}
        self.assertEqual(pcts, {64})
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            evidence_path = tmp / "evidence.json"
            evidence_path.write_text(json.dumps(SYN102),
                                     encoding="utf-8")
            outs = []
            for name in ("one.json", "two.json"):
                out = tmp / name
                code = crc.main(["--config", str(CONFIG),
                                 "--evidence", str(evidence_path),
                                 "--out", str(out)])
                self.assertEqual(code, 0)
                outs.append(out.read_bytes())
            self.assertEqual(outs[0], outs[1])

    def test_2_never_100(self):
        # Every band stays at or below 97, and the direct band
        # with zero deductions gives 97, not 100. (An inference
        # verdict always carries its -2 inference step, so the
        # inference band with one inference step is 87.)
        cases = [
            ([_option("A", "correct", "direct", "r1"),
              _option("B", "incorrect", "direct", "r1")], 97),
            ([_option("A", "correct", "inference", "r1",
                      inference=True),
              _option("B", "incorrect", "direct", "r1")], 87),
            ([_option("A", "correct", "partial", "r1"),
              _option("B", "incorrect", "direct", "r1")], 74),
            ([_option("A", "correct", "pdf_only", "r1"),
              _option("B", "incorrect", "direct", "r1")], 49),
        ]
        for options, expected in cases:
            ev = _evidence(options, _receipts("r1"))
            block = crc.calculate(ev, self.config)
            self.assertEqual(block["confidence_pct"], expected)
            self.assertLess(block["confidence_pct"], 100)

    def test_3_attach_never_alters_stored_key(self):
        item = {
            "qid": "SYN-100-item-a",
            "exam": "SYN-100",
            "run": "run1",
            "queue": "owner",
            "stored_key": "AD",
            "marked_answer": "AD",
            "proposed_key": ["c", "e"],
            "stem": "Which two statements are true?",
            "options": {"a": "one", "b": "two"},
        }
        before = copy.deepcopy(item)
        before_text = json.dumps(before, sort_keys=True)
        brp.attach_ai_suggestion(item, copy.deepcopy(SYN101),
                                 self.config)
        self.assertEqual(item["stored_key"], "AD")
        self.assertEqual(item["stored_key"], before["stored_key"])
        after = dict(item)
        block = after.pop("ai_suggestion")
        self.assertEqual(json.dumps(after, sort_keys=True), before_text)
        self.assertEqual(block["suggested_key"], "CE")
        self.assertEqual(block["confidence_pct"], 97)
        self.assertEqual(block["suggested_by"], "musi")
        self.assertTrue(block["not_owner_checked"])

    def test_4_no_receipts(self):
        # 4 options, all unsure, band pdf_only: start 49 minus
        # 16 equals 33. Below 50, every option verdict unsure.
        options = [_option(letter, "unsure", "pdf_only", None)
                   for letter in "ABCD"]
        block = crc.calculate(_evidence(options, {}, stored_key="AB"),
                              self.config)
        self.assertLess(block["confidence_pct"], 50)
        self.assertEqual(block["confidence_pct"], 33)
        self.assertEqual(block["suggested_key"], "AB")
        self.assertTrue(all(o["verdict"] == "unsure"
                            for o in block["per_option"]))

    def test_5_band_assignment(self):
        # One fixture per band, each with the expected band and
        # the expected start value before deductions. The
        # inference fixture carries its -2 inference step, so
        # its final number is 87 and its basis names the start
        # of 89.
        cases = [
            ([_option("A", "correct", "direct", "r1"),
              _option("B", "incorrect", "direct", "r1")],
             "Band 90 to 97", 97, None),
            ([_option("A", "correct", "inference", "r1",
                      inference=True),
              _option("B", "incorrect", "direct", "r1")],
             "Band 75 to 89", 87, "Start 89 minus 2 equals 87"),
            ([_option("A", "correct", "partial", "r1"),
              _option("B", "incorrect", "direct", "r1")],
             "Band 50 to 74", 74, None),
            ([_option("A", "correct", "pdf_only", "r1"),
              _option("B", "incorrect", "direct", "r1")],
             "Band 30 to 49", 49, None),
        ]
        for options, band, expected, start_text in cases:
            block = crc.calculate(_evidence(options, _receipts("r1")),
                                  self.config)
            self.assertEqual(block["confidence_pct"], expected)
            self.assertTrue(block["confidence_basis"].startswith(band),
                            block["confidence_basis"])
            if start_text is not None:
                self.assertIn(start_text, block["confidence_basis"])

    def test_6_each_deduction_and_its_cap(self):
        # version_mismatch x4 costs 9, not 12.
        options = [_option(letter, "correct", "partial",
                           "vm%d" % i, version_mismatch=True)
                   for i, letter in enumerate("ABCD")]
        receipts = {("vm%d" % i): {"version": "7.0",
                                   "sha256": "0" * 64}
                    for i in range(4)}
        block = crc.calculate(_evidence(options, receipts), self.config)
        self.assertEqual(block["confidence_pct"], 74 - 9)
        self.assertIn("version_mismatch x4 -9",
                      block["confidence_basis"])
        # unsure x5 costs 16, not 20.
        options = [_option(letter, "unsure", "pdf_only", None)
                   for letter in "ABCDE"]
        block = crc.calculate(_evidence(options, {}), self.config)
        self.assertEqual(block["confidence_pct"], 49 - 16)
        self.assertIn("unsure_option x5 -16",
                      block["confidence_basis"])
        # inference x5 costs 8, not 10.
        options = [_option(letter, "correct", "inference", "r1",
                           inference=True)
                   for letter in "ABCDE"]
        block = crc.calculate(
            _evidence(options, _receipts("r1")), self.config)
        self.assertEqual(block["confidence_pct"], 89 - 8)
        self.assertIn("inference_step x5 -8",
                      block["confidence_basis"])
        # conflicting x3 costs 10, not 15. The direct band floor
        # of 90 holds the result there, and the basis shows both
        # the -10 deduction and the floor.
        options = [_option(letter, "correct", "direct", "c%d" % i,
                           conflicting=True)
                   for i, letter in enumerate("ABC")]
        receipts = {("c%d" % i): {"version": "8.0",
                                  "sha256": "0" * 64}
                    for i in range(3)}
        block = crc.calculate(_evidence(options, receipts), self.config)
        self.assertEqual(block["confidence_pct"], 90)
        self.assertIn("conflicting_source x3 -10",
                      block["confidence_basis"])
        self.assertIn("Start 97 minus 10 equals 87, floored at band "
                      "bottom 90", block["confidence_basis"])

    def test_6b_no_double_count(self):
        # One option flagged both version_mismatch and inference
        # counts only the version_mismatch: 74 minus 3 is 71,
        # not 69.
        options = [
            _option("A", "correct", "partial", "vm1",
                    version_mismatch=True, inference=True),
            _option("B", "incorrect", "direct", "r1"),
        ]
        receipts = {"vm1": {"version": "7.0", "sha256": "0" * 64},
                    "r1": {"version": "8.0", "sha256": "0" * 64}}
        block = crc.calculate(_evidence(options, receipts), self.config)
        self.assertEqual(block["confidence_pct"], 71)
        self.assertIn("version_mismatch x1 -3",
                      block["confidence_basis"])
        self.assertNotIn("inference_step", block["confidence_basis"])

    def test_7_floor(self):
        # Partial band, deductions totalling more than 24: the
        # result is exactly 50, the band bottom, not lower.
        options = ([_option(letter, "unsure", "partial", None)
                    for letter in "ABCDE"]
                   + [_option(letter, "correct", "partial",
                              "vm%d" % i, version_mismatch=True)
                      for i, letter in enumerate("FGH")])
        receipts = {("vm%d" % i): {"version": "9.1",
                                   "sha256": "0" * 64}
                    for i in range(3)}
        block = crc.calculate(_evidence(options, receipts), self.config)
        self.assertEqual(block["confidence_pct"], 50)

    def test_8_suggested_key_rule(self):
        # The letters of the options marked correct, in order,
        # with no spaces.
        block = crc.calculate(copy.deepcopy(SYN103), self.config)
        self.assertEqual(block["suggested_key"], "AC")
        # When none is marked correct, the suggested key equals
        # the stored key.
        options = [_option(letter, "incorrect", "direct", "r1")
                   for letter in "AB"]
        options[0]["verdict"] = "unsure"
        options[0]["class"] = "partial"
        options[0]["receipt_id"] = None
        block = crc.calculate(_evidence(options, _receipts("r1"),
                                        stored_key="AB"), self.config)
        self.assertEqual(block["suggested_key"], "AB")

    def test_9_validation_failures(self):
        cases = []
        # A receipt_id that is not in the receipts map.
        ev = _evidence([_option("A", "correct", "direct", "missing"),
                        _option("B", "incorrect", "direct", "r1")],
                       _receipts("r1"))
        cases.append(ev)
        # A correct verdict with a null receipt_id.
        ev = _evidence([_option("A", "correct", "direct", None),
                        _option("B", "incorrect", "direct", "r1")],
                       _receipts("r1"))
        cases.append(ev)
        # A verdict outside correct, incorrect, unsure.
        ev = _evidence([_option("A", "maybe", "direct", "r1"),
                        _option("B", "incorrect", "direct", "r1")],
                       _receipts("r1"))
        cases.append(ev)
        # A version_mismatch flag that disagrees with the
        # receipt version against the exam version.
        ev = _evidence([_option("A", "correct", "direct", "r1",
                                version_mismatch=True),
                        _option("B", "incorrect", "direct", "r1")],
                       _receipts("r1"))
        cases.append(ev)
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            for i, ev in enumerate(cases):
                evidence_path = tmp / ("evidence-%d.json" % i)
                evidence_path.write_text(json.dumps(ev),
                                         encoding="utf-8")
                out = tmp / ("out-%d.json" % i)
                code = crc.main(["--config", str(CONFIG),
                                 "--evidence", str(evidence_path),
                                 "--out", str(out)])
                self.assertEqual(code, 2, "case %d" % i)
                self.assertFalse(out.is_file(), "case %d" % i)

    def test_10_five_synthetic_items(self):
        for qid, evidence, key, pct, basis in SYN_ITEMS:
            block = crc.calculate(copy.deepcopy(evidence), self.config)
            self.assertEqual(block["suggested_key"], key, qid)
            self.assertEqual(block["confidence_pct"], pct, qid)
            self.assertEqual(block["confidence_basis"], basis, qid)
            self.assertEqual(block["suggested_by"], "musi", qid)
            self.assertTrue(block["not_owner_checked"], qid)
            self.assertLess(block["confidence_pct"], 100, qid)
            letters = "".join(o["letter"]
                              for o in block["per_option"])
            self.assertEqual(
                letters,
                "".join(o["letter"] for o in evidence["options"]), qid)


class AttachTests(unittest.TestCase):
    def setUp(self):
        self.config = crc.load_config(CONFIG)

    def test_unresolved_receipt_marks_option_unsure(self):
        item = {"qid": "SYN-100-item-a", "stored_key": "AD"}
        block = brp.attach_ai_suggestion(
            item, copy.deepcopy(SYN101), self.config,
            known_receipt_ids={"some-other-receipt"})
        # Every SYN101 receipt failed to resolve, so every option
        # is unsure, the band is partial, and the suggested key
        # falls back to the stored key: 74 minus 16 is 58.
        self.assertTrue(all(o["verdict"] == "unsure"
                            for o in block["per_option"]))
        self.assertEqual(block["suggested_key"], "AD")
        self.assertEqual(block["confidence_pct"], 58)
        self.assertTrue(block["confidence_basis"].startswith(
            "Band 50 to 74 (official sources partial)."),
            block["confidence_basis"])
        self.assertIn("did not resolve in the verified receipts dir",
                      block["per_option"][0]["reason"])
        self.assertEqual(item["stored_key"], "AD")

    def test_stored_key_mismatch_fails_loudly(self):
        item = {"qid": "SYN-100-item-a", "stored_key": "BE"}
        with self.assertRaises(crc.ValidationError):
            brp.attach_ai_suggestion(item, copy.deepcopy(SYN101),
                                     self.config)
        self.assertNotIn("ai_suggestion", item)


class BuilderTests(unittest.TestCase):
    """build_pack --ai-suggestions: a matching item gets the
    block, an item with no evidence set gets no such field."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.run_dir = self.root / "run"
        (self.run_dir / "extracted").mkdir(parents=True)
        (self.run_dir / "export").mkdir(parents=True)
        self.split = {
            "q001": {"question_key": "q001", "pages": [1],
                     "stem": "Which service stores keys?",
                     "options": {"a": "Vault", "b": "Notes"},
                     "answer_raw": "A", "question_images": [],
                     "answer_images": [],
                     "ocr_table": [["Answer Options", "Answer Area", ""]]},
            "q002": {"question_key": "q002", "pages": [2],
                     "stem": "Pick the right word.",
                     "options": {"a": "hot", "b": "cool"},
                     "answer_raw": "B", "question_images": [],
                     "answer_images": [],
                     "ocr_table": [["Answer Options", "Answer Area", ""]]},
        }
        with open(self.run_dir / "extracted" / "split.json", "w",
                  encoding="utf-8") as fh:
            json.dump(self.split, fh)
        fidelity = {"items": [
            {"question_key": "q001", "status": "held",
             "reason": "OCR overall confidence 70.6 is below 95",
             "key_source": "pixel:marker_box+image_diff",
             "coverage_percent": 41.0, "ocr_overall_confidence": 70.6},
            {"question_key": "q002", "status": "held",
             "reason": "answer key is not certain",
             "key_source": "pixel_disagree"},
        ]}
        with open(self.run_dir / "export" / "fidelity.json", "w",
                  encoding="utf-8") as fh:
            json.dump(fidelity, fh)
        self.out = self.root / "review" / "run1"
        self.suggestions = self.root / "suggestions"
        self.suggestions.mkdir()
        evidence = _evidence([
            _option("A", "correct", "direct", "r1"),
            _option("B", "incorrect", "direct", "r1"),
        ], _receipts("r1"), stored_key="A")
        with open(self.suggestions / "q001.json", "w",
                  encoding="utf-8") as fh:
            json.dump(evidence, fh)

    def tearDown(self):
        self.tmp.cleanup()

    def test_builder_attaches_only_matching_items(self):
        brp.build_pack(self.run_dir, "SYN-100", "run1", self.out,
                       ai_suggestions_dir=self.suggestions)
        q001 = json.loads((self.out / "items" / "q001.json").read_text())
        self.assertEqual(q001["stored_key"], "A")
        self.assertEqual(q001["ai_suggestion"]["suggested_key"], "A")
        self.assertEqual(q001["ai_suggestion"]["confidence_pct"], 97)
        q002 = json.loads((self.out / "items" / "q002.json").read_text())
        self.assertEqual(q002["stored_key"], "B")
        self.assertNotIn("ai_suggestion", q002)


class RendererTests(unittest.TestCase):
    def test_suggestion_renders_next_to_stored_key(self):
        item = {
            "qid": "SYN-100-item-a",
            "queue": "owner",
            "question_kind": "which_answer",
            "question": "Which answer does the page mark?",
            "stem": "Which two statements are true?",
            "options": {"a": "one", "b": "two"},
            "stored_key": "AD",
            "proposed_key": ["c", "e"],
            "ai_suggestion": {
                "suggested_key": "CE",
                "per_option": [
                    {"letter": "A", "verdict": "incorrect",
                     "reason": "reason for A",
                     "receipt_id": "syn-direct-a"},
                    {"letter": "C", "verdict": "correct",
                     "reason": "reason for C",
                     "receipt_id": "syn-direct-b"},
                ],
                "confidence_pct": 97,
                "confidence_basis": "Band 90 to 97 (official "
                                    "current-version 8.0 page states the "
                                    "deciding fact directly for every "
                                    "option). No deductions.",
                "suggested_by": "musi",
                "not_owner_checked": True,
            },
        }
        html_text = rrp._ai_suggestion_html(item)
        self.assertIn("AI suggests <b>CE</b>, 97 percent confidence, "
                      "because Band 90 to 97", html_text)
        self.assertIn("<b>A</b> incorrect: reason for A "
                      "(syn-direct-a)", html_text)
        self.assertIn("<b>C</b> correct: reason for C "
                      "(syn-direct-b)", html_text)
        full = rrp._item_html(item)
        # The suggestion sits next to the stored key, and the
        # pick-one card is unchanged: no answer is pre-selected.
        self.assertIn("Stored key:", full)
        self.assertIn("AI suggests", full)
        self.assertNotIn("checked", full)

    def test_no_suggestion_renders_nothing(self):
        self.assertEqual(rrp._ai_suggestion_html({}), "")
        self.assertEqual(
            rrp._ai_suggestion_html({"qid": "q001"}), "")

    def test_no_receipt_renders_as_no_receipt(self):
        item = {"ai_suggestion": {
            "suggested_key": "AB",
            "per_option": [
                {"letter": "C", "verdict": "unsure",
                 "reason": "No saved official receipt says so.",
                 "receipt_id": None},
            ],
            "confidence_pct": 33,
            "confidence_basis": "Band 30 to 49 (only the PDF or "
                                "unofficial material supports it). "
                                "Deductions: unsure_option x1 -4. "
                                "Start 49 minus 4 equals 45.",
            "suggested_by": "musi",
            "not_owner_checked": True,
        }}
        html_text = rrp._ai_suggestion_html(item)
        self.assertIn("(no receipt)", html_text)


if __name__ == "__main__":
    unittest.main()
