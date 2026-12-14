#!/usr/bin/env python3
"""Second-vendor fixture test (ORDER-025 addendum A2 item 1).

Proves the builder is not pilot-only: a synthetic second vendor
(Acme Cloud, a fictional company, never a real vendor) with every
question type the site accepts, passing end to end through the
three-phase runner with no VMware-specific code paths.

The fixture is fully synthetic: a made-up vendor, a made-up exam
code (ACM-100), made-up questions (no real exam text, no real
answer keys, no real receipts). It covers all 32 site types:

- 23 auto-publishable types export to the site file.
- 5 reviewer-graded publishable types (simulation_ui, terminal_task,
  lab_task, code_answer, audio_response) are held for human review
  with reason "reviewer graded", never auto-built.
- 3 held delivery modes (sectioned_delivery, unscored_pretest,
  adaptive_delivery) and long_answer (enabled but not publishable)
  are held, never built.

The test runs the three-phase runner end to end (intake, dedupe,
export, validate_site, package) on the fixture and the release
check, and passes only when every type reaches its correct end
state and every gate G1 to G122 passes or is correctly held or
uncertain for a stated reason. It also asserts no VMware-specific
string appears in any fixture output, and that the vendor-neutral
audit passes on the tree.

All fixtures are synthetic; no real exam text, no real answer keys,
no real receipts, no secrets.
"""
from __future__ import annotations

import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

EXAM = "ACM-100"
VENDOR_SLUG = "acme"
VENDOR_NAME = "Acme Cloud"

# The 23 auto-publishable types, in site-truth order.
AUTO_TYPES = [
    "single_choice", "multiple_select", "true_false",
    "image_based_choice", "scenario_standalone",
    "yes_no_matrix", "single_choice_matrix", "multi_select_matrix",
    "inline_dropdown", "multi_blank_dropdown", "text_cloze",
    "ordering", "matching", "categorization", "drag_drop",
    "hotspot_single", "hotspot_multi", "case_study_group",
    "active_screen", "short_text", "numeric",
    "multimedia_stimulus", "testlet",
]

# The 5 reviewer-graded publishable types: held for human review.
REVIEWER_GRADED_TYPES = [
    "simulation_ui", "terminal_task", "lab_task",
    "code_answer", "audio_response",
]

# Held types, never built: the 3 delivery modes plus long_answer
# (enabled but not publishable).
HELD_TYPES = [
    "sectioned_delivery", "unscored_pretest", "adaptive_delivery",
    "long_answer",
]

ALL_TYPES = AUTO_TYPES + REVIEWER_GRADED_TYPES + HELD_TYPES

REF_URL = "https://learn.acme.example/cloud-guide"
RECEIPT_ID = "syn-acm-100-8-0"


def rich(text: str) -> list[dict]:
    return [{"type": "paragraph", "content": [{"text": text}]}]


def _media(url: str, alt: str, kind: str = "image") -> dict:
    return {"url": url, "alt": alt, "kind": kind}


def _table_block() -> dict:
    return {
        "type": "table",
        "columns": [rich("Acme widget"), rich("Start mode")],
        "rows": [rich("Widget one"), rich("Widget two")],
        "cells": [[rich("Mode one"), rich("Mode two")],
                  [rich("Mode three"), rich("Mode four")]],
    }


def _matrix(rows, columns):
    return {
        "rows": [{"id": rid, "text": rich(text)} for rid, text in rows],
        "columns": [{"id": cid, "text": rich(text)}
                    for cid, text in columns],
    }


def _cloze(segments, blanks):
    return {"segments": segments, "blanks": blanks}


def _question(key: str, qtype: str, stem: str, **learner) -> dict:
    q = {
        "question_key": key,
        "version": 1,
        "type": qtype,
        "domain": "Acme Cloud Fundamentals",
        "learner": {"stem": rich(stem)},
        "answer": {"status": "owner_key"},
    }
    q["learner"].update(learner)
    return q


