"""Tests for ORDER-029 item 10 (skill 0.2.80, vendor patch p069).

DEV-501 failed validate_site because real question text holds a
literal '<' followed by a letter: Apex and Java generics such as
Map<String, Integer>, Lightning style tags such as <c:widget>, and
prose naming an HTML tag such as <span>. The pinned site schema
forbids that in every rich_text and plain_text string, and the live
site importer rejects the same strings, so the export writes the
entity &lt; instead. The site renders the entity as the character
it stands for, so the learner still sees the code as written, and
no lookalike character is used. The validator still rejects real
markup: it only skips code_snippet.code, the one field the schema
itself leaves unpatterned.

All fixtures are synthetic (Acme Cloud / ACM-100). No real exam
text, keys or images are used. Skipped unless the patched upstream
checkout is available at skill/vendor/certpassly-exam-pipeline.
"""
import copy
import html
import json
import os
import sys
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
UPSTREAM = ROOT / "vendor" / "certpassly-exam-pipeline"
VENDOR_SCRIPTS = UPSTREAM / "scripts"

if (VENDOR_SCRIPTS / "export_question_v2.py").is_file():
    sys.path.insert(0, str(VENDOR_SCRIPTS))
    sys.path.insert(0, str(ROOT / "scripts"))
    import export_question_v2 as EX
    import validate_question_v2 as VAL
    import build_technical_export as BTE
    import site_schema
    _HAVE_VENDOR = True
else:
    _HAVE_VENDOR = False


def _vendored_main_schema():
    """The real live 04ff main schema, vendored in the skill."""
    path = ROOT / "docs" / "musi" / "site-types" / "04ff67b84" / "question.schema.json"
    schema = json.loads(path.read_text(encoding="utf-8"))
    assert site_schema.schema_is_04ff(path), "vendored 04ff file hash mismatch"
    return schema


def _validate(question):
    return VAL.validate_doc(
        question, _vendored_main_schema(), VAL.load_registry(),
        VAL.load_allowlist())


def _item(key, stem, choices, answer_key):
    return {
        "question_key": key,
        "question_type": "single_choice",
        "domain": "Acme Cloud Basics",
        "prompt_text": stem,
        "options": [
            {"id": str(i), "option_letter": "abcd"[i], "text": text}
            for i, text in enumerate(choices)
        ],
        "answer_key": answer_key,
        "answer_key_status": "owner_key",
    }


def _rich_text(rich):
    parts = []
    for block in rich or []:
        for node in block.get("content") or []:
            parts.append(node.get("text") or "")
    return " ".join(parts)


def _all_text(doc):
    out = []

    def walk(node):
        if isinstance(node, dict):
            if isinstance(node.get("text"), str):
                out.append(node["text"])
            for value in node.values():
                walk(value)
        elif isinstance(node, list):
            for value in node:
                walk(value)
        elif isinstance(node, str):
            out.append(node)

    walk(doc)
    return " ".join(out)


