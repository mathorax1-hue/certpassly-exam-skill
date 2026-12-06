"""Validator public-log leak tests (ORDER-029 item 15, skill 0.2.80).

The exam repo is public, so its Actions run log is public. The
leak-check-public-log job on batch 4 run 47687257921 found 1 phrase
hit and 0 secret hits in that log: the validator echoed question
text in its error output. The validator (vendor
scripts/validate_question_v2.py) printed raw jsonschema messages
that embed the offending value (stem, option and slot text), raw
type-schema messages after the path, and HOLD lines whose fix hint
names the media file (the leak check counts a media file name as a
phrase). The site-schema PHP wrapper echoed the site validator's
error strings the same way.

The fix: the validator prints only the public form (question key,
reason code, JSON path) and writes the full errors to a private
--detail-out file; the PHP wrapper prints counts only and writes
its full errors to its own --detail-out file. The public summary
already carries codes and counts only; the test below proves it
for a validator-failure run too.

All fixtures are synthetic Acme Cloud / ACM-100 text with invented
distinctive words (quarkonium, zephyrgate). No real exam text,
keys, receipts or secrets appear here.
"""
from __future__ import annotations

import contextlib
import importlib.util
import io
import json
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
VENDOR = ROOT / "vendor" / "certpassly-exam-pipeline"
VALIDATOR = VENDOR / "scripts" / "validate_question_v2.py"
PHP_WRAPPER = VENDOR / "scripts" / "validate_site_schema.php"
PIN_SCHEMA = VENDOR / "reference" / "site-format" / "v2" / "question.schema.json"

sys.path.insert(0, str(ROOT / "scripts"))

import check_log_leak as leak  # noqa: E402
import run_three_phase as rtp  # noqa: E402

EXAM = "ACM-100"
# Invented distinctive words. They appear only in the synthetic
# exam text below, so any occurrence in public output is a leak.
STEM = "Which Acme Cloud service publishes only quarkonium facts for zephyrgate workloads?"
CHOICE = "Quarkonium relay for zephyrgate traffic"
SLOT = "Quarkonium tile for zephyrgate sorting"
MEDIA = "acme-exhibit-9.jpg"
STATUS = "quarkonium-status"
EXAM_WORDS = ("quarkonium", "zephyrgate")


def assert_no_exam_words(test, blob: str, where: str) -> None:
    lowered = blob.lower()
    for word in EXAM_WORDS:
        test.assertNotIn(word, lowered, "%s leaked exam text: %s" % (where, word))
    test.assertNotIn(MEDIA, blob, "%s leaked a media file name" % where)


def _load_validator():
    spec = importlib.util.spec_from_file_location(
        "validate_question_v2_item15", VALIDATOR)
    mod = importlib.util.module_from_spec(spec)
    sys.modules["validate_question_v2_item15"] = mod
    spec.loader.exec_module(mod)
    return mod


def _site_doc() -> dict:
    return {
        "exam": {"vendor": "Acme", "certification": "Acme Cloud Associate",
                 "exam_code": EXAM, "name": "Acme Cloud Associate"},
        "questions": [
            # q001: stem as a plain string, not a rich_text list.
            # The main-schema message embeds the whole stem text.
            {"question_key": EXAM + "-q001", "version": 1,
             "type": "single_choice", "domain": "Acme Cloud Basics",
             "learner": {"stem": STEM,
                         "choices": [[{"type": "paragraph",
                                      "content": [{"text": CHOICE}]}]]},
             "answer": {"answer_key": ["c1"], "status": "owner_key"}},
            # q002: object drag_slots. The type-schema message and
            # the main-schema message both embed the slot text.
            {"question_key": EXAM + "-q002", "version": 1,
             "type": "drag_drop", "domain": "Acme Cloud Basics",
             "learner": {"stem": [{"type": "paragraph",
                                   "content": [{"text": STEM}]}],
                         "choices": [[{"type": "paragraph",
                                      "content": [{"text": CHOICE}]}]],
                         "interaction": {"drag_slots": {"slot-0": SLOT,
                                                       "slot-1": SLOT}}},
             "answer": {"answer_key": {"item-0": "slot-0"},
                        "status": "owner_key"}},
            # q003: media url naming a missing exhibit file. The
            # HOLD line fix hint names the media file.
            {"question_key": EXAM + "-q003", "version": 1,
             "type": "single_choice", "domain": "Acme Cloud Basics",
             "learner": {"stem": [{"type": "paragraph",
                                   "content": [{"text": STEM}]}],
                         "choices": [[{"type": "paragraph",
                                      "content": [{"text": CHOICE}]}]],
                         "media": [{"url": "/storage/ACM-100/media/" + MEDIA,
                                    "alt": "a long enough alt string here"}]},
             "answer": {"answer_key": ["c1"], "status": "owner_key"}},
            # q004: invalid status value. The enum message embeds
            # the value, and the status check names it too.
            {"question_key": EXAM + "-q004", "version": 1,
             "type": "single_choice", "domain": "Acme Cloud Basics",
             "learner": {"stem": [{"type": "paragraph",
                                   "content": [{"text": STEM}]}],
                         "choices": [[{"type": "paragraph",
                                      "content": [{"text": CHOICE}]}]]},
             "answer": {"answer_key": ["c1"], "status": STATUS}},
        ],
    }


