"""Tests for ORDER-029 item 7 (skill 0.2.80, vendor patch p068).

A schema-compatible answer_count_mismatch stays a private flagged draft.
A multiple_select key with fewer than two selections is held before
site validation. The original key remains evidence, not an approved
answer. Any second fidelity reason still holds the item.

All fixtures are synthetic (Acme Cloud / ACM-100). No real exam
text, keys or images are used. Skipped unless the patched upstream
checkout is available at skill/vendor/certpassly-exam-pipeline.
"""
import importlib.util
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT / "vendor" / "certpassly-exam-pipeline"
VENDOR_SCRIPTS = UPSTREAM / "scripts"


def _load(name, path):
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


if (VENDOR_SCRIPTS / "qtypes.py").is_file():
    sys.path.insert(0, str(VENDOR_SCRIPTS))
    sys.path.insert(0, str(ROOT / "scripts"))
    _old_skill_root = os.environ.get("CERTPASSLY_SKILL_ROOT")
    os.environ["CERTPASSLY_SKILL_ROOT"] = str(UPSTREAM)
    import qtypes
    import fidelity
    import build_technical_export as bte
    _HAVE_VENDOR = True
else:
    _HAVE_VENDOR = False


STEM = "Choose two Acme Cloud services that store backups."
OPTIONS = {"a": "Vault", "b": "Archive", "c": "Ledger", "d": "Beacon"}
SOURCE = (STEM + "\nA. Vault\nB. Archive\nC. Ledger\nD. Beacon")

STEM_THREE = STEM.replace("Choose two", "Choose three", 1)
SOURCE_THREE = SOURCE.replace(STEM, STEM_THREE, 1)


def _item(key, stem, options, answer_raw, source_text):
    return {"question_key": key, "stem": stem,
            "options": dict(options), "answer_raw": answer_raw,
            "question_images": [], "answer_images": [],
            "source_text": source_text}


@unittest.skipUnless(_HAVE_VENDOR, "patched upstream checkout is missing")
class OnlyAnswerCountMismatchTests(unittest.TestCase):
    """The helper is exactly the mismatch and nothing else."""

    def _gate(self, reason, rule_id):
        return {"ok": False, "reason": reason, "rule_id": rule_id}

    def test_schema_compatible_pure_mismatch_is_only(self):
        gate = self._gate(
            "answer_count_mismatch: stem asks for 3 choices "
            "but the key has 2", "answer_count_mismatch")
        self.assertTrue(bte._only_answer_count_mismatch(
            gate, {}, {"held": False},
            {"type": "multiple_select", "answer": {"answer_key": [0, 1]}}))

    def test_no_waiver_for_below_minimum_key(self):
        for key in ([], [1]):
            with self.subTest(entries=len(key)):
                gate = self._gate(
                    f"answer_count_mismatch: stem asks for 2 choices but the key has {len(key)}",
                    "answer_count_mismatch")
                self.assertFalse(bte._only_answer_count_mismatch(
                    gate, {}, {"held": False},
                    {"type": "multiple_select", "answer": {"answer_key": key}}))

    def test_mixed_reasons_are_not_only(self):
        gate = self._gate(
            "answer_count_mismatch: stem asks for 2 choices "
            "but the key has 1; key must be a single index",
            "answer_count_mismatch")
        self.assertFalse(bte._only_answer_count_mismatch(
            gate, {}, {"held": False}, {"type": "multiple_select"}))

    def test_other_rule_id_is_not_only(self):
        gate = self._gate("OCR overall confidence 91.9 is below 95",
                          None)
        self.assertFalse(bte._only_answer_count_mismatch(
            gate, {}, {"held": False}, {"type": "multiple_select"}))

    def test_unbuilt_question_is_not_only(self):
        gate = self._gate(
            "answer_count_mismatch: stem asks for 2 choices "
            "but the key has 1", "answer_count_mismatch")
        self.assertFalse(bte._only_answer_count_mismatch(
            gate, {}, {"held": False}, None))

    def test_structure_hold_is_not_only(self):
        gate = self._gate(
            "answer_count_mismatch: stem asks for 2 choices "
            "but the key has 1", "answer_count_mismatch")
        self.assertFalse(bte._only_answer_count_mismatch(
            gate, {"_structure_hold": "drag and drop pairs unreadable"},
            {"held": False}, {"type": "multiple_select"}))

    def test_classifier_hold_is_not_only(self):
        gate = self._gate(
            "answer_count_mismatch: stem asks for 2 choices "
            "but the key has 1", "answer_count_mismatch")
        self.assertFalse(bte._only_answer_count_mismatch(
            gate, {}, {"held": True, "reason": "no type rule matched"},
            {"type": "multiple_select"}))

    def test_empty_reason_is_not_only(self):
        gate = self._gate("", "answer_count_mismatch")
        self.assertFalse(bte._only_answer_count_mismatch(
            gate, {}, {"held": False}, {"type": "multiple_select"}))