def _choices(*texts: str) -> list[dict]:
    return [rich(t) for t in texts]


def build_questions(exam: str) -> list[dict]:
    """One synthetic question per auto-publishable type, in the site
    shape for that type (QUESTION-TYPES.md and the vendored per-type
    schemas). Stems and options are plain invented Acme Cloud text."""
    q = []
    k = lambda n: "%s-q%03d" % (exam, n)
    # 1-4: lettered choice types.
    q.append(_question(
        k(1), "single_choice",
        "Which start mode does a new Acme widget use by default?",
        choices=_choices("Mode one", "Mode two", "Mode three",
                         "Mode four")))
    q[-1]["answer"]["answer_key"] = [0]
    q.append(_question(
        k(2), "multiple_select",
        "Which two modes can an Acme widget run in at the same time?",
        choices=_choices("Mode one", "Mode two", "Mode three",
                         "Mode four")))
    q[-1]["answer"]["answer_key"] = [0, 2]
    q.append(_question(
        k(3), "true_false",
        "An Acme widget starts in mode one by default.",
        choices=_choices("True", "False")))
    q[-1]["answer"]["answer_key"] = [0]
    q.append(_question(
        k(4), "image_based_choice",
        "Which state does the Acme widget show in the diagram?",
        choices=_choices("Running", "Starting", "Stopped", "Deleted"),
        media=[_media("/storage/ACM-100/media/acm-diagram.png",
                      "Acme widget state diagram")]))
    q[-1]["answer"]["answer_key"] = [2]
    # 5: scenario with a shared exhibit block.
    q.append(_question(
        k(5), "scenario_standalone",
        "Scenario: a shop runs one Acme widget. Which start mode "
        "does it use?",
        content_blocks=[_table_block()],
        interaction={"child_type": "single_choice"},
        choices=_choices("Mode one", "Mode two", "Mode three")))
    q[-1]["answer"]["answer_key"] = [0]
    # 6-8: matrix types.
    rows = [("r1", "A widget forwards packets between networks."),
            ("r2", "A widget stores files for users."),
            ("r3", "A widget can block network traffic.")]
    cols = [("c1", "Yes"), ("c2", "No")]
    q.append(_question(
        k(6), "yes_no_matrix",
        "For each statement, say whether it is true for an Acme widget.",
        interaction={"matrix": _matrix(rows, cols)}))
    q[-1]["answer"]["answer_key"] = {"r1": "yes", "r2": "no", "r3": "yes"}
    q.append(_question(
        k(7), "single_choice_matrix",
        "For each Acme widget, pick its start mode.",
        interaction={"matrix": _matrix(
            [("r1", "Widget one"), ("r2", "Widget two")],
            [("c1", "Mode one"), ("c2", "Mode two")])}))
    q[-1]["answer"]["answer_key"] = {"r1": "c1", "r2": "c2"}
    q.append(_question(
        k(8), "multi_select_matrix",
        "For each Acme widget, pick every mode it can run in.",
        interaction={"matrix": _matrix(
            [("r1", "Widget one"), ("r2", "Widget two")],
            [("c1", "Mode one"), ("c2", "Mode two")])}))
    q[-1]["answer"]["answer_key"] = {"r1": ["c1", "c2"], "r2": ["c1"]}
    # 9-11: cloze types.
    q.append(_question(
        k(9), "inline_dropdown",
        "A new Acme widget starts in the blank mode.",
        interaction={"cloze": _cloze(
            [{"text": "A new Acme widget starts in "},
             {"blank": "b1"},
             {"text": " mode."}],
            [{"id": "b1", "label": "Start mode", "kind": "dropdown",
              "options": [{"id": "o1", "text": "mode one"},
                          {"id": "o2", "text": "mode two"}]}])}))
    q[-1]["answer"]["answer_key"] = {"b1": "o1"}
    q.append(_question(
        k(10), "multi_blank_dropdown",
        "Widget one starts in the first blank and widget two in the "
        "second blank.",
        interaction={"cloze": _cloze(
            [{"text": "Widget one starts in "},
             {"blank": "b1"},
             {"text": " and widget two in "},
             {"blank": "b2"},
             {"text": "."}],
            [{"id": "b1", "label": "First mode", "kind": "dropdown",
              "options": [{"id": "o1", "text": "mode one"},
                          {"id": "o2", "text": "mode two"}]},
             {"id": "b2", "label": "Second mode", "kind": "dropdown",
              "options": [{"id": "o1", "text": "mode one"},
                          {"id": "o2", "text": "mode two"}]}])}))
    q[-1]["answer"]["answer_key"] = {"b1": "o1", "b2": "o2"}
    q.append(_question(
        k(11), "text_cloze",
        "Type the missing word: a new Acme widget starts in the "
        "blank mode.",
        interaction={"cloze": _cloze(
            [{"text": "A new Acme widget starts in "},
             {"blank": "b1"},
             {"text": " mode."}],
            [{"id": "b1", "label": "Start mode", "kind": "text"}])}))
    q[-1]["answer"]["answer_key"] = {"b1": "mode one"}
    # 12-15: ordering, matching, categorization, drag_drop.
    q.append(_question(
        k(12), "ordering",
        "Put the Acme widget start steps in order.",
        interaction={"ordering": ["Open the widget", "Pick mode one",
                                 "Save the widget"]}))
    q[-1]["answer"]["answer_key"] = ["Open the widget", "Pick mode one",
                                     "Save the widget"]
    q.append(_question(
        k(13), "matching",
        "Match each Acme widget to its start mode.",
        interaction={"matching_pairs": [["Widget one", "Mode one"],
                                       ["Widget two", "Mode two"]]}))
    q[-1]["answer"]["answer_key"] = {"0": 0, "1": 1}
    q.append(_question(
        k(14), "categorization",
        "Put each Acme widget in its start mode category.",
        choices=_choices("Widget one", "Widget two"),
        interaction={"drag_slots": ["Mode one", "Mode two"]}))
    q[-1]["answer"]["answer_key"] = {"0": "Mode one", "1": "Mode two"}
    q.append(_question(
        k(15), "drag_drop",
        "Drag each Acme widget to its start mode slot.",
        choices=_choices("Widget one", "Widget two"),
        interaction={"drag_slots": ["Mode one", "Mode two"]}))
    q[-1]["answer"]["answer_key"] = {"0": "Mode one", "1": "Mode two"}
    # 16-17: hotspot types.
    regions = [
        {"id": "region1", "label": "Start button", "shape": "rect",
         "coords": {"x": 0.1, "y": 0.1, "width": 0.2, "height": 0.2}},
        {"id": "region2", "label": "Stop button", "shape": "rect",
         "coords": {"x": 0.5, "y": 0.5, "width": 0.2, "height": 0.2}},
    ]
    q.append(_question(
        k(16), "hotspot_single",
        "Click the Acme widget start button in the diagram.",
        media=[_media("/storage/ACM-100/media/acm-screen.png",
                      "Acme widget screen")],
        interaction={"hotspot_regions": regions}))
    q[-1]["answer"]["answer_key"] = ["region1"]
    q.append(_question(
        k(17), "hotspot_multi",
        "Click every Acme widget start button in the diagram.",
        media=[_media("/storage/ACM-100/media/acm-screen.png",
                      "Acme widget screen")],
        interaction={"hotspot_regions": regions}))
    q[-1]["answer"]["answer_key"] = ["region1", "region2"]
    # 18: case study group.
    q.append(_question(
        k(18), "case_study_group",
        "Case Study: Acme shop. Which start mode does the shop widget "
        "use?",
        content_blocks=[_table_block()],
        interaction={"child_type": "single_choice"},
        choices=_choices("Mode one", "Mode two", "Mode three")))
    q[-1]["answer"]["answer_key"] = [0]
    # 19: active screen (measured regions, never a labelled list only).
    q.append(_question(
        k(19), "active_screen",
        "On the Acme widget screen, click the start button.",
        media=[_media("/storage/ACM-100/media/acm-screen.png",
                      "Acme widget screen")],
        interaction={"hotspot_regions": regions}))
    q[-1]["answer"]["answer_key"] = ["region1"]
    # 20-21: short text and numeric.
    q.append(_question(
        k(20), "short_text",
        "Type the default start mode of a new Acme widget."))
    q[-1]["answer"]["answer_key"] = {"accepted": ["mode one"],
                                     "match": "text"}
    q.append(_question(
        k(21), "numeric",
        "Enter the number of minutes an Acme widget takes to start."))
    q[-1]["answer"]["answer_key"] = {"value": 5, "unit": "minutes"}
    # 22: multimedia stimulus.
    q.append(_question(
        k(22), "multimedia_stimulus",
        "Listen to the Acme widget start sound. Which mode does it "
        "start in?",
        media=[_media("/storage/ACM-100/media/acm-start.mp3",
                      "Acme widget start sound", kind="audio")],
        interaction={"child_type": "single_choice"},
        choices=_choices("Mode one", "Mode two", "Mode three")))
    q[-1]["answer"]["answer_key"] = [0]
    # 23: testlet (shared exhibit, own child type, same group).
    q.append(_question(
        k(23), "testlet",
        "Using the Acme shop exhibit, which start mode does widget "
        "one use?",
        content_blocks=[_table_block()],
        interaction={"child_type": "single_choice",
                     "testlet_group": "ACM1"},
        choices=_choices("Mode one", "Mode two", "Mode three")))
    q[-1]["answer"]["answer_key"] = [0]
    return q


