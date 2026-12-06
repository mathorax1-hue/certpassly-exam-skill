"""Tests for ORDER-008 Phase A patches p018-p022 (skill 0.2.44).

p018: the validation gate runs each question against its vendored site
  type file (29 files from docs/musi/site-types/04ff67b84/), the way the
  site TypeSchemaValidator does, including the PHP json_decode list rule.
  A main-schema pass is not a pass.
p019: the HTML gate rejects a string if EITHER the live 8330 pattern or
  the ad73ca751 pattern matches. Both use javascript\\s*:.
p020: Microsoft official hosts are exactly learn.microsoft.com and
  azure.microsoft.com (exact host match, not a suffix match).
p021: an OCR retry is judged recovered without the domain hold. A
  recovered item is not sent to AI fallback only because of the
  domain hold. (0.2.79 p066 supersedes the p021 hold itself: a
  domain-only hold is no longer a hold, so the recovered item
  exports, with the OCR reason kept on the gate record.)
p022: validate_site reports failures but does not stop the rest of the
  run. The file is not import-ready, and fingerprint, worklist and
  domain map still run.

All fixtures here are synthetic; no real exam text is used. Skipped
unless a patched upstream checkout is available (CERTPASSLY_UPSTREAM
or skill/vendor/certpassly-exam-pipeline).
"""
import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from types import SimpleNamespace
from unittest import mock

ROOT = Path(__file__).resolve().parents[1]


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "build_technical_export.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "build_technical_export.py").is_file():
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


BTE = _load("build_technical_export") if UP is not None else None
VAL = _load("validate_question_v2") if UP is not None else None
RP = _load("run_pipeline") if UP is not None else None

STEM = [{"type": "paragraph", "content": [{"text": "Choose the correct answer."}]}]
SLOTS = [{"id": "slot-0", "label": "s1"}, {"id": "slot-1", "label": "s2"}]


