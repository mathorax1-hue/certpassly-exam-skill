"""Tests for scripts/build_review_pack.py (step 8b Phase 1).

Synthetic fixtures only; no real exam content, no network, no
paid AI. The fixtures cover each hold reason in the fixed
question table, the owner/research routing, and the image
copying (PNG, max 1600 px wide).
"""
import hashlib
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_review_pack as brp


def _make_image(path, width, height):
    from PIL import Image
    im = Image.new("RGB", (width, height), color=(200, 200, 200))
    im.save(path, "PNG")


def _split_item(qid, stem, options, answer_raw, pages, images):
    return {
        "question_key": qid,
        "pages": pages,
        "stem": stem,
        "options": options,
        "answer_raw": answer_raw,
        "question_images": images[:1],
        "answer_images": images[1:],
        "ocr_table": [["Answer Options", "Answer Area", ""]],
    }


def _fidelity_row(qid, reason, key_source="", coverage=None,
                  ocr_conf=None):
    return {
        "question_key": qid,
        "status": "held",
        "reason": reason,
        "key_source": key_source,
        "coverage_percent": coverage,
        "ocr_overall_confidence": ocr_conf,
    }


class QuestionTableTests(unittest.TestCase):
    def test_ocr_reason_gets_text_right(self):
        kind = brp.choose_question(
            ["OCR overall confidence 70.6 is below 95",
             "OCR passes disagree on: page.jpg"])
        self.assertEqual(kind, brp.QUESTION_TEXT_RIGHT)
        self.assertEqual(brp.QUESTION_TEXT[kind], "Is this text right?")

    def test_key_reason_gets_which_answer(self):
        kind = brp.choose_question(["answer key is not certain"])
        self.assertEqual(kind, brp.QUESTION_WHICH_ANSWER)
        self.assertEqual(brp.QUESTION_TEXT[kind],
                         "Which answer does the page mark?")

    def test_no_type_rule_gets_type_it(self):
        kind = brp.choose_question(["no type rule matched"])
        self.assertEqual(kind, brp.QUESTION_TYPE_IT)
        self.assertEqual(brp.QUESTION_TEXT[kind],
                         "Type the question, choices and answer")

    def test_nothing_built_gets_type_it(self):
        kind = brp.choose_question(["question was not built"])
        self.assertEqual(kind, brp.QUESTION_TYPE_IT)

    def test_file_name_reason_gets_file_name_right(self):
        kind = brp.choose_question(
            ["exhibit file name low confidence"])
        self.assertEqual(kind, brp.QUESTION_FILE_NAME_RIGHT)
        self.assertEqual(brp.QUESTION_TEXT[kind],
                         "Is this file name right?")

    def test_unknown_reason_falls_back_to_text_right(self):
        kind = brp.choose_question(["some other hold"])
        self.assertEqual(kind, brp.QUESTION_TEXT_RIGHT)


class RoutingTests(unittest.TestCase):
    def test_no_marked_answer_goes_to_research(self):
        item = {"answer_raw": ""}
        row = {"key_source": "n/a"}
        self.assertEqual(
            brp.route_queue(item, row, brp.QUESTION_TEXT_RIGHT),
            "research")

    def test_pixel_key_goes_to_owner(self):
        item = {"answer_raw": ""}
        row = {"key_source": "pixel:marker_box+image_diff"}
        self.assertEqual(
            brp.route_queue(item, row, brp.QUESTION_TEXT_RIGHT),
            "owner")

    def test_text_answer_goes_to_owner(self):
        item = {"answer_raw": "D"}
        row = {"key_source": "text"}
        self.assertEqual(
            brp.route_queue(item, row, brp.QUESTION_TEXT_RIGHT),
            "owner")

    def test_which_answer_question_goes_to_research(self):
        # The key is uncertain, so even with a marked answer the
        # item goes to research, not to the owner.
        item = {"answer_raw": ""}
        row = {"key_source": "pixel_disagree"}
        self.assertEqual(
            brp.route_queue(item, row, brp.QUESTION_WHICH_ANSWER),
            "research")

    def test_type_it_always_goes_to_owner(self):
        item = {"answer_raw": ""}
        row = {"key_source": "n/a"}
        self.assertEqual(
            brp.route_queue(item, row, brp.QUESTION_TYPE_IT),
            "owner")


class BuildPackTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.run_dir = self.root / "run"
        (self.run_dir / "extracted").mkdir(parents=True)
        (self.run_dir / "export").mkdir(parents=True)
        self.media = self.run_dir / "media" / "src"
        self.media.mkdir(parents=True)
        # Two test images: one wide (over 1600 px), one small.
        _make_image(self.media / "p-1_1.png", 2000, 400)
        _make_image(self.media / "p-2_1.png", 800, 300)
        self.split = {
            "q001": _split_item(
                "q001", "Which service stores keys?",
                {"a": "Vault", "b": "Notes"}, "A", [1],
                ["p-1_1.png", "p-2_1.png"]),
            "q002": _split_item(
                "q002", "", {}, "", [2], ["p-2_1.png"]),
            "q003": _split_item(
                "q003", "Pick the right word.",
                {"a": "hot", "b": "cool"}, "", [3],
                ["p-1_1.png"]),
        }
        with open(self.run_dir / "extracted" / "split.json", "w",
                  encoding="utf-8") as fh:
            json.dump(self.split, fh)
        self.fidelity = {"items": [
            _fidelity_row(
                "q001", "OCR overall confidence 70.6 is below 95",
                key_source="pixel:marker_box+image_diff",
                coverage=41.0, ocr_conf=70.6),
            _fidelity_row("q002", "no type rule matched",
                          key_source="n/a"),
            _fidelity_row("q003", "answer key is not certain",
                          key_source="pixel_disagree"),
            {"question_key": "q004", "status": "exported",
             "reason": "", "key_source": "text"},
        ]}
        with open(self.run_dir / "export" / "fidelity.json", "w",
                  encoding="utf-8") as fh:
            json.dump(self.fidelity, fh)
        self.out = self.root / "review" / "run1"

    def tearDown(self):
        self.tmp.cleanup()

    def test_builds_one_item_per_held_question(self):
        manifest = brp.build_pack(
            self.run_dir, "SYN-100", "run1", self.out)
        self.assertEqual(manifest["held"], 3)
        self.assertEqual(manifest["owner_queue"], 2)
        self.assertEqual(manifest["research_queue"], 1)
        items = sorted((self.out / "items").glob("*.json"))
        self.assertEqual([p.name for p in items],
                         ["q001.json", "q002.json", "q003.json"])
        self.assertTrue((self.out / "manifest.json").is_file())

    def test_item_fields_and_question_kinds(self):
        brp.build_pack(self.run_dir, "SYN-100", "run1", self.out)
        q001 = json.loads((self.out / "items" / "q001.json").read_text())
        self.assertEqual(q001["qid"], "q001")
        self.assertEqual(q001["exam"], "SYN-100")
        self.assertEqual(q001["queue"], "owner")
        self.assertEqual(q001["question_kind"], brp.QUESTION_TEXT_RIGHT)
        self.assertEqual(q001["stem"], "Which service stores keys?")
        self.assertEqual(q001["options"],
                         {"a": "Vault", "b": "Notes"})
        self.assertEqual(q001["marked_answer"], "A")
        self.assertEqual(q001["key_source"],
                         "pixel:marker_box+image_diff")
        self.assertEqual(q001["pages"], [1])
        q002 = json.loads((self.out / "items" / "q002.json").read_text())
        self.assertEqual(q002["question_kind"], brp.QUESTION_TYPE_IT)
        self.assertEqual(q002["queue"], "owner")
        self.assertIsNone(q002["marked_answer"])
        q003 = json.loads((self.out / "items" / "q003.json").read_text())
        self.assertEqual(q003["question_kind"],
                         brp.QUESTION_WHICH_ANSWER)
        self.assertEqual(q003["queue"], "research")

    def test_images_are_png_max_1600_wide(self):
        from PIL import Image
        brp.build_pack(self.run_dir, "SYN-100", "run1", self.out)
        q001 = json.loads((self.out / "items" / "q001.json").read_text())
        # q001 has two images; the first was 2000 px wide.
        self.assertEqual(len(q001["image_paths"]), 2)
        for rel in q001["image_paths"]:
            self.assertTrue(rel.endswith(".png"))
            with Image.open(self.out / rel) as im:
                self.assertLessEqual(im.size[0], 1600)
                self.assertEqual(im.format, "PNG")
        wide = Image.open(self.out / "images" / "q001-1.png")
        self.assertEqual(wide.size[0], 1600)

    def test_missing_image_is_skipped_not_fatal(self):
        self.split["q001"]["question_images"] = ["p-9_9.png"]
        with open(self.run_dir / "extracted" / "split.json", "w",
                  encoding="utf-8") as fh:
            json.dump(self.split, fh)
        manifest = brp.build_pack(
            self.run_dir, "SYN-100", "run1", self.out)
        self.assertEqual(manifest["held"], 3)
        q001 = json.loads((self.out / "items" / "q001.json").read_text())
        self.assertEqual(q001["image_paths"], ["images/q001-2.png"])

    def test_written_images_are_real_pngs(self):
        brp.build_pack(self.run_dir, "SYN-100", "run1", self.out)
        for rel in ["images/q001-1.png", "images/q001-2.png",
                    "images/q002-1.png", "images/q003-1.png"]:
            self.assertTrue(brp._is_real_png(self.out / rel),
                            rel + " is not a real PNG")

    def test_is_real_png_rejects_text(self):
        bad = self.root / "bad.png"
        bad.write_text("not a png", encoding="utf-8")
        self.assertFalse(brp._is_real_png(bad))
        brp.build_pack(self.run_dir, "SYN-100", "run1", self.out)
        q001 = json.loads((self.out / "items" / "q001.json").read_text())
        self.assertEqual(q001["ocr_best_guess"],
                         "Answer Options Answer Area")