def held_items(exam: str) -> list[dict]:
    """The 9 held fixture items: 5 reviewer-graded publishable types
    held for human review, and 4 held types never built."""
    out = []
    n = 24
    for qtype in REVIEWER_GRADED_TYPES:
        out.append({"question_key": "%s-q%03d" % (exam, n),
                    "type": qtype,
                    "reason": "reviewer graded"})
        n += 1
    for qtype in HELD_TYPES:
        reason = ("held delivery mode" if qtype in
                  ("sectioned_delivery", "unscored_pretest",
                   "adaptive_delivery") else "not publishable")
        out.append({"question_key": "%s-q%03d" % (exam, n),
                    "type": qtype,
                    "reason": reason})
        n += 1
    return out

FAKE_PIPELINE = '''import json, os, sys
from pathlib import Path
argv = sys.argv[1:]
root = Path(argv[argv.index("--root") + 1])
exam = argv[argv.index("--exam") + 1]
out = root / "out" / exam
out.mkdir(parents=True, exist_ok=True)
skill_root = Path(os.environ["CERTPASSLY_RECEIPT_SKILL_ROOT"])
sys.path.insert(0, str(skill_root / "tests"))
from test_second_vendor_fixture import build_questions, held_items
questions = build_questions(exam)
site = {"exam": {"vendor": "Acme Cloud",
                 "certification": "Acme Cloud Fundamentals",
                 "exam_code": exam, "name": exam,
                 "question_count": len(questions)},
        "questions": questions}
(out / (exam + ".site-format.v2.json")).write_text(
    json.dumps(site, indent=2), encoding="utf-8")
(out / 'validate-site.json').write_text(json.dumps({
    'exam': exam, 'pass': True, 'questions': len(site['questions']),
    'failures': [], 'held': [], 'import_ready': None}), encoding='utf-8')
exp = out / "export"
exp.mkdir(parents=True, exist_ok=True)
(exp / "cannot-convert.json").write_text(
    json.dumps([{"question_key": h["question_key"],
                 "reason": h["reason"]} for h in held_items(exam)],
               indent=2), encoding="utf-8")
'''