@unittest.skipUnless(VAL is not None, "no upstream checkout")
class TypeSchemasGateTests(unittest.TestCase):
    """p018: the gate validates against the vendored site type files."""

    def test_load_type_schemas_has_29_files(self):
        schemas = VAL.load_type_schemas()
        self.assertEqual(len(schemas), 29, sorted(schemas))
        for name in ("inline_dropdown", "drag_drop", "yes_no_matrix",
                     "single_choice", "matching", "categorization"):
            self.assertIn(name, schemas)

    def test_load_type_schemas_missing_dir_raises(self):
        with self.assertRaises(RuntimeError):
            VAL.load_type_schemas(types_dir="/nonexistent-dir-xyz")

    def test_inline_dropdown_bad_shape_fails_good_shape_passes(self):
        schemas = VAL.load_type_schemas()
        main_schema = VAL.load_schema()
        bad = {"question_key": "q1", "version": 1, "type": "inline_dropdown",
               "domain": "Test Domain",
               "learner": {"stem": STEM, "choices": [[{"type": "paragraph", "content": [{"text": "a"}]}]]},
               "answer": {"answer_key": [1], "status": "owner_key"}}
        errs = VAL.check_type_schema(bad, "$.questions[0]", schemas, main_schema)
        self.assertEqual(len(errs), 2, errs)
        self.assertTrue(any("interaction" in e for e in errs), errs)
        self.assertTrue(any("not of type 'object'" in e for e in errs), errs)
        good = {"question_key": "q2", "version": 1, "type": "inline_dropdown",
                "domain": "Test Domain",
                "learner": {"stem": STEM, "interaction": {"cloze": {
                    "segments": [{"blank": "b1"}],
                    "blanks": [{"id": "b1", "label": "blank 1", "kind": "dropdown",
                                "options": [{"id": "o1", "text": "a"}, {"id": "o2", "text": "b"}]}]}}},
                "answer": {"answer_key": {"b1": "o2"}, "status": "owner_key"}}
        self.assertEqual(VAL.check_type_schema(good, "$.questions[0]", schemas, main_schema), [])

    def test_drag_drop_numeric_keys_fail_php_list_rule(self):
        schemas = VAL.load_type_schemas()
        main_schema = VAL.load_schema()
        bad = {"question_key": "q5", "version": 1, "type": "drag_drop",
               "domain": "Test Domain",
               "learner": {"stem": STEM, "choices": [STEM, STEM],
                           "interaction": {"drag_slots": SLOTS}},
               "answer": {"answer_key": {"0": "0", "1": "1", "2": "2", "3": "3"},
                          "status": "owner_key"}}
        errs = VAL.check_type_schema(bad, "$.questions[0]", schemas, main_schema)
        self.assertTrue(any("must be object" in e and "PHP" in e for e in errs), errs)
        good = dict(bad)
        good["answer"] = {"answer_key": {"item-0": "slot-0", "item-1": "slot-1"},
                          "status": "owner_key"}
        self.assertEqual(VAL.check_type_schema(good, "$.questions[0]", schemas, main_schema), [])

    def test_unknown_type_is_reported(self):
        schemas = VAL.load_type_schemas()
        main_schema = VAL.load_schema()
        q = {"question_key": "q9", "version": 1, "type": "not_a_real_type",
             "domain": "Test Domain",
             "learner": {"stem": STEM},
             "answer": {"answer_key": [0], "status": "owner_key"}}
        errs = VAL.check_type_schema(q, "$.questions[0]", schemas, main_schema)
        self.assertTrue(any("no site type schema" in e for e in errs), errs)

    def test_validate_doc_runs_type_schema_gate(self):
        # A doc whose only problem is the type shape must fail, even
        # though the main schema passes.
        doc = {
            "exam": {"vendor": "Example Vendor", "certification": "Example Certification",
                     "exam_code": "EX-TEST", "name": "Test exam"},
            "questions": [{
                "question_key": "q1", "version": 1, "type": "inline_dropdown",
                "domain": "Test Domain",
                "learner": {"stem": STEM, "choices": [[{"type": "paragraph", "content": [{"text": "a"}]}]]},
                "answer": {"answer_key": [1], "status": "owner_key"},
            }],
        }
        errs = VAL.validate_doc(doc, VAL.load_schema(), VAL.load_registry())
        self.assertTrue(any("interaction" in e for e in errs), errs)


@unittest.skipUnless(BTE is not None, "no upstream checkout")
class RetryDomainHoldTests(unittest.TestCase):
    """p021: judge OCR recovery without the domain hold."""

    def test_domain_only_hold(self):
        self.assertTrue(BTE._domain_only_hold({"reason": "domain_unmapped"}))
        self.assertTrue(BTE._domain_only_hold(
            {"reason": "domain_unmapped; DRAG DROP with numbered items and lettered slots in the text"}))
        self.assertFalse(BTE._domain_only_hold({"reason": "OCR overall confidence 94.1 is below 95"}))
        self.assertFalse(BTE._domain_only_hold({"reason": ""}))
        self.assertFalse(BTE._domain_only_hold({}))
        self.assertFalse(BTE._domain_only_hold(None))

    def test_retry_recovered(self):
        q = {"question_key": "q1"}
        self.assertTrue(BTE._retry_recovered(None, q))
        self.assertTrue(BTE._retry_recovered({"reason": "domain_unmapped"}, q))
        self.assertTrue(BTE._retry_recovered(
            {"reason": "domain_unmapped; Yes/No statement grid from OCR or layout"}, q))
        self.assertFalse(BTE._retry_recovered({"reason": "OCR overall confidence 94.1 is below 95"}, q))
        self.assertFalse(BTE._retry_recovered(None, None))
        self.assertFalse(BTE._retry_recovered({"reason": "domain_unmapped"}, None))

    def test_adopt_recovered_domain_only_exports_and_keeps_recovered_reason(self):
        hold = {"question_key": "q1", "reason": "OCR overall confidence 94.1 is below 95"}
        hold2 = {"question_key": "q1", "reason": "domain_unmapped; Yes/No statement grid from OCR or layout"}
        q2 = {"question_key": "q1", "type": "yes_no_matrix"}
        q, h, _r, g = BTE._adopt_recovered(hold, hold2, q2, {}, {})
        self.assertEqual(q, q2)
        # 0.2.79 p066 supersedes the p021 domain hold: a domain-only
        # hold is no longer a hold, so the recovered item exports.
        # The OCR reason it recovered from stays on the gate record,
        # so the recovery is still visible in the fidelity row.
        self.assertIsNone(h)
        self.assertEqual(g.get("recovered_from"), "OCR overall confidence 94.1 is below 95")
        # No hold is left, so no AI fallback fires on it.
        sys.path.insert(0, str(UP / "scripts"))
        import ocr_retry
        self.assertFalse(ocr_retry.is_ocr_hold(
            h, {"ocr_agree": True, "ocr_min_word_confidence": 96.0, "ocr_overall_confidence": 97.0}))

    def test_adopt_recovered_none_hold_is_full_recovery(self):
        q2 = {"question_key": "q1"}
        q, h, _r, _g = BTE._adopt_recovered({"reason": "OCR overall confidence 94.1 is below 95"},
                                            None, q2, {}, {})
        self.assertEqual(q, q2)
        self.assertIsNone(h)


