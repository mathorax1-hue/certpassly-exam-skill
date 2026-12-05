"""Tests for ORDER-007 patches p012, p013, p015 (skill 0.2.43).

p012: inline_dropdown keeps the cloze shape the site type schema requires.
  site_inline_dropdown no longer removes the cloze, writes learner.choices
  and sets answer_key to a list. The cloze and the object key stay.
p013: drag_drop, matching and categorization keys use stable string ids.
  A JSON object whose keys are the consecutive strings "0","1","2",... is
  read by PHP json_decode as a list, so the site rejects the key as not an
  object. item-<i> -> slot-<j> (drag_drop, categorization) and
  item-<i> -> target-<j> (matching) keep the same pairing and stay an
  object after PHP json_decode.
p015: the site HTML pattern after EXAM-009. "< 5" is not a tag;
  "<b>" and "javascript:" still fail. option_explanations must not appear
  inside learner. ORDER-008 Phase A (p019): the gate rejects a string if
  EITHER the live 8330 pattern or the ad73ca751 pattern matches, so "<!"
  is held (live 8330 matches it) even though the ad73 pattern alone
  does not, and "javascript :" fails (both use javascript\s*:).

All fixtures here are synthetic; no real exam text is used. Skipped
unless a patched upstream checkout is available (CERTPASSLY_UPSTREAM
or skill/vendor/certpassly-exam-pipeline).
"""
import json
import os
import subprocess
import sys
import unittest
from pathlib import Path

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
TS = _load("text_structures") if UP is not None else None
VAL = _load("validate_question_v2") if UP is not None else None
EX = _load("export_question_v2") if UP is not None else None
FID = _load("fidelity") if UP is not None else None


def _php_is_list(json_text):
    """True when PHP json_decode reads the JSON value as a list."""
    code = (
        "$v = json_decode($argv[1], true);"
        "echo is_array($v) && array_is_list($v) ? 'list' : 'object';"
    )
    out = subprocess.run(
        ["php", "-r", code, json_text],
        capture_output=True, text=True, timeout=30)
    if out.returncode != 0:
        raise RuntimeError("php failed: %s" % out.stderr.strip())
    return out.stdout.strip() == "list"


@unittest.skipUnless(BTE is not None, "no upstream checkout")
class InlineDropdownClozeTests(unittest.TestCase):
    def test_site_inline_dropdown_keeps_cloze_and_object_key(self):
        q = {
            "question_key": "q001",
            "type": "inline_dropdown",
            "learner": {
                "stem": [{"type": "paragraph", "content": [{"text": "Pick one."}]}],
                "interaction": {
                    "cloze": {
                        "segments": [{"text": "The score is "}, {"blank": "b1"}, {"text": "."}],
                        "blanks": [{
                            "id": "b1", "label": "Answer box 1", "kind": "dropdown",
                            "options": [
                                {"id": "o1", "text": "one"},
                                {"id": "o2", "text": "two"},
                            ],
                        }],
                    },
                },
            },
            "answer": {"answer_key": {"b1": "o2"}, "status": "owner_key"},
        }
        out = BTE.site_inline_dropdown(q)
        self.assertEqual(out, q)
        self.assertIn("interaction", out["learner"])
        self.assertIn("cloze", out["learner"]["interaction"])
        self.assertEqual(out["answer"]["answer_key"], {"b1": "o2"})
        self.assertNotIn("choices", out["learner"])

    def test_site_inline_dropdown_leaves_other_types_alone(self):
        q = {"question_key": "q002", "type": "single_choice", "learner": {}, "answer": {}}
        self.assertEqual(BTE.site_inline_dropdown(q), q)