class PrefixedKeyTests(unittest.TestCase):
    """Run E defect: the fidelity report keys questions with the
    exam prefix ("EXAM-q001") while the split keys them bare
    ("q001"). On 0.2.64 the builder looked the split up by the
    prefixed key, missed, and shipped items with empty stem and
    options and no marked answer. These tests fail on 0.2.64 and
    pass on 0.2.65.
    """

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.run_dir = self.root / "run"
        (self.run_dir / "extracted").mkdir(parents=True)
        (self.run_dir / "export").mkdir(parents=True)
        self.media = self.run_dir / "media" / "src"
        self.media.mkdir(parents=True)
        _make_image(self.media / "p-1_1.png", 800, 300)
        self.split = {
            "q001": _split_item(
                "q001", "Which service stores keys?",
                {"a": "Vault", "b": "Notes"}, "B", [1],
                ["p-1_1.png"]),
        }
        with open(self.run_dir / "extracted" / "split.json", "w",
                  encoding="utf-8") as fh:
            json.dump(self.split, fh)
        self.fidelity = {"items": [
            _fidelity_row("SYN-100-q001", "domain_unmapped",
                          key_source="text", coverage=100.0),
        ]}
        with open(self.run_dir / "export" / "fidelity.json", "w",
                  encoding="utf-8") as fh:
            json.dump(self.fidelity, fh)
        self.out = self.root / "review" / "run1"

    def tearDown(self):
        self.tmp.cleanup()

    def _item(self):
        brp.build_pack(self.run_dir, "SYN-100", "run1", self.out)
        return json.loads(
            (self.out / "items" / "SYN-100-q001.json").read_text())

    def test_prefixed_fidelity_key_matches_bare_split_key(self):
        item = self._item()
        self.assertEqual(item["qid"], "SYN-100-q001")
        self.assertEqual(item["stem"], "Which service stores keys?")
        self.assertEqual(item["options"], {"a": "Vault", "b": "Notes"})
        self.assertEqual(item["marked_answer"], "B")
        self.assertEqual(item["stored_key"], "B")
        self.assertEqual(item["pages"], [1])
        self.assertEqual(item["image_paths"], ["images/SYN-100-q001-1.png"])

    def test_held_item_without_overlay_lists_source_missing(self):
        # No overlay row and no receipts dir: the source URL and
        # quote are missing. The receipt fields are not listed,
        # because receipt grading was never asked for.
        item = self._item()
        self.assertIsNone(item["proposed_key"])
        self.assertIsNone(item["source_url"])
        self.assertIsNone(item["quote"])
        self.assertIsNone(item["receipt_id"])
        self.assertIsNone(item["receipt_sha256"])
        self.assertEqual(item["missing_fields"],
                         ["source_url", "quote"])

    def test_held_item_with_receipt_grading_lists_receipt_missing(self):
        # Receipt grading asked for (receipts dir and vendor) but
        # no overlay row and no receipt: the receipt fields are
        # listed as missing too.
        receipts = self.root / "receipts"
        receipts.mkdir()
        brp.build_pack(
            self.run_dir, "SYN-100", "run1", self.out,
            receipts_dir=str(receipts), vendor="vmware")
        item = json.loads(
            (self.out / "items" / "SYN-100-q001.json").read_text())
        self.assertEqual(item["missing_fields"],
                         ["source_url", "quote", "receipt_id",
                          "receipt_sha256"])

    def test_held_item_carries_proposed_key_and_source_with_receipt(self):
        # A researched-keys overlay row for the held item, plus a
        # verified saved receipt for its source URL and quote.
        quote = "The vault stores keys for every service."
        url = "https://docs.broadcom.com/doc/test-page"
        overlay = {"exam": "SYN-100", "keys": [{
            "question_key": "q001",
            "status": "researched, not owner-confirmed",
            "key": ["b"],
            "type": "single_choice",
            "confidence": "High",
            "sources": [{"url": url, "quote": quote}],
        }]}
        overlay_path = self.root / "researched-keys.json"
        overlay_path.write_text(json.dumps(overlay), encoding="utf-8")
        receipts = self.root / "receipts"
        receipts.mkdir()
        saved = receipts / "receipt-1.html"
        saved.write_text(
            "<html><body><p>%s</p></body></html>" % quote,
            encoding="utf-8")
        blob = saved.read_bytes()
        record = {
            "source_url": url,
            "saved_content_path": "receipt-1.html",
            "sha256": hashlib.sha256(blob).hexdigest(),
            "bytes": len(blob),
            "content_type": "text/html",
            "quote": quote,
            "captured_at": "2026-12-05T06:00:00+05:00",
            "capture_mode": "downloaded",
        }
        (receipts / "receipt-1.source.json").write_text(
            json.dumps(record), encoding="utf-8")
        brp.build_pack(
            self.run_dir, "SYN-100", "run1", self.out,
            researched_keys_path=str(overlay_path),
            receipts_dir=str(receipts), vendor="vmware")
        item = json.loads(
            (self.out / "items" / "SYN-100-q001.json").read_text())
        self.assertEqual(item["stem"], "Which service stores keys?")
        self.assertEqual(item["proposed_key"], ["b"])
        self.assertEqual(item["source_url"], url)
        self.assertEqual(item["quote"], quote)
        self.assertEqual(item["receipt_id"], "receipt-1")
        self.assertEqual(item["receipt_sha256"], record["sha256"])
        self.assertEqual(item["missing_fields"], [])

    def test_confirm_item_uses_bare_split_key(self):
        site = {"questions": [{
            "question_key": "SYN-100-q001",
            "type": "single_choice",
            "answer": {"answer_key": {"r1": "b"},
                       "status": "researched_unverified"},
        }]}
        with open(self.run_dir / "SYN-100.site-format.v2.json", "w",
                  encoding="utf-8") as fh:
            json.dump(site, fh)
        self.fidelity["items"] = [{
            "question_key": "SYN-100-q001",
            "status": "exported",
            "researched": True,
            "reason": "",
            "key_source": "text",
            "coverage_percent": 100.0,
        }]
        with open(self.run_dir / "export" / "fidelity.json", "w",
                  encoding="utf-8") as fh:
            json.dump(self.fidelity, fh)
        manifest = brp.build_pack(
            self.run_dir, "SYN-100", "run1", self.out)
        self.assertEqual(manifest["confirm_queue"], 1)
        item = json.loads(
            (self.out / "items" / "SYN-100-q001.json").read_text())
        self.assertEqual(item["queue"], "confirm")
        self.assertEqual(item["stem"], "Which service stores keys?")
        self.assertEqual(item["options"], {"a": "Vault", "b": "Notes"})
        self.assertEqual(item["researched_key"], ["b"])


