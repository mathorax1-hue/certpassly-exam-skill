#!/usr/bin/env python3
"""Ship-flagged decisions for verifiable held items (ORDER-029, t436u).

Item 3: a cannot_convert lab task whose text is verified by a second
read that agrees ships flagged as type lab_task, reviewer graded,
with flag lab_task_reviewer_graded, confidence 50 and source
c4_verified, and no machine key. An unverified lab task, and a stem
with no task at all, stay held.

Item 4: an OCR-below-90 hold (ocr_low) whose text is verified by a
second read that agrees ships flagged ocr_below_threshold with its
confidence level. An unverified low-OCR item stays held. When the
passes disagree but the PDF text layer settles the text, the
ocr_passes_disagree flag is added too.

Exact duplicates always stay held. Any other hold reason stays
held: no flag is ever guessed.

All fixtures are synthetic; no real exam text, keys, receipts or
secrets. The fixture vendor is a made-up example host, not a real
vendor.
"""
from __future__ import annotations

import json
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))

import ship_flagged as sf  # noqa: E402

EXAM = "ACM-100"


def lab_item(key, stem, ocr_agree=True, ocr=None, text_layer=False):
    """One synthetic cannot_convert lab task item."""
    return {"question_key": key,
            "question_type": "cannot_convert",
            "hold_reason": "cannot_convert",
            "stem": stem,
            "ocr_confidence": ocr,
            "ocr_agree": ocr_agree,
            "text_layer_agree": text_layer}


def low_ocr_item(key, stem, ocr, agree=True, text_layer=False,
                 second=None, qtype="single_choice"):
    """One synthetic OCR-below-90 hold item."""
    return {"question_key": key,
            "question_type": qtype,
            "hold_reason": "ocr_low",
            "stem": stem,
            "ocr_confidence": ocr,
            "second_read_confidence": second,
            "ocr_agree": agree,
            "text_layer_agree": text_layer}