@unittest.skipUnless(TS is not None, "no upstream checkout")
class StringIdKeyTests(unittest.TestCase):
    def _matching_item(self):
        return {
            "question_key": "q1",
            "stem": "Match each item to its pair.",
            "source_text": "Match each item to its pair.\n1. Alpha\n2. Beta",
            "options": {"A": "one", "B": "two"},
            "answer_raw": "1-B, 2-A",
        }

    def test_matching_key_uses_string_ids(self):
        st, why, _strong = TS.detect(self._matching_item())
        self.assertIsNotNone(st, why)
        self.assertEqual(st["type"], "matching")
        key = st["key"]
        self.assertEqual(set(key), {"item-0", "item-1"})
        self.assertTrue(all(v.startswith("target-") for v in key.values()))
        # Same pairing as the numeric shape: item 0 -> target 1, item 1 -> target 0.
        self.assertEqual(key, {"item-0": "target-1", "item-1": "target-0"})
        self.assertFalse(_php_is_list(json.dumps(key)))

    def test_categorization_key_uses_string_ids(self):
        item = {
            "question_key": "q1",
            "stem": "Categorize each item.",
            "source_text": "Categorize each item.\n1. Alpha\n2. Beta",
            "options": {"A": "Group X", "B": "Group Y"},
            "answer_raw": "1-A, 2-B",
        }
        st, why, _strong = TS.detect(item)
        self.assertIsNotNone(st, why)
        self.assertEqual(st["type"], "categorization")
        key = st["key"]
        self.assertEqual(set(key), {"item-0", "item-1"})
        self.assertTrue(all(v.startswith("slot-") for v in key.values()))
        self.assertFalse(_php_is_list(json.dumps(key)))

    def test_numeric_keys_would_be_a_php_list(self):
        # The test is meaningful only if the old shape really fails.
        self.assertTrue(_php_is_list(json.dumps({"0": "0", "1": "1", "2": "2", "3": "3"})))
        self.assertFalse(_php_is_list(json.dumps({"item-0": "slot-0", "item-1": "slot-1"})))


@unittest.skipUnless(FID is not None, "no upstream checkout")
class FidelityStringIdKeyTests(unittest.TestCase):
    """The fidelity gate must accept the string-id key shape (p013).

    Before this fix the gate held every drag_drop item with
    "drag_drop key must place every item" because it expected numeric
    string keys, which PHP reads as a list.
    """

    def _drag_drop_question(self, key):
        return {
            "question_key": "q1",
            "learner": {
                "stem": "Drag each item to its slot.",
                "choices": ["Alpha", "Beta"],
                "interaction": {"drag_slots": ["Slot A", "Slot B"]},
            },
            "answer": {"answer_key": key},
        }

    def test_drag_drop_string_id_key_passes(self):
        ok, reasons = FID.interaction_agrees(
            "drag_drop", self._drag_drop_question(
                {"item-0": "slot-0", "item-1": "slot-1"}))
        self.assertTrue(ok, reasons)

    def test_drag_drop_numeric_key_fails(self):
        ok, reasons = FID.interaction_agrees(
            "drag_drop", self._drag_drop_question({"0": "0", "1": "1"}))
        self.assertFalse(ok)
        self.assertTrue(any("must place every item" in r for r in reasons), reasons)

    def test_drag_drop_slot_that_does_not_exist_fails(self):
        ok, reasons = FID.interaction_agrees(
            "drag_drop", self._drag_drop_question(
                {"item-0": "slot-0", "item-1": "slot-9"}))
        self.assertFalse(ok)
        self.assertTrue(any("does not exist" in r for r in reasons), reasons)

    def test_matching_string_id_key_passes(self):
        q = {
            "question_key": "q1",
            "learner": {
                "stem": "Match each item to its pair.",
                "interaction": {"matching_pairs": [["Alpha", "one"], ["Beta", "two"]]},
            },
            "answer": {"answer_key": {"item-0": "target-0", "item-1": "target-1"}},
        }
        ok, reasons = FID.interaction_agrees("matching", q)
        self.assertTrue(ok, reasons)

    def test_matching_numeric_key_fails(self):
        q = {
            "question_key": "q1",
            "learner": {
                "stem": "Match each item to its pair.",
                "interaction": {"matching_pairs": [["Alpha", "one"], ["Beta", "two"]]},
            },
            "answer": {"answer_key": {"0": "0", "1": "1"}},
        }
        ok, reasons = FID.interaction_agrees("matching", q)
        self.assertFalse(ok)
        self.assertTrue(any("must name every item once" in r for r in reasons), reasons)