class OutOfScopeTests(unittest.TestCase):
    """ORDER-020 W3: held_out_of_scope items go to research, never owner.

    The routing keys on the out-of-scope set from the reviewed
    mapping file, not on the stored reason string: a 0.2.65 run
    wrote domain_unmapped before the ruling, so the stale reason
    must not route the item to the owner queue.
    """

    def test_out_of_scope_item_goes_to_research_despite_marked_answer(self):
        row = {"question_key": "SYN-100-q001", "reason": "domain_unmapped",
               "key_source": "pixel:marker_box+image_diff"}
        item = {"answer_raw": "A"}
        self.assertEqual(
            brp.route_queue(item, row, brp.QUESTION_TEXT_RIGHT,
                            out_of_scope={"SYN-100-q001": "citation"}),
            "research")
        self.assertEqual(
            brp.route_queue(item, row, brp.QUESTION_TEXT_RIGHT),
            "owner")

    def test_build_pack_routes_out_of_scope_to_research_with_citation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = root / "run"
            (run_dir / "extracted").mkdir(parents=True)
            (run_dir / "export").mkdir(parents=True)
            split = {
                "q001": _split_item(
                    "q001", "Which service stores keys?",
                    {"a": "Vault", "b": "Notes"}, "A", [1], []),
                "q002": _split_item(
                    "q002", "Pick the right word.",
                    {"a": "hot", "b": "cool"}, "", [3], []),
            }
            (run_dir / "extracted" / "split.json").write_text(
                json.dumps(split), encoding="utf-8")
            fidelity = {"items": [
                _fidelity_row("SYN-100-q001", "domain_unmapped",
                              key_source="pixel:marker_box+image_diff"),
                _fidelity_row("SYN-100-q002", "answer key is not certain",
                              key_source="pixel_disagree"),
            ]}
            (run_dir / "export" / "fidelity.json").write_text(
                json.dumps(fidelity), encoding="utf-8")
            citation = ("task statement 2.2 is excluded by the current "
                        "guide")
            mapping = root / "mapping.json"
            mapping.write_text(json.dumps([
                {"question_key": "SYN-100-q001",
                 "status": "held_out_of_scope", "citation": citation},
            ]), encoding="utf-8")
            out = root / "review" / "run1"
            manifest = brp.build_pack(
                run_dir, "SYN-100", "run1", out,
                mapping_path=str(mapping))
            self.assertEqual(manifest["held"], 2)
            self.assertEqual(manifest["owner_queue"], 0)
            self.assertEqual(manifest["research_queue"], 2)
            q001 = json.loads(
                (out / "items" / "SYN-100-q001.json").read_text())
            self.assertEqual(q001["queue"], "research")
            self.assertTrue(q001["held_out_of_scope"])
            self.assertEqual(q001["citation"], citation)
            self.assertEqual(q001["hold_reasons"],
                             ["held_out_of_scope; " + citation])
            self.assertEqual(q001["stem"], "Which service stores keys?")
            q002 = json.loads(
                (out / "items" / "SYN-100-q002.json").read_text())
            self.assertEqual(q002["queue"], "research")
            self.assertNotIn("held_out_of_scope", q002)

    def test_staged_confirm_item_is_copied_verbatim(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = root / "run"
            (run_dir / "extracted").mkdir(parents=True)
            (run_dir / "export").mkdir(parents=True)
            (run_dir / "extracted" / "split.json").write_text(
                "{}", encoding="utf-8")
            (run_dir / "export" / "fidelity.json").write_text(
                json.dumps({"items": []}), encoding="utf-8")
            staged = {
                "qid": "SYN-100-q008",
                "exam": "SYN-100",
                "run": "run1",
                "queue": "confirm",
                "question_kind": "confirm_reviewed_read_alt",
                "question": "Does this alt text describe the exhibit?",
                "stem": "A synthetic stem.",
                "options": {"a": "First", "b": "Second"},
                "stored_key": "C",
                "image_paths": ["exams/SYN-100/runs/run1/media/src/p-4_1.jpg"],
                "corrected_by": "musi_review",
                "owner_checked": False,
            }
            staged_path = root / "q008-confirm.json"
            staged_path.write_text(json.dumps(staged), encoding="utf-8")
            out = root / "review" / "run1"
            manifest = brp.build_pack(
                run_dir, "SYN-100", "run1", out,
                confirm_item_paths=[str(staged_path)])
            self.assertEqual(manifest["held"], 0)
            self.assertEqual(manifest["confirm_queue"], 1)
            self.assertEqual(manifest["items"],
                             [{"qid": "SYN-100-q008", "queue": "confirm",
                               "question_kind": "confirm_reviewed_read_alt"}])
            copied = json.loads(
                (out / "items" / "SYN-100-q008.json").read_text())
            self.assertEqual(copied, staged)

    def test_staged_confirm_item_with_wrong_queue_is_skipped(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            run_dir = root / "run"
            (run_dir / "extracted").mkdir(parents=True)
            (run_dir / "export").mkdir(parents=True)
            (run_dir / "extracted" / "split.json").write_text(
                "{}", encoding="utf-8")
            (run_dir / "export" / "fidelity.json").write_text(
                json.dumps({"items": []}), encoding="utf-8")
            staged = {"qid": "SYN-100-q008", "queue": "owner"}
            staged_path = root / "q008.json"
            staged_path.write_text(json.dumps(staged), encoding="utf-8")
            out = root / "review" / "run1"
            manifest = brp.build_pack(
                run_dir, "SYN-100", "run1", out,
                confirm_item_paths=[str(staged_path)])
            self.assertEqual(manifest["confirm_queue"], 0)
            self.assertFalse((out / "items" / "SYN-100-q008.json").exists())


if __name__ == "__main__":
    unittest.main()