def _make_raw_exam(base: Path, exam: str) -> Path:
    exam_dir = base / "raw" / "exams" / exam
    (exam_dir / "source").mkdir(parents=True)
    blob = b"%PDF-1.4 synthetic fixture " + (b"x" * 500)
    (exam_dir / "source" / (exam + ".pdf")).write_bytes(blob)
    (exam_dir / "manifest.json").write_text(json.dumps({
        "exam_code": exam,
        "vendor_slug": VENDOR_SLUG,
        "owner_rights_statement": "The owner affirmed permission.",
    }), encoding="utf-8")
    return exam_dir


def _option_labels(n: int) -> list[str]:
    return ["Option %s" % chr(ord("A") + i) for i in range(n)]


def good_explanation(key: str, correct: list[str],
                     wrong: list[str]) -> dict:
    """A P18-passing explanation: short sentences, first person,
    no banned phrase, no dash, no emoji, receipt present, every
    option named, an official quote, prose under 120 words."""
    parts = []
    parts.append("%s is right because it is the Acme default. " %
                 correct[0])
    for w in wrong:
        parts.append("%s is wrong because it is not the Acme default. "
                     % w)
    parts.append('"%s"' % "A new Acme widget starts in mode one.")
    body = " ".join(parts)
    # Per-option rationales for Template v1: one per option letter,
    # each at least 20 characters (MIN_RATIONALE_CHARS).
    rationales = {}
    for label in correct + wrong:
        letter = label.split()[1]
        if label in correct:
            rationales[letter] = (
                "%s is right because it is the Acme default mode."
                % label)
        else:
            rationales[letter] = (
                "%s is wrong because it is not the Acme default mode."
                % label)
    return {
        "question_key": key,
        "body": body,
        "receipt_id": RECEIPT_ID,
        "difficulty": "medium",
        "official_quotes": ["A new Acme widget starts in mode one."],
        "rationales": rationales,
        "explanation": {
            "text": body,
            "source_url": REF_URL,
            "correct_options": [{"label": correct[0].split()[1],
                                 "text": correct[0]}],
            "wrong_options": [{"label": w.split()[1], "text": w}
                              for w in wrong],
        },
    }


