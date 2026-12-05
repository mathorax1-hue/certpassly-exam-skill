#!/usr/bin/env python3
"""Tests for ORDER-014 G5 (vendor links): the references sidecar,
the p043 exporter patch, and the link-domain gate check.

Measured on the accepted skill 0.2.58: the vendored exporter wrote
every https URL from a bank item's sources into answer.references
(export_question_v2.py references_and_evidence line 608, export_item
lines 779 and 793-794), with no host rule anywhere in scripts/ and
no link-domain check in scripts/site_import_gate.php. The 04ff site
rejects the whole file when a host in answer.references is not on
SITE_FORMAT_LINK_DOMAINS (EXAM-008).

The fix: p043 keeps only certpassly.com hosts in answer.references,
official vendor links go to <CODE>.references.sidecar.json built by
scripts/build_references_sidecar.py, and scripts/verify_site_schemas.py
fails a v2 file whose answer.references holds any other host.

All fixtures are synthetic; no real exam text and no answer keys.
The vendor host used below is a synthetic example URL, not a real
citation. No test is skipped except the exporter tests, which need
the vendored upstream checkout.
"""
from __future__ import annotations

import importlib.util
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
SCRIPT_DIR = ROOT / "scripts"
TYPES_DIR = (ROOT / "vendor" / "certpassly-exam-pipeline" / "reference"
             / "site-format" / "v2" / "types")

VENDOR_URL = "https://learn.microsoft.com/synthetic-guide"
SITE_URL = "https://certpassly.com/synthetic-guide"

sys.path.insert(0, str(SCRIPT_DIR))


def _load_script(name):
    path = SCRIPT_DIR / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


GATE = _load_script("verify_site_schemas")
SIDECAR = _load_script("build_references_sidecar")


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "export_question_v2.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "export_question_v2.py").is_file():
        return vend
    return None


def _load_exporter():
    up = _upstream_dir()
    if up is None:
        return None
    sys.path.insert(0, str(up / "scripts"))
    path = up / "scripts" / "export_question_v2.py"
    spec = importlib.util.spec_from_file_location(
        "export_question_v2_p043", path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["export_question_v2_p043"] = mod
    spec.loader.exec_module(mod)
    return mod


EX = _load_exporter()

# The 8330 plain text pattern from the ORDER-008 addendum.
PLAIN_TEXT_PATTERN = r"^(?![\s\S]*<\s*[A-Za-z!/?])[\s\S]*$"


def explicit_04ff_schema() -> dict:
    """A small schema with the documented 04ff constraints, plus
    answer.references as the real 04ff schema defines it (an array
    of https URLs, any host). The schema allows a vendor link; only
    the link-domain check rejects it."""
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
                "required": ["vendor", "certification", "exam_code",
                             "name"],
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
                    "references": {
                        "type": "array",
                        "items": {"type": "string",
                                  "pattern": "^https://[^\\s<>]+$"},
                    },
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
                    "choose_n": {"type": "integer", "minimum": 1},
                },
            },
            "content_block": {"type": "object"},
            "media": {"type": "object"},
        },
    }


def rich_text(text: str) -> list:
    return [{"type": "paragraph", "content": [{"text": text}]}]


def single_choice(key: str, references=None) -> dict:
    question = {
        "question_key": key,
        "version": 1,
        "type": "single_choice",
        "domain": "Synthetic Domain",
        "learner": {
            "stem": rich_text("Synthetic stem for %s." % key),
            "choices": [rich_text("Synthetic choice one."),
                        rich_text("Synthetic choice two.")],
        },
        "answer": {"answer_key": [0], "status": "owner_key"},
    }
    if references:
        question["answer"]["references"] = list(references)
    return question


def site_file(questions, exam_code="TEST-FIXTURE") -> dict:
    return {
        "exam": {"vendor": "Synthetic Vendor",
                 "certification": "Synthetic Cert",
                 "exam_code": exam_code,
                 "name": "Synthetic Exam"},
        "questions": questions,
    }


def bank_item(key: str, urls) -> dict:
    """One synthetic bank item with vendor sources, the shape the
    exporter reads in references_and_evidence."""
    return {
        "question_key": key,
        "question_type": "single_choice",
        "answer_key_status": "owner_key",
        "answer_key": "A",
        "prompt_text": "Synthetic stem for %s." % key,
        "options": [{"id": "A", "text": "Synthetic choice one."},
                    {"id": "B", "text": "Synthetic choice two."}],
        "sources": [{"url": url, "title": "Synthetic source"}
                    for url in urls],
    }


class ReferencesSidecarTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.schema = self.base / "question.schema.json"
        self.schema.write_text(
            json.dumps(explicit_04ff_schema(), indent=2), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def write_json(self, name, data):
        path = self.base / name
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        return path

    def run_gate(self, site_path, extra=None):
        out = self.base / "report.json"
        args = ["--site-file", str(site_path),
                "--schema", str(self.schema),
                "--types-dir", str(TYPES_DIR),
                "--output", str(out)]
        if extra:
            args.extend(extra)
        return GATE.main(args), out

    def test_vendor_link_in_answer_references_fails_gate(self):
        """A v2 file with a vendor link in answer.references fails
        the gate rule, even though the schema allows the URL."""
        site_path = self.write_json(
            "vendor-link.json",
            site_file([single_choice("q001", [VENDOR_URL]),
                       single_choice("q002")]))
        rc, out = self.run_gate(site_path)
        self.assertEqual(rc, 1)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "failed")
        self.assertEqual(report["schema_errors"], [])
        self.assertEqual(report["failed_count"], 0)
        self.assertEqual(report["link_domain_checked"], 1)
        self.assertEqual(report["link_domain_failures"],
                         [{"question_key": "q001",
                           "host": "learn.microsoft.com"}])
        # Only the question id and the host are listed, never the
        # full URL and never question text.
        self.assertNotIn("synthetic-guide", json.dumps(report))
        self.assertNotIn("Synthetic", json.dumps(report["failures"]))

    def test_certpassly_link_in_answer_references_passes_gate(self):
        site_path = self.write_json(
            "site-link.json",
            site_file([single_choice("q001", [SITE_URL])]))
        rc, out = self.run_gate(site_path)
        self.assertEqual(rc, 0)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["link_domain_checked"], 1)
        self.assertEqual(report["link_domain_failures"], [])

    def test_allowed_link_host_passes_gate(self):
        site_path = self.write_json(
            "allowed-link.json",
            site_file([single_choice("q001", [VENDOR_URL])]))
        rc, out = self.run_gate(
            site_path, ["--allowed-link-host", "learn.microsoft.com"])
        self.assertEqual(rc, 0)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["link_domain_failures"], [])

    def test_sidecar_path_passes(self):
        """The sidecar path passes: the vendor link lives in
        <CODE>.references.sidecar.json next to the site file, and
        the v2 file itself is clean and passes the gate."""
        site_path = self.write_json(
            "TEST-FIXTURE.site-format.v2.json",
            site_file([single_choice("q001"), single_choice("q002")]))
        bank_path = self.write_json(
            "bank.json",
            {"questions": [bank_item("q001", [VENDOR_URL]),
                           bank_item("q002", [])]})
        rc = SIDECAR.main(["--site-file", str(site_path),
                           "--references-input", str(bank_path)])
        self.assertEqual(rc, 0)
        sidecar_path = self.base / "TEST-FIXTURE.references.sidecar.json"
        self.assertTrue(sidecar_path.is_file())
        sidecar = json.loads(sidecar_path.read_text(encoding="utf-8"))
        self.assertEqual(sidecar["exam_code"], "TEST-FIXTURE")
        self.assertEqual(sidecar["references"],
                         {"q001": [VENDOR_URL]})
        # The clean v2 file passes the gate.
        rc, out = self.run_gate(site_path)
        self.assertEqual(rc, 0)
        report = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(report["status"], "passed")
        self.assertEqual(report["link_domain_checked"], 0)

    def test_sidecar_builder_accepts_key_to_list_mapping(self):
        site_path = self.write_json(
            "TEST-FIXTURE.site-format.v2.json",
            site_file([single_choice("q001")]))
        mapping_path = self.write_json(
            "mapping.json", {"q001": [VENDOR_URL, VENDOR_URL]})
        rc = SIDECAR.main(["--site-file", str(site_path),
                           "--references-input", str(mapping_path)])
        self.assertEqual(rc, 0)
        sidecar = json.loads(
            (self.base / "TEST-FIXTURE.references.sidecar.json")
            .read_text(encoding="utf-8"))
        # Duplicates are removed, first-seen order kept.
        self.assertEqual(sidecar["references"], {"q001": [VENDOR_URL]})

    def test_sidecar_skips_keys_not_in_site_file(self):
        site_path = self.write_json(
            "TEST-FIXTURE.site-format.v2.json",
            site_file([single_choice("q001")]))
        bank_path = self.write_json(
            "bank.json",
            {"questions": [bank_item("q001", [VENDOR_URL]),
                           bank_item("q999", [VENDOR_URL])]})
        summary = SIDECAR.build_sidecar(site_path, bank_path)
        self.assertEqual(summary["skipped_keys_not_in_site_file"], ["q999"])
        sidecar = json.loads(
            (self.base / "TEST-FIXTURE.references.sidecar.json")
            .read_text(encoding="utf-8"))
        self.assertEqual(sidecar["references"], {"q001": [VENDOR_URL]})

    def test_sidecar_summary_reports_vendor_links_still_in_site_file(self):
        site_path = self.write_json(
            "TEST-FIXTURE.site-format.v2.json",
            site_file([single_choice("q001", [VENDOR_URL])]))
        bank_path = self.write_json(
            "bank.json", {"questions": [bank_item("q001", [VENDOR_URL])]})
        summary = SIDECAR.build_sidecar(site_path, bank_path)
        self.assertEqual(summary["site_file_vendor_links"], 1)
        self.assertEqual(summary["reference_count"], 1)


@unittest.skipUnless(EX is not None, "no upstream checkout")
class ExporterVendorLinksTests(unittest.TestCase):
    def test_exporter_drops_vendor_links_from_answer_references(self):
        """p043: export_item writes no answer.references for a
        vendor source URL."""
        out = EX.export_item(bank_item("q001", [VENDOR_URL]))
        self.assertNotIn("references", out["answer"])

    def test_exporter_keeps_certpassly_link_in_answer_references(self):
        out = EX.export_item(bank_item("q001", [SITE_URL]))
        self.assertEqual(out["answer"].get("references"), [SITE_URL])

    def test_exporter_keeps_certpassly_link_and_drops_vendor_link(self):
        out = EX.export_item(
            bank_item("q001", [VENDOR_URL, SITE_URL]))
        self.assertEqual(out["answer"].get("references"), [SITE_URL])

    def test_exporter_still_collects_vendor_urls_for_sidecar(self):
        """p043 filters only at write time: references_and_evidence
        still returns the vendor URL, so the sidecar builder can
        read the same bank input the exporter reads."""
        refs, _source, _evidence = EX.references_and_evidence(
            bank_item("q001", [VENDOR_URL]))
        self.assertEqual(refs, [VENDOR_URL])


if __name__ == "__main__":
    unittest.main()
