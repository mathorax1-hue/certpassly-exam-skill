"""Tests for ORDER-013 option D: the owner confirmation queue.

A researched_unverified item is exported, not held, so it never
reached the review pack before. Now it gets one confirm entry:
the owner confirms the key, corrects it, or rejects it. The next
build reads the owner answer with no hand editing. All fixtures
are synthetic; no real exam text or key is used.
"""
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor" / "certpassly-exam-pipeline"
sys.path.insert(0, str(ROOT / "scripts"))
sys.path.insert(0, str(VENDOR / "scripts"))

import build_review_pack as brp
import render_review_page as rrp
import apply_review_answers as ara

URL = "https://learn.microsoft.com/synthetic"
QUOTE = "Synthetic proof quote"
STEM = ("For each statement, select Yes if the statement is true. "
        "Otherwise, select No.")
ROW1 = "First check the store"
ROW2 = "Second check the door"


def _make_image(path, width=800, height=300):
    from PIL import Image
    Image.new("RGB", (width, height), color=(200, 200, 200)).save(
        path, "PNG")


def _split_item(qid, stem=STEM, images=None):
    return {
        "question_key": qid,
        "pages": [1],
        "stem": stem,
        "options": {},
        "answer_raw": "",
        "question_images": images or [],
        "answer_images": [],
        "ocr_table": [["Answer Options", "Answer Area", ""]],
    }


def _site_question(qid, status, key=None, qtype="yes_no_matrix"):
    return {
        "question_key": "TEST-" + qid,
        "version": 1,
        "type": qtype,
        "domain": "Synthetic Domain",
        "learner": {"stem": [{"type": "paragraph",
                              "content": [{"text": STEM}]}]},
        "answer": {"answer_key": key if key is not None
                   else {"r1": "yes", "r2": "no"},
                   "status": status},
    }


def _site_doc(questions):
    return {
        "exam": {"vendor": "Test", "certification": "TEST",
                 "exam_code": "TEST", "name": "TEST",
                 "question_count": len(questions)},
        "questions": questions,
    }


def _overlay_row(qid, key=None, sources=None):
    row = {"question_key": "TEST-" + qid,
           "key": key if key is not None else ["yes", "no"],
           "type": "yes_no_matrix",
           "status": "researched, not owner-confirmed",
           "confidence": "High"}
    if sources is not None:
        row["sources"] = sources
    return row


def _confirm_item(qid="q001", key=None, source_url=URL, quote=QUOTE):
    item = {
        "qid": qid,
        "exam": "TEST",
        "run": "run1",
        "queue": "confirm",
        "question_kind": "confirm_researched_key",
        "question": "Is this key right?",
        "stem": STEM,
        "options": {},
        "pages": [1],
        "image_paths": [],
        "question_type": "yes_no_matrix",
        "researched_key": key if key is not None else ["yes", "no"],
        "key_rows": [{"id": "r1", "text": ROW1},
                     {"id": "r2", "text": ROW2}],
        "source_url": source_url,
        "quote": quote,
        "confidence": "High",
        "missing_fields": [],
        "coverage_percent": 100.0,
        "ocr_overall_confidence": None,
    }
    return item


def _held_item(qid="q002", kind="text_right", queue="owner"):
    return {
        "qid": qid,
        "exam": "TEST",
        "run": "run1",
        "queue": queue,
        "hold_reasons": ["OCR overall confidence 70.6 is below 95"],
        "question_kind": kind,
        "question": "Is this text right?",
        "stem": "Which service stores keys?",
        "options": {"a": "Vault", "b": "Notes"},
        "marked_answer": "A",
        "key_source": None,
        "pages": [1],
        "image_paths": [],
        "ocr_best_guess": None,
    }


class ConfirmPackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.run_dir = self.root / "run"
        (self.run_dir / "extracted").mkdir(parents=True)
        (self.run_dir / "export").mkdir(parents=True)
        self.media = self.run_dir / "media" / "src"
        self.media.mkdir(parents=True)
        _make_image(self.media / "p-1_1.png")
        self.split = {"q001": _split_item("q001", images=["p-1_1.png"])}
        (self.run_dir / "extracted" / "split.json").write_text(
            json.dumps(self.split), encoding="utf-8")
        (self.run_dir / "extracted" / "visual_draft.json").write_text(
            json.dumps({"q001": {"rows": [{"id": "r1", "text": ROW1},
                                          {"id": "r2", "text": ROW2}]}}),
            encoding="utf-8")
        self.out = self.root / "review" / "run1"

    def tearDown(self):
        self.tmp.cleanup()

    def _write_inputs(self, fidelity_items, site_questions,
                      overlay_rows=None):
        (self.run_dir / "export" / "fidelity.json").write_text(
            json.dumps({"items": fidelity_items}), encoding="utf-8")
        site_path = self.run_dir / "TEST.site-format.v2.json"
        site_path.write_text(
            json.dumps(_site_doc(site_questions)), encoding="utf-8")
        overlay_path = self.root / "researched-keys.json"
        overlay_path.write_text(
            json.dumps({"exam": "TEST",
                        "keys": overlay_rows or []}), encoding="utf-8")
        return site_path, overlay_path

    def _build(self, fidelity_items, site_questions, overlay_rows=None,
               site_file=True):
        site_path, overlay_path = self._write_inputs(
            fidelity_items, site_questions, overlay_rows)
        kwargs = {"researched_keys_path": overlay_path}
        if site_file:
            kwargs["site_file"] = site_path
        else:
            # No site file: the status cannot be known.
            site_path.unlink()
        return brp.build_pack(self.run_dir, "TEST", "run1", self.out,
                              **kwargs)

    def test_researched_unverified_item_gets_one_confirm_entry(self):
        manifest = self._build(
            [{"question_key": "q001", "status": "exported",
              "researched": True, "coverage_percent": 100.0,
              "ocr_overall_confidence": None}],
            [_site_question("q001", "researched_unverified")],
            [_overlay_row("q001", sources=[{"url": URL,
                                            "quote": QUOTE}])])
        self.assertEqual(manifest["confirm_queue"], 1)
        self.assertEqual(manifest["held"], 0)
        self.assertEqual(manifest["owner_queue"], 0)
        self.assertEqual(manifest["research_queue"], 0)
        self.assertEqual(manifest["items"],
                         [{"qid": "q001", "queue": "confirm",
                           "question_kind": "confirm_researched_key"}])
        item = json.loads(
            (self.out / "items" / "q001.json").read_text())
        self.assertEqual(item["qid"], "q001")
        self.assertEqual(item["queue"], "confirm")
        self.assertEqual(item["question_kind"],
                         "confirm_researched_key")
        self.assertEqual(item["question"], "Is this key right?")
        self.assertEqual(item["stem"], STEM)
        self.assertEqual(item["researched_key"], ["yes", "no"])
        self.assertEqual(item["key_rows"],
                         [{"id": "r1", "text": ROW1},
                          {"id": "r2", "text": ROW2}])
        self.assertEqual(item["source_url"], URL)
        self.assertEqual(item["quote"], QUOTE)
        self.assertEqual(item["missing_fields"], [])
        self.assertEqual(item["image_paths"], ["images/q001-1.png"])
        self.assertTrue(brp._is_real_png(
            self.out / "images" / "q001-1.png"))

    def test_researched_official_item_gets_none(self):
        manifest = self._build(
            [{"question_key": "q001", "status": "exported",
              "researched": True, "coverage_percent": 100.0}],
            [_site_question("q001", "researched_official")],
            [_overlay_row("q001", sources=[{"url": URL,
                                            "quote": QUOTE}])])
        self.assertEqual(manifest["confirm_queue"], 0)
        self.assertEqual(manifest["items"], [])
        self.assertFalse((self.out / "items" / "q001.json").is_file())

    def test_held_item_gets_no_confirm_entry(self):
        manifest = self._build(
            [{"question_key": "q001", "status": "held",
              "researched": True, "reason": "answer key is not certain"},
             {"question_key": "q002", "status": "held",
              "reason": "no type rule matched"}],
            [_site_question("q001", "researched_unverified")],
            [_overlay_row("q001", sources=[{"url": URL,
                                            "quote": QUOTE}])])
        self.assertEqual(manifest["confirm_queue"], 0)
        self.assertEqual(manifest["held"], 2)
        # q001 still gets its ordinary held item, not a confirm entry.
        item = json.loads(
            (self.out / "items" / "q001.json").read_text())
        self.assertNotEqual(item["queue"], "confirm")
        self.assertNotEqual(item["question_kind"],
                            "confirm_researched_key")

    def test_no_site_file_means_no_confirm_entry(self):
        manifest = self._build(
            [{"question_key": "q001", "status": "exported",
              "researched": True}],
            [_site_question("q001", "researched_unverified")],
            [_overlay_row("q001", sources=[{"url": URL,
                                            "quote": QUOTE}])],
            site_file=False)
        self.assertEqual(manifest["confirm_queue"], 0)

    def test_missing_source_fields_are_listed_not_guessed(self):
        # The overlay row has no sources, so the loader drops it:
        # the entry still comes from the export, but the source
        # fields say missing instead of being filled by guessing.
        manifest = self._build(
            [{"question_key": "q001", "status": "exported",
              "researched": True}],
            [_site_question("q001", "researched_unverified")],
            [_overlay_row("q001", sources=None)])
        self.assertEqual(manifest["confirm_queue"], 1)
        item = json.loads(
            (self.out / "items" / "q001.json").read_text())
        self.assertIsNone(item["source_url"])
        self.assertIsNone(item["quote"])
        self.assertEqual(item["missing_fields"],
                         ["source_url", "quote"])
        self.assertEqual(item["researched_key"], ["yes", "no"])

    def test_manifest_keeps_existing_counts(self):
        # One held item plus one confirm item: the held counts are
        # exactly as before, with confirm_queue added.
        self.split["q002"] = _split_item(
            "q002", stem="Pick the right word.",
            images=[])
        self.split["q002"]["options"] = {"a": "hot", "b": "cool"}
        (self.run_dir / "extracted" / "split.json").write_text(
            json.dumps(self.split), encoding="utf-8")
        manifest = self._build(
            [{"question_key": "q001", "status": "exported",
              "researched": True},
             {"question_key": "q002", "status": "held",
              "reason": "answer key is not certain",
              "key_source": "pixel_disagree"}],
            [_site_question("q001", "researched_unverified")],
            [_overlay_row("q001", sources=[{"url": URL,
                                            "quote": QUOTE}])])
        self.assertEqual(manifest["held"], 1)
        self.assertEqual(manifest["owner_queue"], 0)
        self.assertEqual(manifest["research_queue"], 1)
        self.assertEqual(manifest["confirm_queue"], 1)
        self.assertEqual(
            [i["qid"] for i in manifest["items"]], ["q002", "q001"])


class ConfirmRenderTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.pack = self.root / "review" / "run1"
        (self.pack / "items").mkdir(parents=True)
        self.item = _confirm_item()
        with open(self.pack / "items" / "q001.json", "w",
                  encoding="utf-8") as fh:
            json.dump(self.item, fh)
        with open(self.pack / "manifest.json", "w",
                  encoding="utf-8") as fh:
            json.dump({"exam": "TEST", "run": "run1", "held": 0,
                       "owner_queue": 0, "research_queue": 0,
                       "confirm_queue": 1}, fh)
        self.out = self.pack / "index.html"

    def tearDown(self):
        self.tmp.cleanup()

    def _render(self):
        count, groups = rrp.render_page(self.pack, self.out)
        return count, groups, self.out.read_text(encoding="utf-8")

    def test_confirm_section_has_clickable_yes_no(self):
        _, _, text = self._render()
        self.assertIn('id="q001"', text)
        self.assertIn('name="ans-q001" value="yes"', text)
        self.assertIn('name="ans-q001" value="no"', text)
        self.assertIn("Is this key right?", text)

    def test_confirm_page_shows_key_source_and_quote(self):
        _, _, text = self._render()
        self.assertIn("First check the store", text)
        self.assertIn("Second check the door", text)
        self.assertIn("learn.microsoft.com/synthetic", text)
        self.assertIn(QUOTE, text)

    def test_confirm_page_has_corrected_key_input(self):
        _, _, text = self._render()
        self.assertIn('name="corrected-q001"', text)
        self.assertIn("same form as shown", text)

    def test_confirm_page_has_no_external_url(self):
        _, _, text = self._render()
        self.assertNotIn("https://", text)
        self.assertNotIn("http://", text)
        self.assertNotIn("<script src", text)
        self.assertNotIn("<link", text)
        self.assertNotIn("@import", text)

    def test_missing_fields_are_shown_as_missing(self):
        item = _confirm_item(source_url=None, quote=None)
        item["missing_fields"] = ["source_url", "quote"]
        item["researched_key"] = None
        with open(self.pack / "items" / "q001.json", "w",
                  encoding="utf-8") as fh:
            json.dump(item, fh)
        _, _, text = self._render()
        self.assertIn("Researched key: missing from the pack.", text)
        self.assertIn("Source: missing from the pack.", text)
        self.assertIn("Quote: missing from the pack.", text)

    def test_download_script_collects_corrected_key(self):
        _, _, text = self._render()
        self.assertIn('input[name=\\"corrected-"+qid+\\"]', text)
        self.assertIn("corrected_key", text)


class ConfirmApplyTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.pack = self.root / "review" / "run1"
        (self.pack / "items").mkdir(parents=True)
        for item in (_confirm_item(), _held_item()):
            with open(self.pack / "items" / (item["qid"] + ".json"),
                      "w", encoding="utf-8") as fh:
                json.dump(item, fh)
        self.corrections = self.root / "owner-corrections.json"

    def tearDown(self):
        self.tmp.cleanup()

    def _answers(self, answers):
        path = self.root / "answers.json"
        with open(path, "w", encoding="utf-8") as fh:
            json.dump({"exam": "TEST", "run": "run1",
                       "answers": answers}, fh)
        return path

    def _read_corrections(self):
        data = json.loads(self.corrections.read_text())
        return {r["question_key"]: r for r in data["corrections"]}

    def test_confirm_yes_is_accepted(self):
        path = self._answers([{"qid": "q001", "answer": "yes"}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(rejected, [])
        self.assertEqual([a["qid"] for a in accepted], ["q001"])
        rows = self._read_corrections()
        self.assertEqual(rows["q001"]["owner_decision"], "confirmed")
        self.assertTrue(rows["q001"]["confirm"])
        self.assertEqual(rows["q001"]["corrected_by"], "owner")
        self.assertEqual(rows["q001"]["clears"], [])

    def test_confirm_no_is_accepted(self):
        path = self._answers([{"qid": "q001", "answer": "no"}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(rejected, [])
        rows = self._read_corrections()
        self.assertEqual(rows["q001"]["owner_decision"], "rejected")
        self.assertTrue(rows["q001"]["confirm"])

    def test_confirm_corrected_key_is_accepted(self):
        path = self._answers([{"qid": "q001", "answer": "no",
                               "corrected_key": ["no", "yes"]}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(rejected, [])
        rows = self._read_corrections()
        self.assertEqual(rows["q001"]["owner_decision"], "corrected")
        self.assertEqual(rows["q001"]["corrected_key"], ["no", "yes"])

    def test_confirm_corrected_key_wrong_length_is_rejected(self):
        path = self._answers([{"qid": "q001", "answer": "no",
                               "corrected_key": ["no"]}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(accepted, [])
        self.assertEqual(len(rejected), 1)
        self.assertIn("2 values", rejected[0])
        self.assertFalse(self.corrections.is_file())

    def test_confirm_corrected_key_bad_value_is_rejected(self):
        path = self._answers([{"qid": "q001", "answer": "no",
                               "corrected_key": ["no", "maybe"]}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(accepted, [])
        self.assertIn("yes or no", rejected[0])

    def test_confirm_corrected_key_wrong_type_is_rejected(self):
        path = self._answers([{"qid": "q001", "answer": "no",
                               "corrected_key": "no, yes"}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(accepted, [])
        self.assertIn("must be a list", rejected[0])

    def test_confirm_yes_with_corrected_key_is_rejected(self):
        path = self._answers([{"qid": "q001", "answer": "yes",
                               "corrected_key": ["no", "yes"]}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(accepted, [])
        self.assertIn("cannot carry a corrected_key", rejected[0])

    def test_confirm_answer_must_be_yes_or_no(self):
        path = self._answers([{"qid": "q001", "answer": "maybe"}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(accepted, [])
        self.assertIn("must be yes or no", rejected[0])

    def test_confirm_unknown_qid_is_rejected(self):
        path = self._answers([{"qid": "q999", "answer": "yes"}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(accepted, [])
        self.assertIn("no item for qid q999", rejected[0])

    def test_confirm_answer_for_non_confirm_item_is_rejected(self):
        # q002 is a held text_right item, not a confirm item: a
        # corrected key for it is rejected, not applied as a
        # text correction.
        path = self._answers([{"qid": "q002", "answer": "no",
                               "corrected_key": ["no", "yes"]}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(accepted, [])
        self.assertIn("only for confirm items", rejected[0])
        self.assertFalse(self.corrections.is_file())

    def test_existing_answer_kinds_are_unchanged(self):
        # A plain yes for the held text_right item still behaves
        # exactly as before the confirm queue existed.
        path = self._answers([{"qid": "q002", "answer": "yes"}])
        accepted, rejected = ara.apply_answers(
            self.pack, path, self.corrections)
        self.assertEqual(rejected, [])
        rows = self._read_corrections()
        self.assertEqual(rows["q002"]["owner_decision"], "approved")
        self.assertNotIn("confirm", rows["q002"])


# --- End-to-end: the real builder, the real pack, the real applier ---

BTE = None
V2 = None


def _load_builder_modules():
    global BTE, V2
    if BTE is None:
        import importlib.util

        def _load(name, path):
            spec = importlib.util.spec_from_file_location(name, path)
            mod = importlib.util.module_from_spec(spec)
            sys.modules[name] = mod
            spec.loader.exec_module(mod)
            return mod

        BTE = _load("build_technical_export_confirm_queue",
                    VENDOR / "scripts" / "build_technical_export.py")
        V2 = _load("validate_question_v2_confirm_queue",
                   VENDOR / "scripts" / "validate_question_v2.py")
    return BTE, V2


SCHEMA_04FF = (ROOT / "docs" / "musi" / "site-types" / "04ff67b84"
               / "question.schema.json")


def _make_pdf(path, text):
    import fitz
    doc = fitz.open()
    doc.new_page().insert_text((72, 72), text)
    doc.save(path)


@unittest.skipUnless(
    __import__("importlib").util.find_spec("fitz") is not None,
    "PyMuPDF (fitz) is not installed")
class ConfirmBuildTests(unittest.TestCase):
    """The three answer paths end to end on real fixtures."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root = self.base / "root"
        self.out = self.root / "out" / "TEST"
        (self.out / "extracted").mkdir(parents=True)
        (self.out / "media" / "src").mkdir(parents=True)
        (self.root / "docs" / "musi" / "researched-keys").mkdir(
            parents=True)
        (self.root / "catalog.csv").write_text(
            "exam_code,vendor,certification,exam_name,sheet_label\n"
            "TEST,Microsoft,Synthetic Cert,Synthetic,TEST\n",
            encoding="utf-8")
        source_q001 = STEM + " " + ROW1 + " " + ROW2 + " Yes No"
        split = {
            "q001": {"question_key": "q001", "source_number": 1,
                     "stem": STEM, "options": {}, "pages": [1],
                     "source_text": source_q001,
                     "question_images": ["p-1_1.png"],
                     "answer_images": []},
            "q002": {"question_key": "q002", "source_number": 2,
                     "stem": "which color is the sky?",
                     "options": {"a": "Blue", "b": "Green"},
                     "answer_raw": "A", "pages": [1],
                     "source_text": "which color is the sky? "
                                    "Blue Green",
                     "question_images": [], "answer_images": []},
            "q003": {"question_key": "q003", "source_number": 3,
                     "stem": "A note about the weather.",
                     "options": {}, "pages": [1],
                     "question_images": [], "answer_images": []},
        }
        (self.out / "extracted" / "split.json").write_text(
            json.dumps(split), encoding="utf-8")
        (self.out / "extracted" / "visual_draft.json").write_text(
            json.dumps({"q001": {"rows": [{"id": "r1", "text": ROW1},
                                          {"id": "r2", "text": ROW2}]}}),
            encoding="utf-8")
        (self.out / "extracted" / "ocr.json").write_text(
            json.dumps({"items": {
                "q001": {"question_key": "q001"},
                "q002": {"question_key": "q002"},
                "q003": {"question_key": "q003"}}}),
            encoding="utf-8")
        row = {"question_key": "TEST-q001", "key": ["yes", "no"],
               "type": "yes_no_matrix",
               "status": "researched, not owner-confirmed",
               "sources": [{"url": URL, "quote": QUOTE}],
               "confidence": "High"}
        (self.root / "docs" / "musi" / "researched-keys"
         / "TEST.json").write_text(
            json.dumps({"exam": "TEST", "keys": [row]}), encoding="utf-8")
        _make_image(self.out / "media" / "src" / "p-1_1.png")
        _make_pdf(self.out / "TEST.pdf", source_q001)
        # Temp skill root: the vendor config with a real mapped
        # domain, so the export is not held domain_unmapped.
        self.skill_root = self.base / "skill-root"
        shutil.copytree(VENDOR / "config", self.skill_root / "config")
        shutil.copytree(VENDOR / "reference" / "site-format",
                        self.skill_root / "reference" / "site-format")
        rules_path = (self.skill_root / "config"
                      / "question_type_rules.json")
        rules = json.loads(rules_path.read_text(encoding="utf-8"))
        rules["default_domain"] = "Synthetic Domain"
        rules_path.write_text(json.dumps(rules, indent=2),
                              encoding="utf-8")
        self._old_env = os.environ.get("CERTPASSLY_SKILL_ROOT")
        os.environ["CERTPASSLY_SKILL_ROOT"] = str(self.skill_root)
        import paths
        import qtypes
        import vision_util
        qtypes._RULES = None
        qtypes._MARKER_RX = None
        vision_util._OCR_CFG = None
        self._paths_mod = paths
        self._old_root = paths.root()
        paths.set_root(str(self.root))
        self.bte, self.v2 = _load_builder_modules()
        self.pack_dir = self.root / "review" / "run1"
        self.corrections = self.root / "review" / "owner-corrections.json"
        # Baseline build, then the review pack built from it.
        self.assertEqual(self._build(), 0)
        manifest = brp.build_pack(self.out, "TEST", "run1",
                                  self.pack_dir, root=str(self.root))
        self.assertEqual(manifest["confirm_queue"], 1)

    def tearDown(self):
        self._paths_mod.set_root(self._old_root)
        if self._old_env is not None:
            os.environ["CERTPASSLY_SKILL_ROOT"] = self._old_env
        else:
            os.environ.pop("CERTPASSLY_SKILL_ROOT", None)
        import qtypes
        import vision_util
        qtypes._RULES = None
        qtypes._MARKER_RX = None
        vision_util._OCR_CFG = None
        self.tmp.cleanup()

    def _build(self):
        return self.bte.main(["--exam", "TEST",
                              "--out-dir", str(self.out),
                              "--root", str(self.root)])

    def _site_questions(self):
        doc = json.loads(
            (self.out / "TEST.site-format.v2.json").read_text())
        return {q["question_key"]: q for q in doc["questions"]}

    def _site_answer(self, qid="TEST-q001"):
        return self._site_questions()[qid]["answer"]

    def _validate(self):
        schema = self.v2.load_schema(SCHEMA_04FF)
        registry = self.v2.load_registry()
        allow = self.v2.load_allowlist()
        doc = json.loads(
            (self.out / "TEST.site-format.v2.json").read_text())
        return self.v2.validate_doc(doc, schema, registry, allow)

    def _held_list(self):
        held = json.loads(
            (self.out / "export" / "cannot-convert.json").read_text())
        return sorted((h.get("question_key"), h.get("reason"))
                      for h in held)

    def _assert_only_q003_held(self):
        held = self._held_list()
        self.assertEqual([h[0] for h in held], ["q003"])
        self.assertIn("no type rule matched", held[0][1])

    def _apply(self, answers):
        path = self.root / "answers.json"
        path.write_text(json.dumps(
            {"exam": "TEST", "run": "run1", "answers": answers}),
            encoding="utf-8")
        accepted, rejected = ara.apply_answers(
            self.pack_dir, path, self.corrections)
        self.assertEqual(rejected, [])
        return accepted

    def test_baseline_is_researched_unverified(self):
        answer = self._site_answer()
        self.assertEqual(answer["status"], "researched_unverified")
        self.assertEqual(answer["answer_key"], {"r1": "yes", "r2": "no"})
        self.assertEqual(self._validate(), [])
        self._assert_only_q003_held()

    def test_build_with_yes_promotes_to_owner_key(self):
        self._apply([{"qid": "q001", "answer": "yes"}])
        self.assertEqual(self._build(), 0)
        answer = self._site_answer()
        self.assertEqual(answer["status"], "owner_key")
        self.assertEqual(answer["answer_key"], {"r1": "yes", "r2": "no"})
        self.assertIn("confirmed", answer.get("source") or "")
        self.assertFalse(answer.get("scoring_excluded"))
        self.assertFalse(answer.get("reviewer_needed"))
        self.assertEqual(self._validate(), [])
        report = json.loads(
            (self.out / "export" / "technical_report.json").read_text())
        self.assertEqual(
            report.get("owner_confirmations", {}).get("confirmed"),
            ["q001"])
        self._assert_only_q003_held()

    def test_build_with_corrected_key(self):
        self._apply([{"qid": "q001", "answer": "no",
                      "corrected_key": ["no", "yes"]}])
        self.assertEqual(self._build(), 0)
        answer = self._site_answer()
        self.assertEqual(answer["status"], "owner_key")
        self.assertEqual(answer["answer_key"], {"r1": "no", "r2": "yes"})
        self.assertIn("corrected", answer.get("source") or "")
        self.assertEqual(self._validate(), [])
        report = json.loads(
            (self.out / "export" / "technical_report.json").read_text())
        self.assertEqual(
            report.get("owner_confirmations", {}).get("corrected"),
            ["q001"])

    def test_build_with_no_rejects_the_key(self):
        self._apply([{"qid": "q001", "answer": "no"}])
        self.assertEqual(self._build(), 0)
        answer = self._site_answer()
        self.assertEqual(answer["status"], "answer_not_found")
        self.assertTrue(answer.get("scoring_excluded"))
        self.assertTrue(answer.get("reviewer_needed"))
        # No key is invented in place of the rejected one.
        self.assertEqual(answer["answer_key"], {})
        # Not held and not deleted: the question is still in the
        # site file and in the bank, and not in cannot-convert.
        self.assertIn("TEST-q001", self._site_questions())
        bank = json.loads(
            (self.out / "questions.json").read_text())
        bank_q = [q for q in bank["questions"]
                  if q["question_key"] == "q001"]
        self.assertEqual(len(bank_q), 1)
        self.assertFalse(bank_q[0]["held"])
        self.assertEqual(
            [h for h in self._held_list() if h[0] == "q001"], [])
        report = json.loads(
            (self.out / "export" / "technical_report.json").read_text())
        self.assertEqual(
            report.get("owner_confirmations", {}).get("rejected"),
            ["q001"])
        # The empty key fails the per-type minProperties rule, so
        # the file does not validate: that is the honest signal
        # that a human key is still needed, not a hidden pass.
        errs = self._validate()
        self.assertEqual(len(errs), 1)
        self.assertIn("answer_key", errs[0])

    def test_build_without_answers_is_unchanged(self):
        # No answers.json and no corrections file: the build is the
        # same as today (researched_unverified, exported, not held).
        self.assertFalse(self.corrections.is_file())
        self.assertEqual(self._build(), 0)
        answer = self._site_answer()
        self.assertEqual(answer["status"], "researched_unverified")
        self.assertEqual(answer["answer_key"], {"r1": "yes", "r2": "no"})
        self._assert_only_q003_held()

    def test_owner_answer_is_never_overridden_by_overlay(self):
        # The overlay is still present on the rebuild. A confirmed
        # key stays owner_key, and a corrected key stays corrected.
        self._apply([{"qid": "q001", "answer": "yes"}])
        self.assertEqual(self._build(), 0)
        self.assertEqual(self._site_answer()["status"], "owner_key")
        self.assertEqual(self._build(), 0)
        self.assertEqual(self._site_answer()["status"], "owner_key")
        self.assertEqual(self._site_answer()["answer_key"],
                         {"r1": "yes", "r2": "no"})
        self._apply([{"qid": "q001", "answer": "no",
                      "corrected_key": ["no", "yes"]}])
        self.assertEqual(self._build(), 0)
        self.assertEqual(self._site_answer()["status"], "owner_key")
        self.assertEqual(self._site_answer()["answer_key"],
                         {"r1": "no", "r2": "yes"})

    def test_existing_stem_form_correction_still_works(self):
        # An owner correction row in the existing stem form, with no
        # confirm row, still applies exactly as before.
        self.corrections.parent.mkdir(parents=True, exist_ok=True)
        self.corrections.write_text(json.dumps(
            {"exam": "TEST", "corrections": [
                {"question_key": "q002",
                 "owner_decision": "approved",
                 "stem": "Which color is the sky?",
                 "options": {"a": "Blue", "b": "Green"},
                 "answer_raw": "A",
                 "corrected_by": "owner",
                 "corrected_at": "2026-12-05",
                 "source": "hand test",
                 "clears": []}]}), encoding="utf-8")
        self.assertEqual(self._build(), 0)
        q002 = self._site_questions()["TEST-q002"]
        stem_text = "".join(
            c.get("text", "") for block in
            q002["learner"]["stem"] for c in block.get("content", []))
        self.assertEqual(stem_text, "Which color is the sky?")
        self.assertEqual(q002["answer"]["status"], "owner_key")
        # The researched item is untouched by the stem correction.
        self.assertEqual(self._site_answer()["status"],
                         "researched_unverified")

    def test_hold_list_unchanged_by_confirm_round(self):
        before = self._held_list()
        self._apply([{"qid": "q001", "answer": "yes"}])
        self.assertEqual(self._build(), 0)
        self.assertEqual(self._held_list(), before)


if __name__ == "__main__":
    unittest.main()
