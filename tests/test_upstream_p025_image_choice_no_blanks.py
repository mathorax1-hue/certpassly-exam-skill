"""Tests for upstream patch v1.3.1-p025-image-choice-excludes-blanks.

AB-730 q012: the staged owner correction supplies lettered options a-d
for a question whose visual has one drop-down blank. The lettered
options plus the "exhibit" stem marker plus the question image made
image_based_choice match, while the blank made inline_dropdown match,
so the type was "not unique" and the item held. p025 adds
visual_blanks_min 1 to image_based_choice's none list: a question with
a drop-down blank is never an image-based choice, whatever its options
look like. A genuine image-based choice has no blanks, so it still
matches. All fixtures are synthetic; no real exam text is used.

Skipped unless a patched upstream checkout is available
(CERTPASSLY_UPSTREAM or skill/vendor/certpassly-exam-pipeline).
"""
import importlib.util
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "qtypes.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "qtypes.py").is_file():
        return vend
    return None


def _load_qtypes():
    up = _upstream_dir()
    if up is None:
        return None
    os.environ["CERTPASSLY_SKILL_ROOT"] = str(up)
    sys.path.insert(0, str(up / "scripts"))
    spec = importlib.util.spec_from_file_location("qtypes", up / "scripts" / "qtypes.py")
    mod = importlib.util.module_from_spec(spec)
    sys.modules["qtypes"] = mod
    spec.loader.exec_module(mod)
    return mod, up


_LOADED = _load_qtypes()
QT, UP = _LOADED if _LOADED else (None, None)

# Synthetic stem in the q012 shape: an exhibit image and a drop-down.
STEM = ("HOTSPOT - You have a conversation as shown in the following "
        "exhibit. Use the drop-down menus to select the answer choice "
        "that completes the statement based on the information "
        "presented in the graphic. Document1.docx [answer choice]")


def _corrected_item():
    return {
        "question_key": "q012",
        "stem": STEM,
        "options": {
            "a": "is in a notebook.",
            "b": "has a sensitivity label applied.",
            "c": "is NOT a supported file type.",
            "d": "is NOT accessible outside of your organization.",
        },
        "answer_raw": "D",
        "question_images": ["p-13_1.png"],
    }


def _stored_item():
    # The stored item has no lettered options: the options live in the
    # drop-down blanks, not in options.
    return {
        "question_key": "q012",
        "stem": STEM,
        "options": {},
        "answer_raw": "",
        "question_images": ["p-13_1.png"],
    }


@unittest.skipUnless(QT is not None, "needs a patched upstream checkout")
class ImageChoiceExcludesBlanksTests(unittest.TestCase):
    def _ids(self, item, visual):
        rules = QT.load_rules(path=str(UP / "config" / "question_type_rules.json"))
        return [r["id"] for r in QT.matching_rules(item, visual, rules)]

    def test_corrected_dropdown_matches_only_inline_dropdown(self):
        # Lettered options + exhibit + image + one blank: before p025
        # this matched both image_based_choice and inline_dropdown.
        ids = self._ids(_corrected_item(), {"blanks": [{"id": "blank1"}]})
        self.assertEqual(ids, ["inline_dropdown"], ids)

    def test_genuine_image_choice_still_matches(self):
        # Same lettered options, exhibit and image, but no blanks: a
        # genuine image-based choice still matches, and nothing else.
        ids = self._ids(_corrected_item(), {})
        self.assertEqual(ids, ["image_based_choice"], ids)

    def test_stored_dropdown_matches_only_inline_dropdown(self):
        # No lettered options and one blank: inline_dropdown only, as
        # before the patch.
        ids = self._ids(_stored_item(), {"blanks": [{"id": "blank1"}]})
        self.assertEqual(ids, ["inline_dropdown"], ids)

    def test_multi_blank_dropdown_excluded_too(self):
        # Two blanks: image_based_choice is excluded the same way, and
        # multi_blank_dropdown is the only match.
        ids = self._ids(_corrected_item(),
                        {"blanks": [{"id": "blank1"}, {"id": "blank2"}]})
        self.assertEqual(ids, ["multi_blank_dropdown"], ids)


if __name__ == "__main__":
    unittest.main()