@unittest.skipUnless(_HAVE_VENDOR, "no upstream checkout")
class ExportAngleBracketsTests(unittest.TestCase):
    def test_generics_and_component_tag_export_and_pass(self):
        stem = ("Which code creates a count map? "
                "Map<String, Integer> counts = new Map<String, Integer>;")
        choices = [
            "Map<String, Integer> counts = new Map<String, Integer>;",
            "<c:widget>",
            "A plain label",
            "None of these",
        ]
        exported = EX.export_item(_item("ACM-100-q001", stem, choices, [0]))
        errs = _validate(exported)
        self.assertEqual(errs, [], errs)
        blob = json.dumps(exported, ensure_ascii=False)
        self.assertIn("Map&lt;String, Integer>", blob)
        self.assertIn("&lt;c:widget>", blob)
        self.assertNotIn("<c:widget>", blob)
        self.assertNotIn("Map<String, Integer>", blob)
        # The learner still sees the code as written: unescaping the
        # exported text gives back the source text exactly.
        self.assertEqual(html.unescape(_rich_text(exported["learner"]["stem"])), stem)
        self.assertEqual(
            html.unescape(_rich_text(exported["learner"]["choices"][0])), choices[0])
        self.assertEqual(
            html.unescape(_rich_text(exported["learner"]["choices"][1])), choices[1])

    def test_prose_tag_mentions_export_and_pass(self):
        stem = ("A label rendered with an HTML <span> tag, <div> tag, "
                "or neither. Use an Acme panel to group widgets.")
        choices = ["Acme panel", "Acme script", "Acme chart", "Acme column"]
        exported = EX.export_item(_item("ACM-100-q002", stem, choices, [0]))
        errs = _validate(exported)
        self.assertEqual(errs, [], errs)
        blob = json.dumps(exported, ensure_ascii=False)
        self.assertIn("&lt;span>", blob)
        self.assertIn("&lt;div>", blob)
        self.assertNotIn("<span>", blob)
        self.assertNotIn("<div>", blob)
        self.assertEqual(html.unescape(_rich_text(exported["learner"]["stem"])), stem)

    def test_html_to_rich_keeps_tag_mentions(self):
        stem = ("A label rendered with an HTML <span> tag, <div> tag, "
                "or neither.")
        blocks, _tables = EX.html_to_rich(stem)
        self.assertEqual(html.unescape(_rich_text(blocks)), stem)

    def test_html_to_rich_keeps_real_marks(self):
        blocks, _tables = EX.html_to_rich(
            "Use <b>bold</b> and <a href=\"https://example.com\">link</a> here.")
        texts = [node for block in blocks for node in block["content"]]
        self.assertEqual(
            [node.get("marks") for node in texts if node["text"] == "bold"],
            [["bold"]])
        self.assertEqual(
            [node.get("link") for node in texts if node["text"] == "link"],
            ["https://example.com"])

    def test_technical_export_learner_escapes(self):
        item = {
            "question_key": "ACM-100-q003",
            "stem": ("Which code creates a count map? "
                     "Map<String, Integer> counts = new Map<String, Integer>;"),
            "options": {
                "a": "Map<String, Integer> counts = new Map<String, Integer>;",
                "b": "<c:widget>",
                "c": "A plain label",
                "d": "None of these",
            },
            "question_images": [],
            "answer_images": [],
        }
        learner, _interaction, _reason = BTE.build_learner(
            "single_choice", item, None, None, "ACM-100")
        blob = json.dumps(learner, ensure_ascii=False)
        self.assertIn("Map&lt;String, Integer>", blob)
        self.assertIn("&lt;c:widget>", blob)
        self.assertNotIn("<c:widget>", blob)
        self.assertEqual(
            html.unescape(_rich_text(learner["stem"])), item["stem"])
        self.assertEqual(
            html.unescape(_rich_text(learner["choices"][1])), "<c:widget>")

    def test_export_escapes_script_to_inert_text(self):
        # A script payload in source text becomes visible text, not
        # markup: the export escapes it, so the output validates and
        # the live importer accepts it as text. The validator below
        # still rejects the same payload when it arrives literal.
        stem = "Which payload shows a script? <script>alert(1)</script>"
        exported = EX.export_item(
            _item("ACM-100-q004", stem, ["One", "Two"], [0]))
        self.assertEqual(_validate(exported), [])
        blob = json.dumps(exported, ensure_ascii=False)
        self.assertIn("&lt;script>", blob)
        self.assertNotIn("<script>", blob)

    def test_plain_text_without_brackets_unchanged(self):
        self.assertEqual(
            EX.plain_to_rich("Plain Acme text."),
            [{"type": "paragraph", "content": [{"text": "Plain Acme text."}]}])
        self.assertEqual(EX.escape_site_text("<c:widget>"), "&lt;c:widget>")
        self.assertEqual(
            EX.escape_site_text("&lt;c:widget>"), "&lt;c:widget>")
        self.assertEqual(EX.escape_site_text(None), "")


@unittest.skipUnless(_HAVE_VENDOR, "no upstream checkout")
class ValidatorAngleBracketsTests(unittest.TestCase):
    def _question(self, stem_text):
        return {
            "question_key": "ACM-100-q010",
            "version": 1,
            "type": "single_choice",
            "domain": "Acme Cloud Basics",
            "learner": {
                "stem": [{"type": "paragraph",
                          "content": [{"text": stem_text}]}],
                "choices": [
                    [{"type": "paragraph", "content": [{"text": "One"}]}],
                    [{"type": "paragraph", "content": [{"text": "Two"}]}]],
            },
            "answer": {"answer_key": [0], "status": "owner_key"},
        }

    def test_code_snippet_code_with_brackets_passes(self):
        question = self._question("Which code creates a count map?")
        question["learner"]["content_blocks"] = [{
            "type": "code_snippet",
            "language": "java",
            "code": ("Map<String, Integer> counts = "
                     "new Map<String, Integer>;\n<c:widget>"),
        }]
        self.assertEqual(VAL.check_html(question), [])
        self.assertEqual(_validate(question), [])

    def test_literal_script_still_fails(self):
        question = self._question(
            "Which payload shows a script? <script>alert(1)</script>")
        errs = VAL.check_html(question)
        self.assertTrue(any("HTML or script" in e for e in errs), errs)
        errs = _validate(question)
        self.assertTrue(any("HTML or script" in e for e in errs), errs)

    def test_literal_tag_still_fails(self):
        question = self._question("A label with <b>bold</b> markup.")
        errs = VAL.check_html(question)
        self.assertTrue(any("HTML or script" in e for e in errs), errs)

    def test_javascript_and_data_uri_still_fail(self):
        for text in ("See javascript:alert(1) here.",
                     "See data:text/html,<b>x</b> here."):
            question = self._question(text)
            errs = VAL.check_html(question)
            self.assertTrue(any("HTML or script" in e for e in errs), errs)


if __name__ == "__main__":
    unittest.main()