@unittest.skipUnless(RP is not None, "no upstream checkout")
class ValidateSiteNonfatalTests(unittest.TestCase):
    """p022: validate_site reports failures but does not stop the run."""

    def _site_doc(self, with_relative_media=True):
        q = {"question_key": "TEST-q001", "version": 1, "type": "single_choice",
             "domain": "Test Domain",
             "learner": {"stem": STEM},
             "answer": {"answer_key": [0], "status": "owner_key"}}
        if with_relative_media:
            q["learner"]["media"] = [{"url": "/storage/TEST/media/p-1.png", "kind": "image"}]
        return {"exam": {"vendor": "Example Vendor", "certification": "Example Certification",
                         "exam_code": "TEST", "name": "Test exam"},
                "questions": [q]}

    def _skill_root_with_unmatchable_resolver(self, tmp):
        # Build a temp skill-root-shaped dir whose resolver can verify
        # no file at all: the expected-hash constant is replaced by a
        # hash no file has, and no vendored copy exists under the temp
        # root. This simulates a tree where the 04ff file was never
        # vendored, now that the real skill tree has it (ORDER-010).
        resolver_src = (ROOT / "scripts" / "site_schema.py").read_text(encoding="utf-8")
        resolver_src = resolver_src.replace(
            "a946be9df045ee5c335b56a91723c81dfd10242d06af4f70436d2cbde2d8c55d", "0" * 64)
        skill_root = Path(tmp) / "skill-root"
        (skill_root / "scripts").mkdir(parents=True)
        (skill_root / "scripts" / "site_schema.py").write_text(resolver_src, encoding="utf-8")
        return str(skill_root)

    def test_validate_site_without_04ff_schema_exits_2(self):
        # ORDER-009 Phase A item 1 (p032): the gate refuses to run
        # against any schema but the live 04ff file. With no 04ff file
        # supplied and none vendored, the stage fails fast with exit 2
        # and names the missing file; no validate-site.json is written.
        # The resolver is found through CERTPASSLY_RECEIPT_SKILL_ROOT
        # (ORDER-014B item 1, p045), so the test points it at a temp
        # skill root whose resolver can verify nothing (see
        # _skill_root_with_unmatchable_resolver).
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out" / "TEST"
            out.mkdir(parents=True)
            (out / "TEST.site-format.v2.json").write_text(
                json.dumps(self._site_doc(True)), encoding="utf-8")
            RP.paths.set_root(tmp)
            skill_root = self._skill_root_with_unmatchable_resolver(tmp)
            env = {"CERTPASSLY_RECEIPT_SKILL_ROOT": skill_root}
            try:
                opts = SimpleNamespace()
                logf = io.StringIO()
                with mock.patch.dict(os.environ, env, clear=False):
                    os.environ.pop("CERTPASSLY_SITE_SCHEMA", None)
                    with self.assertRaises(SystemExit) as cm:
                        RP.stage_validate_site(opts, logf, "TEST")
                self.assertEqual(cm.exception.code, 2)
                self.assertIn("04ff", logf.getvalue())
                self.assertFalse((out / "validate-site.json").is_file())
            finally:
                RP.paths.set_root(os.getcwd())

    def _schema_with_matching_hash(self, tmp):
        # Build a temp skill-root-shaped dir whose resolver accepts a
        # temp copy of the pin schema: the resolver file is copied with
        # its expected-hash constant replaced by the temp file's hash.
        # This exercises the real resolve path without depending on the
        # real 04ff bytes.
        schema_src = ROOT / "vendor" / "certpassly-exam-pipeline" / "reference" / "site-format" / "v2" / "question.schema.json"
        schema_bytes = schema_src.read_bytes()
        schema_path = Path(tmp) / "schema.json"
        schema_path.write_bytes(schema_bytes)
        digest = hashlib.sha256(schema_bytes).hexdigest()
        resolver_src = (ROOT / "scripts" / "site_schema.py").read_text(encoding="utf-8")
        resolver_src = resolver_src.replace(
            "a946be9df045ee5c335b56a91723c81dfd10242d06af4f70436d2cbde2d8c55d", digest)
        skill_root = Path(tmp) / "skill-root"
        (skill_root / "scripts").mkdir(parents=True)
        (skill_root / "scripts" / "site_schema.py").write_text(resolver_src, encoding="utf-8")
        # The stage also resolves a pipeline config through the skill
        # root (vendor config/pipeline.example.yaml); copy it so the
        # temp root behaves like the real one.
        (skill_root / "config").mkdir(parents=True)
        example = ROOT / "vendor" / "certpassly-exam-pipeline" / "config" / "pipeline.example.yaml"
        (skill_root / "config" / "pipeline.example.yaml").write_bytes(example.read_bytes())
        return str(skill_root), str(schema_path)

    def test_validate_site_failure_does_not_raise_and_writes_report(self):
        # ORDER-019 addendum (p056): the site ruling keeps relative
        # links, so the /storage/ url in this fixture passes the M1
        # pattern check now; the stage still fails, because the M2
        # file check finds no exhibit file in the temp dir (there is
        # no media/src folder next to the site file). The failure is
        # still reported, not fatal, and the pipeline continues.
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out" / "TEST"
            out.mkdir(parents=True)
            (out / "TEST.site-format.v2.json").write_text(
                json.dumps(self._site_doc(True)), encoding="utf-8")
            RP.paths.set_root(tmp)
            skill_root, schema_path = self._schema_with_matching_hash(tmp)
            env = {"CERTPASSLY_RECEIPT_SKILL_ROOT": skill_root,
                   "CERTPASSLY_SITE_SCHEMA": schema_path}
            try:
                opts = SimpleNamespace()
                logf = io.StringIO()
                # Must not raise SystemExit: the failure is reported,
                # and the pipeline continues to package.
                with mock.patch.dict(os.environ, env):
                    RP.stage_validate_site(opts, logf, "TEST")
                report = json.loads((out / "validate-site.json").read_text(encoding="utf-8"))
                self.assertFalse(report["pass"])
                self.assertFalse(report["import_ready"])
                self.assertTrue(report["failures"])
                self.assertIn("TEST", getattr(opts, "validate_site_failures", []))
            finally:
                RP.paths.set_root(os.getcwd())

    def test_validate_site_missing_file_still_exits(self):
        with tempfile.TemporaryDirectory() as tmp:
            RP.paths.set_root(tmp)
            try:
                opts = SimpleNamespace()
                logf = io.StringIO()
                with self.assertRaises(SystemExit) as cm:
                    RP.stage_validate_site(opts, logf, "TEST")
                self.assertEqual(cm.exception.code, 2)
            finally:
                RP.paths.set_root(os.getcwd())


if __name__ == "__main__":
    unittest.main()
