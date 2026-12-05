"""Regression test for ORDER-018 U4 (patch p055, ORDER-019 V2): a
verified reviewed read may supply alt text for an exhibit image the
stored OCR read as zero words.

Exam approved the rule with conditions (ORDER-019): the read sha256
must match the stored read; the alt text describes what the exhibit
shows and never names or hints at the answer; the item stays marked
corrected_by musi_review, never owner_checked; q008 also goes into
the review pack as a confirm item for the owner. This file enforces
each condition: only a source musi_review read counts, the alt text
is the read body verbatim (email omitted) with no added words, and
the used-read record carries corrected_by musi_review.

Run D (public run 47506969870) held q008, an image_based_choice
question whose exhibit image has no OCR words at all (the stored OCR
item is empty), so the builder could not write alt text and p051 held
it with "held_source_image; image_based_choice requires learner.media
but no exhibit image has alt text" (ORDER-020 W0, p057: the reason
head is the machine-readable source code). A reviewed read of that
image exists on raw-exam main at docs/musi/reads/2V0-21.23/p-4_1.txt,
source musi_review, with the image sha256, but no pipeline loader
reads it: alt_for reads OCR words only.

The fix adds the loader. When the stored OCR has no words for an
image, alt text comes from the committed reviewed read of that same
image, but only when the read names this question and its recorded
sha256 matches the crop bytes under <out>/media/src, so no caption is
invented and no unverified words reach the export. The read words
also join the fidelity coverage source (through the existing
_extra_source field), because the gate counts export words against
PDF plus OCR words: without that step the reviewed alt text would
itself be held as extra words. OCR words still win whenever the OCR
read has any.

All fixtures are synthetic; no real exam text, key or image is used.
"""
from __future__ import annotations

import hashlib
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor" / "certpassly-exam-pipeline"
sys.path.insert(0, str(VENDOR / "scripts"))

import build_technical_export as bte
import fidelity


READ_TEXT = """source: musi_review
question_key: TEST-P055-q001
image: p-9_9.jpg
image_sha256: PLACEHOLDER
kind: exhibit_alarm_actions

Alarm actions section, headed THEN. Visible text and controls:

- Trigger the alarm and [select severity dropdown]
- Send email notifications [toggle ON]
"""

READ_BODY = ("Alarm actions section, headed THEN. Visible text and "
             "controls: - Trigger the alarm and [select severity "
             "dropdown] - Send email notifications [toggle ON]")


def _image_item(key, images):
    return {
        "question_key": key,
        "stem": "Refer to the exhibit. Which option is correct?",
        "options": {"a": "First option", "b": "Second option",
                    "c": "Third option", "d": "Fourth option"},
        "answer_raw": "C",
        "question_images": images,
        "source_text": ("Refer to the exhibit. Which option is correct?\n"
                        "A. First option\nB. Second option\n"
                        "C. Third option\nD. Fourth option"),
    }


class ParseReviewedReadTests(unittest.TestCase):
    def test_valid_read_parses(self):
        rec = bte.parse_reviewed_read(READ_TEXT.replace("PLACEHOLDER", "abc"))
        self.assertIsNotNone(rec)
        self.assertEqual(rec["source"], "musi_review")
        self.assertEqual(rec["question_key"], "TEST-P055-q001")
        self.assertEqual(rec["image"], "p-9_9.jpg")
        self.assertEqual(rec["image_sha256"], "abc")
        self.assertEqual(rec["text"], READ_BODY)

    def test_missing_sha256_is_not_a_read(self):
        text = READ_TEXT.replace("image_sha256: PLACEHOLDER\n", "")
        self.assertIsNone(bte.parse_reviewed_read(text))

    def test_missing_body_is_not_a_read(self):
        text = READ_TEXT.split("\n\n")[0] + "\n"
        self.assertIsNone(bte.parse_reviewed_read(text))

    def test_empty_text_is_not_a_read(self):
        self.assertIsNone(bte.parse_reviewed_read(""))
        self.assertIsNone(bte.parse_reviewed_read(None))

    def test_non_musi_review_source_is_not_a_read(self):
        # ORDER-019 V2 approval condition: only a reviewer read
        # counts. A read marked owner_checked is an owner answer, not
        # reviewer evidence, and must never supply alt text here.
        text = READ_TEXT.replace("source: musi_review",
                                 "source: owner_checked")
        self.assertIsNone(bte.parse_reviewed_read(
            text.replace("PLACEHOLDER", "abc")))
        text = READ_TEXT.replace("source: musi_review", "source: owner")
        self.assertIsNone(bte.parse_reviewed_read(
            text.replace("PLACEHOLDER", "abc")))


