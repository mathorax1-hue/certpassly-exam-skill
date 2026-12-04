"""Tests for scripts/check_site_sync.py.

All fixtures are synthetic and live in temp dirs. No vendor checkout and
no site files are needed, so these tests run in public CI. No real exam
text, no question text, no answer keys.
"""
import copy
import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import check_site_sync as sync  # noqa: E402


def _registry(types, top_blocks=None):
    reg = {"site_format_version": "v2", "types": types}
    for block in top_blocks or []:
        reg[block] = {}
    return reg


def _type(enabled, publishable, reviewer=False, sandbox=None, auto=None):
    entry = {"enabled": enabled, "publishable": publishable}
    if reviewer:
        entry["reviewer_graded"] = True
    if sandbox is not None:
        entry["requires_sandbox"] = sandbox
    if auto is not None:
        entry["auto_grade"] = auto
    return entry


def _synced_registry():
    types = {}
    for name, want in sync.SITE_TRUTH.items():
        types[name] = _type(want["enabled"], want["publishable"],
                            reviewer=bool(want["reviewer_graded"]),
                            sandbox=want["requires_sandbox"],
                            auto=want["auto_grade"])
    reg = _registry(types)
    for block, value in sync.SITE_BLOCKS.items():
        # Deep copy: the test mutates reg blocks, and must not mutate
        # the module constant SITE_BLOCKS.
        reg[block] = copy.deepcopy(value)
    return reg


def _synced_schema():
    return {"$defs": {
        "media": {"properties": {"url": {}, "alt": {}, "kind": {}, "captions": {}}},
        "interaction": {"properties": {"child_type": {}, "testlet_group": {}}},
        "answer": {"properties": {"unscored": {}}},
    }}


SITE_PHP = """<?php
return [
  'schema_version' => 'question.v1',
  'aliases' => ['multiple_choice' => 'multiple_select'],
  'types' => [
    'single_choice' => ['enabled' => true, 'publishable' => true, 'auto_grade' => true],
    'long_answer' => ['enabled' => true, 'publishable' => false, 'reviewer_graded' => true, 'auto_grade' => false],
    'sectioned_delivery' => ['enabled' => false, 'publishable' => false, 'auto_grade' => false],
  ],
];
"""


class SyncCheckTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)
        self.registry_path = self.dir / "question_types.json"
        self.schema_path = self.dir / "question.schema.json"
        self.registry_path.write_text(json.dumps(_synced_registry()), encoding="utf-8")
        self.schema_path.write_text(json.dumps(_synced_schema()), encoding="utf-8")

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, **kw):
        return sync.run_sync(self.registry_path, self.schema_path, **kw)

    def test_synced_registry_passes(self):
        report = self._run(site_config=None, site_schema=None, site_commit="04ff67b84")
        self.assertTrue(report["in_sync"], report["drift"])
        self.assertEqual(report["counts_ours"], sync.EXPECTED_COUNTS)
        self.assertEqual(report["counts_site"], sync.EXPECTED_COUNTS)
        self.assertEqual(report["site_commit"], "04ff67b84")

    def test_flipped_publishable_is_drift(self):
        reg = _synced_registry()
        reg["types"]["active_screen"]["publishable"] = False
        self.registry_path.write_text(json.dumps(reg), encoding="utf-8")
        report = self._run(site_config=None, site_schema=None, site_commit="04ff67b84")
        self.assertFalse(report["in_sync"])
        self.assertIn({"type": "active_screen", "field": "publishable", "where": "ours"},
                      report["drift"])

    def test_missing_type_is_drift(self):
        reg = _synced_registry()
        del reg["types"]["audio_response"]
        self.registry_path.write_text(json.dumps(reg), encoding="utf-8")
        report = self._run(site_config=None, site_schema=None, site_commit="04ff67b84")
        self.assertFalse(report["in_sync"])
        self.assertIn({"type": "audio_response", "field": "missing_type", "where": "ours"},
                      report["drift"])

    def test_missing_top_block_is_drift(self):
        reg = _synced_registry()
        del reg["adaptive"]
        self.registry_path.write_text(json.dumps(reg), encoding="utf-8")
        report = self._run(site_config=None, site_schema=None, site_commit="04ff67b84")
        self.assertFalse(report["in_sync"])
        self.assertIn({"type": "(registry)", "field": "missing_top_block:adaptive", "where": "ours"},
                      report["drift"])

    def test_wrong_top_block_value_is_drift(self):
        # The check compares helper block values, not just presence.
        reg = _synced_registry()
        reg["adaptive"]["start"] = "easy"
        self.registry_path.write_text(json.dumps(reg), encoding="utf-8")
        report = self._run(site_config=None, site_schema=None, site_commit="04ff67b84")
        self.assertFalse(report["in_sync"])
        self.assertIn({"type": "(registry)", "field": "top_block_value:adaptive", "where": "ours"},
                      report["drift"])

    def test_reveal_block_key_is_sealed_feedback_modes(self):
        # The site key is sealed_feedback_modes, not sealed_modes.
        reg = _synced_registry()
        self.assertEqual(reg["reveal"]["sealed_feedback_modes"], ["timed_exam"])
        self.assertNotIn("sealed_modes", reg["reveal"])

    def test_missing_schema_field_is_drift(self):
        schema = _synced_schema()
        del schema["$defs"]["answer"]["properties"]["unscored"]
        self.schema_path.write_text(json.dumps(schema), encoding="utf-8")
        report = self._run(site_config=None, site_schema=None, site_commit="04ff67b84")
        self.assertFalse(report["in_sync"])
        self.assertIn({"type": "(schema)", "field": "missing_field:$defs.answer.properties.unscored",
                       "where": "ours"}, report["drift"])

    def test_reviewer_graded_false_may_be_written_or_omitted(self):
        # A type the truth says is not reviewer graded may carry the
        # field as false, or omit it. Both are in sync.
        reg = _synced_registry()
        reg["types"]["single_choice"]["reviewer_graded"] = False
        self.registry_path.write_text(json.dumps(reg), encoding="utf-8")
        report = self._run(site_config=None, site_schema=None, site_commit="04ff67b84")
        self.assertTrue(report["in_sync"], report["drift"])
        del reg["types"]["single_choice"]["reviewer_graded"]
        self.registry_path.write_text(json.dumps(reg), encoding="utf-8")
        report = self._run(site_config=None, site_schema=None, site_commit="04ff67b84")
        self.assertTrue(report["in_sync"], report["drift"])

    def test_live_site_config_is_parsed_and_checked(self):
        site_config = self.dir / "question_types.php"
        site_config.write_text(SITE_PHP, encoding="utf-8")
        site_schema = self.dir / "site.schema.json"
        site_schema.write_text("{}", encoding="utf-8")
        report = self._run(site_config=site_config, site_schema=site_schema,
                           site_commit="04ff67b84")
        # The tiny synthetic site has only 3 types, so the embedded truth
        # (32 types) drifts from it. That is the check working.
        self.assertFalse(report["in_sync"])
        self.assertEqual(report["site_question_types_sha256"],
                         hashlib.sha256(SITE_PHP.encode()).hexdigest())
        self.assertEqual(report["site_schema_sha256"],
                         hashlib.sha256(b"{}").hexdigest())
        self.assertEqual(report["counts_site"],
                         {"types": 3, "publishable": 1, "staging": 1, "blocked": 1})

    def test_parse_site_config_reads_flags(self):
        live = sync.parse_site_config(SITE_PHP)
        self.assertEqual(len(live), 3)
        self.assertTrue(live["single_choice"]["enabled"])
        self.assertTrue(live["single_choice"]["publishable"])
        self.assertFalse(live["long_answer"]["publishable"])
        self.assertTrue(live["long_answer"]["reviewer_graded"])
        self.assertFalse(live["sectioned_delivery"]["enabled"])

    def test_parse_site_config_ignores_helper_blocks(self):
        # Helper blocks after the types array (reveal, choose_n_words,
        # adaptive, audio_capture, answer_fields) are not types. A greedy
        # regex would count them and report 37 types instead of 32.
        php = """<?php
return [
  'schema_version' => 'question.v1',
  'aliases' => ['multiple_choice' => 'multiple_select'],
  'types' => [
    'single_choice' => ['enabled' => true, 'publishable' => true],
    'long_answer' => ['enabled' => true, 'publishable' => false],
  ],
  'reveal' => ['sealed_modes' => ['never'], 'answer_fields' => ['answer_key']],
  'choose_n_words' => ['min' => 1],
  'adaptive' => ['levels' => ['easy', 'medium', 'hard', 'expert']],
  'audio_capture' => ['max_seconds' => 120],
  'answer_fields' => ['answer_key', 'explanation'],
];
"""
        live = sync.parse_site_config(php)
        self.assertEqual(sorted(live.keys()), ["long_answer", "single_choice"])
        self.assertEqual(sync.count_types(live),
                         {"types": 2, "publishable": 1, "staging": 1, "blocked": 0})

    def test_registry_hash_mode_matches(self):
        report = self._run(site_config=None, site_schema=None, site_commit="04ff67b84")
        report_path = self.dir / "sync-report.json"
        report_path.write_text(json.dumps(report), encoding="utf-8")
        result = sync.check_registry_hash(self.registry_path, report_path)
        self.assertTrue(result["match"])
        self.assertEqual(result["actual"], report["our_registry_sha256"])

    def test_registry_hash_mode_mismatch(self):
        report = self._run(site_config=None, site_schema=None, site_commit="04ff67b84")
        report["our_registry_sha256"] = "0" * 64
        report_path = self.dir / "sync-report.json"
        report_path.write_text(json.dumps(report), encoding="utf-8")
        result = sync.check_registry_hash(self.registry_path, report_path)
        self.assertFalse(result["match"])

    def test_report_has_no_site_code(self):
        report = self._run(site_config=None, site_schema=None, site_commit="04ff67b84")
        text = json.dumps(report)
        self.assertNotIn("return", text)
        self.assertNotIn("<?php", text)


