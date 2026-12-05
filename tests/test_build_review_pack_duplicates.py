"""Tests for the ORDER-021 X6 duplicate pack item.

Synthetic fixtures only; no real exam content, no network, no
paid AI. A held duplicate has no fidelity row, so the pack
builder never saw it: the held list came from fidelity rows
only, and the dedupe record (extracted/dedupe-held.json) was
never read. These tests fail on the pristine tree (no duplicate
item, no duplicate_queue count) and pass on the fixed tree.
"""
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import build_review_pack as brp
import render_review_page as rrp


def _split_item(qid, stem, options, answer_raw, pages):
    return {
        "question_key": qid,
        "pages": pages,
        "stem": stem,
        "options": options,
        "answer_raw": answer_raw,
        "question_images": [],
        "answer_images": [],
        "ocr_table": [],
    }


def _fidelity_row(qid, reason, key_source="text"):
    return {
        "question_key": qid,
        "status": "held",
        "reason": reason,
        "key_source": key_source,
        "coverage_percent": 100.0,
        "ocr_overall_confidence": None,
    }


class DuplicatePackTests(unittest.TestCase):
    """ORDER-021 X6: a held duplicate with no fidelity row gets
    a pack item (duplicate_of, no owner action, stays held)."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)
        self.run_dir = self.root / "run"
        (self.run_dir / "extracted").mkdir(parents=True)
        (self.run_dir / "export").mkdir(parents=True)
        (self.run_dir / "media" / "src").mkdir(parents=True)
        self.split = {
            "q001": _split_item(
                "q001", "Which service stores keys?",
                {"a": "Vault", "b": "Notes"}, "A", [1]),
            "q002": _split_item(
                "q002", "Pick the right word.",
                {"a": "hot", "b": "cool"}, "B", [3]),
        }
        (self.run_dir / "extracted" / "split.json").write_text(
            json.dumps(self.split), encoding="utf-8")
        self.fidelity = {"items": [
            _fidelity_row("SYN-100-q001", "domain_unmapped",
                          key_source="text"),
            _fidelity_row("SYN-100-q002", "answer key is not certain",
                          key_source="pixel_disagree"),
        ]}
        (self.run_dir / "export" / "fidelity.json").write_text(
            json.dumps(self.fidelity), encoding="utf-8")
        # q001 is out of scope under the current guide, so it
        # routes to research even with a marked answer, like the
        # real q022/q077. q002 has an uncertain key, so it routes
        # to research too. Owner queue stays 0 in this fixture.
        self.mapping = self.root / "mapping.json"
        self.mapping.write_text(json.dumps([
            {"question_key": "SYN-100-q001",
             "status": "held_out_of_scope",
             "citation": "task statement 2.2 is excluded by the "
                         "current guide"},
        ]), encoding="utf-8")
        # The duplicate record: bare keys, as the runner writes it.
        # q003 duplicates q001 and has no fidelity row.
        self.dedupe = {"held": [
            {"question_key": "q003", "duplicate_of": "q001",
             "kind": "exact_text"},
        ]}
        (self.run_dir / "extracted" / "dedupe-held.json").write_text(
            json.dumps(self.dedupe), encoding="utf-8")
        self.out = self.root / "review" / "run1"

    def tearDown(self):
        self.tmp.cleanup()

    def _build(self, **kwargs):
        kwargs.setdefault("mapping_path", str(self.mapping))
        return brp.build_pack(
            self.run_dir, "SYN-100", "run1", self.out, **kwargs)

    def _item(self, qid):
        return json.loads(
            (self.out / "items" / (qid + ".json")).read_text())

    def test_duplicate_without_fidelity_row_gets_pack_item(self):
        manifest = self._build()
        self.assertEqual(manifest["held"], 3)
        self.assertEqual(manifest["duplicate_queue"], 1)
        self.assertEqual(manifest["owner_queue"], 0)
        self.assertEqual(manifest["research_queue"], 2)
        self.assertEqual(manifest["confirm_queue"], 0)
        self.assertIn({"qid": "SYN-100-q003", "queue": "duplicate",
                       "question_kind": "duplicate_of"},
                      manifest["items"])
        item = self._item("SYN-100-q003")
        self.assertEqual(item["qid"], "SYN-100-q003")
        self.assertEqual(item["queue"], "duplicate")
        self.assertEqual(item["question_kind"], "duplicate_of")
        self.assertEqual(item["hold_reasons"], ["duplicate_of q001"])
        self.assertEqual(item["duplicate_of"], "SYN-100-q001")
        self.assertEqual(item["duplicate_kind"], "exact_text")
        self.assertFalse(item["has_fidelity_row"])
        self.assertFalse(item["needs_owner_action"])
        self.assertIn("SYN-100-q001", item["question"])
        self.assertIn("No action needed", item["question"])

    def test_duplicate_item_claims_no_key_stem_or_options(self):
        # The item is a visibility marker for the dedupe hold, not
        # a reviewable question: it must not present a key, a stem
        # or options it does not have, and it must say plainly
        # that no fidelity row exists for it.
        self._build()
        item = self._item("SYN-100-q003")
        self.assertEqual(item["stem"], "")
        self.assertEqual(item["options"], {})
        self.assertIsNone(item["marked_answer"])
        self.assertIsNone(item["stored_key"])
        self.assertIsNone(item["proposed_key"])
        self.assertIsNone(item["key_source"])
        self.assertEqual(item["pages"], [])
        self.assertEqual(item["image_paths"], [])
        self.assertIsNone(item["source_url"])
        self.assertIsNone(item["quote"])

    def test_other_pack_items_are_unchanged(self):
        manifest = self._build()
        self.assertEqual(manifest["held"], 3)
        self.assertEqual(manifest["owner_queue"], 0)
        self.assertEqual(manifest["research_queue"], 2)
        q001 = self._item("SYN-100-q001")
        self.assertEqual(q001["queue"], "research")
        self.assertEqual(q001["question_kind"], "text_right")
        self.assertEqual(q001["stem"], "Which service stores keys?")
        self.assertEqual(q001["marked_answer"], "A")
        q002 = self._item("SYN-100-q002")
        self.assertEqual(q002["queue"], "research")
        self.assertEqual(q002["question_kind"], "which_answer")
        self.assertNotIn("duplicate_of", q002)
        self.assertNotIn("duplicate_queue", q002)

    def test_duplicate_with_a_fidelity_row_is_not_doubled(self):
        # A duplicate that already has a held fidelity row keeps
        # its ordinary held item; no second item is built for it.
        self.fidelity["items"].append(
            _fidelity_row("SYN-100-q003", "answer key is not certain",
                          key_source="pixel_disagree"))
        (self.run_dir / "export" / "fidelity.json").write_text(
            json.dumps(self.fidelity), encoding="utf-8")
        manifest = self._build()
        self.assertEqual(manifest["held"], 3)
        self.assertEqual(manifest["duplicate_queue"], 0)
        items = sorted(p.name for p in (self.out / "items").glob("*.json"))
        self.assertEqual(items, ["SYN-100-q001.json",
                                 "SYN-100-q002.json",
                                 "SYN-100-q003.json"])
        item = self._item("SYN-100-q003")
        self.assertEqual(item["question_kind"], "which_answer")
        self.assertNotIn("duplicate_of", item)

    def test_duplicate_of_an_exported_question_is_skipped(self):
        # The dedupe record names a question the run exported:
        # it is not held, so no pack item is built for it.
        self.fidelity["items"].append({
            "question_key": "SYN-100-q003", "status": "exported",
            "reason": "", "key_source": "text",
        })
        (self.run_dir / "export" / "fidelity.json").write_text(
            json.dumps(self.fidelity), encoding="utf-8")
        manifest = self._build()
        self.assertEqual(manifest["held"], 2)
        self.assertEqual(manifest["duplicate_queue"], 0)
        self.assertFalse((self.out / "items" / "SYN-100-q003.json")
                         .exists())

    def test_missing_dedupe_file_builds_pack_unchanged(self):
        (self.run_dir / "extracted" / "dedupe-held.json").unlink()
        manifest = self._build()
        self.assertEqual(manifest["held"], 2)
        self.assertEqual(manifest["owner_queue"], 0)
        self.assertEqual(manifest["research_queue"], 2)
        self.assertEqual(manifest["duplicate_queue"], 0)
        self.assertFalse((self.out / "items" / "SYN-100-q003.json")
                         .exists())

    def test_malformed_dedupe_rows_are_skipped_not_fatal(self):
        bad = {"held": [
            {"question_key": "q003"},
            {"duplicate_of": "q001", "kind": "exact_text"},
            "q003",
            {"question_key": "q004", "duplicate_of": "q002",
             "kind": "exact_text"},
            {"question_key": "", "duplicate_of": "q001",
             "kind": "exact_text"},
        ]}
        (self.run_dir / "extracted" / "dedupe-held.json").write_text(
            json.dumps(bad), encoding="utf-8")
        manifest = self._build()
        self.assertEqual(manifest["held"], 3)
        self.assertEqual(manifest["duplicate_queue"], 1)
        item = self._item("SYN-100-q004")
        self.assertEqual(item["duplicate_of"], "SYN-100-q002")
        self.assertFalse((self.out / "items" / "SYN-100-q003.json")
                         .exists())

    def test_dedupe_loader_reads_bare_and_prefixed_keys(self):
        rows = brp._load_dedupe_held(
            self.run_dir / "extracted" / "dedupe-held.json", "SYN-100")
        self.assertEqual(rows, {"q003": {"duplicate_of": "SYN-100-q001",
                                         "kind": "exact_text"}})
        prefixed = {"held": [
            {"question_key": "SYN-100-q005", "duplicate_of": "q002",
             "kind": "exact_text"},
        ]}
        path = self.root / "dedupe-prefixed.json"
        path.write_text(json.dumps(prefixed), encoding="utf-8")
        rows = brp._load_dedupe_held(path, "SYN-100")
        self.assertEqual(rows, {"q005": {"duplicate_of": "SYN-100-q002",
                                         "kind": "exact_text"}})

    def test_dedupe_loader_returns_empty_for_missing_file(self):
        rows = brp._load_dedupe_held(self.root / "no-such.json",
                                     "SYN-100")
        self.assertEqual(rows, {})

    def test_rendered_page_shows_duplicate_with_no_answer_controls(self):
        self._build()
        out_path = self.out / "index.html"
        count, _groups = rrp.render_page(self.out, out_path)
        self.assertEqual(count, 3)
        html = out_path.read_text(encoding="utf-8")
        self.assertIn("SYN-100-q003", html)
        self.assertIn("No action needed", html)
        self.assertIn("SYN-100-q001", html)
        self.assertNotIn('name="ans-SYN-100-q003"', html)


if __name__ == "__main__":
    unittest.main()