@unittest.skipUnless(VAL is not None and EX is not None, "no upstream checkout")
class SiteHtmlPatternTests(unittest.TestCase):
    def test_less_than_five_is_not_a_tag(self):
        # ORDER-008 addendum item 5: "< 5" is not held by the new
        # (ad73) pattern alone, and live 8330 does not match it either
        # (the character after "< " is a digit, not a letter).
        for text in ("< 5", "5 < 10", "score < 5 percent"):
            self.assertFalse(VAL.HTML_OR_SCRIPT_AD73.search(text), text)
            self.assertFalse(VAL.HTML_OR_SCRIPT_8330.search(text), text)
            self.assertFalse(VAL.HTML_OR_SCRIPT.search(text), text)
            self.assertFalse(EX.HTML_TAG_RE_AD73.search(text), text)
            self.assertFalse(EX.HTML_TAG_RE_8330.search(text), text)
            self.assertFalse(EX.HTML_TAG_RE.search(text), text)

    def test_less_than_letter_is_rejected_by_live_8330(self):
        # "a < b" is not a tag under the ad73 pattern alone, but live
        # 8330 matches "< b" (a letter after "< "), so the gate must
        # hold it. The skill must not be looser than live 8330.
        self.assertFalse(VAL.HTML_OR_SCRIPT_AD73.search("a < b"))
        self.assertTrue(VAL.HTML_OR_SCRIPT_8330.search("a < b"))
        self.assertTrue(VAL.HTML_OR_SCRIPT.search("a < b"))
        self.assertFalse(EX.HTML_TAG_RE_AD73.search("a < b"))
        self.assertTrue(EX.HTML_TAG_RE_8330.search("a < b"))
        self.assertTrue(EX.HTML_TAG_RE.search("a < b"))

    def test_bang_is_rejected_by_live_8330(self):
        # ORDER-008 addendum item 5: "<!" is not a tag under the ad73
        # pattern alone, but live 8330 matches it ("!" is in its class),
        # so the gate must hold it. The skill must not be looser than
        # live 8330.
        self.assertFalse(VAL.HTML_OR_SCRIPT_AD73.search("<!"))
        self.assertTrue(VAL.HTML_OR_SCRIPT_8330.search("<!"))
        self.assertTrue(VAL.HTML_OR_SCRIPT.search("<!"))
        self.assertFalse(EX.HTML_TAG_RE_AD73.search("<!"))
        self.assertTrue(EX.HTML_TAG_RE_8330.search("<!"))
        self.assertTrue(EX.HTML_TAG_RE.search("<!"))

    def test_real_tags_and_script_still_fail(self):
        for text in ("<b>", "<b>bold</b>", "<a href=\"x\">", "javascript:", "javascript :", "<!-- c -->", "<?xml"):
            self.assertTrue(VAL.HTML_OR_SCRIPT.search(text), text)
            self.assertTrue(EX.HTML_TAG_RE.search(text), text)

    def test_option_explanations_forbidden_in_learner(self):
        self.assertIn("option_explanations", VAL.FORBIDDEN_LEARNER_KEYS)
        q = {
            "question_key": "q1",
            "type": "single_choice",
            "learner": {"stem": [], "option_explanations": {"a": "why"}},
            "answer": {"answer_key": [0], "status": "owner_key"},
        }
        errs = VAL.check_learner_leak(q, "$.questions[0]")
        self.assertTrue(any("option_explanations" in e for e in errs), errs)


if __name__ == "__main__":
    unittest.main()


@unittest.skipUnless(BTE is not None, "no upstream checkout")
class DomainUnmappedHoldTests(unittest.TestCase):
    """ORDER-007 item 4 (p016): never write domain Unassigned into the
    site file. Without an official domain list the question is held as
    domain_unmapped and kept out of the exported site file. It stays in
    the bank as held, never deleted. A real official domain exports."""

    def _item(self):
        return {
            "question_key": "q001",
            "stem": "What is 2+2?",
            "options": {"A": "3", "B": "4", "C": "5"},
            "answer_raw": "B",
        }

    def test_unassigned_domain_holds_question(self):
        q, hold, _result, _gate = BTE.export_one(
            self._item(), {}, {}, "EXAM", "Unassigned", 40.0, fid_cfg=None)
        self.assertIsNotNone(q)
        self.assertIsNotNone(hold)
        self.assertTrue(str(hold.get("reason") or "").startswith("domain_unmapped"),
                        hold.get("reason"))

    def test_real_domain_exports_question(self):
        q, hold, _result, _gate = BTE.export_one(
            self._item(), {}, {}, "EXAM", "Real Domain", 40.0, fid_cfg=None)
        self.assertIsNotNone(q)
        self.assertIsNone(hold)
        self.assertEqual(q.get("domain"), "Real Domain")


