"""Tests for ORDER-020 W0, patch p057: source-material items never stop a build.

Owner rule (5 Dec 2026): a failure caused only by the source material
(a bad PDF page, a broken or missing question image) must hold the item
with a machine-readable reason and build everything else. Only a
builder or script fault may fail a run.

- validate_site (validate_question_v2.py --held-out, run_pipeline.py
  stage_validate_site): a missing exhibit image file holds the
  question with held_source_image, removes it from the site file and
  records it in validate-site.json; the run passes. A validation
  error tied to one question holds only that question
  (held_validate_site, ORDER-029 item 14, t438u); only a file level
  error, one that names no question, still fails loudly. The
  held-items file is a required output after an exit 0: a missing
  file fails the stage loudly instead of passing silently. A missing
  media folder with media urls is a wrong config and fails loudly.
- export (build_technical_export.py): a type that needs learner.media
  holds with held_source_image (the p051 reason, now headed by the
  machine-readable code); an item whose OCR record names unreadable
  pages holds with held_source_pdf_page.
- extract (ocr_extract.py): a page whose render fails is recorded in
  the OCR record as unreadable_pages. (extract_owner_pdf.py): pages
  pdftohtml did not emit are recorded in extracted/page_errors.json.

All fixtures are synthetic; no real exam text is used. Skipped
unless a patched upstream checkout is available (CERTPASSLY_UPSTREAM
or skill/vendor/certpassly-exam-pipeline).
"""
from __future__ import annotations

import io
import json
import os
import sys
import tempfile
import unittest
from contextlib import redirect_stdout
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
RUN_F_RAW_XML = (Path(__file__).resolve().parents[2] / "order020" / "rune"
                 / "extracted" / "raw.xml")


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "build_technical_export.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "build_technical_export.py").is_file():
        return vend
    return None


UP = _upstream_dir()


def _load(name):
    if UP is None:
        return None
    sys.path.insert(0, str(UP / "scripts"))
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        name, UP / "scripts" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


VQ = _load("validate_question_v2") if UP is not None else None
BTE = _load("build_technical_export") if UP is not None else None
OE = _load("ocr_extract") if UP is not None else None
EOP = _load("extract_owner_pdf") if UP is not None else None


def _para(text):
    return [{"type": "paragraph", "content": [{"text": text}]}]


def _question(key, stem, url=None):
    learner = {"stem": _para(stem),
               "choices": [_para("Option A"), _para("Option B")]}
    if url:
        learner["media"] = [{"url": url, "alt": "exhibit"}]
    return {"question_key": key, "version": 1, "type": "single_choice",
            "domain": "Synthetic", "learner": learner,
            "answer": {"answer_key": [0], "status": "owner_key"}}


def _doc(questions):
    return {"exam": {"vendor": "Example Vendor",
                     "certification": "Example Certification",
                     "exam_code": "SYN-100", "name": "Synthetic exam"},
            "questions": questions}


@unittest.skipUnless(UP is not None, "patched upstream checkout not found")
class SplitSourceHoldsTests(unittest.TestCase):
    def test_missing_media_file_becomes_a_hold(self):
        holds, builder = VQ.split_source_holds([
            "SYN-100-q003: missing media file p-3.jpg for "
            "/storage/SYN-100/media/p-3.jpg (not found in /media/src)"])
        self.assertEqual(builder, [])
        self.assertEqual(holds, [{
            "id": "SYN-100-q003",
            "reason": "held_source_image",
            "stage": "validate_site",
            "fix_hint": "Restore the exhibit image p-3.jpg in the run "
                        "media, then rebuild"}])

    def test_two_missing_files_for_one_question_merge(self):
        holds, builder = VQ.split_source_holds([
            "SYN-100-q003: missing media file p-3.jpg for "
            "/storage/SYN-100/media/p-3.jpg (not found in /media/src)",
            "SYN-100-q003: missing media file p-3b.jpg for "
            "/storage/SYN-100/media/p-3b.jpg (not found in /media/src)"])
        self.assertEqual(builder, [])
        self.assertEqual(len(holds), 1)
        self.assertIn("p-3.jpg and p-3b.jpg", holds[0]["fix_hint"])

    def test_builder_errors_are_not_holds(self):
        errs = ["$.questions[0].learner: 'media' is a required property",
                "$.questions[1]: duplicate question text of SYN-100-q001",
                "SYN-100-q002: media url media/p-2.jpg is not an allowed link "
                "(must start with https:// or /storage/ and contain no space or < >)"]
        holds, builder = VQ.split_source_holds(errs)
        self.assertEqual(holds, [])
        self.assertEqual(builder, errs)

    def test_empty_errors_give_empty_holds(self):
        self.assertEqual(VQ.split_source_holds([]), ([], []))