class TestLabTaskShipsFlagged(unittest.TestCase):
    """Item 3: a verified lab task ships flagged, reviewer graded."""

    def test_verified_lab_task_ships_as_lab_task(self):
        item = lab_item(
            EXAM + "-q001",
            "Create a pod named demo-pod with image nginx in the "
            "namespace test-ns and expose it on port 80.",
            ocr_agree=True, ocr=None, text_layer=True)
        decision = sf.decide(item)
        self.assertEqual(decision["decision"], "ship")
        self.assertEqual(decision["ship_type"], "lab_task")
        self.assertEqual(decision["flags"], ["lab_task_reviewer_graded"])
        self.assertEqual(decision["confidence_pct"], 50)
        self.assertEqual(decision["confidence_source"], "c4_verified")
        self.assertTrue(decision["reviewer_needed"])
        self.assertEqual(decision["answer_status"], "answer_not_found")

    def test_verified_kubectl_task_ships_flagged(self):
        item = lab_item(
            EXAM + "-q002",
            "Run kubectl get pods in every namespace and write the "
            "list to /opt/pods-list.txt for the reviewer.",
            ocr_agree=True, ocr=91.0)
        decision = sf.decide(item)
        self.assertEqual(decision["decision"], "ship")
        self.assertEqual(decision["ship_type"], "lab_task")
        self.assertIn("lab_task_reviewer_graded", decision["flags"])

    def test_sidecar_entry_matches_ready_flags_shape(self):
        decision = sf.decide(lab_item(
            EXAM + "-q003",
            "Scale the deployment web-server to 6 pods and confirm "
            "all 6 reach the ready state.",
            ocr_agree=True))
        entry = sf.sidecar_entry(decision)
        self.assertEqual(entry["question_key"], EXAM + "-q003")
        self.assertEqual(entry["flags"], ["lab_task_reviewer_graded"])
        self.assertEqual(entry["confidence_pct"], 50)
        self.assertTrue(entry["reviewer_needed"])
        self.assertEqual(entry["answer_status"], "answer_not_found")
        self.assertEqual(entry["citation"], "")

    def test_unverified_lab_task_stays_held(self):
        item = lab_item(
            EXAM + "-q004",
            "Create a deployment named shop-app with image nginx "
            "version 1.25 and 3 replicas in namespace shop.",
            ocr_agree=False, ocr=82.0)
        decision = sf.decide(item)
        self.assertEqual(decision["decision"], "hold")
        self.assertIn("not verified", decision["hold_reason"])
        self.assertIsNone(sf.sidecar_entry(decision))

    def test_fragment_with_no_task_stays_held(self):
        item = lab_item(
            EXAM + "-q005",
            "View the pvc",
            ocr_agree=True, ocr=90.8)
        decision = sf.decide(item)
        self.assertEqual(decision["decision"], "hold")
        self.assertIn("no verifiable lab task", decision["hold_reason"])

    def test_narration_fragment_stays_held(self):
        item = lab_item(
            EXAM + "-q006",
            "Let us see what has changed in the volume we had "
            "initially created. Our status has now changed from "
            "available to bound.",
            ocr_agree=True, ocr=90.4)
        decision = sf.decide(item)
        self.assertEqual(decision["decision"], "hold")

    def test_explanatory_text_is_not_a_lab_task(self):
        item = lab_item(
            EXAM + "-q007",
            "A persistent volume is a piece of storage in a cluster. "
            "Persistent volumes are a cluster-level resource like "
            "nodes, which do not belong to any namespace. It is "
            "provisioned by an administrator in advance.",
            ocr_agree=False, ocr=78.2)
        self.assertFalse(sf.is_lab_task(item["stem"]))
        self.assertEqual(sf.decide(item)["decision"], "hold")

    def test_terminal_transcript_is_not_a_lab_task(self):
        stem = ("Save and create the claim operator@cloudshell:~ "
                "(demo-shell-1)$ kubect1 create -f app-data.yaml "
                "persistentvolumeclaim/app-data created")
        self.assertFalse(sf.is_lab_task(stem))

    def test_ocr_misread_kubect1_still_counts_as_command(self):
        stem = ("kubect1 get pods -o wide and kubect1 get pods "
                "with jsonpath to list every pod name and address.")
        self.assertTrue(sf.is_lab_task(stem))


class TestLowOcrShipsFlagged(unittest.TestCase):
    """Item 4: a verified low-OCR item ships flagged with confidence."""

    def test_verified_low_ocr_ships_flagged(self):
        item = low_ocr_item(
            EXAM + "-q101",
            "Which port does the service listen on for plain web "
            "traffic in the example deployment?",
            ocr=82.5, agree=True, second=84.0)
        decision = sf.decide(item)
        self.assertEqual(decision["decision"], "ship")
        self.assertEqual(decision["flags"], ["ocr_below_threshold"])
        # Lower of the two agreeing reads.
        self.assertEqual(decision["confidence_pct"], 82)
        self.assertEqual(decision["confidence_source"],
                         "second_read_agree")
        self.assertTrue(decision["reviewer_needed"])

    def test_text_layer_verified_low_ocr_ships_flagged(self):
        item = low_ocr_item(
            EXAM + "-q102",
            "Which port does the service listen on for plain web "
            "traffic in the example deployment?",
            ocr=66.0, agree=False, text_layer=True)
        decision = sf.decide(item)
        self.assertEqual(decision["decision"], "ship")
        self.assertEqual(decision["flags"],
                         ["ocr_below_threshold", "ocr_passes_disagree"])
        self.assertEqual(decision["confidence_pct"], 50)
        self.assertEqual(decision["confidence_source"], "c4_verified")

    def test_text_layer_only_confidence_uses_c4_floor(self):
        item = low_ocr_item(
            EXAM + "-q103",
            "Which port does the service listen on for plain web "
            "traffic in the example deployment?",
            ocr=None, agree=True, text_layer=True)
        decision = sf.decide(item)
        self.assertEqual(decision["decision"], "ship")
        self.assertEqual(decision["confidence_pct"], 50)

    def test_unverified_low_ocr_stays_held(self):
        item = low_ocr_item(
            EXAM + "-q104",
            "Which port does the service listen on for plain web "
            "traffic in the example deployment?",
            ocr=75.0, agree=False, text_layer=False)
        decision = sf.decide(item)
        self.assertEqual(decision["decision"], "hold")
        self.assertIn("not verified", decision["hold_reason"])
        self.assertIsNone(sf.sidecar_entry(decision))

    def test_empty_stem_low_ocr_stays_held(self):
        item = low_ocr_item(EXAM + "-q105", "", ocr=60.0, agree=True)
        self.assertEqual(sf.decide(item)["decision"], "hold")

    def test_ocr_below_threshold_head_routes_the_same(self):
        item = low_ocr_item(
            EXAM + "-q106",
            "Which port does the service listen on for plain web "
            "traffic in the example deployment?",
            ocr=88.0, agree=True)
        item["hold_reason"] = "ocr_below_threshold: overall 88.0"
        decision = sf.decide(item)
        self.assertEqual(decision["decision"], "ship")
        self.assertEqual(decision["confidence_pct"], 88)