@unittest.skipUnless(BTE is not None, "no upstream checkout")
class ResearchedStatusTests(unittest.TestCase):
    """ORDER-007 item 5 (p014): a researched key is never owner_key in the
    site file. researched_official only when every source host is an
    official vendor host for the exam; otherwise researched_unverified.
    Pixel and text keys stay owner_key."""

    def _rk_module(self):
        sys.path.insert(0, str(ROOT / "scripts"))
        import importlib.util
        spec = importlib.util.spec_from_file_location(
            "researched_keys", ROOT / "scripts" / "researched_keys.py")
        mod = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(mod)
        return mod

    def test_official_microsoft_hosts(self):
        rk = self._rk_module()
        srcs = [
            {"url": "https://learn.microsoft.com/en-us/azure/x", "quote": "q"},
            {"url": "https://azure.microsoft.com/en-us/pricing/x", "quote": "q"},
        ]
        self.assertEqual(rk.researched_status(srcs, "Microsoft"), "researched_official")

    def test_non_official_host_is_unverified(self):
        rk = self._rk_module()
        srcs = [{"url": "https://example-forum.com/x", "quote": "q"}]
        self.assertEqual(rk.researched_status(srcs, "Microsoft"), "researched_unverified")

    def test_spoof_hosts_are_unverified(self):
        # ORDER-008 addendum item 1: exact host match only. A suffix
        # match would call notmicrosoft.com and evilazure.com official,
        # and would accept techcommunity.microsoft.com and
        # portal.azure.com, which are not official documentation hosts.
        rk = self._rk_module()
        for host in ("notmicrosoft.com", "evilazure.com",
                     "techcommunity.microsoft.com", "portal.azure.com"):
            srcs = [{"url": "https://%s/en-us/x" % host, "quote": "q"}]
            self.assertEqual(rk.researched_status(srcs, "Microsoft"),
                             "researched_unverified", host)

    def test_official_hosts_stay_official(self):
        # The stored AZ-900 overlay sources are only learn.microsoft.com
        # and azure.microsoft.com, so q057, q060 and q145 stay
        # researched_official under the exact match.
        rk = self._rk_module()
        for host in ("learn.microsoft.com", "azure.microsoft.com"):
            srcs = [{"url": "https://%s/en-us/x" % host, "quote": "q"}]
            self.assertEqual(rk.researched_status(srcs, "Microsoft"),
                             "researched_official", host)

    def test_unknown_vendor_is_unverified(self):
        rk = self._rk_module()
        srcs = [{"url": "https://learn.microsoft.com/en-us/azure/x", "quote": "q"}]
        self.assertEqual(rk.researched_status(srcs, "UnknownVendor"), "researched_unverified")

    def test_researched_key_never_takes_owner_key(self):
        # export_one with a researched key on the item uses the stored
        # site_status, not owner_key, even though the key is complete.
        item = {
            "question_key": "q060",
            "stem": ("For each of the following statements, select Yes if "
                     "the statement is true. Otherwise, select No."),
            "options": {},
            "answer_raw": "",
            "_researched_key": {
                "question_key": "q060",
                "key": ["yes", "no", "yes"],
                "status": "researched, not owner-confirmed",
                "site_status": "researched_official",
            },
        }
        visual = {
            "rows": [
                {"id": "r1", "text": "Statement one."},
                {"id": "r2", "text": "Statement two."},
                {"id": "r3", "text": "Statement three."},
            ],
            "key": {"r1": "yes", "r2": "no", "r3": "yes"},
        }
        q, hold, _result, _gate = BTE.export_one(
            item, visual, {}, "EXAM", "Real Domain", 40.0, fid_cfg=None)
        self.assertIsNotNone(q)
        self.assertIsNone(hold)
        self.assertEqual(q["answer"]["status"], "researched_official")


