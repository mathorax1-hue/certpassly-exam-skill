#!/usr/bin/env python3
"""Tests for ORDER-027 item 7: CISSP option parsing (skill 0.2.78).

Batch 1 on 0.2.77 held 21 CISSP items with answer letters that do not
map to choice ids. The fix maps answer letters to choice ids across
letter case, spacing and option labels that are not single letters
("A." vs "A" vs "(A)" vs "Option A"), in both parsers that read an
answer:

- the skill parser (scripts/apply_answer_keys.py letters_to_indexes,
  used for researched answers), and
- the upstream parsers (fidelity.py _answer_letters and key_certainty,
  build_technical_export.py letter_indexes, vendor patch p063).

A letter that still cannot be mapped after the fix ships to ready
flagged, not held: flag invalid_researched_key (ORDER-028 addendum
A1 Ruling 2; ORDER-027 item 7 first named it
answer_letter_unmapped), a reason naming the
letter and why it could not be mapped, a confidence level per the
t436u C1-C4 rules, and the owner key recorded, with answer_key null,
status answer_not_found, scoring excluded and reviewer_needed true
in the file, and the flag entry in the ready-flags sidecar.

All fixtures are synthetic; no real exam text, keys, receipts or
secrets. The fixture vendor is Acme Cloud, exam ACM-100, a made-up
example host, never a real vendor. The upstream classes are skipped
unless a patched upstream checkout is available (CERTPASSLY_UPSTREAM
or skill/vendor/certpassly-exam-pipeline); they fail on the unpatched
pin, where "Option B" is not a clean letter list.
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
sys.path.insert(0, str(ROOT / "scripts"))

import apply_answer_keys  # noqa: E402
import ready_flags  # noqa: E402

EXAM = "ACM-100"
HOST = "learn.vendor-official.example"


def _upstream_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "fidelity.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "fidelity.py").is_file():
        return vend
    return None


def _load_upstream(name):
    up = _upstream_dir()
    if up is None:
        return None, None
    sys.path.insert(0, str(up / "scripts"))
    spec = importlib.util.spec_from_file_location(
        name, up / "scripts" / (name + ".py"))
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod, up


FID, UP = _load_upstream("fidelity")
BT, _UP2 = _load_upstream("build_technical_export")


class ParseAnswerLettersTests(unittest.TestCase):
    """The skill parser maps every label form to the same letters."""

    def test_bare_letters(self):
        self.assertEqual(apply_answer_keys.parse_answer_letters("B"), ["B"])
        self.assertEqual(apply_answer_keys.parse_answer_letters("b"), ["B"])
        self.assertEqual(apply_answer_keys.parse_answer_letters("BE"), ["B", "E"])
        self.assertEqual(apply_answer_keys.parse_answer_letters("be"), ["B", "E"])

    def test_spacing(self):
        self.assertEqual(apply_answer_keys.parse_answer_letters("  B  "), ["B"])
        self.assertEqual(apply_answer_keys.parse_answer_letters("B D"), ["B", "D"])
        self.assertEqual(apply_answer_keys.parse_answer_letters("B\tD"), ["B", "D"])

    def test_label_forms(self):
        self.assertEqual(apply_answer_keys.parse_answer_letters("B."), ["B"])
        self.assertEqual(apply_answer_keys.parse_answer_letters("(B)"), ["B"])
        self.assertEqual(apply_answer_keys.parse_answer_letters("B)"), ["B"])
        self.assertEqual(apply_answer_keys.parse_answer_letters("Option B"), ["B"])
        self.assertEqual(apply_answer_keys.parse_answer_letters("option b"), ["B"])
        self.assertEqual(apply_answer_keys.parse_answer_letters("Answer: B"), ["B"])
        self.assertEqual(apply_answer_keys.parse_answer_letters("Answer B"), ["B"])
        self.assertEqual(apply_answer_keys.parse_answer_letters("Options B and D"),
                         ["B", "D"])

    def test_lists(self):
        self.assertEqual(apply_answer_keys.parse_answer_letters("B, D"), ["B", "D"])
        self.assertEqual(apply_answer_keys.parse_answer_letters("B; D"), ["B", "D"])
        self.assertEqual(apply_answer_keys.parse_answer_letters("B and D"), ["B", "D"])
        self.assertEqual(apply_answer_keys.parse_answer_letters("B/D"), ["B", "D"])
        self.assertEqual(apply_answer_keys.parse_answer_letters(["B", "D"]), ["B", "D"])
        self.assertEqual(apply_answer_keys.parse_answer_letters(("b",)), ["B"])

    def test_not_a_letter_list(self):
        self.assertIsNone(apply_answer_keys.parse_answer_letters(""))
        self.assertIsNone(apply_answer_keys.parse_answer_letters("   "))
        self.assertIsNone(apply_answer_keys.parse_answer_letters("Z"))
        self.assertIsNone(apply_answer_keys.parse_answer_letters("I"))
        self.assertIsNone(apply_answer_keys.parse_answer_letters("B, Z"))
        self.assertIsNone(apply_answer_keys.parse_answer_letters("A1"))
        self.assertIsNone(apply_answer_keys.parse_answer_letters("Option"))
        # Prose is never mined for a key.
        self.assertIsNone(apply_answer_keys.parse_answer_letters("A. Attack"))
        self.assertIsNone(
            apply_answer_keys.parse_answer_letters("B Discovery"))


class LettersToIndexesTests(unittest.TestCase):
    """letters_to_indexes maps the parsed letters to choice indexes."""

    def test_maps_after_fix(self):
        self.assertEqual(apply_answer_keys.letters_to_indexes("B", 4), [1])
        self.assertEqual(apply_answer_keys.letters_to_indexes("b", 4), [1])
        self.assertEqual(apply_answer_keys.letters_to_indexes("  B  ", 4), [1])
        self.assertEqual(apply_answer_keys.letters_to_indexes("B.", 4), [1])
        self.assertEqual(apply_answer_keys.letters_to_indexes("(B)", 4), [1])
        self.assertEqual(apply_answer_keys.letters_to_indexes("Option B", 4), [1])
        self.assertEqual(apply_answer_keys.letters_to_indexes("Answer: B", 4), [1])
        self.assertEqual(apply_answer_keys.letters_to_indexes("B, D", 4), [1, 3])
        self.assertEqual(apply_answer_keys.letters_to_indexes("B and D", 4), [1, 3])
        self.assertEqual(apply_answer_keys.letters_to_indexes("BE", 5), [1, 4])
        self.assertEqual(apply_answer_keys.letters_to_indexes("AC", 4), [0, 2])

    def test_no_mapping_is_none(self):
        self.assertIsNone(apply_answer_keys.letters_to_indexes("Z", 4))
        self.assertIsNone(apply_answer_keys.letters_to_indexes("E", 4))
        self.assertIsNone(apply_answer_keys.letters_to_indexes("Option E", 4))
        self.assertIsNone(apply_answer_keys.letters_to_indexes("B, Z", 4))
        self.assertIsNone(apply_answer_keys.letters_to_indexes("", 4))
        self.assertIsNone(apply_answer_keys.letters_to_indexes("A1", 4))
        self.assertIsNone(apply_answer_keys.letters_to_indexes("A. Attack", 4))


def _site_file():
    """A synthetic ACM-100 site file with six fixture cases."""
    def q(qid, qtype, choices, key, status="owner_key"):
        return {
            "question_key": EXAM + "-" + qid,
            "version": 1,
            "type": qtype,
            "domain": "Unassigned",
            "learner": {
                "stem": [{"type": "paragraph",
                          "content": [{"text": "Synthetic question " + qid + "?"}]}],
                "choices": [[{"type": "paragraph",
                              "content": [{"text": c}]}] for c in choices],
            },
            "answer": {"answer_key": key, "status": status},
        }

    return {
        "exam": {"vendor": "Acme Cloud", "certification": EXAM,
                 "exam_code": EXAM, "name": EXAM, "question_count": 6},
        "questions": [
            # q001: researched "Option B" maps to choice 1.
            q("q001", "single_choice", ["North", "South", "East", "West"], [0]),
            # q002: researched "b, d" maps to choices 1 and 3.
            q("q002", "multiple_select",
              ["Red", "Blue", "Green", "Yellow"], []),
            # q003: researched "Z" names no option; ships flagged.
            q("q003", "single_choice", ["One", "Two", "Three", "Four"], []),
            # q004: researched "E" is past the last option; ships flagged.
            q("q004", "single_choice", ["Up", "Down", "Left", "Right"], []),
            # q005: source page unreadable; still held.
            q("q005", "single_choice", ["A1", "A2", "A3", "A4"], [0]),
            # q006: researched answer as a list ["C"] maps to choice 2.
            q("q006", "single_choice", ["First", "Second", "Third", "Fourth"], [0]),
        ],
    }


def _record():
    """The answer-keys record for the six fixture cases."""
    def item(qid, pdf, researched, level, pct, status="researched_unverified",
             source_status=None):
        row = {
            "question_key": EXAM + "-" + qid,
            "pdf_answer": pdf,
            "researched_answer": researched,
            "confidence_level": level,
            "confidence_pct": pct,
            "citation_url": "https://%s/answer" % HOST,
            "answer_status": status,
        }
        if source_status is not None:
            row["source_status"] = source_status
        return row

    return {
        "exam": EXAM,
        "rule": "t416u",
        "items": [
            item("q001", "A", "Option B", "high", 92, "researched_official"),
            item("q002", "not_found", "b, d", "medium", 70),
            item("q003", "Z", "Z", "low", 40),
            item("q004", "E", "E", "medium", 60),
            item("q005", "A", "B", "high", 92,
                 source_status="unreadable"),
            item("q006", "A", ["C"], "high", 90, "researched_official"),
        ],
    }


class ApplyUnmappedFlagTests(unittest.TestCase):
    """Mapped letters ship; unmapped letters ship flagged, not held."""

    def test_mapped_and_flagged(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            site_path = base / (EXAM + ".site-format.v2.json")
            site_path.write_text(json.dumps(_site_file(), indent=2),
                                 encoding="utf-8")
            sidecar = base / "review" / ("ready-flags-%s.json" % EXAM)
            report = apply_answer_keys.apply(
                site_path, _record(), [], None, sidecar)
            # Nothing is held except the unreadable source.
            self.assertEqual(report["held_count"], 1)
            self.assertEqual(report["held"][0]["question_key"], EXAM + "-q005")
            self.assertEqual(report["held"][0]["reason"], "source_unreadable")
            # Five items ship; two of them flagged.
            self.assertEqual(report["shipped_count"], 5)
            self.assertEqual(report["flagged_count"], 2)
            site = json.loads(site_path.read_text(encoding="utf-8"))
            by_key = {q["question_key"]: q for q in site["questions"]}
            # q001: "Option B" maps to choice 1.
            a1 = by_key[EXAM + "-q001"]["answer"]
            self.assertEqual(a1["answer_key"], [1])
            self.assertEqual(a1["status"], "researched_official")
            self.assertFalse(a1["reviewer_needed"])
            # q002: "b, d" maps to choices 1 and 3.
            a2 = by_key[EXAM + "-q002"]["answer"]
            self.assertEqual(a2["answer_key"], [1, 3])
            self.assertEqual(a2["status"], "researched_unverified")
            # q006: list form ["C"] maps to choice 2.
            a6 = by_key[EXAM + "-q006"]["answer"]
            self.assertEqual(a6["answer_key"], [2])
            # q003: "Z" ships flagged with the owner key recorded.
            a3 = by_key[EXAM + "-q003"]["answer"]
            self.assertIsNone(a3["answer_key"])
            self.assertEqual(a3["status"], "answer_not_found")
            self.assertTrue(a3["scoring_excluded"])
            self.assertTrue(a3["reviewer_needed"])
            app3 = next(e for e in report["applied"]
                        if e["question_key"] == EXAM + "-q003")
            self.assertEqual(app3["researched_answer"], "Z")
            self.assertEqual(app3["flag"], "invalid_researched_key")
            self.assertIn("Z", app3["flag_reason"])
            self.assertEqual(app3["flag_confidence_pct"], 30)
            self.assertEqual(app3["flag_confidence_source"],
                             "c4_pdf_only")
            # q004: "E" past the last option ships flagged too.
            a4 = by_key[EXAM + "-q004"]["answer"]
            self.assertIsNone(a4["answer_key"])
            self.assertTrue(a4["reviewer_needed"])
            app4 = next(e for e in report["applied"]
                        if e["question_key"] == EXAM + "-q004")
            self.assertIn("E", app4["flag_reason"])
            self.assertIn("4 options (A to D)", app4["flag_reason"])
            self.assertEqual(app4["flag_confidence_pct"], 30)
            self.assertEqual(app4["flag_confidence_source"],
                             "c4_pdf_only")
            # The sidecar carries both flags, with the t436u shape.
            data = json.loads(sidecar.read_text(encoding="utf-8"))
            self.assertEqual(data["exam"], EXAM)
            self.assertEqual(data["rule"], "t436u")
            self.assertEqual(len(data["items"]), 2)
            by_flag = {e["question_key"]: e for e in data["items"]}
            f3 = by_flag[EXAM + "-q003"]
            self.assertEqual(f3["flags"], ["invalid_researched_key"])
            self.assertIn("Z", f3["flag_reason"])
            self.assertEqual(f3["confidence_pct"], 30)
            self.assertEqual(f3["confidence_source"], "c4_pdf_only")
            self.assertEqual(f3["citation"],
                             "https://%s/answer" % HOST)
            self.assertTrue(f3["reviewer_needed"])
            self.assertEqual(f3["answer_status"], "answer_not_found")
            f4 = by_flag[EXAM + "-q004"]
            self.assertEqual(f4["confidence_pct"], 30)
            self.assertEqual(f4["confidence_source"], "c4_pdf_only")

    def test_sidecar_merge_keeps_other_flags(self):
        with tempfile.TemporaryDirectory() as tmp:
            base = Path(tmp)
            site_path = base / (EXAM + ".site-format.v2.json")
            site_path.write_text(json.dumps(_site_file(), indent=2),
                                 encoding="utf-8")
            sidecar = base / "review" / ("ready-flags-%s.json" % EXAM)
            # A flag another step already wrote stays in place.
            ready_flags.write_sidecar(
                sidecar, EXAM,
                [ready_flags.build_entry(EXAM + "-q009", ["domain_unmapped"],
                                         "Domain is not mapped.", 62, "c4_verified",
                                         "researched_unverified")])
            report = apply_answer_keys.apply(
                site_path, _record(), [], None, sidecar)
            self.assertEqual(report["flagged_count"], 2)
            data = json.loads(sidecar.read_text(encoding="utf-8"))
            keys = [e["question_key"] for e in data["items"]]
            self.assertIn(EXAM + "-q009", keys)
            self.assertIn(EXAM + "-q003", keys)
            self.assertIn(EXAM + "-q004", keys)
            # A second apply merges without duplicating the flag.
            apply_answer_keys.apply(site_path, _record(), [], None, sidecar)
            data = json.loads(sidecar.read_text(encoding="utf-8"))
            f3 = next(e for e in data["items"]
                      if e["question_key"] == EXAM + "-q003")
            self.assertEqual(f3["flags"], ["invalid_researched_key"])

    def test_confidence_falls_back_to_c4(self):
        # No pct in the record: C4 pdf_only floor, 30.
        pct, source = ready_flags.confidence_from_record(None)
        self.assertEqual((pct, source), (30, "c4_pdf_only"))
        pct, source = ready_flags.confidence_from_record(150)
        self.assertEqual((pct, source), (30, "c4_pdf_only"))
        pct, source = ready_flags.confidence_from_record(55)
        self.assertEqual((pct, source), (55, "answer_keys_record"))


@unittest.skipUnless(FID is not None, "needs a patched upstream checkout")
class UpstreamAnswerLettersTests(unittest.TestCase):
    """p063: the fidelity gate reads label forms as letters, not prose."""

    def test_label_forms_are_letters(self):
        self.assertEqual(FID._answer_letters("B"), ["B"])
        self.assertEqual(FID._answer_letters("b"), ["B"])
        self.assertEqual(FID._answer_letters("  B  "), ["B"])
        self.assertEqual(FID._answer_letters("B."), ["B"])
        self.assertEqual(FID._answer_letters("(B)"), ["B"])
        self.assertEqual(FID._answer_letters("Option B"), ["B"])
        self.assertEqual(FID._answer_letters("option b"), ["B"])
        self.assertEqual(FID._answer_letters("Answer: B"), ["B"])
        self.assertEqual(FID._answer_letters("Answer B"), ["B"])
        self.assertEqual(FID._answer_letters("B, D"), ["B", "D"])
        self.assertEqual(FID._answer_letters("B and D"), ["B", "D"])
        self.assertEqual(FID._answer_letters("Options B and D"), ["B", "D"])

    def test_prose_is_still_not_a_key(self):
        self.assertEqual(FID._answer_letters("A Section: Security Operations"), [])
        self.assertEqual(FID._answer_letters("D Section: Security Assessment and Testing"), [])
        self.assertEqual(FID._answer_letters("A. Attack"), [])
        self.assertEqual(FID._answer_letters("B Discovery"), [])
        self.assertEqual(FID._answer_letters(""), [])

    def test_option_letter(self):
        self.assertEqual(FID._option_letter("A"), "A")
        self.assertEqual(FID._option_letter("a"), "A")
        self.assertEqual(FID._option_letter("A."), "A")
        self.assertEqual(FID._option_letter("(A)"), "A")
        self.assertEqual(FID._option_letter("A)"), "A")
        self.assertEqual(FID._option_letter("Option A"), "A")
        self.assertEqual(FID._option_letter("option d"), "D")
        self.assertIsNone(FID._option_letter("AB"))
        self.assertIsNone(FID._option_letter("1"))
        self.assertIsNone(FID._option_letter(""))
        self.assertIsNone(FID._option_letter("Attack"))


def _cfg():
    return FID.load_fidelity_config(str(UP))


def _question(key, n_choices):
    return {"type": "single_choice",
            "answer": {"answer_key": key},
            "learner": {"choices": ["choice %d" % i for i in range(n_choices)]}}


def _item(raw, options):
    item = {"question_key": "qtest", "answer_raw": raw}
    if options is not None:
        item["options"] = options
    return item


@unittest.skipUnless(FID is not None, "needs a patched upstream checkout")
class UpstreamKeyCertaintyTests(unittest.TestCase):
    """p063: label-form answers and labels map; unmapped stays held."""

    def test_option_b_maps(self):
        out = FID.key_certainty(
            _item("Option B", {"a": "one", "b": "two", "c": "three", "d": "four"}),
            "single_choice", _question([1], 4), None, _cfg())
        self.assertTrue(out["ok"])
        self.assertEqual(out["source"], "text")

    def test_answer_colon_b_maps(self):
        out = FID.key_certainty(
            _item("Answer: B", {"a": "one", "b": "two", "c": "three", "d": "four"}),
            "single_choice", _question([1], 4), None, _cfg())
        self.assertTrue(out["ok"])
        self.assertEqual(out["source"], "text")

    def test_label_form_option_keys_map(self):
        # Options labelled "A.", "B.", "(C)", "Option D": letter C is
        # the third choice, not the alphabet position of the label.
        options = {"A.": "one", "B.": "two", "(C)": "three", "Option D": "four"}
        out = FID.key_certainty(
            _item("C", options), "single_choice", _question([2], 4), None, _cfg())
        self.assertTrue(out["ok"])
        self.assertEqual(out["source"], "text")
        out = FID.key_certainty(
            _item("(C)", options), "single_choice", _question([2], 4), None, _cfg())
        self.assertTrue(out["ok"])

    def test_unmapped_letter_stays_held(self):
        out = FID.key_certainty(
            _item("Option E", {"a": "one", "b": "two", "c": "three", "d": "four"}),
            "single_choice", _question([1], 4), None, _cfg())
        self.assertFalse(out["ok"])
        self.assertEqual(out["source"], "text_unmapped")
        self.assertEqual(out["reason"],
                         "answer letter E has no matching option "
                         "(option text may sit in the stem)")
        # With no options listed at all, the generic reason is used.
        out = FID.key_certainty(
            _item("Option E", None),
            "single_choice", _question([1], 4), None, _cfg())
        self.assertFalse(out["ok"])
        self.assertEqual(out["source"], "text_unmapped")
        self.assertEqual(out["reason"],
                         "answer letters do not map to existing choice ids")

    def test_section_header_stays_held(self):
        out = FID.key_certainty(
            _item("A Section: Security Operations",
                  {"a": "one", "b": "two", "c": "three", "d": "four"}),
            "multiple_select", _question([0, 2], 4), None, _cfg())
        self.assertFalse(out["ok"])
        self.assertEqual(out["source"], "text_unmapped")


@unittest.skipUnless(BT is not None, "needs a patched upstream checkout")
class UpstreamLetterIndexesTests(unittest.TestCase):
    """p063: the export key reads the same clean letter list."""

    def test_label_forms_map(self):
        self.assertEqual(BT.letter_indexes("Option B", 4), [1])
        self.assertEqual(BT.letter_indexes("Answer: B", 4), [1])
        self.assertEqual(BT.letter_indexes("(B)", 4), [1])
        self.assertEqual(BT.letter_indexes("B.", 4), [1])
        self.assertEqual(BT.letter_indexes("b", 4), [1])
        self.assertEqual(BT.letter_indexes("B, D", 4), [1, 3])

    def test_prose_is_never_mined(self):
        self.assertEqual(BT.letter_indexes("A Section: Security Operations", 4), [])
        self.assertEqual(BT.letter_indexes("A. Attack", 4), [])
        self.assertEqual(BT.letter_indexes("", 4), [])

    def test_build_answer_key(self):
        item = {"answer_raw": "Option B",
                "options": {"a": "one", "b": "two", "c": "three", "d": "four"}}
        key, complete = BT.build_answer_key("single_choice", item, {}, {})
        self.assertTrue(complete)
        self.assertEqual(key, [1])
        item = {"answer_raw": "A Section: Security Operations",
                "options": {"a": "one", "b": "two", "c": "three", "d": "four"}}
        key, complete = BT.build_answer_key("single_choice", item, {}, {})
        self.assertFalse(complete)
        self.assertEqual(key, [])


if __name__ == "__main__":
    unittest.main()
