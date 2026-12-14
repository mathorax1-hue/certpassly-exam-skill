"""Tests for ORDER-008 Phase B patch p030 (skill 0.2.52).

p030: an OCR retry that reads no words at all must not "recover" an item.
With no tesseract binary installed, ocr_lines_configured returns no lines
silently, ocr_image reports agree=True by default (two empty passes
agree), and any item whose only hold was "OCR passes disagree" then
exports on zero evidence. On the 0.2.51 tree before tesseract was
reinstalled, 4A0-AI1 q048 "recovered" this way and the test-domain
re-emit exported 76 instead of the honest 75. The guard lives in
_retry_read_empty and is used by both retry_item and retry_page_region;
when the re-read is empty the original OCR item is kept and the log
records still_held with a note, like the existing no_retry_image path.

All fixtures here are synthetic; no real exam text or images are used.
Skipped unless a patched upstream checkout is available
(CERTPASSLY_UPSTREAM or skill/vendor/certpassly-exam-pipeline).
"""
import os
import sys
import tempfile
import unittest
from pathlib import Path

import cv2
import numpy as np

ROOT = Path(__file__).resolve().parents[1]


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "ocr_retry.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "ocr_retry.py").is_file():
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


OCR_RETRY = _load("ocr_retry") if UP is not None else None


def _empty_rec(fname):
    # Exactly what ocr_image returns when no OCR engine output exists:
    # no words, no confidences, agree True by default.
    return {"file": fname, "role": "question-retry", "lines": [],
            "mean_confidence": None, "min_confidence": None,
            "word_count": 0, "notes": [], "words": [], "passes": {},
            "agree": True}


def _worded_rec(fname):
    return {"file": fname, "role": "question-retry",
            "lines": [{"text": "TEST fixture words", "x": 0.0, "y": 0.0,
                       "x1": 1.0, "y1": 1.0, "c": 96}],
            "mean_confidence": 96.0, "min_confidence": 92.0,
            "word_count": 3, "notes": [],
            "words": [{"text": "TEST", "conf": 96.0},
                      {"text": "fixture", "conf": 95.0},
                      {"text": "words", "conf": 92.0}],
            # cfg={} still requests the default primary pass. A real
            # worded ocr_image() result includes its individual read.
            "passes": {"primary": {"text": "TEST fixture words", "word_count": 3,
                                  "words": [{"text": "TEST", "conf": 96.0},
                                            {"text": "fixture", "conf": 95.0},
                                            {"text": "words", "conf": 92.0}]}},
            "agree": True}


@unittest.skipUnless(OCR_RETRY is not None, "no upstream checkout")
class RetryNoEmptyRecoveryTests(unittest.TestCase):
    def test_retry_read_empty(self):
        self.assertTrue(OCR_RETRY._retry_read_empty([]))
        self.assertTrue(OCR_RETRY._retry_read_empty(None))
        self.assertTrue(OCR_RETRY._retry_read_empty([_empty_rec("a.png")]))
        self.assertTrue(OCR_RETRY._retry_read_empty(
            [_empty_rec("a.png"), _empty_rec("b.png")]))
        self.assertFalse(OCR_RETRY._retry_read_empty([_worded_rec("a.png")]))
        self.assertFalse(OCR_RETRY._retry_read_empty(
            [_empty_rec("a.png"), _worded_rec("b.png")]))

    def _run_retry(self, fake_rec):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out_dir = Path(tmp.name)
        media = out_dir / "media" / "src"
        media.mkdir(parents=True)
        # A real image file so enhance_image (cv2) can run; the OCR
        # result itself is faked, so its content does not matter.
        cv2.imwrite(str(media / "p-1.png"),
                    np.full((20, 20, 3), 255, dtype=np.uint8))
        item = {"question_key": "q001", "question_images": ["p-1.png"]}
        ocr_item = {"question_key": "q001", "confidence": 65.5,
                    "min_confidence": 0.0, "agree": False,
                    "notes": ["OCR passes disagree"]}
        orig = OCR_RETRY.O.ocr_image
        OCR_RETRY.O.ocr_image = lambda d, n, c, r: (fake_rec(n), [])
        self.addCleanup(setattr, OCR_RETRY.O, "ocr_image", orig)
        return OCR_RETRY.retry_item(item, ocr_item, str(out_dir), None, {}), ocr_item

    def test_empty_read_keeps_original_and_stays_held(self):
        (new_ocr, log), ocr_item = self._run_retry(_empty_rec)
        self.assertIs(new_ocr, ocr_item)
        self.assertNotIn("retry_applied", new_ocr)
        self.assertEqual(log["outcome"], "still_held")
        self.assertIn("retry OCR read no words", log["notes"])
        self.assertEqual(log["after"]["words_read"], 0)

    def test_worded_read_adopts_new_ocr(self):
        (new_ocr, log), _ = self._run_retry(_worded_rec)
        self.assertTrue(new_ocr.get("retry_applied"))
        self.assertEqual(new_ocr["confidence"], 96.0)
        self.assertEqual(new_ocr["min_confidence"], 92.0)
        self.assertTrue(new_ocr["agree"])
        self.assertEqual(log["after"]["overall_confidence"], 96.0)
        self.assertTrue(log["after"]["agree"])


if __name__ == "__main__":
    unittest.main()