@unittest.skipUnless(VAL is not None, "no upstream checkout")
class TypeShapeAndMediaGateTests(unittest.TestCase):
    """ORDER-007 items 7 and 8 (p017): the validation gate runs the
    per-type shapes the way the site TypeSchemaValidator does, not only
    the main schema. Relative media urls are reported by question id and
    keep the file from import-ready."""

    def _q(self, typ, learner=None, answer=None):
        return {
            "question_key": "q1",
            "type": typ,
            "domain": "Test Domain",
            "learner": learner or {},
            "answer": answer or {},
        }

    def test_inline_dropdown_requires_cloze_and_object_key(self):
        # The stored AZ-900 shape: choices plus a list key, no cloze.
        q = self._q("inline_dropdown",
                    {"stem": [], "choices": [[{"type": "paragraph", "content": [{"text": "x"}]}]]},
                    {"answer_key": [1], "status": "owner_key"})
        errs = VAL.check_type_shape(q, "$.questions[0]")
        self.assertTrue(any("cloze" in e for e in errs), errs)
        self.assertTrue(any("must be object" in e for e in errs), errs)
        # The fixed shape passes.
        q2 = self._q("inline_dropdown",
                     {"stem": [], "interaction": {"cloze": {"segments": [{"blank": "b1"}], "blanks": [{"id": "b1", "kind": "dropdown", "options": [{"id": "o1", "text": "a"}, {"id": "o2", "text": "b"}]}]}}},
                     {"answer_key": {"b1": "o2"}, "status": "owner_key"})
        self.assertEqual(VAL.check_type_shape(q2, "$.questions[0]"), [])

    def test_drag_drop_numeric_keys_fail_string_ids_pass(self):
        q = self._q("drag_drop", {"stem": []},
                    {"answer_key": {"0": "0", "1": "1", "2": "2", "3": "3"}, "status": "owner_key"})
        errs = VAL.check_type_shape(q, "$.questions[0]")
        self.assertTrue(any("must be object" in e for e in errs), errs)
        q2 = self._q("drag_drop", {"stem": []},
                     {"answer_key": {"item-0": "slot-0", "item-1": "slot-1"}, "status": "owner_key"})
        self.assertEqual(VAL.check_type_shape(q2, "$.questions[0]"), [])
        # Non-consecutive numeric keys were never the PHP problem.
        q3 = self._q("drag_drop", {"stem": []},
                     {"answer_key": {"2": "0", "0": "1"}, "status": "owner_key"})
        self.assertEqual(VAL.check_type_shape(q3, "$.questions[0]"), [])

    def test_relative_media_url_reported_by_question_id(self):
        # ORDER-019 addendum (p056): site ruling from Ori keeps relative
        # links, so a /storage/ media url passes the schema pattern and
        # an https url passes too. What still fails is a url that
        # matches neither form, reported by question id.
        q = self._q("single_choice",
                    {"stem": [], "media": [{"url": "/storage/AZ-900/media/p-1.png", "kind": "image"}]},
                    {"answer_key": [0], "status": "owner_key"})
        self.assertEqual(VAL.check_media_urls(q, "$.questions[0]"), [])
        q2 = self._q("single_choice",
                     {"stem": [], "media": [{"url": "https://example.com/media/p-1.png", "kind": "image"}]},
                     {"answer_key": [0], "status": "owner_key"})
        self.assertEqual(VAL.check_media_urls(q2, "$.questions[0]"), [])
        q3 = self._q("single_choice",
                     {"stem": [], "media": [{"url": "media/p-1.png", "kind": "image"}]},
                     {"answer_key": [0], "status": "owner_key"})
        errs = VAL.check_media_urls(q3, "$.questions[0]")
        self.assertEqual(len(errs), 1)
        self.assertIn("q1", errs[0])
        self.assertIn("media/p-1.png", errs[0])

    def test_stored_az900_file_type_and_media_counts(self):
        # ORDER-008 Phase A item 1: hermetic. The stored run 46241881096
        # site file had 33 type errors (16 inline_dropdown missing
        # cloze, 16 inline_dropdown key not an object, 1 drag_drop q005
        # numeric keys) plus 6 relative media urls. The fixture below
        # rebuilds those same bad shapes inline (no copy of the full
        # AZ-900 site file, no path outside this repo), and the fixed
        # shapes pass. A main-schema pass is not a pass: the gate is
        # check_type_schema against the vendored site type files.
        stem = [{"type": "paragraph", "content": [{"text": "Choose the correct answer."}]}]
        slots = [{"id": "slot-0", "label": "s1"}, {"id": "slot-1", "label": "s2"}]
        type_schemas = VAL.load_type_schemas()
        main_schema = VAL.load_schema()

        def bad_dropdown(i):
            return {"question_key": "AZ-900-q%03d" % i, "version": 1,
                    "type": "inline_dropdown", "domain": "Test Domain",
                    "learner": {"stem": stem, "choices": [[{"type": "paragraph", "content": [{"text": "a"}]}]]},
                    "answer": {"answer_key": [1], "status": "owner_key"}}

        def bad_drag():
            return {"question_key": "AZ-900-q005", "version": 1,
                    "type": "drag_drop", "domain": "Test Domain",
                    "learner": {"stem": stem, "choices": [stem, stem],
                                "interaction": {"drag_slots": slots}},
                    "answer": {"answer_key": {"0": "0", "1": "1", "2": "2", "3": "3"},
                               "status": "owner_key"}}

        def good_dropdown():
            return {"question_key": "AZ-900-q900", "version": 1,
                    "type": "inline_dropdown", "domain": "Test Domain",
                    "learner": {"stem": stem, "interaction": {"cloze": {
                        "segments": [{"blank": "b1"}],
                        "blanks": [{"id": "b1", "label": "blank 1", "kind": "dropdown",
                                    "options": [{"id": "o1", "text": "a"}, {"id": "o2", "text": "b"}]}]}}},
                    "answer": {"answer_key": {"b1": "o2"}, "status": "owner_key"}}

        def good_drag():
            return {"question_key": "AZ-900-q901", "version": 1,
                    "type": "drag_drop", "domain": "Test Domain",
                    "learner": {"stem": stem, "choices": [stem, stem],
                                "interaction": {"drag_slots": slots}},
                    "answer": {"answer_key": {"item-0": "slot-0", "item-1": "slot-1"},
                               "status": "owner_key"}}

        bad = [bad_dropdown(i) for i in range(1, 17)] + [bad_drag()]
        type_errs = []
        for i, q in enumerate(bad):
            type_errs.extend(VAL.check_type_schema(q, "$.questions[%d]" % i, type_schemas, main_schema))
        self.assertEqual(len(type_errs), 33, type_errs)
        for q in (good_dropdown(), good_drag()):
            self.assertEqual(VAL.check_type_schema(q, "$.questions[0]", type_schemas, main_schema), [])
        # 6 relative media urls, by question id, as in the stored file.
        # ORDER-019 addendum (p056): the site ruling keeps relative
        # links, so these 6 urls pass the schema pattern now; the
        # stored file still had 6 relative media urls, but the
        # validator no longer flags them. The file-existence check
        # (M2) is what would fail them now, when the exhibit file is
        # missing from the package media folder.
        media_ids = ["AZ-900-q001", "AZ-900-q004", "AZ-900-q005",
                     "AZ-900-q020", "AZ-900-q057", "AZ-900-q060"]
        media_errs = []
        for qid in media_ids:
            q = {"question_key": qid, "type": "single_choice", "domain": "Test Domain",
                 "learner": {"stem": stem, "media": [{"url": "/storage/AZ-900/media/p-1.png", "kind": "image"}]},
                 "answer": {"answer_key": [0], "status": "owner_key"}}
            media_errs.extend(VAL.check_media_urls(q, "$.questions[0]"))
        self.assertEqual(len(media_errs), 0, media_errs)
