"""Tests for ORDER-029 item 12 (skill 0.2.80, vendor patch p071).

AIGP batch 3 run 47685915398: 179 exported, 43 held, and 40 of the
holds are "Case Study block without a Question: line". That is a parser
fault, not source material. The AIGP case studies have no "Question:"
line; their shape is "CASE STUDY - Please use the following to answer
the next question: <case narrative> <question sentence>", where the
question is the final sentence of the stem. The old parser required a
"Question:" line, so every such block was held.

The fix: when no "Question:" line exists, split the block at the last
sentence boundary, so the final sentence becomes the question and
everything before it is the case text. The existing "Question:"-line
path is unchanged. A block whose final sentence does not look like a
question is still held, never guessed.

All fixtures are synthetic (Acme Cloud / ACM-100). No real exam text,
keys or images are used. Skipped unless the patched upstream checkout
is available at skill/vendor/certpassly-exam-pipeline.
"""
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT / "vendor" / "certpassly-exam-pipeline"
VENDOR_SCRIPTS = UPSTREAM / "scripts"


def _load(name, path):
    import importlib.util
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


if (VENDOR_SCRIPTS / "text_structures.py").is_file():
    sys.path.insert(0, str(VENDOR_SCRIPTS))
    sys.path.insert(0, str(ROOT / "scripts"))
    _old_skill_root = os.environ.get("CERTPASSLY_SKILL_ROOT")
    os.environ["CERTPASSLY_SKILL_ROOT"] = str(UPSTREAM)
    TS = _load("text_structures", VENDOR_SCRIPTS / "text_structures.py")
    import build_technical_export as bte
    _HAVE_VENDOR = True
else:
    _HAVE_VENDOR = False


OPTIONS = {"a": "Vault", "b": "Archive", "c": "Locker", "d": "Safe"}

TITLE_LINE = ("CASE STUDY - Please use the following to answer the next "
              "question: Acme Cloud is a small local flower delivery company.")

CASE_LINES = [
    "It operates a few stores and has a limited IT budget.",
    "To reduce the time spent on customer service, which is a major "
    "drain on employee time, the company plans to implement a simple chatbot.",
    "The chatbot will answer common questions about delivery times and order status.",
]

CASE_TEXT = " ".join(CASE_LINES)

QUESTION_ENDS_WITH_MARK = (
    "Which of the following deployment options is the simplest, quickest "
    "and most cost effective option for this company?")
QUESTION_ENDS_WITH_COLON = (
    "The best approach to enable a customer who wants information on the "
    "chatbot's answers is to provide:")
QUESTION_WITH_CHOOSE_TAIL = (
    "Which of the following actions would require a change to the "
    "company's privacy policy? (Choose three.)")


def _with_options(source):
    """source_text carries the lettered option lines after the stem,
    as the PDF text layer gives them, so the case block must stop at
    the first option line."""
    return source + "\n" + "\n".join(
        "%s. %s" % (k.upper(), v) for k, v in sorted(OPTIONS.items()))


def _member(key, question, mid_line=False):
    """One AIGP-shape member of the shared Acme Cloud case.

    mid_line puts the question on the same line as the last narrative
    sentence, so the split must find the sentence boundary inside a
    line, not only between lines.
    """
    if mid_line:
        body = "\n".join(CASE_LINES[:-1] + [CASE_LINES[-1] + " " + question])
    else:
        body = "\n".join(CASE_LINES + [question])
    source = TITLE_LINE + "\n" + body
    return {"question_key": key, "stem": source, "options": dict(OPTIONS),
            "answer_raw": "A", "source_number": int(key[-1]),
            "source_text": _with_options(source)}


def _question_line_member(key):
    """The old shape: a "Question:" line after the case text."""
    source = ("Case Study: Acme Cloud Backup\n"
              "Acme Cloud stores customer backups in Vault.\n"
              "The backups are encrypted at rest.\n"
              "Question: Which of the following backup locations meets "
              "the retention rule?")
    return {"question_key": key, "stem": source, "options": dict(OPTIONS),
            "answer_raw": "A", "source_number": 1,
            "source_text": _with_options(source)}


def _statement_final_member(key):
    """No Question: line and the final sentence is a plain statement,
    so there is no identifiable question and the item must be held."""
    source = (TITLE_LINE + "\n"
              "It operates a few stores and has a limited IT budget.\n"
              "The company stores its backups in Vault.")
    return {"question_key": key, "stem": source, "options": dict(OPTIONS),
            "answer_raw": "A", "source_number": 1,
            "source_text": _with_options(source)}


def _single_sentence_member(key):
    """No Question: line and only one sentence in the block, so there
    is no case text and no question to split off."""
    source = TITLE_LINE
    return {"question_key": key, "stem": source, "options": dict(OPTIONS),
            "answer_raw": "A", "source_number": 1,
            "source_text": _with_options(source)}