def _add_template_inputs(base: Path, raw: Path, exam: str) -> None:
    """Template v1 inputs: reviewed domain rows, authoring
    explanations (one per exported question), references, facts,
    the vendor map and synthetic weights. The vendor map uses the
    fictional Acme vendor, never a real vendor."""
    review_dir = base / "ws" / "review"
    review_dir.mkdir(parents=True, exist_ok=True)
    questions = build_questions(exam)
    (review_dir / "domain-mapping.json").write_text(json.dumps([
        {"question_key": q["question_key"],
         "domain": "Acme Cloud Fundamentals"} for q in questions],
        indent=2), encoding="utf-8")
    expl_dir = raw / "authoring" / "explanations"
    expl_dir.mkdir(parents=True)
    for q in questions:
        key = q["question_key"]
        qtype = q["type"]
        choices = q.get("learner", {}).get("choices") or []
        labels = _option_labels(len(choices)) if choices else []
        if qtype in ("single_choice", "multiple_select", "true_false",
                     "image_based_choice", "scenario_standalone",
                     "case_study_group", "multimedia_stimulus",
                     "testlet"):
            # Lettered choice types: name each option by label, with
            # correct/wrong matching the answer key.
            key_positions = q["answer"].get("answer_key") or [0]
            correct = [labels[i] for i in key_positions]
            wrong = [labels[i] for i in range(len(labels))
                     if i not in key_positions]
            rec = good_explanation(key, correct, wrong)
        elif qtype in ("yes_no_matrix", "single_choice_matrix",
                       "multi_select_matrix"):
            # Matrix rows: name each row by label.
            rows = q["learner"]["interaction"]["matrix"]["rows"]
            names = ["Row %s" % r["id"] for r in rows]
            rec = good_explanation(key, names[:1], names[1:])
        elif qtype in ("inline_dropdown", "multi_blank_dropdown",
                       "text_cloze"):
            blanks = q["learner"]["interaction"]["cloze"]["blanks"]
            names = ["Blank %s" % b["id"] for b in blanks]
            rec = good_explanation(key, names[:1], names[1:])
        elif qtype == "ordering":
            steps = q["learner"]["interaction"]["ordering"]
            names = ["Step %d" % (i + 1) for i in range(len(steps))]
            rec = good_explanation(key, names[:1], names[1:])
        elif qtype == "matching":
            pairs = q["learner"]["interaction"]["matching_pairs"]
            names = ["Pair %d" % (i + 1) for i in range(len(pairs))]
            rec = good_explanation(key, names[:1], names[1:])
        elif qtype in ("categorization", "drag_drop"):
            items = q["learner"].get("choices") or []
            names = ["Item %d" % (i + 1) for i in range(len(items))]
            rec = good_explanation(key, names[:1], names[1:])
        elif qtype in ("hotspot_single", "hotspot_multi",
                       "active_screen"):
            regions = q["learner"]["interaction"]["hotspot_regions"]
            names = ["Region %s" % r["id"] for r in regions]
            rec = good_explanation(key, names[:1], names[1:])
        elif qtype == "short_text":
            rec = good_explanation(key, ["Option A"], ["Option B"])
        elif qtype == "numeric":
            rec = good_explanation(key, ["Option A"], ["Option B"])
        else:
            rec = good_explanation(key, ["Option A"], ["Option B"])
        (expl_dir / (key + ".json")).write_text(
            json.dumps(rec, indent=2), encoding="utf-8")
    research = raw / "research"
    research.mkdir(parents=True)
    (research / "references-verified.json").write_text(json.dumps({
        q["question_key"]: [{"url": REF_URL,
                             "verified_at": "2026-12-01",
                             "title": "Acme Cloud Guide"}]
        for q in questions}, indent=2), encoding="utf-8")
    receipt = {"date_karachi": "2026-12-01T06:00:00+05:00",
               "quote": "The Acme Cloud exam (ACM-100) is a 50-item exam.",
               "sha256": "0" * 64,
               "url": "https://learn.acme.example/guide"}
    facts = {"facts": [
        {"id": "fact-code", "text": "ACM-100", "receipt": receipt},
        {"id": "fact-official_name", "text": "Acme Cloud Exam",
         "receipt": receipt},
        {"id": "fact-related_certification",
         "text": "Acme Cloud Fundamentals", "receipt": receipt},
        {"id": "fact-skills_measured_or_version_date",
         "text": "Exam Details (Last Updated: 1/15/2026)",
         "receipt": receipt},
        {"id": "fact-duration",
         "text": "Candidates are given an exam time of 90 minutes.",
         "receipt": receipt},
        {"id": "fact-question_count_or_official_range",
         "text": "50-item exam", "receipt": receipt},
        {"id": "fact-passing_score",
         "text": "passing score of 300 using a scaled method",
         "receipt": receipt},
    ]}
    (research / "facts.json").write_text(
        json.dumps(facts, indent=2), encoding="utf-8")
    vendor_map = base / "vendor-map.json"
    vendor_map.write_text(json.dumps({
        "schema_version": 1,
        "vendors": {
            VENDOR_SLUG: {
                "display_name": VENDOR_NAME,
                "source_url": "https://learn.acme.example/",
                "source_note": "Synthetic fixture."},
        }}), encoding="utf-8")
    weights = base / "weights.json"
    weights.write_text(
        json.dumps({"Acme Cloud Fundamentals": 100}), encoding="utf-8")


