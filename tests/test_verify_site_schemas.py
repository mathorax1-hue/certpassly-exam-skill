#!/usr/bin/env python3
"""Tests for scripts/verify_site_schemas.py.

All fixtures are synthetic; no real exam text and no answer keys.
The explicit main schema built in setUp carries the documented 04ff
constraints: additionalProperties false, the 8330 plain text pattern,
interaction without prompt_template, and drag_slots as an array.
"""
from __future__ import annotations

import contextlib
import importlib.util
import json
import os
import tempfile
import unittest
from pathlib import Path
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]
SCRIPT = ROOT / "scripts" / "verify_site_schemas.py"
TYPES_DIR = (ROOT / "vendor" / "certpassly-exam-pipeline" / "reference"
             / "site-format" / "v2" / "types")
PIN_SCHEMA_SHA256 = ("caa0af25383aa0e25d9eca7131e96b99f93fb1920678d2007946b"
                     "2931de23177")

spec = importlib.util.spec_from_file_location("verify_site_schemas", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

# The 8330 plain text pattern from the ORDER-008 addendum.
PLAIN_TEXT_PATTERN = r"^(?![\s\S]*<\s*[A-Za-z!/?])[\s\S]*$"


def explicit_04ff_schema() -> dict:
    """A small schema with the documented 04ff constraints."""
    return {
        "$schema": "https://json-schema.org/draft/2020-12/schema",
        "type": "object",
        "additionalProperties": False,
        "required": ["exam", "questions"],
        "properties": {
            "exam": {"$ref": "#/$defs/exam"},
            "questions": {"type": "array", "minItems": 1,
                          "items": {"$ref": "#/$defs/question"}},
        },
        "$defs": {
            "plain_text": {"type": "string", "pattern": PLAIN_TEXT_PATTERN},
            "exam": {
                "type": "object",
                "additionalProperties": False,
                "required": ["vendor", "certification", "exam_code", "name"],
                "properties": {
                    "vendor": {"$ref": "#/$defs/plain_text"},
                    "certification": {"$ref": "#/$defs/plain_text"},
                    "exam_code": {"$ref": "#/$defs/plain_text"},
                    "name": {"$ref": "#/$defs/plain_text"},
                },
            },
            "question": {
                "type": "object",
                "additionalProperties": False,
                "required": ["question_key", "version", "type", "domain",
                             "learner", "answer"],
                "properties": {
                    "question_key": {"type": "string",
                                     "pattern": "^[A-Za-z0-9._-]+$"},
                    "version": {"type": "integer", "minimum": 1},
                    "type": {"type": "string", "pattern": "^[a-z0-9_]+$"},
                    "domain": {"$ref": "#/$defs/plain_text"},
                    "learner": {"$ref": "#/$defs/learner"},
                    "answer": {"$ref": "#/$defs/answer"},
                },
            },
            "learner": {
                "type": "object",
                "additionalProperties": False,
                "required": ["stem"],
                "properties": {
                    "stem": {"$ref": "#/$defs/rich_text"},
                    "choices": {"type": "array",
                                "items": {"$ref": "#/$defs/rich_text"}},
                    "content_blocks": {"type": "array",
                                       "items": {"$ref": "#/$defs/content_block"}},
                    "media": {"type": "array",
                              "items": {"$ref": "#/$defs/media"}},
                    "interaction": {"$ref": "#/$defs/interaction"},
                },
            },
            "answer": {
                "type": "object",
                "additionalProperties": False,
                "required": ["answer_key", "status"],
                "properties": {
                    "answer_key": {},
                    "status": {"enum": ["owner_key", "researched_official",
                                        "researched_unverified",
                                        "answer_not_found"]},
                },
            },
            "rich_text": {"type": "array", "minItems": 1,
                          "items": {"$ref": "#/$defs/rich_block"}},
            "rich_block": {
                "type": "object",
                "additionalProperties": False,
                "required": ["type", "content"],
                "properties": {
                    "type": {"const": "paragraph"},
                    "content": {"type": "array", "minItems": 1,
                                "items": {"$ref": "#/$defs/inline"}},
                },
            },
            "inline": {
                "type": "object",
                "additionalProperties": False,
                "required": ["text"],
                "properties": {
                    "text": {"$ref": "#/$defs/plain_text"},
                },
            },
            "interaction": {
                "type": "object",
                "additionalProperties": False,
                "required": [],
                "properties": {
                    "drag_slots": {
                        "type": "array",
                        "items": {"anyOf": [
                            {"$ref": "#/$defs/plain_text"},
                            {"$ref": "#/$defs/drag_slot"},
                        ]},
                    },
                    "choose_n": {"type": "integer", "minimum": 1},
                },
            },
            "drag_slot": {
                "type": "object",
                "additionalProperties": False,
                "required": ["id", "label"],
                "properties": {
                    "id": {"type": "string", "pattern": "^[A-Za-z0-9_-]+$"},
                    "label": {"$ref": "#/$defs/plain_text"},
                },
            },
            "content_block": {"type": "object"},
            "media": {"type": "object"},
        },
    }


def rich_text(text: str) -> list:
    return [{"type": "paragraph", "content": [{"text": text}]}]


def single_choice(key: str, choices: int = 2) -> dict:
    return {
        "question_key": key,
        "version": 1,
        "type": "single_choice",
        "domain": "Synthetic Domain",
        "learner": {
            "stem": rich_text("Synthetic stem for %s." % key),
            "choices": [rich_text("Synthetic choice %d." % i)
                        for i in range(choices)],
        },
        "answer": {"answer_key": [0], "status": "owner_key"},
    }


def site_file(questions) -> dict:
    return {
        "exam": {"vendor": "Synthetic Vendor",
                 "certification": "Synthetic Cert",
                 "exam_code": "TEST-FIXTURE",
                 "name": "Synthetic Exam"},
        "questions": questions,
    }


class VerifySiteSchemasTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.schema = self.base / "question.schema.json"
        self.schema.write_text(
            json.dumps(explicit_04ff_schema(), indent=2), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def write_site(self, name, questions):
        path = self.base / name
        path.write_text(json.dumps(site_file(questions), indent=2),
                        encoding="utf-8")
        return path

    def run_cli(self, site_path, extra=None):
        out = self.base / "report.json"
        args = ["--site-file", str(site_path),
                "--schema", str(self.schema),
                "--types-dir", str(TYPES_DIR),
                "--output", str(out)]
        if extra:
            args.extend(extra)
        return tool.main(args), out

    def test_valid_file_passes_against_type_files(self):
        site_path = self.write_site("valid.json",
                                    [single_choice("q001"),
                                     single_choice("q002")])
        rc, out = self.run_cli(site_path)
        self.assertEqual(rc, 0)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["question_count"], 2)
        self.assertEqual(report["checked_count"], 2)
        self.assertEqual(report["failed_count"], 0)
        self.assertEqual(report["failures"], [])
        self.assertEqual(report["schema_errors"], [])
        # The explicit test schema is used, never the patched pin schema.
        self.assertEqual(report["main_schema"], str(self.schema))
        self.assertNotEqual(report["main_schema_sha256"], PIN_SCHEMA_SHA256)
        self.assertFalse(report["main_schema_matches_04ff"])

    def test_questions_alias_accepted(self):
        site_path = self.write_site("alias.json", [single_choice("q001")])
        out = self.base / "report.json"
        rc = tool.main(["--questions", str(site_path),
                        "--schema", str(self.schema),
                        "--types-dir", str(TYPES_DIR),
                        "--output", str(out)])
        self.assertEqual(rc, 0)

    def test_single_choice_with_one_choice_fails_type_shape(self):
        site_path = self.write_site("one-choice.json",
                                    [single_choice("q001", choices=1)])
        rc, out = self.run_cli(site_path)
        self.assertEqual(rc, 1)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["failed_count"], 1)
        self.assertEqual(report["failures"][0]["question_key"], "q001")
        self.assertTrue(any("choices" in err
                            for err in report["failures"][0]["errors"]))
        # Only the id is listed, never question text.
        self.assertNotIn("Synthetic", json.dumps(report["failures"]))

    def test_missing_domain_fails_main_schema(self):
        bad = single_choice("q001")
        del bad["domain"]
        site_path = self.write_site("no-domain.json", [bad])
        rc, out = self.run_cli(site_path)
        self.assertEqual(rc, 1)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "failed")
        self.assertTrue(any("domain" in err
                            for err in report["schema_errors"]))

    def test_html_in_stem_fails_plain_text_pattern(self):
        bad = single_choice("q001")
        bad["learner"]["stem"] = rich_text("Synthetic <b>bold</b> stem.")
        site_path = self.write_site("html.json", [bad])
        rc, out = self.run_cli(site_path)
        self.assertEqual(rc, 1)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "failed")

    def test_04ff_rejects_object_drag_slots(self):
        question = {
            "question_key": "q001",
            "version": 1,
            "type": "drag_drop",
            "domain": "Synthetic Domain",
            "learner": {
                "stem": rich_text("Synthetic drag stem."),
                "choices": [rich_text("Item one."), rich_text("Item two.")],
                "interaction": {"drag_slots": {"slot_a": "Target A"}},
            },
            "answer": {"answer_key": {"0": "slot_a"},
                       "status": "owner_key"},
        }
        site_path = self.write_site("object-slots.json", [question])
        rc, out = self.run_cli(site_path)
        self.assertEqual(rc, 1)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertTrue(any("drag_slots" in err
                            for err in report["schema_errors"]))

    def test_04ff_rejects_prompt_template(self):
        question = {
            "question_key": "q001",
            "version": 1,
            "type": "drag_drop",
            "domain": "Synthetic Domain",
            "learner": {
                "stem": rich_text("Synthetic drag stem."),
                "choices": [rich_text("Item one."), rich_text("Item two.")],
                "interaction": {
                    "drag_slots": [{"id": "slot_a", "label": "Target A"}],
                    "prompt_template": "Synthetic template.",
                },
            },
            "answer": {"answer_key": {"0": "slot_a"},
                       "status": "owner_key"},
        }
        site_path = self.write_site("prompt-template.json", [question])
        rc, out = self.run_cli(site_path)
        self.assertEqual(rc, 1)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertTrue(any("prompt_template" in err
                            for err in report["schema_errors"]))

    @contextlib.contextmanager
    def _no_04ff(self):
        """Make the 04ff resolver fail for the duration of the block.

        The real file is now vendored in this tree (ORDER-010), so
        the missing-file case cannot be exercised by doing nothing.
        Point the resolver's skill root at an empty temp dir (no
        vendored file there) and clear CERTPASSLY_SITE_SCHEMA, so
        resolve_04ff_schema raises SiteSchemaMissing. This keeps
        the fail-closed path tested instead of skipped.
        """
        self.assertIsNotNone(tool._SITE_SCHEMA)
        tmp = tempfile.TemporaryDirectory()
        try:
            with mock.patch.object(
                    tool._SITE_SCHEMA, "_skill_root",
                    return_value=Path(tmp.name)):
                with mock.patch.dict(os.environ, {}, clear=False):
                    os.environ.pop("CERTPASSLY_SITE_SCHEMA", None)
                    yield
        finally:
            tmp.cleanup()

    def test_missing_04ff_file_fails_with_site_schema_missing(self):
        with self._no_04ff():
            site_path = self.write_site("valid.json", [single_choice("q001")])
            out = self.base / "report.json"
            rc = tool.main(["--site-file", str(site_path),
                            "--types-dir", str(TYPES_DIR),
                            "--output", str(out)])
            self.assertEqual(rc, 1)
            report = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual(report["status"], "failed")
            self.assertIn("site_schema_missing", report.get("error", ""))
            self.assertEqual(report["failed_count"], 0)
            self.assertEqual(report["checked_count"], 0)

    def test_resolver_raises_site_schema_missing_without_explicit(self):
        with self._no_04ff():
            with self.assertRaises(tool.SiteSchemaMissing):
                tool._resolve_04ff_schema()

    def test_unknown_type_fails_by_id(self):
        bad = single_choice("q001")
        bad["type"] = "not_a_real_type"
        site_path = self.write_site("unknown-type.json", [bad])
        rc, out = self.run_cli(site_path)
        self.assertEqual(rc, 1)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["failures"][0]["question_key"], "q001")
        self.assertTrue(any("type_schema_missing" in err
                            for err in report["failures"][0]["errors"]))


if __name__ == "__main__":
    unittest.main()
