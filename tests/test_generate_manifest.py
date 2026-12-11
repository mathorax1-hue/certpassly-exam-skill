"""Tests for the MM-10 manifest generator (synthetic fixtures only).

No real exam data is used here. Every fixture is built in a
temporary directory from invented question IDs.
"""

import hashlib
import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import generate_manifest
import double_assembly
from content_digest import content_digest


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def _blob_sha(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _choice(text):
    return [{"type": "paragraph", "content": [{"text": text}]}]


def _site_bytes(ids):
    return json.dumps(
        {"questions": [
            {"question_key": qid,
             "type": "single_choice",
             "learner": {
                 "stem": _choice("Stem for %s." % qid),
                 "choices": [_choice("Alpha"), _choice("Beta")]},
             } for qid in ids]},
        indent=2, sort_keys=True).encode("utf-8")


def _site_question(qid):
    return {
        "question_key": qid,
        "type": "single_choice",
        "learner": {
            "stem": _choice("Stem for %s." % qid),
            "choices": [_choice("Alpha"), _choice("Beta")]},
    }


class _Fixture:
    """One small synthetic package in a temp directory."""

    def __init__(self, root):
        self.root = Path(root)
        self.exam = "SYNTH-EXAM"
        self.exported = ["SYNTH-EXAM-q%03d" % n for n in range(1, 6)]
        self.held = ["SYNTH-EXAM-q006"]
        self.site_ids = list(self.exported)
        self.site_bytes = _site_bytes(self.site_ids)
        self.inputs = self.root / "inputs"
        self.reference_dir = self.root / "reference"
        self.out = self.root / "out"
        self._build()

    def _build(self):
        current = self.inputs / self.exam / "current"
        current.mkdir(parents=True)
        (current / "index.json").write_text(json.dumps({
            "exported": self.exported, "held": self.held,
            "incoming": len(self.exported) + len(self.held)}), encoding="utf-8")
        (current / "site.json").write_bytes(self.site_bytes)
        # Four of five exported questions have an explanation;
        # q005 is pending.
        (current / "explanations.json").write_text(
            json.dumps(self.exported[:4]), encoding="utf-8")
        # Legacy flag names with an explicit legacy input
        # declaration (t114 MM-09: untyped flags need it).
        (current / "flags.json").write_text(json.dumps({
            "input_version": "legacy-v1",
            "flags": [
                {"question_key": "SYNTH-EXAM-q001", "flags": ["verified"]},
                {"question_key": "SYNTH-EXAM-q006",
                 "flags": ["held_no_official_source"]},
            ],
        }), encoding="utf-8")
        (current / "duplicates.json").write_text(json.dumps({}), encoding="utf-8")
        (current / "receipts.json").write_text(json.dumps({
            "manifest_count": 1, "manifest_files": ["r1.md"],
            "actual_files": ["r1.md"], "last_verified": None,
        }), encoding="utf-8")
        (current / "researched-keys.json").write_text(json.dumps({
            "keys": [{"question_id": "SYNTH-EXAM-q001"},
                     {"question_id": "SYNTH-EXAM-q002"}],
            "not_applied_ids": [],
        }), encoding="utf-8")
        (current / "location.json").write_text(json.dumps({
            "package_location": "ready-exams/" + self.exam}), encoding="utf-8")
        # Pinned sidecars: one file per explained question, each
        # carrying the v1 digest recomputed from the site file.
        sidecars_dir = current / "sidecars"
        sidecars_dir.mkdir(parents=True)
        for qid in self.exported[:4]:
            _, digest = content_digest(_site_question(qid))
            (sidecars_dir / (qid + ".json")).write_text(json.dumps({
                "question_key": qid, "content_hash": digest,
            }), encoding="utf-8")
        (self.inputs / self.exam / "provenance.json").write_text(
            json.dumps({"exam": self.exam}), encoding="utf-8")
        self.pins = {
            "exam": self.exam, "run_id": "1",
            "site_sha256": _sha256(self.site_bytes),
            "site_blob": _blob_sha(self.site_bytes),
            "site_bytes": len(self.site_bytes),
            "ready_exams_pin": "deadbeef",
        }
        ref_dir = self.reference_dir / self.exam
        ref_dir.mkdir(parents=True)
        (ref_dir / "manifest-v2.json").write_text(json.dumps({
            "exam_id": self.exam,
            "package_location": "ready-exams/" + self.exam,
            "held_items": list(self.held),
            "pending_items": [{"question_id": "SYNTH-EXAM-q005",
                               "reason": "no explanation staged"}],
            "researched_keys": {
                "applied_shipped": 2,
                "decided_by_musi": ["SYNTH-EXAM-q001", "SYNTH-EXAM-q002"],
                "researched_not_owner_confirmed": [],
            },
            "site_file": {"sha256": _sha256(self.site_bytes),
                          "git_blob": _blob_sha(self.site_bytes)},
        }), encoding="utf-8")

    def pins_file(self):
        path = self.root / "pins.json"
        path.write_text(json.dumps({
            "ready_exams_pin": "deadbeef", "exams": [self.pins]}),
            encoding="utf-8")
        return path


class GenerateManifestTests(unittest.TestCase):
    def test_generates_correct_manifest_and_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            report = generate_manifest.generate_one(
                fx.exam, fx.pins, fx.inputs, fx.reference_dir, fx.out,
                {}, "test-sha")
            self.assertEqual(report["outcome"], "assembled")
            self.assertEqual(report["verification"]["verdict"], "PASS")
            self.assertEqual(report["verification"]["failures"], [])
            staged = fx.out / fx.exam / "generated"
            manifest = json.loads((staged / "manifest.json").read_text())
            self.assertEqual(manifest["held_items"], fx.held)
            self.assertEqual(
                [e["question_id"] for e in manifest["pending_items"]],
                ["SYNTH-EXAM-q005"])
            self.assertEqual(
                manifest["pending_items"][0]["reason"], "no explanation staged")
            self.assertEqual(manifest["in_count"], 6)
            self.assertEqual(manifest["incoming_count"], 6)
            self.assertEqual(manifest["site_file"]["sha256"],
                             _sha256(fx.site_bytes))
            self.assertEqual(manifest["site_file"]["git_blob"],
                             _blob_sha(fx.site_bytes))
            self.assertEqual(
                manifest["researched_keys"]["applied_shipped"], 2)
            self.assertEqual(
                manifest["researched_keys"]["decided_ids"],
                ["SYNTH-EXAM-q001", "SYNTH-EXAM-q002"])
            self.assertEqual(
                manifest["researched_keys"]["undecided_ids"], [])
            self.assertEqual(
                manifest["researched_keys"]["applied_on_site_ids"],
                ["SYNTH-EXAM-q001", "SYNTH-EXAM-q002"])
            self.assertEqual(
                manifest["researched_keys"]["decision_evidence"],
                "reference-lists")
            self.assertEqual(manifest["package_location"],
                             "ready-exams/" + fx.exam)
            # The reference declares no in_count, so the generator
            # records adding it; that is an addition, not a conflict.
            self.assertEqual(report["reference_differences"],
                             ["in_count added by the generator: 6 "
                              "(reference declares none)"])
            # The staged site file is byte for byte the input bytes.
            self.assertEqual((staged / "site.json").read_bytes(), fx.site_bytes)
            # The staged sidecars are byte for byte the inputs.
            for qid in fx.exported[:4]:
                staged_sidecar = (
                    staged / "sidecars" / (qid + ".json")).read_bytes()
                input_sidecar = (
                    fx.inputs / fx.exam / "current" / "sidecars"
                    / (qid + ".json")).read_bytes()
                self.assertEqual(staged_sidecar, input_sidecar)
            # The staged receipts inventory is explicit.
            staged_receipts = json.loads(
                (staged / "receipts.json").read_text())
            self.assertEqual(staged_receipts["manifest_count"], 1)
            self.assertEqual(staged_receipts["manifest_files"], ["r1.md"])
            # The staged content_hash tally is recomputed, not copied.
            staged_tally = json.loads(
                (staged / "content_hash.json").read_text())
            self.assertEqual(staged_tally["total"], 4)
            self.assertEqual(staged_tally["with_hash"], 4)
            self.assertEqual(staged_tally["without_hash"], 0)
            # Pending writing and technical holds are reconciled
            # separately.
            self.assertEqual(report["pending_writing"]["count"], 1)
            self.assertEqual(report["technical_holds"]["count"], 1)

    def test_same_count_wrong_held_id_is_reported_not_adopted(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            # Same count, wrong ID: the reference holds an exported
            # question instead of the true held question.
            ref_path = fx.reference_dir / fx.exam / "manifest-v2.json"
            ref = json.loads(ref_path.read_text())
            ref["held_items"] = ["SYNTH-EXAM-q001"]
            ref_path.write_text(json.dumps(ref), encoding="utf-8")
            report = generate_manifest.generate_one(
                fx.exam, fx.pins, fx.inputs, fx.reference_dir, fx.out,
                {}, "test-sha")
            self.assertEqual(report["outcome"], "assembled")
            staged = fx.out / fx.exam / "generated"
            manifest = json.loads((staged / "manifest.json").read_text())
            # The generator keeps the derived held set, not the
            # reference's wrong ID.
            self.assertEqual(manifest["held_items"], fx.held)
            self.assertTrue(
                any("held set differs" in d
                    for d in report["reference_differences"]),
                report["reference_differences"])
            # The verifier still passes the generated manifest,
            # because the generated held set is correct.
            self.assertEqual(report["verification"]["verdict"], "PASS")

    def test_reformatted_site_file_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            # Reformat the site file: same questions, different bytes.
            reformatted = json.dumps(
                {"questions": [{"question_key": qid} for qid in fx.site_ids]},
                sort_keys=True).encode("utf-8")
            (fx.inputs / fx.exam / "current" / "site.json").write_bytes(
                reformatted)
            report = generate_manifest.generate_one(
                fx.exam, fx.pins, fx.inputs, fx.reference_dir, fx.out,
                {}, "test-sha")
            self.assertEqual(report["outcome"], "refused")
            self.assertIn("does not match the pinned SHA-256",
                          report["refusal"])
            self.assertIsNone(report["verification"])
            self.assertFalse((fx.out / fx.exam / "generated").exists())

    def test_two_runs_are_byte_identical(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            out_a = fx.root / "out-a"
            out_b = fx.root / "out-b"
            ra = generate_manifest.generate_one(
                fx.exam, fx.pins, fx.inputs, fx.reference_dir, out_a,
                {}, "test-sha")
            rb = generate_manifest.generate_one(
                fx.exam, fx.pins, fx.inputs, fx.reference_dir, out_b,
                {}, "test-sha")
            self.assertEqual(ra["outcome"], "assembled")
            self.assertEqual(rb["outcome"], "assembled")
            files_a = {str(p.relative_to(out_a / fx.exam / "generated")):
                       _sha256(p.read_bytes())
                       for p in (out_a / fx.exam / "generated").rglob("*")
                       if p.is_file()}
            files_b = {str(p.relative_to(out_b / fx.exam / "generated")):
                       _sha256(p.read_bytes())
                       for p in (out_b / fx.exam / "generated").rglob("*")
                       if p.is_file()}
            self.assertEqual(files_a, files_b)
            report_a = json.loads(
                (out_a / fx.exam / "generation-report.json").read_text())
            report_b = json.loads(
                (out_b / fx.exam / "generation-report.json").read_text())
            self.assertEqual(report_a, report_b)
            # No timestamp in any staged file.
            for name in files_a:
                text = (out_a / fx.exam / "generated" / name).read_text(
                    encoding="utf-8", errors="ignore")
                self.assertNotIn("generated_at", text)

    def test_missing_reference_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            empty_ref = fx.root / "no-reference"
            empty_ref.mkdir()
            report = generate_manifest.generate_one(
                fx.exam, fx.pins, fx.inputs, empty_ref, fx.out,
                {}, "test-sha")
            self.assertEqual(report["outcome"], "assembled")
            self.assertEqual(report["reference_differences"],
                             ["no reference corrected manifest found"])
            # Pending reason falls back to the factual default.
            staged = fx.out / fx.exam / "generated"
            manifest = json.loads((staged / "manifest.json").read_text())
            self.assertEqual(
                manifest["pending_items"][0]["reason"],
                generate_manifest.PENDING_FALLBACK_REASON)

    def test_legacy_list_eleven_proposed_as_applied_fails_explicitly(self):
        # The overlay proposes 11 keys as applied; the reference
        # lists 4 decided and 7 undecided. Only the 4 decided
        # IDs that resolve to a site question are applied. The
        # 11-proposal fails explicitly: the generated manifest
        # carries the undecided set, and the report names it.
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            decided = ["SYNTH-EXAM-q%03d" % n for n in range(1, 5)]
            undecided = ["SYNTH-EXAM-q%03d" % n for n in range(5, 12)]
            # The overlay holds all 11 keys (4 decided, 7 not).
            overlay = {"keys": [{"question_id": qid}
                                for qid in decided + undecided],
                       "not_applied_ids": []}
            # The site file must hold all 11, so rebuild the
            # fixture inputs around the 11 IDs. The held question
            # is moved out of the 11 so no ID is both exported
            # and held.
            all_ids = decided + undecided
            site_bytes = _site_bytes(all_ids)
            current = fx.inputs / fx.exam / "current"
            (current / "site.json").write_bytes(site_bytes)
            (current / "index.json").write_text(json.dumps({
                "exported": all_ids, "held": ["SYNTH-EXAM-q099"],
                "incoming": len(all_ids) + 1}), encoding="utf-8")
            (current / "explanations.json").write_text(
                json.dumps(all_ids), encoding="utf-8")
            (current / "flags.json").write_text(json.dumps({
                "input_version": "legacy-v1",
                "flags": [{"question_key": "SYNTH-EXAM-q001",
                           "flags": ["verified"]}],
            }), encoding="utf-8")
            (current / "researched-keys.json").write_text(
                json.dumps(overlay), encoding="utf-8")
            sidecars_dir = current / "sidecars"
            for old in sidecars_dir.glob("*.json"):
                old.unlink()
            for qid in all_ids:
                _, digest = content_digest(_site_question(qid))
                (sidecars_dir / (qid + ".json")).write_text(json.dumps({
                    "question_key": qid, "content_hash": digest,
                }), encoding="utf-8")
            pins = dict(fx.pins)
            pins["site_sha256"] = _sha256(site_bytes)
            pins["site_blob"] = _blob_sha(site_bytes)
            pins["site_bytes"] = len(site_bytes)
            ref_path = fx.reference_dir / fx.exam / "manifest-v2.json"
            ref = json.loads(ref_path.read_text())
            ref["held_items"] = ["SYNTH-EXAM-q099"]
            ref["site_file"] = {"sha256": pins["site_sha256"],
                                "git_blob": pins["site_blob"]}
            ref["researched_keys"] = {
                "applied_shipped": 4,
                "decided_by_musi": decided,
                "researched_not_owner_confirmed": undecided,
            }
            ref["pending_items"] = []
            ref_path.write_text(json.dumps(ref), encoding="utf-8")
            report = generate_manifest.generate_one(
                fx.exam, pins, fx.inputs, fx.reference_dir, fx.out,
                {}, "test-sha")
            self.assertEqual(report["outcome"], "assembled")
            staged = fx.out / fx.exam / "generated"
            manifest = json.loads((staged / "manifest.json").read_text())
            keys = manifest["researched_keys"]
            self.assertEqual(keys["applied_shipped"], 4)
            self.assertEqual(keys["decided_ids"], decided)
            self.assertEqual(keys["undecided_ids"], undecided)
            self.assertEqual(keys["applied_on_site_ids"], decided)
            # The 11-proposal is explicitly rejected in the report.
            self.assertEqual(
                report["generated_manifest"]["applied_shipped"], 4)
            self.assertEqual(
                report["generated_manifest"]["undecided"], 7)

    def test_nse4_shape_retains_46_holds_and_verifies(self):
        # Positive fixture in the NSE4 shape: 38 exported, 46
        # held, 34 explained, 4 pending. The generated package
        # retains all 46 holds, stages identical site bytes, and
        # verifies every bound artifact.
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            exported = ["SYNTH-EXAM-q%03d" % n for n in range(1, 39)]
            held = ["SYNTH-EXAM-q%03d" % n for n in range(101, 147)]
            explained = exported[:34]
            site_bytes = _site_bytes(exported)
            current = fx.inputs / fx.exam / "current"
            (current / "site.json").write_bytes(site_bytes)
            (current / "index.json").write_text(json.dumps({
                "exported": exported, "held": held,
                "incoming": len(exported) + len(held)}), encoding="utf-8")
            (current / "explanations.json").write_text(
                json.dumps(explained), encoding="utf-8")
            sidecars_dir = current / "sidecars"
            for old in sidecars_dir.glob("*.json"):
                old.unlink()
            for qid in explained:
                _, digest = content_digest(_site_question(qid))
                (sidecars_dir / (qid + ".json")).write_text(json.dumps({
                    "question_key": qid, "content_hash": digest,
                }), encoding="utf-8")
            (current / "flags.json").write_text(json.dumps({
                "input_version": "legacy-v1", "flags": [],
            }), encoding="utf-8")
            pins = dict(fx.pins)
            pins["site_sha256"] = _sha256(site_bytes)
            pins["site_blob"] = _blob_sha(site_bytes)
            pins["site_bytes"] = len(site_bytes)
            ref_path = fx.reference_dir / fx.exam / "manifest-v2.json"
            ref = json.loads(ref_path.read_text())
            ref["held_items"] = held
            ref["site_file"] = {"sha256": pins["site_sha256"],
                                "git_blob": pins["site_blob"]}
            ref["pending_items"] = [
                {"question_id": qid, "reason": "no explanation staged"}
                for qid in exported[34:]]
            ref["researched_keys"] = {
                "applied_shipped": 0, "decided_by_musi": [],
                "researched_not_owner_confirmed": []}
            ref_path.write_text(json.dumps(ref), encoding="utf-8")
            (current / "researched-keys.json").write_text(json.dumps({
                "keys": [], "not_applied_ids": []}), encoding="utf-8")
            report = generate_manifest.generate_one(
                fx.exam, pins, fx.inputs, fx.reference_dir, fx.out,
                {}, "test-sha")
            self.assertEqual(report["outcome"], "assembled")
            self.assertEqual(report["verification"]["verdict"], "PASS")
            staged = fx.out / fx.exam / "generated"
            manifest = json.loads((staged / "manifest.json").read_text())
            self.assertEqual(manifest["held_items"], held)
            self.assertEqual(manifest["held_count"], 46)
            self.assertEqual((staged / "site.json").read_bytes(), site_bytes)
            self.assertEqual(
                len(list((staged / "sidecars").glob("*.json"))), 34)
            self.assertEqual(report["sidecar_verification"]["verified"], 34)

    def test_altered_sidecar_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            sidecar = (fx.inputs / fx.exam / "current" / "sidecars"
                       / "SYNTH-EXAM-q001.json")
            record = json.loads(sidecar.read_text())
            record["content_hash"] = "0" * 64
            sidecar.write_text(json.dumps(record), encoding="utf-8")
            report = generate_manifest.generate_one(
                fx.exam, fx.pins, fx.inputs, fx.reference_dir, fx.out,
                {}, "test-sha")
            self.assertEqual(report["outcome"], "refused")
            self.assertIn("sidecar verification failed", report["refusal"])
            self.assertFalse((fx.out / fx.exam / "generated").exists())

    def test_missing_sidecar_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            (fx.inputs / fx.exam / "current" / "sidecars"
             / "SYNTH-EXAM-q001.json").unlink()
            report = generate_manifest.generate_one(
                fx.exam, fx.pins, fx.inputs, fx.reference_dir, fx.out,
                {}, "test-sha")
            self.assertEqual(report["outcome"], "refused")
            self.assertIn("missing sidecar", report["refusal"])

    def test_receipt_claim_without_ledger_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            sidecar = (fx.inputs / fx.exam / "current" / "sidecars"
                       / "SYNTH-EXAM-q001.json")
            record = json.loads(sidecar.read_text())
            record["receipt_ids"] = ["receipt-001"]
            sidecar.write_text(json.dumps(record), encoding="utf-8")
            report = generate_manifest.generate_one(
                fx.exam, fx.pins, fx.inputs, fx.reference_dir, fx.out,
                {}, "test-sha")
            self.assertEqual(report["outcome"], "refused")
            self.assertIn("no receipt ledger", report["refusal"])

    def test_reordered_site_bytes_are_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            # Same questions, different order and formatting.
            reordered = json.dumps(
                {"questions": [
                    {"question_key": qid,
                     "type": "single_choice",
                     "learner": {
                         "stem": _choice("Stem for %s." % qid),
                         "choices": [_choice("Alpha"), _choice("Beta")]},
                     } for qid in reversed(fx.site_ids)]},
                sort_keys=True).encode("utf-8")
            (fx.inputs / fx.exam / "current" / "site.json").write_bytes(
                reordered)
            report = generate_manifest.generate_one(
                fx.exam, fx.pins, fx.inputs, fx.reference_dir, fx.out,
                {}, "test-sha")
            self.assertEqual(report["outcome"], "refused")
            self.assertIn("does not match the pinned SHA-256",
                          report["refusal"])

    def test_pending_and_held_overlap_is_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            # q005 is pending (no explanation) and also held:
            # the two reconciliations must not overlap.
            (fx.inputs / fx.exam / "current" / "index.json").write_text(
                json.dumps({
                    "exported": fx.exported, "held": ["SYNTH-EXAM-q005"],
                    "incoming": len(fx.exported) + 1}), encoding="utf-8")
            report = generate_manifest.generate_one(
                fx.exam, fx.pins, fx.inputs, fx.reference_dir, fx.out,
                {}, "test-sha")
            self.assertEqual(report["outcome"], "refused")
            self.assertIn("both pending writing and technically held",
                          report["refusal"])

    def test_main_rejects_unknown_exam_and_zero_matches(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            with self.assertRaises(SystemExit) as caught:
                generate_manifest.main([
                    "--inputs-dir", str(fx.inputs),
                    "--pins", str(fx.pins_file()),
                    "--reference-dir", str(fx.reference_dir),
                    "--out-dir", str(fx.out),
                    "--exam", "NO-SUCH-EXAM",
                    "--builder-sha", "test-sha"])
            self.assertIn("unknown exams", str(caught.exception))
            # All-nine mode with a pins file that omits eight
            # approved exams is refused, not a partial run.
            with self.assertRaises(SystemExit) as caught:
                generate_manifest.main([
                    "--inputs-dir", str(fx.inputs),
                    "--pins", str(fx.pins_file()),
                    "--reference-dir", str(fx.reference_dir),
                    "--out-dir", str(fx.out),
                    "--builder-sha", "test-sha"])
            self.assertIn("all-nine mode", str(caught.exception))


class DoubleAssemblyTests(unittest.TestCase):
    def test_two_runs_identical_and_stale_refused(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            out = Path(tmp) / "double"
            code = double_assembly.main([
                "--inputs-dir", str(fx.inputs),
                "--pins", str(fx.pins_file()),
                "--reference-dir", str(fx.reference_dir),
                "--out-dir", str(out),
                "--builder-sha", "test-sha"])
            self.assertEqual(code, 0)
            report = json.loads(
                (out / "determinism-report.json").read_text())
            self.assertTrue(report["identical"])
            self.assertEqual(report["differing"], [])
            self.assertTrue(report["stale_test"]["refused"])
            self.assertIn("does not match the pinned SHA-256",
                          report["stale_test"]["reason"])


if __name__ == "__main__":
    unittest.main()