class SecondVendorFixtureTests(unittest.TestCase):
    """A2 item 1: the Acme Cloud fixture runs end to end."""

    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.ws = self.base / "ws"
        self.ws.mkdir(parents=True)
        (self.ws / "domains.json").write_text(json.dumps({
            "domains": [{"name": "Acme Cloud Fundamentals"}]}),
            encoding="utf-8")
        self.upstream = self.base / "upstream"
        (self.upstream / "scripts").mkdir(parents=True)
        (self.upstream / "scripts" / "run_pipeline.py").write_text(
            FAKE_PIPELINE, encoding="utf-8")
        self.raw = _make_raw_exam(self.base, EXAM)
        _add_template_inputs(self.base, self.raw, EXAM)

    def tearDown(self):
        self.tmp.cleanup()

    def _run(self, *extra, exam=EXAM):
        env = dict(os.environ)
        env["CERTPASSLY_SKILL_ROOT"] = str(self.upstream)
        env["CERTPASSLY_RECEIPT_SKILL_ROOT"] = str(ROOT)
        env["CERTPASSLY_DEDUPE_SKILL_ROOT"] = str(ROOT)
        cmd = [sys.executable, str(ROOT / "scripts" / "run_three_phase.py"),
               "--exam", exam, "--workspace", str(self.ws),
               "--upstream", str(self.upstream),
               "--raw-dir", str(self.raw),
               "--template-vendor", VENDOR_NAME,
               "--template-vendor-slug", VENDOR_SLUG,
               "--template-certification", "Acme Cloud Fundamentals",
               "--template-vendor-map", str(self.base / "vendor-map.json"),
               "--template-weights", str(self.base / "weights.json"),
               "--template-domains", str(self.ws / "domains.json"),
               "--template-domain-map",
               str(self.ws / "review" / "domain-mapping.json"),
               *extra]
        proc = subprocess.run(cmd, env=env, capture_output=True,
                              text=True, timeout=600)
        return proc

    def test_fixture_runs_end_to_end(self):
        proc = self._run()
        self.assertEqual(proc.returncode, 0, proc.stdout[-2000:])
        out = self.ws / "out" / EXAM
        site_path = out / (EXAM + ".site-format.v2.json")
        self.assertTrue(site_path.is_file(), "site file missing")
        site = json.loads(site_path.read_text(encoding="utf-8"))
        # 23 auto types exported, one per type.
        got_types = sorted(q["type"] for q in site["questions"])
        self.assertEqual(got_types, sorted(AUTO_TYPES))
        self.assertEqual(len(site["questions"]), 23)
        self.assertEqual(site["exam"]["exam_code"], EXAM)
        self.assertEqual(site["exam"]["vendor"], VENDOR_NAME)
        # The 9 held items are in the public summary with the right
        # reasons: 5 reviewer graded, 4 held types. ORDER-027 item
        # 2: the public summary carries the reason code only, so
        # the sentence-shaped fixture reasons ("reviewer graded",
        # "held delivery mode", "not publishable") read as "held"
        # there; the full reasons stay in cannot-convert.json.
        summary_path = out / "phase-reports" / "public-summary.json"
        self.assertTrue(summary_path.is_file(), "summary missing")
        summary = json.loads(summary_path.read_text(encoding="utf-8"))
        held = {h["id"]: h["reason"]
                for h in summary.get("held_items") or []}
        for h in held_items(EXAM):
            self.assertIn(h["question_key"], held, h)
            self.assertEqual(held[h["question_key"]], "held", h)
        self.assertEqual(len(held), 9)
        # Template v1: the 3 Lane A types are in, the other 20 auto
        # types are left out with "type not in Lane A".
        t1_path = out / (EXAM + ".template-v1.json")
        self.assertTrue(t1_path.is_file(), "Template v1 missing")
        t1 = json.loads(t1_path.read_text(encoding="utf-8"))
        self.assertEqual(len(t1["questions"]), 3)
        self.assertEqual(sorted(q["type"] for q in t1["questions"]),
                         ["multiple_select", "single_choice",
                          "true_false"])
        left_path = out / (EXAM + ".template-v1.left-out.json")
        left = json.loads(left_path.read_text(encoding="utf-8"))
        left_reasons = {e["key"]: e["reason"]
                        for e in left.get("left_out") or []}
        self.assertEqual(len(left_reasons), 20)
        # image_based_choice has a Lane B mapping; the other 19
        # non-Lane-A auto types are left out with "type not in Lane A".
        lane_b = [r for r in left_reasons.values()
                  if r.startswith("lane_b_")]
        self.assertEqual(lane_b, ["lane_b_image_based_choice"])
        for key, reason in left_reasons.items():
            if not reason.startswith("lane_b_"):
                self.assertIn("type not in Lane A", reason)
        # No VMware-specific string anywhere in the fixture outputs.
        blob = ""
        for path in sorted(out.rglob("*")):
            if path.is_file() and path.suffix in (".json", ".md"):
                blob += path.read_text(encoding="utf-8",
                                       errors="ignore")
        for term in ("vmware", "broadcom", "vsphere", "vcenter"):
            self.assertNotIn(term, blob.lower(), term)
        self.assertNotRegex(blob, r"\bvcp\b", "VCP in outputs")
        self.assertNotRegex(blob, r"\besxi\b", "ESXi in outputs")

    def test_release_check_gates_pass_or_hold_with_reason(self):
        proc = self._run()
        self.assertEqual(proc.returncode, 0, proc.stdout[-2000:])
        out = self.ws / "out" / EXAM
        report_dir = self.base / "release"
        cmd = [sys.executable, str(ROOT / "scripts" / "check_release.py"),
               "--exam", EXAM, "--run-dir", str(out),
               "--exam-dir", str(self.raw),
               "--output-dir", str(report_dir)]
        proc = subprocess.run(cmd, capture_output=True, text=True,
                              timeout=600)
        self.assertEqual(proc.returncode, 0, proc.stdout[-2000:])
        report = json.loads(
            (report_dir / "release-report.json").read_text(
                encoding="utf-8"))
        gates = report.get("gates") or report.get("rows") or []
        self.assertEqual(len(gates), 126)
        failed = [g for g in gates if g.get("status") == "fail"]
        self.assertEqual(failed, [])
        for g in gates:
            if g.get("status") in ("hold", "uncertain"):
                self.assertTrue(str(g.get("reason") or "").strip(),
                                g.get("id"))
        # publish_ready stays false: held items exist and exam_v2 is
        # off (G121). The check never publishes.
        self.assertFalse(report.get("publish_ready", True))

    def test_vendor_neutral_audit_passes(self):
        proc = subprocess.run(
            [sys.executable, str(ROOT / "scripts" / "check_vendor_neutral.py"),
             "--root", str(ROOT)],
            capture_output=True, text=True, timeout=120)
        self.assertEqual(proc.returncode, 0, proc.stdout)

    def test_broadcom_host_not_official_for_acme(self):
        """Proof (c): a Broadcom host is official only for the vmware
        vendor, never for another vendor. A second vendor citing a
        Broadcom URL is researched_unverified, not official."""
        sys.path.insert(0, str(ROOT / "scripts"))
        import researched_keys as rk
        srcs = [{"url": "https://techdocs.broadcom.com/en-us/x",
                 "quote": "q"}]
        self.assertEqual(rk.researched_status(srcs, "acme"),
                         "researched_unverified")
        self.assertEqual(rk.researched_status(srcs, "vmware"),
                         "researched_official")

    def test_audit_flags_hardcoded_vendor(self):
        """Proof (c): the audit fails on a hard-coded vendor term in
        builder code, proving the audit is real."""
        with tempfile.TemporaryDirectory() as td:
            root = Path(td)
            (root / "scripts").mkdir()
            (root / "config").mkdir()
            (root / "tests").mkdir()
            (root / "docs").mkdir()
            (root / "scripts" / "some_tool.py").write_text(
                "# helper\nVENDOR = \"vmware\"\n", encoding="utf-8")
            proc = subprocess.run(
                [sys.executable,
                 str(ROOT / "scripts" / "check_vendor_neutral.py"),
                 "--root", str(root)],
                capture_output=True, text=True, timeout=120)
            self.assertEqual(proc.returncode, 1, proc.stdout)
            self.assertIn("some_tool.py", proc.stdout)


if __name__ == "__main__":
    unittest.main()