@unittest.skipUnless(VALIDATOR.is_file(), "no upstream checkout")
class ValidatorStdoutLeakTests(unittest.TestCase):
    """The validator CLI prints codes and counts only."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.site_dir = self.base / "site"
        (self.site_dir / "media" / "src").mkdir(parents=True)
        self.site = self.site_dir / (EXAM + ".site-format.v2.json")
        self.site.write_text(json.dumps(_site_doc(), indent=2),
                             encoding="utf-8")
        self.held = self.base / "held.json"
        self.detail = self.base / "detail.json"

    def tearDown(self):
        self.tmp.cleanup()

    def _run_validator(self, held_out=True):
        # ORDER-029 items 14 and 15 interact here: with --held-out
        # every per-question error is held (item 14), so no error
        # lines print and the file passes. The stdout leak tests
        # therefore run WITHOUT --held-out, so the errors print in
        # their public form (item 15) and the return code is 1.
        cmd = [sys.executable, str(VALIDATOR)]
        if held_out:
            cmd += ["--held-out", str(self.held)]
        cmd += ["--detail-out", str(self.detail), str(self.site)]
        return subprocess.run(cmd, capture_output=True, text=True)

    def test_stdout_has_zero_phrase_hits_and_zero_secret_hits(self):
        # The same scan the leak-check-public-log job runs: phrases
        # from the site file against the validator stdout. On the
        # un-fixed validator this finds 3 phrase hits (stem text in
        # the main-schema messages, slot text in the type-schema
        # messages, media file name in the HOLD line).
        result = self._run_validator(held_out=False)
        self.assertEqual(result.returncode, 1,
                         "validation still fails; only the output changed")
        out = result.stdout + result.stderr
        phrases = leak.collect_phrases(self.site, None, None)
        found = leak.scan_text(out, phrases)
        self.assertEqual(found["phrase_hits"], 0, out)
        self.assertEqual(found["secret_hits"], 0, out)
        self.assertFalse(found["leak"])
        assert_no_exam_words(self, out, "validator stdout")

    def test_stdout_names_each_failing_question_with_a_reason_code(self):
        result = self._run_validator(held_out=False)
        out = result.stdout
        for qid in (EXAM + "-q001", EXAM + "-q002",
                    EXAM + "-q003", EXAM + "-q004"):
            self.assertIn(qid, out, out)
        # Every failure line is "qid: reason_code at path" (or
        # "qid: reason_code" for the hold); no raw error text.
        for line in out.splitlines():
            if line.startswith("  - "):
                self.assertRegex(
                    line, r"^  - %s-q00\d: [a-z][a-z0-9_]+( at \$\.questions\[\d+\].*)?$" % EXAM,
                    line)
        self.assertIn("schema_type", out)
        self.assertIn("schema_enum", out)
        self.assertIn("status_invalid", out)
        self.assertIn("media_file_missing", out)
        self.assertIn("FAIL ", out)
        # 13 issues without --held-out: the media error is counted
        # here (with --held-out it becomes a hold instead, so the
        # count there is 12).
        self.assertIn("13 issues, 4 questions", out)

    def test_detail_file_keeps_the_full_errors_privately(self):
        result = self._run_validator()
        # With --held-out every per-question error is held (item
        # 14), so the file passes; the detail file still keeps
        # the full errors for debugging.
        self.assertEqual(result.returncode, 0, result.stdout)
        detail = json.loads(self.detail.read_text(encoding="utf-8"))
        self.assertEqual(len(detail["files"]), 1)
        errors = detail["files"][0]["errors"]
        # The full errors are still there for debugging: the stem
        # text, the slot text and the media file name.
        blob = json.dumps(errors)
        self.assertIn(STEM, blob)
        self.assertIn(SLOT, blob)
        self.assertIn(MEDIA, blob)
        self.assertGreaterEqual(len(errors), 12)
        # The held-out file keeps every hold: the media hold first
        # (held_source_image, fix hint names the media file), then
        # the three validation holds (held_validate_site).
        held = json.loads(self.held.read_text(encoding="utf-8"))
        self.assertEqual([h["id"] for h in held],
                         [EXAM + "-q003", EXAM + "-q001",
                          EXAM + "-q002", EXAM + "-q004"])
        self.assertEqual(held[0]["reason"], "held_source_image")
        self.assertIn(MEDIA, held[0]["fix_hint"])
        for h in held[1:]:
            self.assertEqual(h["reason"], "held_validate_site")

    def test_detail_file_is_written_even_when_nothing_fails(self):
        good = _site_doc()
        question = dict(good["questions"][2])
        question["learner"] = dict(question["learner"])
        question["learner"].pop("media")
        # The type schema needs at least 2 choices; one choice
        # fails with "is too short", so add a second choice.
        question["learner"]["choices"] = [
            [{"type": "paragraph", "content": [{"text": CHOICE}]}],
            [{"type": "paragraph",
              "content": [{"text": "A second Acme Cloud option"}]}],
        ]
        good["questions"] = [question]
        self.site.write_text(json.dumps(good, indent=2), encoding="utf-8")
        result = self._run_validator()
        self.assertEqual(result.returncode, 0, result.stdout)
        detail = json.loads(self.detail.read_text(encoding="utf-8"))
        self.assertEqual(detail["files"][0]["errors"], [])


@unittest.skipUnless(VALIDATOR.is_file(), "no upstream checkout")
class PublicErrorUnitTests(unittest.TestCase):
    """public_error maps raw errors to key, code and path only."""

    def setUp(self):
        self.val = _load_validator()
        self.doc = _site_doc()

    def test_main_schema_message_names_the_question(self):
        err = ("[main schema] $.questions[0].learner.stem: '%s' "
               "is not of type 'array'" % STEM)
        self.assertEqual(
            self.val.public_error(err, self.doc),
            EXAM + "-q001: schema_type at $.questions[0].learner.stem")

    def test_type_schema_message_drops_the_value(self):
        err = ("$.questions[1].learner.interaction.drag_slots: "
               "{'slot-0': '%s'} is not of type 'array'" % SLOT)
        self.assertEqual(
            self.val.public_error(err, self.doc),
            EXAM + "-q002: schema_type at "
            "$.questions[1].learner.interaction.drag_slots")

    def test_media_error_drops_the_url(self):
        err = (EXAM + "-q003: media url /storage/ACM-100/media/" + MEDIA +
               " is not an allowed link (must start with https:// "
               "or /storage/ and contain no space or < >)")
        self.assertEqual(
            self.val.public_error(err, self.doc),
            EXAM + "-q003: media_url_not_allowed")

    def test_duplicate_error_names_the_duplicate(self):
        err = "$.questions[3]: duplicate question text of " + EXAM + "-q003"
        self.assertEqual(
            self.val.public_error(err, self.doc),
            EXAM + "-q004: duplicate_question at $.questions[3]")

    def test_file_level_error_has_no_question_text(self):
        self.assertEqual(
            self.val.public_error("file is not a site format v2 exam "
                                  "object (exam + questions)", self.doc),
            "file: not_exam_document")

    def test_public_error_never_carries_exam_words(self):
        raw = [
            "[main schema] $.questions[0].learner.stem: '%s' "
            "is not of type 'array'" % STEM,
            "$.questions[1].learner.choices: [[{'type': 'paragraph', "
            "'content': [{'text': '%s'}]}]] is too short" % CHOICE,
            EXAM + "-q004: missing media file " + MEDIA + " for "
            "/storage/ACM-100/media/" + MEDIA,
        ]
        for err in raw:
            assert_no_exam_words(
                self, self.val.public_error(err, self.doc), "public_error")


@unittest.skipUnless(PHP_WRAPPER.is_file() and PIN_SCHEMA.is_file()
                     and shutil.which("php"), "no php wrapper")
class PhpWrapperLeakTests(unittest.TestCase):
    """The PHP wrapper prints counts only; errors go to detail-out."""

    STUB = """<?php
