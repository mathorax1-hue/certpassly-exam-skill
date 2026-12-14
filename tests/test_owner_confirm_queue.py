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
import subprocess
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


# Fake upstream for the run_three_phase test: the smallest real
# harness. run_three_phase.py (the real runner) calls this
# run_pipeline.py, which runs the REAL builder
# (build_technical_export.py) and then the REAL validate_site
# command (validate_question_v2.py --schema <live 04ff>), writes
# validate-site.json the way the real pipeline stage does, and
# exits with the validate exit code. No intake, extract or OCR
# stage runs here: the fixture out dir is already built by the
# test, so the harness proves the runner is not marked failed
# when a "no" answer is in the build, not the intake stages.
# Placeholders @VENDOR@, @SCHEMA@ and @SKILL_ROOT@ are filled in
# by the test with the real paths.
FAKE_PIPELINE = (
    "import json, os, subprocess, sys\n"
    "from pathlib import Path\n"
    "argv = sys.argv[1:]\n"
    "root = Path(argv[argv.index('--root') + 1])\n"
    "exam = argv[argv.index('--exam') + 1]\n"
    "out = root / 'out' / exam\n"
    "env = dict(os.environ)\n"
    "env['CERTPASSLY_SKILL_ROOT'] = '@SKILL_ROOT@'\n"
    "bte = subprocess.run([sys.executable,\n"
    "    '@VENDOR@/scripts/build_technical_export.py',\n"
    "    '--exam', exam, '--out-dir', str(out),\n"
    "    '--root', str(root)], capture_output=True, text=True,\n"
    "    env=env)\n"
    "sys.stdout.write(bte.stdout)\n"
    "sys.stderr.write(bte.stderr)\n"
    "if bte.returncode != 0:\n"
    "    sys.exit(bte.returncode)\n"
    "site = out / (exam + '.site-format.v2.json')\n"
    "val = subprocess.run([sys.executable,\n"
    "    '@VENDOR@/scripts/validate_question_v2.py',\n"
    "    '--schema', '@SCHEMA@', str(site)],\n"
    "    capture_output=True, text=True)\n"
    "sys.stdout.write(val.stdout)\n"
    "sys.stderr.write(val.stderr)\n"
    "(out / 'validate-site.json').write_text(json.dumps(\n"
    "    {'exam': exam, 'pass': val.returncode == 0,\n"
    "     'validate_site_only_failure': val.returncode != 0,\n"
    "     'questions': len(json.loads(site.read_text())['questions']), 'held': [],\n"
    "     'failures': ['validate_question_v2.py exit 1'] if val.returncode else [],\n"
    "     'failed_stages': ['validate_site'] if val.returncode else [],\n"
    "     'import_ready': False if val.returncode else None}))\n"
    "sys.exit(val.returncode)\n"
)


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

    def _report(self):
        return json.loads(
            (self.out / "export" / "technical_report.json").read_text())

    def _fidelity_row(self, qid):
        fid = json.loads(
            (self.out / "export" / "fidelity.json").read_text())
        rows = [r for r in fid["items"]
                if r["question_key"] == qid]
        self.assertEqual(len(rows), 1, fid)
        return rows[0]

    def _validate_site_cli(self):
        """The real validate_site command, as the pipeline runs it.

        Returns (exit code, output). The schema is the live 04ff
        file, the same file the pipeline stage resolves.
        """
        proc = subprocess.run(
            [sys.executable,
             str(VENDOR / "scripts" / "validate_question_v2.py"),
             "--schema", str(SCHEMA_04FF),
             str(self.out / "TEST.site-format.v2.json")],
            capture_output=True, text=True)
        return proc.returncode, proc.stdout + proc.stderr

    def _break_source_text(self):
        """Change the source PDF so its text no longer matches.

        The split source_text (the PDF text layer as extracted)
        and the PDF file both change, while the stem and rows stay
        the same. Exam's probe changed one row; this changes two
        row words each way, so coverage falls to 75.0 instead of
        87.5. The point is the same: every answer path must hold.
        """
        bad_source = (STEM + " Third check the window "
                      "Fourth check the garden Yes No")
        split_path = self.out / "extracted" / "split.json"
        split = json.loads(split_path.read_text())
        split["q001"]["source_text"] = bad_source
        split_path.write_text(json.dumps(split), encoding="utf-8")
        _make_pdf(self.out / "TEST.pdf", bad_source)

    def _rebuild_pack(self):
        return brp.build_pack(self.out, "TEST", "run1",
                              self.pack_dir, root=str(self.root))

    def _set_overlay_key(self, key, qid="q001"):
        """Rewrite the researched overlay key for one item."""
        path = (self.root / "docs" / "musi" / "researched-keys"
                / "TEST.json")
        data = json.loads(path.read_text())
        for row in data.get("keys") or []:
            if str(row.get("question_key") or "") == "TEST-" + qid:
                row["key"] = list(key)
        path.write_text(json.dumps(data), encoding="utf-8")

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
        # ORDER-013A Defect B: yes_no_matrix rejects an empty key
        # (per-type minProperties 1, yes_no_matrix.json line 81),
        # so a rejected item cannot export. It is held with the
        # plain reason, not in the site file, kept in the run
        # report as rejected_held, and in the next research queue.
        # The site file that remains validates, so the validate_site
        # command exits 0.
        self._apply([{"qid": "q001", "answer": "no"}])
        self.assertEqual(self._build(), 0)
        self.assertNotIn("TEST-q001", self._site_questions())
        bank = json.loads(
            (self.out / "questions.json").read_text())
        bank_q = [q for q in bank["questions"]
                  if q["question_key"] == "q001"]
        self.assertEqual(len(bank_q), 1)
        self.assertTrue(bank_q[0]["held"])
        held = [h for h in self._held_list() if h[0] == "q001"]
        self.assertEqual(
            held, [("q001", "owner_rejected_key_needs_research")])
        report = self._report()
        self.assertEqual(
            report.get("owner_confirmations", {}).get("rejected_held"),
            ["q001"])
        self.assertEqual(
            report.get("owner_confirmations", {}).get("rejected"), [])
        counts = report.get("owner_confirmations", {}).get("counts")
        self.assertEqual(counts, {"confirmed": 0, "corrected": 0,
                                  "rejected": 0, "rejected_held": 1,
                                  "held_by_gate": 0})
        rc, out = self._validate_site_cli()
        self.assertEqual(rc, 0, out)
        # Held means held: the item goes back to the research
        # queue on the next pack, never deleted, never public.
        manifest = self._rebuild_pack()
        self.assertEqual(manifest["research_queue"], 1)
        self.assertEqual(manifest["owner_queue"], 1)
        item = json.loads(
            (self.pack_dir / "items" / "q001.json").read_text())
        self.assertEqual(item["queue"], "research")
        self.assertEqual(item["question_kind"], "text_right")

    def test_build_with_no_on_accepting_type_exports_answer_not_found(self):
        # ORDER-013A Defect B: scenario_standalone accepts an
        # empty key (no minItems or minProperties on answer_key,
        # scenario_standalone.json line 77), so a rejected item
        # exports with answer_not_found, scoring excluded and
        # reviewer needed, and validate_site exits 0.
        # The confirm queue only offers yes_no_matrix today, so
        # the confirm row is written directly, as the stem-form
        # test writes its row directly; the overlay loader only
        # accepts yes_no_matrix rows, so the row carries that
        # type while the item itself is a scenario item. The
        # rejected decision applies to the key values, not the
        # type label. The split answer letter names no option
        # (C with two options), so the item has no usable text
        # key and the empty key is the honest export.
        split_path = self.out / "extracted" / "split.json"
        split = json.loads(split_path.read_text())
        split["q004"] = {
            "question_key": "q004", "source_number": 4,
            "stem": "Scenario: A synthetic shop. "
                    "Question: Which color is the sky?",
            "options": {"a": "Blue", "b": "Green"},
            "answer_raw": "C", "pages": [1],
            "source_text": ("Scenario: A synthetic shop.\n"
                            "Question: Which color is the sky?\n"
                            "Blue Green"),
            "question_images": [], "answer_images": []}
        split_path.write_text(json.dumps(split), encoding="utf-8")
        (self.out / "extracted" / "ocr.json").write_text(json.dumps(
            {"items": {"q001": {"question_key": "q001"},
                       "q002": {"question_key": "q002"},
                       "q003": {"question_key": "q003"},
                       "q004": {"question_key": "q004"}}}),
            encoding="utf-8")
        overlay_path = (self.root / "docs" / "musi" / "researched-keys"
                        / "TEST.json")
        overlay = json.loads(overlay_path.read_text())
        overlay["keys"].append(
            {"question_key": "TEST-q004", "key": ["yes", "no"],
             "type": "yes_no_matrix",
             "status": "researched, not owner-confirmed",
             "sources": [{"url": URL, "quote": QUOTE}],
             "confidence": "High"})
        overlay_path.write_text(json.dumps(overlay), encoding="utf-8")
        self.corrections.parent.mkdir(parents=True, exist_ok=True)
        self.corrections.write_text(json.dumps(
            {"exam": "TEST", "corrections": [
                {"question_key": "q004", "owner_decision": "rejected",
                 "confirm": True,
                 "stem": "Scenario: A synthetic shop. "
                         "Question: Which color is the sky?",
                 "options": {"a": "Blue", "b": "Green"},
                 "answer_raw": "",
                 "researched_key": ["yes", "no"],
                 "corrected_key": None,
                 "source_url": URL, "quote": QUOTE,
                 "corrected_by": "owner",
                 "corrected_at": "2026-12-05",
                 "source": "hand test", "clears": []}]}),
            encoding="utf-8")
        self.assertEqual(self._build(), 0)
        answer = self._site_questions()["TEST-q004"]["answer"]
        self.assertEqual(answer["status"], "answer_not_found")
        self.assertEqual(answer["answer_key"], [])
        self.assertTrue(answer.get("scoring_excluded"))
        self.assertTrue(answer.get("reviewer_needed"))
        self.assertEqual(
            [h for h in self._held_list() if h[0] == "q004"], [])
        report = self._report()
        self.assertEqual(
            report.get("owner_confirmations", {}).get("rejected"),
            ["q004"])
        self.assertEqual(
            report.get("owner_confirmations", {}).get("counts"),
            {"confirmed": 0, "corrected": 0,
             "rejected": 1, "rejected_held": 0,
             "held_by_gate": 0})
        rc, out = self._validate_site_cli()
        self.assertEqual(rc, 0, out)

    def test_no_on_bad_text_is_held_with_coverage_number(self):
        # ORDER-013A Defect A, reproduced from Exam's probe: the
        # source text no longer matches the question, so the no
        # path must hold like every other path, and the coverage
        # is a number, not None.
        self._break_source_text()
        self._apply([{"qid": "q001", "answer": "no"}])
        self.assertEqual(self._build(), 0)
        row = self._fidelity_row("q001")
        self.assertEqual(row["status"], "held")
        self.assertEqual(row["coverage_percent"], 75.0)
        self.assertIn("missing words", row["reason"])
        self.assertIn("extra words", row["reason"])
        self.assertNotIn("TEST-q001", self._site_questions())

    def test_corrected_key_on_bad_text_is_held(self):
        # Defect A, corrected variant: a corrected key on input
        # that fails the fidelity check is held, with a number
        # for coverage.
        self._break_source_text()
        self._apply([{"qid": "q001", "answer": "no",
                      "corrected_key": ["no", "yes"]}])
        self.assertEqual(self._build(), 0)
        row = self._fidelity_row("q001")
        self.assertEqual(row["status"], "held")
        self.assertEqual(row["coverage_percent"], 75.0)
        self.assertNotIn("TEST-q001", self._site_questions())

    def test_owner_answer_on_bad_text_is_listed_held_by_gate(self):
        # ORDER-014 G6a: an owner answer on input that fails the
        # fidelity check is held, and the run report still lists
        # it, under held_by_gate, with its count. Question keys
        # only, never key values. The item stays held in every
        # round: yes, corrected, no.
        self._break_source_text()
        # Yes: confirmed, then held by the text gate.
        self._apply([{"qid": "q001", "answer": "yes"}])
        self.assertEqual(self._build(), 0)
        self._assert_held_by_gate()
        self.assertEqual(
            self._fidelity_row("q001")["key_source"],
            "owner_confirmed")
        # Corrected: corrected, then held by the text gate.
        self._apply([{"qid": "q001", "answer": "no",
                      "corrected_key": ["no", "yes"]}])
        self.assertEqual(self._build(), 0)
        self._assert_held_by_gate()
        self.assertEqual(
            self._fidelity_row("q001")["key_source"],
            "owner_corrected")
        # No: rejected, then held by the text gate, not by the
        # empty-key hold, so it is held_by_gate, not
        # rejected_held.
        self._apply([{"qid": "q001", "answer": "no"}])
        self.assertEqual(self._build(), 0)
        self._assert_held_by_gate()

    def _assert_held_by_gate(self):
        """q001 is held by the text gate and listed held_by_gate.

        The fidelity row says held with a number for coverage and
        the missing-words reason. The run report lists the item
        once, under held_by_gate, with the count, and in no other
        owner_confirmations list. No key value appears in the
        report block: only the question key q001.
        """
        row = self._fidelity_row("q001")
        self.assertEqual(row["status"], "held")
        self.assertEqual(row["coverage_percent"], 75.0)
        self.assertIn("missing words", row["reason"])
        self.assertNotIn("TEST-q001", self._site_questions())
        held = [h for h in self._held_list() if h[0] == "q001"]
        self.assertEqual(len(held), 1)
        self.assertNotEqual(
            held[0][1], "owner_rejected_key_needs_research")
        confirmations = self._report().get("owner_confirmations", {})
        self.assertEqual(confirmations.get("held_by_gate"), ["q001"])
        self.assertEqual(confirmations.get("confirmed"), [])
        self.assertEqual(confirmations.get("corrected"), [])
        self.assertEqual(confirmations.get("rejected"), [])
        self.assertEqual(confirmations.get("rejected_held"), [])
        self.assertEqual(confirmations.get("counts"),
                         {"confirmed": 0, "corrected": 0,
                          "rejected": 0, "rejected_held": 0,
                          "held_by_gate": 1})
        dumped = json.dumps(confirmations)
        self.assertNotIn('"yes"', dumped)
        self.assertNotIn('"no"', dumped)

    def test_yes_on_bad_text_is_held(self):
        # Defect A, yes variant: a confirmed key on input that
        # fails the fidelity check is held, with a number for
        # coverage.
        self._break_source_text()
        self._apply([{"qid": "q001", "answer": "yes"}])
        self.assertEqual(self._build(), 0)
        row = self._fidelity_row("q001")
        self.assertEqual(row["status"], "held")
        self.assertEqual(row["coverage_percent"], 75.0)
        self.assertNotIn("TEST-q001", self._site_questions())

    def test_rejected_key_is_not_offered_again_but_a_new_key_is(self):
        # ORDER-013A Defect B item 4: after a no, the rejected
        # key is never offered again in the confirm queue, and a
        # different key for the same item is offered.
        self._apply([{"qid": "q001", "answer": "no"}])
        self.assertEqual(self._build(), 0)
        manifest = self._rebuild_pack()
        self.assertEqual(manifest["confirm_queue"], 0)
        # A different researched key lands: the old no does not
        # apply to it, so the item is offered again.
        self._set_overlay_key(["no", "yes"])
        self.assertEqual(self._build(), 0)
        self.assertEqual(self._site_answer()["status"],
                         "researched_unverified")
        self.assertEqual(self._site_answer()["answer_key"],
                         {"r1": "no", "r2": "yes"})
        manifest = self._rebuild_pack()
        self.assertEqual(manifest["confirm_queue"], 1)
        item = json.loads(
            (self.pack_dir / "items" / "q001.json").read_text())
        self.assertEqual(item["researched_key"], ["no", "yes"])
        # The same key again is still not offered: rebuild the
        # pack from a build where the overlay is back to the
        # rejected key, and the queue stays empty.
        self._set_overlay_key(["yes", "no"])
        self.assertEqual(self._build(), 0)
        manifest = self._rebuild_pack()
        self.assertEqual(manifest["confirm_queue"], 0)

    def test_report_counts_and_owner_key_source(self):
        # ORDER-013A Phase 3 items 3 and 4: the run report
        # counts the confirmations, and the fidelity row says
        # owner_confirmed for a confirmed key and owner_corrected
        # for a corrected key, inside the internal records only.
        # The site file keeps answer.status owner_key.
        self._apply([{"qid": "q001", "answer": "yes"}])
        self.assertEqual(self._build(), 0)
        report = self._report()
        self.assertEqual(
            report.get("owner_confirmations", {}).get("counts"),
            {"confirmed": 1, "corrected": 0,
             "rejected": 0, "rejected_held": 0,
             "held_by_gate": 0})
        self.assertEqual(self._fidelity_row("q001")["key_source"],
                         "owner_confirmed")
        self.assertEqual(self._site_answer()["status"], "owner_key")
        self._apply([{"qid": "q001", "answer": "no",
                      "corrected_key": ["no", "yes"]}])
        self.assertEqual(self._build(), 0)
        report = self._report()
        self.assertEqual(
            report.get("owner_confirmations", {}).get("counts"),
            {"confirmed": 0, "corrected": 1,
             "rejected": 0, "rejected_held": 0,
             "held_by_gate": 0})
        self.assertEqual(self._fidelity_row("q001")["key_source"],
                         "owner_corrected")
        self.assertEqual(self._site_answer()["status"], "owner_key")

    def test_run_three_phase_with_one_no_answer_is_not_failed(self):
        # ORDER-013A Defect B: run_three_phase on a fixture with
        # one no answer is not marked failed. The fake upstream
        # runs the real builder and the real validate_site
        # command; the real runner does the rest.
        self._apply([{"qid": "q001", "answer": "no"}])
        upstream = self.base / "fake-upstream"
        (upstream / "scripts").mkdir(parents=True)
        script = FAKE_PIPELINE.replace(
            "@VENDOR@", str(VENDOR)).replace(
            "@SCHEMA@", str(SCHEMA_04FF)).replace(
            "@SKILL_ROOT@", str(self.skill_root))
        (upstream / "scripts" / "run_pipeline.py").write_text(
            script, encoding="utf-8")
        env = dict(os.environ)
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "run_three_phase.py"),
             "--exam", "TEST", "--workspace", str(self.root),
             "--upstream", str(upstream)],
            capture_output=True, text=True, env=env)
        self.assertEqual(proc.returncode, 0,
                         proc.stdout + proc.stderr)
        summary = json.loads(
            (self.root / "out" / "TEST" / "phase-reports"
             / "public-summary.json").read_text())
        self.assertEqual(summary["run_status"], "ok")
        self.assertEqual(summary["run_exit_code"], 0)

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
        # ORDER-013A Defect A: the hold list is the same before
        # and after a confirm round, for all four answer kinds
        # (no answers.json, yes, corrected, no). The only planned
        # change is the Defect B hold: on the no path q001 is held
        # with owner_rejected_key_needs_research, because its type
        # rejects an empty key; q003 is unchanged throughout.
        before = self._held_list()
        self.assertEqual(self._build(), 0)
        self.assertEqual(self._held_list(), before)
        self._apply([{"qid": "q001", "answer": "yes"}])
        self.assertEqual(self._build(), 0)
        self.assertEqual(self._held_list(), before)
        self._apply([{"qid": "q001", "answer": "no",
                      "corrected_key": ["no", "yes"]}])
        self.assertEqual(self._build(), 0)
        self.assertEqual(self._held_list(), before)
        self._apply([{"qid": "q001", "answer": "no"}])
        self.assertEqual(self._build(), 0)
        self.assertEqual(
            self._held_list(),
            sorted(before
                   + [("q001", "owner_rejected_key_needs_research")]))


if __name__ == "__main__":
    unittest.main()
