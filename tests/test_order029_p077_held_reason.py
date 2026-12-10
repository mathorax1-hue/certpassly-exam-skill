"""ORDER-029 item 12 follow-up (p077) regression tests: a
validate_site hold records WHY the question was held.

Before p077, validate-site-held.json named each held question with
reason held_validate_site and a generic fix hint, but no validation
error detail: the stored files never said why validate_site held a
question, and the full error lived only in the private --detail-out
file, which is not committed. p077 adds a 'detail' list to each
hold with the public-safe form of every error for that question
("<question_key>: <reason_code> at <json_path>", from
public_error). The detail never carries question, option, key or
explanation text, so it is safe to commit.

All fixtures are synthetic; Acme Cloud, exam ACM-100, no real
exam text is used. Skipped unless a patched upstream checkout is
available (CERTPASSLY_UPSTREAM or skill/vendor/certpassly-exam-pipeline).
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


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "validate_question_v2.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "validate_question_v2.py").is_file():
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


def _para(text):
    return [{"type": "paragraph", "content": [{"text": text}]}]


def _question(key, stem):
    return {"question_key": key, "version": 1, "type": "single_choice",
            "domain": "Acme Basics",
            "learner": {"stem": _para(stem),
                        "choices": [_para("First option"),
                                    _para("Second option")]},
            "answer": {"answer_key": [0], "status": "owner_key"}}


def _doc(questions):
    return {"exam": {"vendor": "Acme Cloud",
                     "certification": "Acme Cloud Associate",
                     "exam_code": "ACM-100",
                     "name": "Acme Cloud Associate"},
            "questions": questions}


def _bad_doc():
    return _doc([
        _question("ACM-100-q001",
                  "First synthetic stem about Acme Cloud storage."),
        _question("ACM-100-q002",
                  "Second synthetic stem with <angle> bracket text."),
        _question("ACM-100-q003",
                  "Third synthetic stem about Acme Cloud networking."),
    ])


@unittest.skipUnless(UP is not None, "patched upstream checkout not found")
class HeldDetailTests(unittest.TestCase):
    def test_hold_carries_a_detail_list(self):
        errs = [
            "$.questions[1].learner.stem[0].content[0].text: HTML or "
            "script is not allowed",
        ]
        holds, remaining = VQ.split_validation_holds(
            errs, _bad_doc()["questions"], _bad_doc())
        self.assertEqual(remaining, [])
        self.assertEqual(len(holds), 1)
        detail = holds[0].get("detail")
        self.assertIsInstance(detail, list)
        self.assertTrue(detail, "detail must not be empty")

    def test_detail_names_the_reason_code_and_path(self):
        errs = [
            "$.questions[1].learner.stem[0].content[0].text: HTML or "
            "script is not allowed",
        ]
        holds, _ = VQ.split_validation_holds(
            errs, _bad_doc()["questions"], _bad_doc())
        detail = holds[0]["detail"]
        self.assertEqual(len(detail), 1)
        self.assertIn("html_not_allowed", detail[0])
        self.assertIn("$.questions[1].learner.stem[0].content[0].text",
                      detail[0])
        self.assertIn("ACM-100-q002", detail[0])

    def test_detail_carries_no_question_text(self):
        errs = [
            "$.questions[1].learner.stem[0].content[0].text: HTML or "
            "script is not allowed",
        ]
        holds, _ = VQ.split_validation_holds(
            errs, _bad_doc()["questions"], _bad_doc())
        detail = " ".join(holds[0]["detail"])
        # The stem words and the option words must never appear.
        for word in ("bracket", "storage", "networking", "First option",
                     "Second option"):
            self.assertNotIn(word, detail)

    def test_each_error_for_the_question_gets_its_own_detail_entry(self):
        errs = [
            "$.questions[1].learner.stem[0].content[0].text: HTML or "
            "script is not allowed",
            "$.questions[1].learner.stem.0: not valid under any schema",
        ]
        holds, _ = VQ.split_validation_holds(
            errs, _bad_doc()["questions"], _bad_doc())
        self.assertEqual(len(holds[0]["detail"]), 2)
        self.assertIn("html_not_allowed", holds[0]["detail"][0])
        self.assertIn("schema_error", holds[0]["detail"][1])

    def test_mismatch_error_names_the_answer_key_reason(self):
        # The shape of the 11-rerun mismatch holds: the answer key
        # is too short for the stem count.
        errs = ["$.questions[0].answer.answer_key: [3] is too short"]
        qs = [_question("ACM-100-q001", "First synthetic stem")]
        holds, _ = VQ.split_validation_holds(errs, qs, _doc(qs))
        self.assertEqual(len(holds), 1)
        detail = holds[0]["detail"]
        self.assertEqual(len(detail), 1)
        self.assertIn("ACM-100-q001", detail[0])
        self.assertIn("$.questions[0].answer.answer_key", detail[0])
        # The key value itself must not appear in the detail.
        self.assertNotIn("[3]", detail[0])

    def test_validator_main_writes_the_detail_to_the_held_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            media = Path(tmp) / "media" / "src"
            media.mkdir(parents=True)
            site = Path(tmp) / "ACM-100.site-format.v2.json"
            site.write_text(json.dumps(_bad_doc()), encoding="utf-8")
            held = Path(tmp) / "held.json"
            out = io.StringIO()
            with redirect_stdout(out):
                rc = VQ.main(["--media-dir", str(media),
                              "--held-out", str(held), str(site)])
            self.assertEqual(rc, 0, out.getvalue())
            data = json.loads(held.read_text(encoding="utf-8"))
            self.assertEqual(len(data), 1)
            detail = data[0].get("detail")
            self.assertIsInstance(detail, list)
            self.assertTrue(detail)
            self.assertTrue(any("html_not_allowed" in d for d in detail))
            joined = " ".join(detail)
            for word in ("bracket", "storage", "networking"):
                self.assertNotIn(word, joined)


if __name__ == "__main__":
    unittest.main()