class SchemaIs04ffTests(unittest.TestCase):
    """ORDER-009 Phase A item 2: the CLI fails when our schema is not
    the live 04ff file. The hash check lives in main(), not run_sync(),
    so run_sync() on synthetic inputs is unchanged."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def test_matching_hash_passes(self):
        fixture = self.dir / "question.schema.json"
        fixture.write_text(json.dumps({"synthetic": True}), encoding="utf-8")
        expected = hashlib.sha256(fixture.read_bytes()).hexdigest()
        self.assertIsNone(sync.check_schema_is_04ff(fixture, expected))

    def test_pin_working_tree_schema_is_not_04ff(self):
        vendor_schema = ROOT / "vendor" / "certpassly-exam-pipeline" / "reference" / "site-format" / "v2" / "question.schema.json"
        drift = sync.check_schema_is_04ff(vendor_schema)
        self.assertIsNotNone(drift)
        self.assertEqual(drift["field"], "schema_not_04ff_live_8330")
        self.assertEqual(drift["expected"], sync.SITE_MAIN_SCHEMA_SHA256_04FF)
        # The working-tree file is the patched pin schema (caa0af25...),
        # not the pristine pin file (da9331c5...) and not the 04ff file.
        self.assertEqual(drift["actual"], hashlib.sha256(vendor_schema.read_bytes()).hexdigest())
        self.assertNotEqual(drift["actual"], drift["expected"])

    def test_cli_default_schema_path_passes(self):
        # ORDER-011 item 6: the default --schema is the vendored live
        # 04ff file, so a run with no --schema is in sync. The old
        # test asserted exit 1 because the default was the pin copy.
        import contextlib
        import io
        report_path = self.dir / "sync-report.json"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = sync.main(["--report", str(report_path)])
        self.assertEqual(code, 0)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertTrue(report["in_sync"])
        self.assertEqual(report["drift"], [])

    def test_cli_explicit_pin_schema_fails(self):
        # ORDER-010: the hash gate also applies to an explicit
        # --schema. The patched pin schema is not the site copy, so
        # the run fails with the same drift record as the default.
        import contextlib
        import io
        vendor_schema = ROOT / "vendor" / "certpassly-exam-pipeline" / "reference" / "site-format" / "v2" / "question.schema.json"
        report_path = self.dir / "sync-report.json"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = sync.main(["--schema", str(vendor_schema),
                              "--report", str(report_path)])
        self.assertEqual(code, 1)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        fields = [d["field"] for d in report["drift"]]
        self.assertIn("schema_not_04ff_live_8330", fields)
        self.assertFalse(report["in_sync"])

    def test_cli_explicit_04ff_schema_passes(self):
        # ORDER-010: with the vendored live 04ff file as --schema,
        # the schema check passes and the whole run is in sync.
        import contextlib
        import io
        vendored = ROOT / "docs" / "musi" / "site-types" / "04ff67b84" / "question.schema.json"
        self.assertTrue(sync.check_schema_is_04ff(vendored) is None)
        report_path = self.dir / "sync-report.json"
        buf = io.StringIO()
        with contextlib.redirect_stdout(buf):
            code = sync.main(["--schema", str(vendored),
                              "--report", str(report_path)])
        self.assertEqual(code, 0)
        report = json.loads(report_path.read_text(encoding="utf-8"))
        self.assertTrue(report["in_sync"])
        self.assertEqual(report["drift"], [])


class CountsTests(unittest.TestCase):
    def test_site_truth_counts_are_32_28_1_3(self):
        self.assertEqual(sync.count_types(sync.SITE_TRUTH), sync.EXPECTED_COUNTS)
        self.assertEqual(len(sync.SITE_TRUTH), 32)

    def test_staging_is_only_long_answer(self):
        staging = [k for k, t in sync.SITE_TRUTH.items()
                   if t["enabled"] and not t["publishable"]]
        self.assertEqual(staging, ["long_answer"])

    def test_blocked_are_only_the_three_delivery_modes(self):
        blocked = sorted(k for k, t in sync.SITE_TRUTH.items() if not t["enabled"])
        self.assertEqual(blocked, ["adaptive_delivery", "sectioned_delivery", "unscored_pretest"])

    def test_reviewer_graded_types(self):
        graded = sorted(k for k, t in sync.SITE_TRUTH.items() if t["reviewer_graded"])
        self.assertEqual(graded, ["audio_response", "code_answer",
                                  "lab_task", "long_answer", "simulation_ui",
                                  "terminal_task"])


if __name__ == "__main__":
    unittest.main()
