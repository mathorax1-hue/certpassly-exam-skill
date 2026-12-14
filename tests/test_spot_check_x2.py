#!/usr/bin/env python3
"""Spot-check page renders and exported count (ORDER-021 X2).

Root cause, measured on Run G: the spot-check reproduced byte
identical from the stored files, with --split, --media-dir and
--strict all passed and the media dir holding all 9 crops, yet
20 of 20 items came back not_available and strict stayed silent.
The trace shows zero file lookups: no sampled item names an image
in split.json (0 of 20; only 9 of 110 questions name one), so the
W2 fix, which only covers split-named images, could never fire.
Text questions had no image source at all. The fix renders each
sampled page from the run source PDF into media/pages. A second
bug: exported_questions only skipped the "held" flag, while the
index marks held rows with export_status "held", so the count
read 109 instead of 107 and the held q022 was sampled.

All fixtures are synthetic; no real exam text.
"""
from __future__ import annotations

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import spot_check_sample as SC


def make_index(n: int, held: tuple[int, ...] = ()) -> dict:
    """Index rows in the real shape: export_status, no held flag."""
    rows = []
    for i in range(n):
        row = {"question_id": "SYN-100-q%03d" % i,
               "export_status": "held" if i in held else "exported"}
        rows.append(row)
    return {"questions": rows}


def make_split(n: int, pages: dict | None = None,
               images: dict | None = None) -> dict:
    split = {}
    for i in range(n):
        key = "q%03d" % i
        split[key] = {"question_key": key,
                      "pages": (pages or {}).get(i, [i + 1]),
                      "stem": "Synthetic stem %d" % i,
                      "options": {"a": "A", "b": "B"},
                      "answer_raw": "A",
                      "question_images": (images or {}).get(i, []),
                      "answer_images": []}
    return split


def make_pdf(path: Path, pages: int) -> Path:
    """A synthetic multi-page PDF, one distinct page per number."""
    import pymupdf
    doc = pymupdf.open()
    for n in range(1, pages + 1):
        page = doc.new_page(width=612, height=792)
        page.insert_text((72, 72), "Synthetic page %d" % n, fontsize=20)
    doc.save(str(path))
    return path


def make_media(folder: Path, names: list[str]) -> dict:
    """Write one small PNG per name; return {name: sha256}."""
    from PIL import Image
    folder.mkdir(parents=True, exist_ok=True)
    shas = {}
    for name in names:
        path = folder / name
        Image.new("RGB", (100, 50), color=(200, 200, 200)).save(path, "PNG")
        shas[name] = hashlib.sha256(path.read_bytes()).hexdigest()
    return shas


class ExportedCountTests(unittest.TestCase):
    """ORDER-021 X2: export_status held rows are not exported."""

    def test_exported_count_excludes_export_status_held(self):
        # 109 rows, 2 held: the Run G shape reads 107, not 109.
        index = make_index(109, held=(21, 76))
        self.assertEqual(len(SC.exported_questions(index)), 107)

    def test_held_rows_are_never_sampled(self):
        index = make_index(109, held=(21, 76))
        result = SC.sample(index, "SYN-100", "run-1")
        self.assertEqual(result["exported"], 107)
        ids = [i["id"] for i in result["items"]]
        self.assertNotIn("SYN-100-q021", ids)
        self.assertNotIn("SYN-100-q076", ids)

    def test_legacy_held_flag_still_excludes(self):
        index = {"questions": [{"id": "q001", "held": True},
                               {"id": "q002"},
                               {"id": "q003", "held": False}]}
        self.assertEqual(
            [q["id"] for q in SC.exported_questions(index)],
            ["q002", "q003"])

    def test_export_status_other_values_are_not_exported(self):
        index = {"questions": [{"id": "q001", "export_status": "held"},
                               {"id": "q002", "export_status": "exported"},
                               {"id": "q003", "export_status": "retired"}]}
        self.assertEqual(
            [q["id"] for q in SC.exported_questions(index)], ["q002"])