@unittest.skipUnless(UP is not None, "patched upstream checkout not found")
class ValidatorHeldOutTests(unittest.TestCase):
    def _site(self, tmp, questions):
        site = Path(tmp) / "SYN-100.site-format.v2.json"
        site.write_text(json.dumps(_doc(questions)), encoding="utf-8")
        return site

    def test_missing_media_only_exits_zero_with_held_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "media" / "src"
            media.mkdir(parents=True)
            from PIL import Image
            Image.new("RGB", (10, 10), color=(1, 2, 3)).save(
                media / "p-1.jpg", "JPEG")
            site = self._site(tmp, [
                _question("SYN-100-q001", "First synthetic stem",
                          "/storage/SYN-100/media/p-1.jpg"),
                _question("SYN-100-q002", "Second synthetic stem"),
                _question("SYN-100-q003", "Third synthetic stem",
                          "/storage/SYN-100/media/p-3.jpg")])
            held = Path(tmp) / "held.json"
            out = io.StringIO()
            with redirect_stdout(out):
                rc = VQ.main(["--no-jsonschema", "--media-dir", str(media),
                              "--held-out", str(held), str(site)])
            self.assertEqual(rc, 0, out.getvalue())
            self.assertIn("HOLD", out.getvalue())
            self.assertIn("SYN-100-q003", out.getvalue())
            self.assertIn("holds=1", out.getvalue())
            data = json.loads(held.read_text(encoding="utf-8"))
            self.assertEqual(data, [{
                "id": "SYN-100-q003", "reason": "held_source_image",
                "stage": "validate_site",
                "fix_hint": "Restore the exhibit image p-3.jpg in the "
                            "run media, then rebuild"}])

    def test_held_file_is_written_empty_when_nothing_is_held(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "media" / "src"
            media.mkdir(parents=True)
            site = self._site(tmp, [
                _question("SYN-100-q001", "First synthetic stem")])
            held = Path(tmp) / "held.json"
            out = io.StringIO()
            with redirect_stdout(out):
                rc = VQ.main(["--no-jsonschema", "--media-dir", str(media),
                              "--held-out", str(held), str(site)])
            self.assertEqual(rc, 0, out.getvalue())
            self.assertEqual(json.loads(held.read_text(encoding="utf-8")), [])

    def test_builder_error_still_fails_with_held_out(self):
        # ORDER-029 item 14 (t438u) changed this rule: a
        # validation error tied to one question now holds only
        # that question instead of failing the run. The duplicate
        # stem holds q002 with held_validate_site, and the missing
        # exhibit image still holds q001 with held_source_image.
        # A file level error (one that names no question) still
        # fails loudly; see test_order029_item14 for that case.
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "media" / "src"
            media.mkdir(parents=True)
            # q002 duplicates q001's stem: a per-question fault.
            site = self._site(tmp, [
                _question("SYN-100-q001", "Same synthetic stem",
                          "/storage/SYN-100/media/p-9.jpg"),
                _question("SYN-100-q002", "Same synthetic stem")])
            held = Path(tmp) / "held.json"
            out = io.StringIO()
            with redirect_stdout(out):
                rc = VQ.main(["--no-jsonschema", "--media-dir", str(media),
                              "--held-out", str(held), str(site)])
            self.assertEqual(rc, 0, out.getvalue())
            # All errors were held, so no error lines print: the
            # HOLD lines name both held questions instead.
            self.assertIn("HOLD", out.getvalue())
            self.assertIn("SYN-100-q001", out.getvalue())
            self.assertIn("SYN-100-q002", out.getvalue())
            data = json.loads(held.read_text(encoding="utf-8"))
            self.assertEqual([h["id"] for h in data],
                             ["SYN-100-q001", "SYN-100-q002"])
            self.assertEqual(data[0]["reason"], "held_source_image")
            self.assertEqual(data[1]["reason"], "held_validate_site")

    def test_missing_media_dir_is_a_loud_config_fault(self):
        with tempfile.TemporaryDirectory() as tmp:
            site = self._site(tmp, [
                _question("SYN-100-q001", "First synthetic stem",
                          "/storage/SYN-100/media/p-1.jpg")])
            held = Path(tmp) / "held.json"
            out = io.StringIO()
            err = io.StringIO()
            with redirect_stdout(out):
                import contextlib
                with contextlib.redirect_stderr(err):
                    rc = VQ.main(["--no-jsonschema", "--media-dir",
                                  str(Path(tmp) / "no-such-dir"),
                                  "--held-out", str(held), str(site)])
            self.assertEqual(rc, 2, out.getvalue())
            self.assertIn("media dir", err.getvalue())
            self.assertFalse(held.is_file())

    def test_without_held_out_a_missing_file_still_fails(self):
        # The old behaviour is unchanged when --held-out is absent:
        # a missing file still fails the run. ORDER-029 item 15:
        # stdout carries the public form only (question key,
        # reason code); the media file name stays in the
        # --detail-out file.
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "media" / "src"
            media.mkdir(parents=True)
            site = self._site(tmp, [
                _question("SYN-100-q001", "First synthetic stem",
                          "/storage/SYN-100/media/p-1.jpg")])
            out = io.StringIO()
            with redirect_stdout(out):
                rc = VQ.main(["--no-jsonschema", "--media-dir", str(media),
                              str(site)])
            self.assertEqual(rc, 1, out.getvalue())
            self.assertIn("SYN-100-q001: media_file_missing",
                          out.getvalue())
            self.assertNotIn("p-1.jpg", out.getvalue())


@unittest.skipUnless(UP is not None, "patched upstream checkout not found")
class ExportSourceHoldTests(unittest.TestCase):
    def test_missing_media_hold_reason_is_held_source_image(self):
        question = {"question_key": "TEST-P057-q001",
                    "type": "image_based_choice",
                    "learner": {"stem": [], "choices": []}, "answer": {}}
        self.assertEqual(
            BTE._missing_media_hold({}, question, "image_based_choice"),
            "held_source_image; image_based_choice requires learner.media "
            "but no exhibit image has alt text")

    def test_export_one_holds_unreadable_page(self):
        item = {
            "question_key": "TEST-P057-q001",
            "stem": "Which option is correct?",
            "options": {"a": "First option", "b": "Second option",
                        "c": "Third option", "d": "Fourth option"},
            "answer_raw": "C",
            "pages": [2],
        }
        ocr = {"unreadable_pages": [2]}
        q, hold, result, gate = BTE.export_one(
            item, None, ocr, "TEST-P057", "Some Domain", 0.9, fid_cfg=None)
        self.assertIsNone(q)
        self.assertIsNotNone(hold)
        self.assertEqual(
            hold["reason"],
            "held_source_pdf_page; page 2 could not be read from the "
            "source PDF")
        self.assertIsNone(gate)

    def test_export_one_without_unreadable_pages_is_unchanged(self):
        item = {
            "question_key": "TEST-P057-q002",
            "stem": "Which option is correct?",
            "options": {"a": "First option", "b": "Second option",
                        "c": "Third option", "d": "Fourth option"},
            "answer_raw": "C",
        }
        q, hold, result, gate = BTE.export_one(
            item, None, None, "TEST-P057", "Some Domain", 0.9, fid_cfg=None)
        self.assertEqual(result["type"], "single_choice")
        self.assertIsNone(hold)


@unittest.skipUnless(UP is not None, "patched upstream checkout not found")
class OcrUnreadablePageTests(unittest.TestCase):
    def test_failed_render_is_recorded_not_fatal(self):
        import fitz
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "syn.pdf"
            doc = fitz.open()
            for text in ("Page one text", "Page two text", "Page three text"):
                page = doc.new_page()
                page.insert_text((72, 72), text)
            doc.save(str(pdf))
            doc.close()
            media = Path(tmp) / "media"
            media.mkdir()
            rec = {"question_key": "TEST-P057-q001", "pages": [2],
                   "stem": "", "options": {}}
            orig = OE.raster_page
            OE.raster_page = lambda *a, **k: None
            try:
                item_ocr, _rec = OE.process_item(
                    rec, str(media), str(pdf), {}, True)
            finally:
                OE.raster_page = orig
            self.assertEqual(item_ocr["unreadable_pages"], [2])
            self.assertTrue(any("page 2 could not be read" in n
                                for n in item_ocr["notes"]))

    def test_successful_render_records_nothing(self):
        import fitz
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "syn.pdf"
            doc = fitz.open()
            page = doc.new_page()
            page.insert_text((72, 72), "Page one text")
            doc.save(str(pdf))
            doc.close()
            media = Path(tmp) / "media"
            media.mkdir()
            rec = {"question_key": "TEST-P057-q002", "pages": [1],
                   "stem": "", "options": {}}
            item_ocr, _rec = OE.process_item(
                rec, str(media), str(pdf), {}, True)
            self.assertEqual(item_ocr["unreadable_pages"], [])
            self.assertTrue((media / "raster-TEST-P057-q002-1.png").is_file())


@unittest.skipUnless(UP is not None, "patched upstream checkout not found")
class ExtractPageGapTests(unittest.TestCase):
    def test_gap_in_page_numbers_is_unreadable(self):
        xml = ('<pdf><page number="1"></page><page number="2"></page>'
               '<page number="4"></page></pdf>')
        self.assertEqual(EOP.unreadable_pages(xml), [3])

    def test_no_gap_means_no_unreadable_page(self):
        xml = ('<pdf><page number="1"></page><page number="2"></page>'
               '<page number="3"></page></pdf>')
        self.assertEqual(EOP.unreadable_pages(xml), [])

    def test_tail_pages_come_from_pdfinfo(self):
        import fitz
        with tempfile.TemporaryDirectory() as tmp:
            pdf = Path(tmp) / "syn.pdf"
            doc = fitz.open()
            for _ in range(3):
                doc.new_page()
            doc.save(str(pdf))
            doc.close()
            xml = ('<pdf><page number="1"></page>'
                   '<page number="2"></page></pdf>')
            self.assertEqual(EOP.unreadable_pages(xml, str(pdf)), [3])

    def test_run_f_raw_xml_has_no_gaps(self):
        # The real Run F extraction read every page: the gap detector
        # must not invent a bad page on real data.
        if not RUN_F_RAW_XML.is_file():
            self.skipTest("Run F raw.xml not fetched locally")
        xml = RUN_F_RAW_XML.read_text(encoding="utf-8")
        self.assertEqual(EOP.unreadable_pages(xml), [])


@unittest.skipUnless(UP is not None, "patched upstream checkout not found")
class StageValidateSiteTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root = self.base / "ws"
        (self.root / "out" / "SYN-100" / "media" / "src").mkdir(parents=True)
        from PIL import Image
        Image.new("RGB", (10, 10), color=(1, 2, 3)).save(
            self.root / "out" / "SYN-100" / "media" / "src" / "p-1.jpg",
            "JPEG")
        site = self.root / "out" / "SYN-100" / "SYN-100.site-format.v2.json"
        site.write_text(json.dumps(_doc([
            _question("SYN-100-q001", "First synthetic stem",
                      "/storage/SYN-100/media/p-1.jpg"),
            _question("SYN-100-q002", "Second synthetic stem"),
            _question("SYN-100-q003", "Third synthetic stem",
                      "/storage/SYN-100/media/p-3.jpg")])), encoding="utf-8")
        self.site = site
        self.old_env = {k: os.environ.get(k) for k in (
            "CERTPASSLY_DEDUPE_SKILL_ROOT", "CERTPASSLY_RECEIPT_SKILL_ROOT",
            "CERTPASSLY_ROOT")}
        os.environ["CERTPASSLY_DEDUPE_SKILL_ROOT"] = str(ROOT)
        os.environ["CERTPASSLY_RECEIPT_SKILL_ROOT"] = str(ROOT)
        import run_pipeline as rp_mod
        import paths as paths_mod
        self.rp = rp_mod
        self.paths = paths_mod
        self.old_root = paths_mod.root() if hasattr(paths_mod, "root") else None
        paths_mod.set_root(str(self.root))

    def tearDown(self):
        self.paths.set_root(self.old_root) if self.old_root else None
        for key, val in self.old_env.items():
            if val is None:
                os.environ.pop(key, None)
            else:
                os.environ[key] = val
        self.tmp.cleanup()

    def _stage(self):
        logf = open(self.base / "stage.log", "w", encoding="utf-8")
        try:
            self.rp.stage_validate_site(type("Opts", (), {})(), logf,
                                        "SYN-100")
        finally:
            logf.close()

    def test_missing_media_is_held_and_the_run_passes(self):
        self._stage()
        report = json.loads(
            (self.root / "out" / "SYN-100" / "validate-site.json")
            .read_text(encoding="utf-8"))
        self.assertTrue(report["pass"], report)
        self.assertEqual(report["failures"], [])
        self.assertEqual(report["questions"], 2)
        self.assertEqual(report["held"], [{
            "id": "SYN-100-q003", "reason": "held_source_image",
            "stage": "validate_site",
            "fix_hint": "Restore the exhibit image p-3.jpg in the run "
                        "media, then rebuild"}])
        self.assertTrue(
            (self.root / "out" / "SYN-100" / "validate-site-held.json")
            .is_file())
        kept = [q["question_key"] for q in
                json.loads(self.site.read_text(encoding="utf-8"))["questions"]]
        self.assertEqual(kept, ["SYN-100-q001", "SYN-100-q002"])

    def test_missing_held_file_fails_loudly(self):
        # A validator that exits 0 but writes no held-items file is a
        # script fault: the stage must fail loudly, never pass silently.
        orig = self.rp._run_check
        self.rp._run_check = lambda *a, **k: 0
        try:
            self._stage()
        finally:
            self.rp._run_check = orig
        report = json.loads(
            (self.root / "out" / "SYN-100" / "validate-site.json")
            .read_text(encoding="utf-8"))
        self.assertFalse(report["pass"], report)
        self.assertTrue(any("no held-items file" in f
                            for f in report["failures"]), report)


if __name__ == "__main__":
    unittest.main()