@unittest.skipUnless(_HAVE_VENDOR, "patched upstream checkout is missing")
class ExportMismatchTests(unittest.TestCase):
    """A pure mismatch exports flagged; a second reason holds it."""

    def setUp(self):
        qtypes._RULES = None
        qtypes._MARKER_RX = None
        self.cfg = fidelity.load_fidelity_config(str(UPSTREAM))

    def tearDown(self):
        qtypes._RULES = None
        qtypes._MARKER_RX = None

    def test_schema_compatible_mismatch_exports_with_pdf_key_and_flag(self):
        item = _item("q201", STEM_THREE, OPTIONS, "B, C", SOURCE_THREE)
        result = qtypes.classify_detailed(item, {})
        self.assertEqual(result["type"], "multiple_select")
        self.assertFalse(result["held"])
        q, hold, _result, gate = bte.export_one(
            item, {}, None, "ACM-100", "Acme Cloud Basics", None,
            fid_cfg=self.cfg)
        self.assertIsNone(hold)
        self.assertIsNotNone(q)
        self.assertEqual(q["type"], "multiple_select")
        self.assertEqual(q["answer"]["answer_key"], [1, 2])
        self.assertEqual(q["answer"]["status"], "owner_key")
        self.assertIsNotNone(gate)
        self.assertEqual(gate.get("flags"), ["answer_count_mismatch"])
        self.assertIn("answer_count_mismatch",
                      gate.get("reason") or "")

    def test_below_minimum_keys_hold_before_site_validation(self):
        for raw, key in (("", []), ("B", [1])):
            with self.subTest(entries=len(key)):
                item = _item("q204", STEM, OPTIONS, raw, SOURCE)
                q, hold, _result, gate = bte.export_one(
                    item, {}, None, "ACM-100", "Acme Cloud Basics", None,
                    fid_cfg=self.cfg)
                self.assertIsNotNone(hold)
                self.assertEqual(hold.get("rule_id"), "answer_count_mismatch")
                self.assertIn("answer_count_mismatch", hold.get("reason") or "")
                self.assertEqual(q["answer"]["answer_key"], key)
                self.assertFalse((gate or {}).get("flags"))

    def test_matching_count_exports_without_a_flag(self):
        item = _item("q202", STEM, OPTIONS, "B, C", SOURCE)
        q, hold, _result, gate = bte.export_one(
            item, {}, None, "ACM-100", "Acme Cloud Basics", None,
            fid_cfg=self.cfg)
        self.assertIsNone(hold)
        self.assertIsNotNone(q)
        self.assertEqual(q["answer"]["answer_key"], [1, 2])
        self.assertFalse((gate or {}).get("flags"))

    def test_mismatch_plus_missing_word_stays_held(self):
        # The source text drops one option word, so coverage
        # fails too: two reasons, not only the mismatch.
        short_source = (STEM_THREE + "\nA. Vault\nB. Archive\nC. Ledger")
        item = _item("q203", STEM_THREE, OPTIONS, "B, C", short_source)
        q, hold, _result, gate = bte.export_one(
            item, {}, None, "ACM-100", "Acme Cloud Basics", None,
            fid_cfg=self.cfg)
        self.assertIsNotNone(hold)
        self.assertIn("answer_count_mismatch",
                      hold.get("reason") or "")
        self.assertRegex(hold.get("reason") or "", r"(?:extra|missing) words")


if __name__ == "__main__":
    unittest.main()
