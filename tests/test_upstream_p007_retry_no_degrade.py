"""Tests for upstream patch v1.3.1-p007-retry-no-degrade.

The OCR retry re-reads a held item with a sharper Tesseract pass.
When that re-read does not recover the item, the old code adopted
the retry's gate, hold, result and ocr_item, so the stored reason
and OCR values became the retry's worse ones (a Tesseract re-read
scoring 24-37) and the item's real hold reason was masked. The
patch keeps the original evaluation when the retry does not recover;
the retry attempt is still recorded in the retry log with its
after_reason. All fixtures here are synthetic; no real exam text
is used.

Skipped unless a patched upstream checkout is available (CERTPASSLY_UPSTREAM
or skill/vendor/certpassly-exam-pipeline).
"""
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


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
    os.environ["CERTPASSLY_SKILL_ROOT"] = str(UP)
    sys.path.insert(0, str(UP / "scripts"))
    import importlib.util
    spec = importlib.util.spec_from_file_location(
        name, UP / "scripts" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


BTE = None
OCR_RETRY = None
if UP is not None:
    # Load ocr_retry first: build_technical_export imports it, and
    # the test monkeypatches OCR_RETRY.retry_item, so both must
    # reference the same module object.
    OCR_RETRY = _load("ocr_retry")
    BTE = _load("build_technical_export")

EXAM = "TEST-P007"
WORDS = ["For", "each", "statement", "select", "Yes", "if", "true",
         "Otherwise", "select", "No", "First", "statement", "is",
         "true", "Second", "statement", "is", "false", "Third",
         "statement", "is", "true"]


def _split():
    return {"q001": {"question_key": "q001", "source_number": 1,
                     "stem": ("For each statement, select Yes if true. "
                              "Otherwise select No."),
                     "question_images": [], "answer_images": [],
                     "answer_raw": ""}}


def _visual():
    return {"q001": {"rows": [{"id": "r1", "text": "First statement is true."},
                              {"id": "r2", "text": "Second statement is false."},
                              {"id": "r3", "text": "Third statement is true."}],
                      "key_by_method": {}, "key": {},
                      "area": {"kind": "yes_no_grid"}}}


def _ocr(conf):
    words = [{"text": w, "conf": float(conf)} for w in WORDS]
    return {"tesseract": "5.5", "items": {"q001": {
        "images": [{"file": "p.jpg", "words": words,
                    "passes": {"p0": {"text": " ".join(
                        w["text"] for w in words)}}}],
        "confidence": float(conf), "min_confidence": float(conf),
        "agree": True}}}


@unittest.skipUnless(UP is not None, "needs a patched upstream checkout")
class RetryNoDegradeTests(unittest.TestCase):
    def test_failed_retry_keeps_original_reason_and_confidence(self):
        # The item is held on its real reason with ensemble OCR
        # confidence 92 (overall below 95, so the retry fires). The
        # retry re-read scores 30 (below the 40 minimum). The stored
        # fidelity reason and confidence must stay the original 92,
        # not the retry's 30, and the retry attempt must still be
        # recorded in the retry log.
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out" / EXAM
            (out / "extracted").mkdir(parents=True)
            (out / "extracted" / "split.json").write_text(
                json.dumps(_split()), encoding="utf-8")
            (out / "extracted" / "visual_draft.json").write_text(
                json.dumps(_visual()), encoding="utf-8")
            (out / "extracted" / "ocr.json").write_text(
                json.dumps(_ocr(92.0)), encoding="utf-8")
            calls = []

            def fake_retry(item, ocr_item, out_dir, pdf, cfg=None):
                calls.append(item.get("question_key"))
                return _ocr(30.0)["items"]["q001"], {
                    "item": item.get("question_key"),
                    "outcome": "still_held"}

            orig = OCR_RETRY.retry_item
            OCR_RETRY.retry_item = fake_retry
            try:
                rc = BTE.main(["--exam", EXAM, "--out-dir", str(out),
                               "--root", str(Path(tmp))])
            finally:
                OCR_RETRY.retry_item = orig
            self.assertEqual(rc, 0)
            self.assertEqual(calls, ["q001"])
            fid = json.loads(
                (out / "export" / "fidelity.json").read_text(
                    encoding="utf-8"))
            self.assertEqual(len(fid["items"]), 1)
            row = fid["items"][0]
            self.assertEqual(row["status"], "held")
            # The original overall confidence, not the retry's 30.
            self.assertEqual(row["ocr_overall_confidence"], 92.0, row)
            self.assertEqual(row["ocr_min_word_confidence"], 92.0, row)
            # The original reason, not the retry's "below 40" reason.
            self.assertIn("92.0 is below 95", row["reason"], row)
            self.assertNotIn("below the minimum 40.0", row["reason"], row)
            # The retry attempt is still recorded.
            retry_log = json.loads(
                (out / "export" / "ocr-retry.json").read_text(
                    encoding="utf-8"))
            self.assertEqual(retry_log["attempted"], 1)
            self.assertEqual(retry_log["still_held"], 2)
            self.assertIn("30.0", retry_log["items"][0]["after_reason"])


if __name__ == "__main__":
    unittest.main()