class TestHoldRules(unittest.TestCase):
    """t436u and t438u: duplicates stay held, holds stay per item."""

    def test_exact_duplicate_stays_held(self):
        item = lab_item(
            EXAM + "-q201",
            "Create a pod named demo-pod with image nginx in the "
            "namespace test-ns and expose it on port 80.",
            ocr_agree=True)
        item["hold_reason"] = "duplicate_of: same as " + EXAM + "-q001"
        decision = sf.decide(item)
        self.assertEqual(decision["decision"], "hold")
        self.assertIn("duplicate", decision["hold_reason"])

    def test_unknown_hold_reason_stays_held(self):
        item = lab_item(
            EXAM + "-q202",
            "Create a pod named demo-pod with image nginx in the "
            "namespace test-ns and expose it on port 80.",
            ocr_agree=True)
        item["hold_reason"] = "answer_not_found: no key in the PDF"
        self.assertEqual(sf.decide(item)["decision"], "hold")

    def test_decisions_are_per_item(self):
        items = [
            lab_item(EXAM + "-q301",
                     "Create a pod named demo-pod with image nginx.",
                     ocr_agree=True),
            lab_item(EXAM + "-q302",
                     "Create a deployment named shop-app with image "
                     "nginx version 1.25 and 3 replicas.",
                     ocr_agree=False),
        ]
        decisions = sf.decide_many(items)
        self.assertEqual([d["decision"] for d in decisions],
                         ["ship", "hold"])

    def test_confidence_never_reaches_100(self):
        item = low_ocr_item(
            EXAM + "-q303",
            "Which port does the service listen on for plain web "
            "traffic in the example deployment?",
            ocr=99.0, agree=True, second=99.0)
        decision = sf.decide(item)
        self.assertLessEqual(decision["confidence_pct"], 97)


class TestCli(unittest.TestCase):
    """The CLI decides a JSON list and writes decisions."""

    def test_cli_round_trip(self):
        items = [
            lab_item(EXAM + "-q401",
                     "Create a pod named demo-pod with image nginx.",
                     ocr_agree=True),
            low_ocr_item(
                EXAM + "-q402",
                "Which port does the service listen on for plain web "
                "traffic in the example deployment?",
                ocr=70.0, agree=False),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            src = Path(tmp) / "items.json"
            out = Path(tmp) / "decisions.json"
            src.write_text(json.dumps(items), encoding="utf-8")
            code = sf.main(["--input", str(src), "--output", str(out)])
            self.assertEqual(code, 0)
            decisions = json.loads(out.read_text(encoding="utf-8"))
            self.assertEqual([d["decision"] for d in decisions],
                             ["ship", "hold"])


if __name__ == "__main__":
    unittest.main()