@unittest.skipUnless(_HAVE_VENDOR, "patched upstream checkout is missing")
class CaseStudyNoQuestionLineTests(unittest.TestCase):
    def test_shared_case_members_group_without_question_line(self):
        split = {"q1": _member("q1", QUESTION_ENDS_WITH_MARK),
                 "q2": _member("q2", QUESTION_ENDS_WITH_COLON),
                 "q3": _member("q3", QUESTION_WITH_CHOOSE_TAIL,
                               mid_line=True)}
        notes = TS.attach_case_studies(split)
        self.assertEqual(notes, [])
        cases = [split[k].get("_case_study") for k in split]
        self.assertTrue(all(c is cases[0] for c in cases))
        case = split["q1"]["_case_study"]
        self.assertEqual(case["text"], CASE_TEXT)
        for k in split:
            self.assertNotIn("_case_conflict", split[k])
            self.assertTrue(split[k]["_case_own_text"])

    def test_final_sentence_becomes_the_question(self):
        split = {"q1": _member("q1", QUESTION_ENDS_WITH_MARK),
                 "q2": _member("q2", QUESTION_ENDS_WITH_COLON),
                 "q3": _member("q3", QUESTION_WITH_CHOOSE_TAIL,
                               mid_line=True)}
        TS.attach_case_studies(split)
        for key, want in (("q1", QUESTION_ENDS_WITH_MARK),
                          ("q2", QUESTION_ENDS_WITH_COLON),
                          ("q3", QUESTION_WITH_CHOOSE_TAIL)):
            st, why = TS.parse_case_member(split[key])
            self.assertIsNone(why, key)
            self.assertEqual(st["type"], "case_study")
            self.assertEqual(st["question"], want)
            self.assertEqual(st["case"]["text"], CASE_TEXT)

    def test_with_structure_reads_no_question_line_case(self):
        split = {"q1": _member("q1", QUESTION_ENDS_WITH_MARK)}
        TS.attach_case_studies(split)
        item = bte.with_structure(split["q1"])
        self.assertNotIn("_structure_hold", item)
        self.assertEqual(item["_structure"]["type"], "case_study")
        self.assertEqual(item["_structure"]["question"],
                         QUESTION_ENDS_WITH_MARK)

    def test_question_line_shape_still_parses(self):
        split = {"q1": _question_line_member("q1")}
        notes = TS.attach_case_studies(split)
        self.assertEqual(notes, [])
        self.assertNotIn("_case_conflict", split["q1"])
        st, why = TS.parse_case_member(split["q1"])
        self.assertIsNone(why)
        self.assertEqual(st["type"], "case_study")
        self.assertEqual(
            st["question"],
            "Which of the following backup locations meets the retention rule?")
        self.assertEqual(
            st["case"]["text"],
            "Acme Cloud stores customer backups in Vault. "
            "The backups are encrypted at rest.")
        self.assertEqual(st["case"]["title"], "Acme Cloud Backup")

    def test_differing_repeat_text_is_still_a_conflict(self):
        first = _member("q1", QUESTION_ENDS_WITH_MARK)
        second = _member("q2", QUESTION_ENDS_WITH_COLON)
        second["source_text"] = _with_options(
            TITLE_LINE + "\n"
            "It operates a few stores and has a large IT budget.\n"
            "To reduce the time spent on customer service, which is a major "
            "drain on employee time, the company plans to implement a simple chatbot.\n"
            "The chatbot will answer common questions about delivery times and order status.\n"
            + QUESTION_ENDS_WITH_COLON)
        second["stem"] = second["source_text"]
        split = {"q1": first, "q2": second}
        notes = TS.attach_case_studies(split)
        self.assertEqual(len(notes), 1)
        self.assertEqual(notes[0]["question_key"], "q2")
        self.assertIn("differs from the copy", split["q2"]["_case_conflict"])
        self.assertNotIn("_case_study", split["q2"])
        self.assertIn("_case_study", split["q1"])

    def test_statement_final_block_is_held_not_guessed(self):
        split = {"q1": _statement_final_member("q1")}
        notes = TS.attach_case_studies(split)
        self.assertEqual(len(notes), 1)
        self.assertIn("no identifiable question sentence",
                      split["q1"]["_case_conflict"])
        item = bte.with_structure(split["q1"])
        self.assertIn("case study: ", item.get("_structure_hold") or "")

    def test_single_sentence_block_is_held(self):
        split = {"q1": _single_sentence_member("q1")}
        notes = TS.attach_case_studies(split)
        self.assertEqual(len(notes), 1)
        self.assertIn("no case text", split["q1"]["_case_conflict"])
        self.assertNotIn("_case_study", split["q1"])

    def test_parse_case_member_holds_statement_final_block(self):
        item = _statement_final_member("q1")
        item["_case_study"] = {"title": "Acme Cloud", "text": CASE_TEXT,
                               "from": "q1"}
        st, why = TS.parse_case_member(item)
        self.assertIsNone(st)
        self.assertIn("no identifiable question sentence", why)


if __name__ == "__main__":
    unittest.main()