class LoadReviewedReadsTests(unittest.TestCase):
    def test_loads_reads_dir_keyed_by_image(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            reads = Path(tmp) / "docs" / "musi" / "reads" / "TEST-P055"
            reads.mkdir(parents=True)
            (reads / "p-9_9.jpg.txt").write_text(
                READ_TEXT.replace("PLACEHOLDER", "abc"), encoding="utf-8")
            (reads / "junk.txt").write_text("not a read\n", encoding="utf-8")
            out = bte.load_reviewed_reads(tmp, "TEST-P055")
        self.assertEqual(set(out), {"p-9_9.jpg"})
        self.assertEqual(out["p-9_9.jpg"]["question_key"], "TEST-P055-q001")

    def test_missing_reads_dir_is_empty(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(bte.load_reviewed_reads(tmp, "TEST-P055"), {})


class ReviewedReadForTests(unittest.TestCase):
    def _setup(self, tmp):
        crop_dir = Path(tmp) / "media" / "src"
        crop_dir.mkdir(parents=True)
        crop = crop_dir / "p-9_9.jpg"
        crop.write_bytes(b"fake crop bytes")
        digest = hashlib.sha256(b"fake crop bytes").hexdigest()
        reads = {"p-9_9.jpg": bte.parse_reviewed_read(
            READ_TEXT.replace("PLACEHOLDER", digest))}
        return tmp, reads, digest

    def test_matching_sha_returns_record(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            _, reads, digest = self._setup(tmp)
            rec = bte.reviewed_read_for(reads, "p-9_9.jpg", "TEST-P055-q001", tmp)
            self.assertIsNotNone(rec)
            self.assertEqual(rec["image_sha256"], digest)

    def test_wrong_sha_returns_none(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            _, reads, _ = self._setup(tmp)
            reads["p-9_9.jpg"] = dict(reads["p-9_9.jpg"], image_sha256="0" * 64)
            self.assertIsNone(
                bte.reviewed_read_for(reads, "p-9_9.jpg", "TEST-P055-q001", tmp))

    def test_missing_crop_returns_none(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            reads = {"p-9_9.jpg": bte.parse_reviewed_read(
                READ_TEXT.replace("PLACEHOLDER", "abc"))}
            self.assertIsNone(
                bte.reviewed_read_for(reads, "p-9_9.jpg", "TEST-P055-q001", tmp))

    def test_wrong_question_returns_none(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            _, reads, _ = self._setup(tmp)
            self.assertIsNone(
                bte.reviewed_read_for(reads, "p-9_9.jpg", "TEST-P055-q999", tmp))

    def test_short_split_key_matches_scoped_key(self):
        # Committed reads name the question by its split key (q001);
        # built items carry the exam scoped key (TEST-P055-q001).
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            _, reads, _ = self._setup(tmp)
            reads["p-9_9.jpg"] = dict(
                reads["p-9_9.jpg"], question_key="q001")
            self.assertIsNotNone(
                bte.reviewed_read_for(reads, "p-9_9.jpg", "TEST-P055-q001", tmp))

    def test_wrong_image_returns_none(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            _, reads, _ = self._setup(tmp)
            self.assertIsNone(
                bte.reviewed_read_for(reads, "p-9_8.jpg", "TEST-P055-q001", tmp))


class AltForTests(unittest.TestCase):
    def _reads(self, tmp):
        crop_dir = Path(tmp) / "media" / "src"
        crop_dir.mkdir(parents=True)
        (crop_dir / "p-9_9.jpg").write_bytes(b"fake crop bytes")
        digest = hashlib.sha256(b"fake crop bytes").hexdigest()
        return {"p-9_9.jpg": bte.parse_reviewed_read(
            READ_TEXT.replace("PLACEHOLDER", digest))}

    def test_ocr_words_win_over_read(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            reads = self._reads(tmp)
            item = _image_item("TEST-P055-q001", ["p-9_9.jpg"])
            ocr = {"images": [{"file": "p-9_9.jpg",
                               "words": [{"text": "ocr"}, {"text": "words"}]}]}
            self.assertEqual(
                bte.alt_for(item, ocr, "p-9_9.jpg", reviewed=reads, out_dir=tmp),
                "ocr words")

    def test_empty_ocr_falls_back_to_verified_read(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            reads = self._reads(tmp)
            item = _image_item("TEST-P055-q001", ["p-9_9.jpg"])
            self.assertEqual(
                bte.alt_for(item, {}, "p-9_9.jpg", reviewed=reads, out_dir=tmp),
                READ_BODY)

    def test_empty_ocr_without_read_is_none(self):
        item = _image_item("TEST-P055-q001", ["p-9_9.jpg"])
        self.assertIsNone(bte.alt_for(item, {}, "p-9_9.jpg"))

    def test_alt_is_verbatim_read_body_no_added_words(self):
        # ORDER-019 V2 approval condition: the alt text describes
        # what the exhibit shows and never names or hints at the
        # answer. The builder adds no words of its own: the alt is
        # the read body verbatim, so no answer hint can enter here.
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            reads = self._reads(tmp)
            item = _image_item("TEST-P055-q001", ["p-9_9.jpg"])
            alt = bte.alt_for(item, {}, "p-9_9.jpg", reviewed=reads, out_dir=tmp)
            self.assertEqual(alt, READ_BODY)
            read_words = set(READ_BODY.lower().split())
            alt_words = set((alt or "").lower().split())
            self.assertEqual(alt_words - read_words, set())

    def test_alt_never_names_the_answer_option(self):
        # The fixture item answers C, "Third option". The alt text
        # must not contain the correct option text or the answer
        # letter as a standalone word.
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            reads = self._reads(tmp)
            item = _image_item("TEST-P055-q001", ["p-9_9.jpg"])
            alt = bte.alt_for(item, {}, "p-9_9.jpg", reviewed=reads, out_dir=tmp)
            self.assertIsNotNone(alt)
            self.assertNotIn("Third option", alt)
            self.assertNotIn(" third option", alt.lower())
            self.assertNotIn(" c ", " " + alt.lower() + " ")

    def test_empty_ocr_with_unverified_read_is_none(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            reads = {"p-9_9.jpg": bte.parse_reviewed_read(
                READ_TEXT.replace("PLACEHOLDER", "0" * 64))}
            item = _image_item("TEST-P055-q001", ["p-9_9.jpg"])
            self.assertIsNone(
                bte.alt_for(item, {}, "p-9_9.jpg", reviewed=reads, out_dir=tmp))

    def test_email_address_is_omitted_from_alt(self):
        # The site output rules never carry an email address, and the
        # fidelity denylist would drop the whole alt line from the
        # coverage source if one were present. The full transcription
        # stays in the read file; only the alt omits the address.
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            crop_dir = Path(tmp) / "media" / "src"
            crop_dir.mkdir(parents=True)
            (crop_dir / "p-9_9.jpg").write_bytes(b"fake crop bytes")
            digest = hashlib.sha256(b"fake crop bytes").hexdigest()
            text = READ_TEXT.replace("PLACEHOLDER", digest)
            text = text.replace("- Send email notifications [toggle ON]",
                                "- Email to * : admin@example.com\n- Send email notifications [toggle ON]")
            reads = {"p-9_9.jpg": bte.parse_reviewed_read(text)}
            item = _image_item("TEST-P055-q001", ["p-9_9.jpg"])
            alt = bte.alt_for(item, {}, "p-9_9.jpg", reviewed=reads, out_dir=tmp)
            self.assertIsNotNone(alt)
            self.assertNotIn("admin@example.com", alt)
            self.assertIn("Email to * :", alt)


class MediaListTests(unittest.TestCase):
    def test_read_builds_media_entry(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            crop_dir = Path(tmp) / "media" / "src"
            crop_dir.mkdir(parents=True)
            (crop_dir / "p-9_9.jpg").write_bytes(b"fake crop bytes")
            digest = hashlib.sha256(b"fake crop bytes").hexdigest()
            reads = {"p-9_9.jpg": bte.parse_reviewed_read(
                READ_TEXT.replace("PLACEHOLDER", digest))}
            item = _image_item("TEST-P055-q001", ["p-9_9.jpg"])
            out = bte.media_list(item, "TEST-P055", {}, reviewed=reads, out_dir=tmp)
            self.assertEqual(out, [{"url": "/storage/TEST-P055/media/p-9_9.jpg",
                                    "alt": READ_BODY}])

    def test_no_read_means_no_media_entry(self):
        item = _image_item("TEST-P055-q001", ["p-9_9.jpg"])
        self.assertEqual(bte.media_list(item, "TEST-P055", {}), [])


class ExportOneTests(unittest.TestCase):
    def test_export_one_exports_image_item_with_verified_read(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            crop_dir = Path(tmp) / "media" / "src"
            crop_dir.mkdir(parents=True)
            (crop_dir / "p-9_9.jpg").write_bytes(b"fake crop bytes")
            digest = hashlib.sha256(b"fake crop bytes").hexdigest()
            reads = {"p-9_9.jpg": bte.parse_reviewed_read(
                READ_TEXT.replace("PLACEHOLDER", digest))}
            item = _image_item("TEST-P055-q001", ["p-9_9.jpg"])
            q, hold, result, gate = bte.export_one(
                item, None, {}, "TEST-P055", "Some Domain", 0.9,
                fid_cfg=None, reviewed=reads, out_dir=tmp)
            self.assertIsNone(hold)
            self.assertEqual(
                q["learner"]["media"],
                [{"url": "/storage/TEST-P055/media/p-9_9.jpg", "alt": READ_BODY}])
            # ORDER-019 V2 approval condition: the recovery stays
            # marked corrected_by musi_review, never owner_checked.
            self.assertEqual(
                item.get("_reviewed_alt_used"),
                [{"image": "p-9_9.jpg", "image_sha256": digest,
                  "corrected_by": "musi_review"}])
            self.assertNotIn("owner_checked", str(item))
            self.assertNotIn("owner_checked", str(q))

    def test_export_marks_read_as_musi_review_not_owner(self):
        # The used-read record carries corrected_by musi_review and
        # no owner_checked marker anywhere on the item or question.
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            crop_dir = Path(tmp) / "media" / "src"
            crop_dir.mkdir(parents=True)
            (crop_dir / "p-9_9.jpg").write_bytes(b"fake crop bytes")
            digest = hashlib.sha256(b"fake crop bytes").hexdigest()
            reads = {"p-9_9.jpg": bte.parse_reviewed_read(
                READ_TEXT.replace("PLACEHOLDER", digest))}
            item = _image_item("TEST-P055-q001", ["p-9_9.jpg"])
            q, hold, result, gate = bte.export_one(
                item, None, {}, "TEST-P055", "Some Domain", 0.9,
                fid_cfg=None, reviewed=reads, out_dir=tmp)
            self.assertIsNone(hold)
            used = item.get("_reviewed_alt_used") or []
            self.assertEqual(len(used), 1)
            self.assertEqual(used[0].get("corrected_by"), "musi_review")
            self.assertNotIn("owner_checked", used[0])
            self.assertEqual(
                (q.get("answer") or {}).get("status"), "owner_key")

    def test_export_one_without_read_is_held_by_p051(self):
        # Needs p051 (ORDER-017): with no read and no OCR words the
        # media hold still applies. On pristine upstream without p051
        # this test fails with hold None instead of the media reason.
        item = _image_item("TEST-P055-q002", ["p-9_9.jpg"])
        q, hold, result, gate = bte.export_one(
            item, None, {}, "TEST-P055", "Some Domain", 0.9, fid_cfg=None)
        self.assertIsNotNone(q)
        self.assertIsNotNone(hold)
        self.assertEqual(
            hold["reason"],
            "held_source_image; image_based_choice requires learner.media "
            "but no exhibit image has alt text")
        self.assertNotIn("media", q["learner"])


class FidelitySourceTests(unittest.TestCase):
    def test_reviewed_alt_words_are_not_extra_words(self):
        item = _image_item("TEST-P055-q001", ["p-9_9.jpg"])
        q = {"question_key": "TEST-P055-q001", "type": "image_based_choice",
             "learner": {"stem": [{"text": "Refer to the exhibit."}],
                         "choices": [{"text": "First option"}],
                         "media": [{"url": "/storage/TEST-P055/media/p-9_9.jpg",
                                    "alt": READ_BODY}]},
             "answer": {"answer_key": [2]}}
        cfg = {"forbid_extra_words": True, "require_100_percent_coverage": True}
        before = fidelity.coverage_report(
            fidelity.token_set(fidelity.source_pdf_text(item, cfg), cfg),
            fidelity.token_set(fidelity.export_text(q), cfg))
        self.assertTrue(before["extra_words"])
        item["_extra_source"] = READ_BODY
        after = fidelity.coverage_report(
            fidelity.token_set(fidelity.source_pdf_text(item, cfg), cfg),
            fidelity.token_set(fidelity.export_text(q), cfg))
        self.assertEqual(after["extra_words"], [])

    def test_apply_marks_source_once_only(self):
        import tempfile
        with tempfile.TemporaryDirectory() as tmp:
            crop_dir = Path(tmp) / "media" / "src"
            crop_dir.mkdir(parents=True)
            (crop_dir / "p-9_9.jpg").write_bytes(b"fake crop bytes")
            digest = hashlib.sha256(b"fake crop bytes").hexdigest()
            reads = {"p-9_9.jpg": bte.parse_reviewed_read(
                READ_TEXT.replace("PLACEHOLDER", digest))}
            item = _image_item("TEST-P055-q001", ["p-9_9.jpg"])
            q = {"question_key": "TEST-P055-q001", "type": "image_based_choice",
                 "learner": {"media": [{"url": "/storage/TEST-P055/media/p-9_9.jpg",
                                        "alt": READ_BODY}]}}
            bte._apply_reviewed_alt_source(item, q, reads, tmp)
            bte._apply_reviewed_alt_source(item, q, reads, tmp)
            self.assertEqual(item["_extra_source"], READ_BODY)
            self.assertEqual(
                item["_reviewed_alt_used"],
                [{"image": "p-9_9.jpg", "image_sha256": digest,
                  "corrected_by": "musi_review"}])


if __name__ == "__main__":
    unittest.main()