class PageRenderTests(unittest.TestCase):
    """ORDER-021 X2: text questions get their page rendered."""

    def test_sample_renders_each_page_from_pdf(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pdf = make_pdf(base / "exam.pdf", 50)
            media = base / "media" / "src"
            media.mkdir(parents=True)
            split = make_split(50)
            index = make_index(50)
            result = SC.sample(index, "SYN-100", "run-1", split=split,
                               media_dir=media, pdf=pdf,
                               pages_dir=base / "media" / "pages")
            self.assertEqual(result["sample_size"], 20)
            for item in result["items"]:
                num = int(item["id"].split("-q")[1])
                self.assertEqual(item["page"], num + 1)
                self.assertEqual(item["image_status"], "available")
                self.assertEqual(item["image_files"],
                                 ["pages/p-%d.png" % (num + 1)])
                render = base / "media" / "pages" / ("p-%d.png" % (num + 1))
                self.assertTrue(render.is_file())
                self.assertEqual(render.read_bytes()[:8],
                                 b"\x89PNG\r\n\x1a\n")
                self.assertEqual(
                    item["image_sha256"],
                    hashlib.sha256(render.read_bytes()).hexdigest())
                self.assertEqual(item["hold_reason"], "")

    def test_sample_renders_all_pages_of_a_two_page_item(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pdf = make_pdf(base / "exam.pdf", 50)
            media = base / "media" / "src"
            media.mkdir(parents=True)
            split = make_split(5, pages={0: [3, 4]})
            index = make_index(5)
            result = SC.sample(index, "SYN-100", "run-1", size=5,
                               split=split, media_dir=media, pdf=pdf,
                               pages_dir=base / "media" / "pages")
            first = [i for i in result["items"]
                     if i["id"] == "SYN-100-q000"][0]
            self.assertEqual(first["page"], 3)
            self.assertEqual(first["image_files"],
                             ["pages/p-3.png", "pages/p-4.png"])
            self.assertEqual(first["image_status"], "available")

    def test_render_reuses_an_existing_png(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pdf = make_pdf(base / "exam.pdf", 5)
            pages_dir = base / "media" / "pages"
            first_target, first_sha = SC.render_page(pdf, 2, pages_dir)
            mtime = first_target.stat().st_mtime_ns
            second_target, second_sha = SC.render_page(pdf, 2, pages_dir)
            self.assertEqual(first_target, second_target)
            self.assertEqual(first_sha, second_sha)
            self.assertEqual(second_target.stat().st_mtime_ns, mtime)

    def test_resolve_attaches_renders_without_touching_results(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pdf = make_pdf(base / "exam.pdf", 50)
            media = base / "media" / "src"
            media.mkdir(parents=True)
            split = make_split(50)
            check = SC.sample(make_index(50), "SYN-100", "run-1")
            filled = {"key_ok": True, "answer_area_ok": True,
                      "words_ok": True, "note": "checked against page"}
            check["items"][0]["result"] = dict(filled)
            resolved = SC.resolve(check, split, media_dir=media, pdf=pdf,
                                  pages_dir=base / "media" / "pages")
            self.assertEqual(resolved["items"][0]["result"], filled)
            self.assertEqual(resolved["items"][0]["image_status"],
                             "available")
            self.assertTrue(resolved["items"][0]["image_files"])
            self.assertEqual(check["items"][0].get("image_status"),
                             "not_available")

    def test_media_crop_still_wins_over_page_render(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pdf = make_pdf(base / "exam.pdf", 50)
            media = base / "media" / "src"
            shas = make_media(media, ["p-1_1.jpg"])
            split = make_split(50, images={0: ["p-1_1.jpg"]})
            index = make_index(50)
            result = SC.sample(index, "SYN-100", "run-1", size=50,
                               split=split, media_dir=media, pdf=pdf,
                               pages_dir=base / "media" / "pages")
            first = [i for i in result["items"]
                     if i["id"] == "SYN-100-q000"][0]
            self.assertEqual(first["image_files"], ["p-1_1.jpg"])
            self.assertEqual(first["image_sha256"], shas["p-1_1.jpg"])
            # The crop won, so no page render was made for q000.
            self.assertFalse(
                (base / "media" / "pages" / "p-1.png").exists())

    def test_sample_without_pdf_stays_not_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "media" / "src"
            media.mkdir(parents=True)
            split = make_split(50)
            result = SC.sample(make_index(50), "SYN-100", "run-1",
                               split=split, media_dir=media)
            for item in result["items"]:
                self.assertEqual(item["image_status"], "not_available")
                self.assertEqual(item["image_files"], [])


class PageRenderHoldTests(unittest.TestCase):
    """ORDER-021 X2: an unreadable page holds the item, never the run."""

    def test_out_of_range_page_holds_item_with_reason(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pdf = make_pdf(base / "exam.pdf", 5)
            media = base / "media" / "src"
            media.mkdir(parents=True)
            split = make_split(5, pages={0: [999]})
            result = SC.sample(make_index(5), "SYN-100", "run-1", size=5,
                               split=split, media_dir=media, pdf=pdf,
                               pages_dir=base / "media" / "pages")
            first = [i for i in result["items"]
                     if i["id"] == "SYN-100-q000"][0]
            self.assertEqual(first["image_status"], "held_source_image")
            self.assertEqual(first["image_files"], [])
            self.assertIn("held_source_image", first["hold_reason"])
            self.assertIn("999", first["hold_reason"])
            others = [i for i in result["items"]
                      if i["id"] != "SYN-100-q000"]
            self.assertTrue(all(i["image_status"] == "available"
                                for i in others))

    def test_strict_missing_pdf_raises_naming_item_and_path(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "media" / "src"
            media.mkdir(parents=True)
            split = make_split(5)
            with self.assertRaises(SC.StrictResolveError) as caught:
                SC.sample(make_index(5), "SYN-100", "run-1", size=5,
                          split=split, media_dir=media,
                          pdf=Path(tmp) / "no-such.pdf",
                          pages_dir=Path(tmp) / "pages", strict=True)
            message = str(caught.exception)
            self.assertIn("no-such.pdf", message)
            self.assertIn("q0", message)

    def test_nonstrict_missing_pdf_stays_not_available(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "media" / "src"
            media.mkdir(parents=True)
            split = make_split(5)
            result = SC.sample(make_index(5), "SYN-100", "run-1", size=5,
                               split=split, media_dir=media,
                               pdf=Path(tmp) / "no-such.pdf",
                               pages_dir=Path(tmp) / "pages")
            for item in result["items"]:
                self.assertEqual(item["image_status"], "not_available")

    def test_missing_pymupdf_is_a_loud_strict_failure(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            pdf = make_pdf(base / "exam.pdf", 5)
            media = base / "media" / "src"
            media.mkdir(parents=True)
            split = make_split(5)
            saved = dict(sys.modules)
            sys.modules["pymupdf"] = None
            sys.modules["fitz"] = None
            try:
                with self.assertRaises(ImportError):
                    SC.render_page(pdf, 1, base / "pages")
                with self.assertRaises(SC.StrictResolveError):
                    SC.sample(make_index(5), "SYN-100", "run-1", size=5,
                              split=split, media_dir=media, pdf=pdf,
                              pages_dir=base / "pages", strict=True)
                plain = SC.sample(make_index(5), "SYN-100", "run-1",
                                  size=5, split=split, media_dir=media,
                                  pdf=pdf, pages_dir=base / "pages")
                for item in plain["items"]:
                    self.assertEqual(item["image_status"], "not_available")
            finally:
                sys.modules.clear()
                sys.modules.update(saved)

    def test_score_counts_held_source_image(self):
        check = SC.sample(make_index(50), "SYN-100", "run-1")
        check["items"][0]["image_status"] = "held_source_image"
        check["items"][0]["hold_reason"] = "held_source_image: page 999"
        result = SC.score(check)
        self.assertEqual(result["held_source_image"], 1)
        self.assertEqual(result["unfilled"], 20)
        self.assertFalse(result["ready"])
        self.assertFalse(result["fully_checked"])


class SpotCheckX2RunnerLikeTests(unittest.TestCase):
    """ORDER-021 X2: the fixed script alone, in a runner-like tree.

    The script alone, copied into a temp dir with no vendor/ and no
    local cache, runs against a fake run dir (index + split +
    media/src + source PDF) and resolves every sampled page.
    """
    def _run_dir(self, base: Path, held: tuple[int, ...] = (),
                 bad_page: dict | None = None):
        script_dir = base / "bin"
        script_dir.mkdir(parents=True)
        shutil.copy2(Path(__file__).resolve().parents[1] / "scripts"
                     / "spot_check_sample.py",
                     script_dir / "spot_check_sample.py")
        run = base / "run"
        media = run / "media" / "src"
        media.mkdir(parents=True, exist_ok=True)
        split = make_split(109, pages=bad_page or {})
        (run / "extracted").mkdir(parents=True, exist_ok=True)
        (run / "extracted" / "split.json").write_text(
            json.dumps(split), encoding="utf-8")
        (run / "questions-index.json").write_text(
            json.dumps(make_index(109, held=held)), encoding="utf-8")
        pdf = make_pdf(base / "exam.pdf", 120)
        return script_dir / "spot_check_sample.py", run, media, pdf

    def test_runner_like_cli_renders_pages_and_counts_107(self):
        with tempfile.TemporaryDirectory() as tmp:
            script, run, media, pdf = self._run_dir(
                Path(tmp), held=(21, 76))
            out = Path(tmp) / "spot-check.json"
            result = subprocess.run(
                [sys.executable, str(script), "sample", "--exam", "SYN-100",
                 "--run-id", "run-1", "--index",
                 str(run / "questions-index.json"), "--split",
                 str(run / "extracted" / "split.json"), "--media-dir",
                 str(media), "--strict", "--pdf", str(pdf),
                 "--pages-dir", str(run / "media" / "pages"),
                 "--output", str(out)],
                capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stderr)
            check = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(check["exported"], 107)
            self.assertEqual(check["sample_size"], 20)
            ids = [i["id"] for i in check["items"]]
            self.assertNotIn("SYN-100-q021", ids)
            self.assertNotIn("SYN-100-q076", ids)
            for item in check["items"]:
                self.assertEqual(item["image_status"], "available")
                self.assertTrue(item["image_files"])
                self.assertTrue(item["image_files"][0].startswith("pages/"))
                self.assertNotEqual(item["page"], "")

    def test_runner_like_cli_strict_missing_pdf_exits_two(self):
        with tempfile.TemporaryDirectory() as tmp:
            script, run, media, pdf = self._run_dir(Path(tmp))
            out = Path(tmp) / "spot-check.json"
            result = subprocess.run(
                [sys.executable, str(script), "sample", "--exam", "SYN-100",
                 "--run-id", "run-1", "--index",
                 str(run / "questions-index.json"), "--split",
                 str(run / "extracted" / "split.json"), "--media-dir",
                 str(media), "--strict", "--pdf",
                 str(Path(tmp) / "no-such.pdf"),
                 "--pages-dir", str(run / "media" / "pages"),
                 "--output", str(out)],
                capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 2)
            self.assertIn("ERROR", result.stderr)
            self.assertIn("no-such.pdf", result.stderr)
            self.assertFalse(out.exists())

    def test_runner_like_cli_bad_page_holds_item_and_exits_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            script, run, media, pdf = self._run_dir(
                Path(tmp), bad_page={0: [999]})
            out = Path(tmp) / "spot-check.json"
            result = subprocess.run(
                [sys.executable, str(script), "sample", "--exam", "SYN-100",
                 "--run-id", "run-1", "--index",
                 str(run / "questions-index.json"), "--split",
                 str(run / "extracted" / "split.json"), "--media-dir",
                 str(media), "--strict", "--pdf", str(pdf),
                 "--pages-dir", str(run / "media" / "pages"),
                 "--size", "109", "--output", str(out)],
                capture_output=True, text=True, timeout=120)
            self.assertEqual(result.returncode, 0, result.stderr)
            check = json.loads(out.read_text(encoding="utf-8"))
            bad = [i for i in check["items"]
                   if i["id"] == "SYN-100-q000"]
            self.assertEqual(len(bad), 1)
            self.assertEqual(bad[0]["image_status"], "held_source_image")
            self.assertIn("999", bad[0]["hold_reason"])
            rest = [i for i in check["items"]
                    if i["id"] != "SYN-100-q000"]
            self.assertTrue(all(i["image_status"] == "available"
                                for i in rest))


sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "scripts"))
import run_three_phase as R3P


FAKE_PIPELINE_X2 = """import json
from pathlib import Path
argv = __import__("sys").argv[1:]
root = Path(argv[argv.index("--root") + 1])
exam = argv[argv.index("--exam") + 1]
out = root / "out" / exam
(out / "extracted").mkdir(parents=True, exist_ok=True)
split = {}
for i in range(25):
    key = "q%03d" % i
    split[key] = {"question_key": key, "source_number": i + 1,
                  "pages": [i + 1], "stem": "", "options": {},
                  "question_images": [], "answer_images": []}
(out / "extracted" / "split.json").write_text(json.dumps(split, indent=1), encoding="utf-8")
ocr = {"tesseract": "5.3.4", "items": {}}
(out / "extracted" / "ocr.json").write_text(json.dumps(ocr, indent=1), encoding="utf-8")
site = {"exam": {"vendor": "Test", "certification": exam,
        "exam_code": exam, "name": exam, "question_count": 1},
        "questions": [{"question_key": exam + "-q001", "version": 1,
        "type": "single_choice", "domain": "Unassigned",
        "learner": {"stem": [{"type": "paragraph",
        "content": [{"text": "What is the capital?"}]}],
        "choices": [[{"type": "paragraph", "content": [{"text": "North"}]}],
        [{"type": "paragraph", "content": [{"text": "South"}]}]]},
        "answer": {"answer_key": [0], "status": "owner_key"}}]}
(out / (exam + ".site-format.v2.json")).write_text(json.dumps(site, indent=2), encoding="utf-8")
(out / 'validate-site.json').write_text(json.dumps({
    'exam': exam, 'pass': True, 'questions': len(site['questions']),
    'failures': [], 'held': [], 'import_ready': None}), encoding='utf-8')
"""


class FindSourcePdfTests(unittest.TestCase):
    """ORDER-021 X2: run_three_phase finds the run source PDF."""

    def test_owner_files_copy_wins(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ws = base / "ws"
            owner = ws / "owner-files" / "SYN-100"
            owner.mkdir(parents=True)
            pdf = make_pdf(owner / "exam.pdf", 3)
            raw = base / "raw" / "exams" / "SYN-100" / "source"
            raw.mkdir(parents=True)
            other = make_pdf(raw / "other.pdf", 3)
            self.assertEqual(R3P._find_source_pdf(ws, "SYN-100", None), pdf)
            self.assertNotEqual(R3P._find_source_pdf(ws, "SYN-100", None),
                                other)

    def test_raw_source_dir_is_the_fallback(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ws = base / "ws"
            ws.mkdir(parents=True)
            raw = base / "raw" / "exams" / "SYN-100" / "source"
            raw.mkdir(parents=True)
            pdf = make_pdf(raw / "exam.pdf", 3)
            found = R3P._find_source_pdf(ws, "SYN-100",
                                         base / "raw" / "exams" / "SYN-100")
            self.assertEqual(found, pdf)

    def test_no_pdf_anywhere_returns_none(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            ws = base / "ws"
            ws.mkdir(parents=True)
            self.assertIsNone(R3P._find_source_pdf(ws, "SYN-100", None))
            self.assertIsNone(R3P._find_source_pdf(
                ws, "SYN-100", base / "raw" / "exams" / "SYN-100"))


class RunThreePhasePdfWiringTests(unittest.TestCase):
    """ORDER-021 X2: run_three_phase passes --pdf to the spot-check.

    The fake pipeline writes a split for 25 text questions; the
    test places a synthetic PDF in owner-files and checks the
    spot-check.json the run writes carries page renders.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.ws = self.base / "ws"
        self.ws.mkdir(parents=True)
        self.upstream = self.base / "upstream"
        (self.upstream / "scripts").mkdir(parents=True)
        (self.upstream / "scripts" / "run_pipeline.py").write_text(
            FAKE_PIPELINE_X2, encoding="utf-8")
        index = self.ws / "out" / "TEST-WIR" / "questions-index.json"
        index.parent.mkdir(parents=True, exist_ok=True)
        index.write_text(json.dumps({
            "questions": [{"id": "q%03d" % i, "page": 1}
                          for i in range(25)],
        }, indent=2), encoding="utf-8")
        owner = self.ws / "owner-files" / "TEST-WIR"
        owner.mkdir(parents=True)
        make_pdf(owner / "test.pdf", 30)

    def tearDown(self):
        self.tmp.cleanup()

    def test_spot_check_renders_pages_when_pdf_is_present(self):
        env = dict(os.environ)
        env.pop("CERTPASSLY_DEDUPE_SKILL_ROOT", None)
        result = subprocess.run(
            [sys.executable,
             str(Path(__file__).resolve().parents[1] / "scripts"
                 / "run_three_phase.py"),
             "--exam", "TEST-WIR", "--workspace", str(self.ws),
             "--upstream", str(self.upstream), "--run-id", "RUN9"],
            capture_output=True, text=True, env=env, timeout=300)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        spot = json.loads(
            (self.ws / "out" / "TEST-WIR" / "phase-reports"
             / "spot-check.json").read_text(encoding="utf-8"))
        self.assertEqual(spot["exported"], 25)
        self.assertEqual(spot["sample_size"], 20)
        for item in spot["items"]:
            self.assertEqual(item["image_status"], "available")
            self.assertTrue(item["image_files"])
            self.assertTrue(item["image_files"][0].startswith("pages/"))
            render = (self.ws / "out" / "TEST-WIR" / "media"
                      / item["image_files"][0])
            self.assertTrue(render.is_file())
            self.assertEqual(render.read_bytes()[:8],
                             b"\x89PNG\r\n\x1a\n")


if __name__ == "__main__":
    unittest.main()
