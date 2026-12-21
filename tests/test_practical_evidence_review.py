from copy import deepcopy
import json
import shutil
from pathlib import Path
import subprocess
import sys
from tempfile import TemporaryDirectory
import unittest
from unittest.mock import patch

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT / "scripts"))
import practical_evidence_review as review


class PracticalEvidenceTest(unittest.TestCase):
    def setUp(self):
        self.temp = TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.root = Path(self.temp.name)
        self.task = "practical-" + "a" * 64
        self.source = review.pdf.digest(b"source")
        self.binding = "b" * 64
        self.packet = {"cards": [{"review_id": self.task, "source_sha256": self.source,
                                "heading": {"page": 1, "bbox": [0, 0, 5, 10]},
                                "private_boundary": {"page": 1, "bbox": [0, 100, 5, 110]},
                                "prompt_lines": [{"text": "Use the supplied exhibit."}],
                                "hold_reasons": ["human_review_required"]}]}
        self.spec = {"version": 1, "packet_sha256": self.binding, "producer_ref": "fixture",
                     "tasks": [{"review_id": self.task, "scope": "Record source observations.",
                                "rights": "not_for_learner_use",
                                "criteria": [{"id": "observations", "observable_outcome": "Separate observable facts from guesses.",
                                              "scope_evidence_ids": ["exhibit"]}],
                                "evidence": [{"id": "exhibit", "kind": "table", "role": "task_exhibit",
                                              "sha256": review.pdf.digest(b"image"), "page": 1,
                                              "bbox": [0, 20, 30, 60], "transcription": "Test  observation"}],
                                "requirements": [{"evidence_id": "exhibit", "needed_for": "Triage"}]}]}
    def call(self, expected_ocr="Test observation"):
        with patch.object(review, "exact_crop", return_value=b"image"), patch.object(review, "read_crop_ocr", return_value=expected_ocr):
            return review.inspect_review(self.root, self.packet, self.binding, {self.source: b"source"}, self.spec)

    def test_exact_review_never_admits_and_preserves_hold(self):
        out = self.call()
        self.assertEqual(out["review_status"], "pending_independent_review")
        self.assertFalse(out["can_import"])
        self.assertFalse(out["can_execute"])
        self.assertFalse(out["can_publish"])
        self.assertFalse(out["tasks"][0]["evidence"][0]["learner_visible"])
        self.assertIn("build_separate_original_scenario", out["tasks"][0]["hold_reasons"])
        self.assertIn("human_review_required", out["tasks"][0]["hold_reasons"])

    def test_reviewer_only_solution_never_satisfies_required_exhibit_or_scope(self):
        self.spec["tasks"][0]["evidence"][0]["role"] = "private_solution"
        self.spec["tasks"][0]["evidence"][0]["bbox"] = [0, 101, 30, 140]
        out = self.call()["tasks"][0]
        self.assertFalse(out["evidence"][0]["learner_visible"])
        self.assertIn("prerequisite_or_exhibit_unverified", out["hold_reasons"])
        self.assertIn("rubric_task_scope_evidence_unverified", out["hold_reasons"])

    def test_mixed_crop_stops_candidate_role(self):
        self.spec["tasks"][0]["evidence"][0]["bbox"][3] = 101
        with self.assertRaisesRegex(ValueError, "crosses private boundary"):
            self.call()

    def test_ocr_mismatch_bounds_criterion_and_exhibit(self):
        out = self.call("not a match")["tasks"][0]
        self.assertIn("ocr_transcription_not_verified", out["hold_reasons"])
        self.assertIn("prerequisite_or_exhibit_unverified", out["hold_reasons"])
        self.assertIn("rubric_task_scope_evidence_unverified", out["hold_reasons"])

    @unittest.skipUnless(shutil.which("tesseract"), "Tesseract unavailable")
    def test_actual_exact_source_crop_ocr(self):
        import pymupdf

        with pymupdf.open() as doc:
            page = doc.new_page(width=300, height=200)
            page.insert_text((30, 48), "Observed event", fontsize=20)
            source = doc.tobytes()
        box = [25, 25, 245, 60]
        crop = review.exact_crop(source, 1, box)
        self.assertEqual(review.normalized(review.read_crop_ocr(crop)), "Observed event")
        self.assertEqual(crop, review.exact_crop(source, 1, box))
        self.assertNotEqual(crop, review.exact_crop(source, 1, [26,25,245,60]))
        with self.assertRaisesRegex(ValueError, "outside exact page"):
            review.exact_crop(source, 1, [-1,25,245,60])

    def test_wrong_source_bytes(self):
        with self.assertRaisesRegex(ValueError, "source bytes"):
            review.inspect_review(self.root, self.packet, self.binding, {self.source: b"other"}, self.spec)

    def test_wrong_source_crop_hash(self):
        self.spec["tasks"][0]["evidence"][0]["sha256"] = "a" * 64
        with self.assertRaisesRegex(ValueError, "crop digest"):
            self.call()

    def test_absent_required_file_and_explicit_holds(self):
        self.spec["tasks"][0]["evidence"][0] = {"id": "exhibit", "kind": "required_file",
                                                "role": "prerequisite", "label": "text/plain", "sha256": "a" * 64}
        self.assertIn("required_file_missing", self.call()["tasks"][0]["hold_reasons"])

    def test_no_review_identity_or_execution_claim_from_untrusted_spec(self):
        from jsonschema import ValidationError
        for field, val in (("can_execute", True), ("independently_reviewed", True), ("answer_key", "test"), ("command", "print(1)")):
            altered = deepcopy(self.spec)
            altered["tasks"][0][field] = val
            with self.assertRaises(ValidationError):
                review.inspect_review(self.root, self.packet, self.binding, {self.source: b"source"}, altered)

    def test_existing_real_entrypoint_readback_matches_original_synthetic(self):
        cmd = [sys.executable, str(ROOT/"scripts"/"phase1_practical_intake.py"),
               "--profile", "synthetic-defensive", "--private-root", str(self.root), "--run", "run", "--ocr", "off"]
        first = subprocess.run(cmd, check=True, capture_output=True)
        receipt = json.loads(first.stdout)
        path = self.root / "run" / "private-practical-review.json"
        packet = json.loads(path.read_bytes())
        self.spec["packet_sha256"] = receipt["private_packet_sha256"]
        self.spec["tasks"][0]["review_id"] = packet["cards"][0]["review_id"]
        self.spec["tasks"][0]["evidence"] = []
        spec = self.root / "spec.json"
        spec.touch(mode=0o600)
        spec.write_text(json.dumps(self.spec))
        actual = subprocess.run(cmd + ["--review-spec", str(spec)], check=True, capture_output=True)
        readback = self.root / "run" / "private-practical-evidence-proposal.json"
        self.assertEqual(json.loads(actual.stdout)["private_evidence_proposal_sha256"], review.pdf.digest(readback.read_bytes()))
        self.assertEqual(json.loads(readback.read_bytes())["review_status"], "pending_independent_review")
        self.assertEqual(review.pdf.digest(path.read_bytes()), receipt["private_packet_sha256"])


if __name__ == "__main__":
    unittest.main()