namespace App\\Support\\SiteFormat;
class SchemaValidator {
    public function __construct($schema) {}
    public function errors($doc) {
        $out = [];
        foreach (($doc['questions'] ?? []) as $q) {
            $stem = '';
            $blocks = ($q['learner']['stem'] ?? []);
            if (is_array($blocks)) {
                foreach ($blocks as $block) {
                    foreach ((($block['content'] ?? [])) as $c) {
                        $stem .= ($c['text'] ?? '');
                    }
                }
            }
            if ($stem !== '') {
                $out[] = 'question ' . ($q['question_key'] ?? '?')
                    . ' stem fails: ' . $stem;
            }
        }
        return $out;
    }
}
"""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.site = self.base / (EXAM + ".site-format.v2.json")
        self.site.write_text(json.dumps(_site_doc(), indent=2),
                             encoding="utf-8")
        self.stub = self.base / "StubValidator.php"
        self.stub.write_text(self.STUB, encoding="utf-8")
        self.detail = self.base / "php-detail.json"

    def tearDown(self):
        self.tmp.cleanup()

    def test_php_wrapper_stdout_has_zero_phrase_hits(self):
        result = subprocess.run(
            ["php", str(PHP_WRAPPER), "--schema", str(PIN_SCHEMA),
             "--validator", str(self.stub),
             "--detail-out", str(self.detail), str(self.site)],
            capture_output=True, text=True)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        out = result.stdout + result.stderr
        phrases = leak.collect_phrases(self.site, None, None)
        found = leak.scan_text(out, phrases)
        self.assertEqual(found["phrase_hits"], 0, out)
        self.assertEqual(found["secret_hits"], 0, out)
        assert_no_exam_words(self, out, "php wrapper stdout")
        self.assertIn("FAIL ", out)
        self.assertIn("3 issues, 4 questions", out)
        detail = json.loads(self.detail.read_text(encoding="utf-8"))
        blob = json.dumps(detail["files"][0]["errors"])
        self.assertIn(STEM, blob)


class PublicSummaryAfterValidatorFailureTests(unittest.TestCase):
    """The public summary of a validator-failure run is codes only."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.reports = self.base / "out" / EXAM / "phase-reports"
        self.reports.mkdir(parents=True)
        self.export = self.base / "out" / EXAM / "export"
        self.export.mkdir(parents=True)
        (self.reports / "research-worklist.json").write_text(
            json.dumps({"exported_question_count": 0, "held": []}),
            encoding="utf-8")
        (self.reports / "domain-mapping.json").write_text(
            json.dumps({"status": "mapped", "unmapped_count": 0}),
            encoding="utf-8")
        (self.export / "cannot-convert.json").write_text(json.dumps([
            {"question_key": EXAM + "-q001",
             "reason": "ocr_low; missing word 'quarkonium'; stem: %s" % STEM},
        ]), encoding="utf-8")
        (self.base / "out" / EXAM / "validate-site.json").write_text(
            json.dumps({"pass": False,
                        "failures": ["validate_question_v2.py exit 1"],
                        "held": [
                            {"id": EXAM + "-q005",
                             "reason": "held_source_image; restore " + MEDIA,
                             "stage": "validate_site",
                             "fix_hint": "Restore the exhibit image "
                                         + MEDIA + " in the run media"},
                        ]}), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def test_summary_and_printed_log_carry_codes_only(self):
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            rtp._write_public_summary(
                self.reports, EXAM, {}, "failed", 1, "validate_site")
        text = (self.reports / "public-summary.json").read_text(
            encoding="utf-8")
        assert_no_exam_words(self, text, "public-summary.json")
        assert_no_exam_words(self, buf.getvalue(), "printed public summary")
        summary = json.loads(text)
        self.assertEqual(summary["run_failed_step"], "validate_site")
        reasons = [e["reason"] for e in summary["held_items"]]
        self.assertEqual(reasons, ["ocr_low", "held_source_image"])
        for entry in summary["held_items"]:
            self.assertNotIn(MEDIA, entry["fix_hint"])
        self.assertEqual(summary["held_count"], 2)


if __name__ == "__main__":
    unittest.main()
