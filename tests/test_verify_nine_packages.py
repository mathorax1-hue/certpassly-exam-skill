"""Tests for the t114 driver hardening in verify_nine_packages.py.

Synthetic fixtures only: invented exam T-EXAM with invented
questions, plus the real SC-900 type shapes (yes_no_matrix and
inline_dropdown) and the six repaired CISM question IDs, each
with synthetic content only. No real exam data is used here.
"""

import hashlib
import json
import sys
import tempfile
import unittest
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent / "scripts"))

import verify_nine_packages
from content_digest import (
    RECIPE_LEGACY_CISM,
    content_digest,
    verify_sidecar_set,
)

NOW = datetime(2026, 12, 11, tzinfo=timezone.utc)
CHECKED = "2026-12-05T00:00:00Z"
PASSAGE = "The synthetic passage states the synthetic answer."
HOST = "learn.microsoft.com"


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def _blob_sha(data):
    return hashlib.sha1(b"blob %d\0" % len(data) + data).hexdigest()


def _choice(text):
    return [{"type": "paragraph", "content": [{"text": text}]}]


def _single(qid):
    return {
        "question_key": qid,
        "type": "single_choice",
        "learner": {
            "stem": _choice("Stem for %s." % qid),
            "choices": [_choice("Alpha"), _choice("Beta")],
        },
    }


def _matrix(qid):
    return {
        "question_key": qid,
        "type": "yes_no_matrix",
        "learner": {
            "stem": _choice("Decide yes or no for each row of %s." % qid),
            "interaction": {
                "kind": "yes_no_matrix",
                "rows": ["Row one", "Row two"],
                "columns": ["Yes", "No"],
            },
        },
    }


def _dropdown(qid):
    return {
        "question_key": qid,
        "type": "inline_dropdown",
        "learner": {
            "stem": _choice("Pick the setting for %s." % qid),
            "interaction": {
                "kind": "inline_dropdown",
                "blanks": [{"options": ["One", "Two"]}],
            },
        },
    }


def _passage_sha256(passage):
    normalized = " ".join(str(passage).split())
    return hashlib.sha256(normalized.encode("utf-8")).hexdigest()


def _write(path, data):
    path.parent.mkdir(parents=True, exist_ok=True)
    if isinstance(data, (dict, list)):
        path.write_text(json.dumps(data, indent=2, sort_keys=True) + "\n",
                        encoding="utf-8")
    else:
        path.write_bytes(data)


class _Fixture:
    """One synthetic package with a current and a corrected variant."""

    def __init__(self, root, exam="T-EXAM"):
        self.root = Path(root)
        self.exam = exam
        self.exported = ["%s-q001" % exam, "%s-q002" % exam,
                         "%s-q003" % exam]
        self.held = ["%s-q004" % exam]
        self.questions = [dict(_single(qid), domain="Basics", version=1) for qid in self.exported]
        self.site_bytes = json.dumps(
            {"exam": dict(vendor="Fixture", certification="Demo", name="Demo", exam_code=exam), "questions": self.questions},
            indent=2, sort_keys=True).encode("utf-8")
        self.inputs = self.root / "inputs"
        self.exam_dir = self.inputs / exam
        self.pins = {
            "exam": exam, "run_id": "1",
            "site_sha256": _sha256(self.site_bytes),
            "site_blob": _blob_sha(self.site_bytes),
            "site_bytes": len(self.site_bytes),
        }
        self._build_variant("current")
        self._build_variant("corrected")

    def _sidecar(self, qid, question):
        _, digest = content_digest(question)
        return {"question_key": qid, "content_hash": digest,
                "receipt_ids": ["receipt-001"]}

    def _build_variant(self, variant):
        current = self.exam_dir / variant
        _write(current / "index.json", {
            "exported": self.exported, "held": self.held,
            "incoming": len(self.exported) + len(self.held)})
        (current / "site.json").write_bytes(self.site_bytes)
        _write(current / "manifest.json", {
            "exam_id": self.exam,
            "held_items": list(self.held),
            "pending_items": [],
            "researched_keys": {
                "applied_shipped": 0, "decided_by_musi": [],
                "researched_not_owner_confirmed": []},
            "site_file": {"sha256": self.pins["site_sha256"],
                          "git_blob": self.pins["site_blob"]},
            "package_location": "ready-exams/" + self.exam,
            "in_count": len(self.exported) + len(self.held),
        })
        _write(current / "explanations.json", list(self.exported))
        _write(current / "flags.json", {
            "input_version": "legacy-v1",
            "flags": [
                {"question_key": self.exported[0], "flags": ["verified"]},
                {"question_key": self.held[0],
                 "flags": ["held_no_official_source"]},
            ]})
        _write(current / "duplicates.json", {})
        _write(current / "receipts.json", {
            "manifest_count": 1,
            "manifest_files": ["receipt-001.md"],
            "actual_files": ["receipt-001.md"],
            "last_verified": CHECKED,
            "manifest_claimed": {"count": 1, "location": None}})
        _write(current / "researched-keys.json", {
            "keys": [], "not_applied_ids": []})
        _write(current / "aliases.json", {})
        _write(current / "content_hash.json", {
            "total": 3, "with_hash": 3, "without_hash": 0})
        for question in self.questions:
            qid = question["question_key"]
            _write(current / "sidecars" / (qid + ".json"),
                   self._sidecar(qid, question))
        _write(current / "receipt-ledger.json", {
            "exam_id": self.exam,
            "ledger_date": "2026-12-05",
            "receipts": [{
                "receipt_id": "receipt-001",
                "exam_id": self.exam,
                "question_ids": list(self.exported),
                "official_url": "https://%s/synthetic/page" % HOST,
                "source_section": "Synthetic section",
                "claim": "The synthetic answer is correct.",
                "retrieval_time": CHECKED,
                "version_or_hash": "v1",
                "quoted_passage": PASSAGE,
                "passage_sha256": _passage_sha256(PASSAGE),
                "verbatim_present": True,
                "supports_claim": True,
                "disposition": "verified",
                "checker": "synthetic",
                "check_note": "Synthetic receipt.",
            }]})
        _write(current / "receipt-policy.json", {
            "official_hosts": [HOST],
            "freshness_days": 90,
            "allow_zero_inventory": False})
        _write(current / "import-evidence.json", {
            "imported_by": "maintainer",
            "site_sha": self.pins["site_sha256"],
            "imported_at": "2026-12-06T00:00:00Z",
            "rows_imported": len(self.exported),
            "verdict": "pass"})

    def variant(self, name="current"):
        return self.exam_dir / name

    def site_questions(self):
        return {q["question_key"]: q for q in self.questions}


def _check(fx, variant="current", now=NOW):
    return verify_nine_packages._check_variant(
        fx.exam_dir, variant, fx.pins, now=now)


def _pins_file(root, exams):
    path = Path(root) / "pins.json"
    path.write_text(json.dumps({
        "ready_exams_pin": "deadbeef", "exams": exams}),
        encoding="utf-8")
    return path


class DriverTests(unittest.TestCase):
    def test_valid_variant_passes_with_all_checklist_gates(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            report = _check(fx)
            self.assertEqual(report["verdict"], "PASS", report["failures"])
            self.assertEqual(report["failures"], [])
            checks = report["driver_checks"]
            self.assertTrue(checks["content_hash"]["pass"])
            self.assertTrue(checks["receipt_evidence"]["pass"])
            self.assertEqual(checks["receipt_evidence"]["verified_rows"], 1)
            self.assertTrue(checks["import_evidence"]["pass"])
            self.assertTrue(checks["checklist_pass"])
            self.assertTrue(all(
                gate["pass"]
                for gate in checks["checklist_gates"].values()))
            self.assertEqual(len(checks["input_digests"]), 16)

    def test_missing_files_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            for missing in ("site.json", "manifest.json", "index.json"):
                (fx.variant() / missing).unlink()
                report = _check(fx)
                self.assertEqual(report["verdict"], "FAIL")
                self.assertTrue(any(
                    "missing or unreadable" in f
                    for f in report["failures"]), report["failures"])
                self.assertFalse(report["driver_checks"]["checklist_pass"])
                fx._build_variant("current")

    def test_forged_clean_tally_fails(self):
        # The tally claims a clean 3 of 3 while one sidecar is
        # wrong: the recomputed digests, not the tally, decide.
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            sidecar = fx.variant() / "sidecars" / (fx.exported[0] + ".json")
            record = json.loads(sidecar.read_text())
            record["content_hash"] = "0" * 64
            sidecar.write_text(json.dumps(record), encoding="utf-8")
            report = _check(fx)
            self.assertEqual(report["verdict"], "FAIL")
            self.assertTrue(any(
                "content_hash" in f for f in report["failures"]),
                report["failures"])

    def test_missing_sidecar_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            (fx.variant() / "sidecars" / (fx.exported[0] + ".json")).unlink()
            report = _check(fx)
            self.assertEqual(report["verdict"], "FAIL")
            self.assertTrue(any(
                "missing sidecar" in f for f in report["failures"]),
                report["failures"])
            # No sidecars directory at all also fails.
            import shutil
            shutil.rmtree(fx.variant() / "sidecars")
            report = _check(fx)
            self.assertEqual(report["verdict"], "FAIL")
            self.assertTrue(any(
                "sidecar bytes not supplied" in f
                for f in report["failures"]), report["failures"])

    def test_wrong_sidecar_id_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            sidecar = fx.variant() / "sidecars" / (fx.exported[0] + ".json")
            record = json.loads(sidecar.read_text())
            record["question_key"] = fx.exported[1]
            sidecar.write_text(json.dumps(record), encoding="utf-8")
            report = _check(fx)
            self.assertEqual(report["verdict"], "FAIL")
            self.assertTrue(any(
                "does not carry question_key" in f
                or "does not match the site question" in f
                for f in report["failures"]), report["failures"])

    def test_changed_digest_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            # Change one stem word in the pinned site file and
            # re-pin it: the sidecar digest no longer matches.
            question = dict(fx.questions[0])
            question["learner"] = {
                "stem": _choice("Stem for %s, changed." % fx.exported[0]),
                "choices": [_choice("Alpha"), _choice("Beta")]}
            questions = [question] + fx.questions[1:]
            site_bytes = json.dumps(
                {"questions": questions},
                indent=2, sort_keys=True).encode("utf-8")
            (fx.variant() / "site.json").write_bytes(site_bytes)
            pins = dict(fx.pins)
            pins["site_sha256"] = _sha256(site_bytes)
            pins["site_blob"] = _blob_sha(site_bytes)
            pins["site_bytes"] = len(site_bytes)
            manifest = json.loads(
                (fx.variant() / "manifest.json").read_text())
            manifest["site_file"] = {"sha256": pins["site_sha256"],
                                     "git_blob": pins["site_blob"]}
            (fx.variant() / "manifest.json").write_text(
                json.dumps(manifest), encoding="utf-8")
            import_evidence = json.loads(
                (fx.variant() / "import-evidence.json").read_text())
            import_evidence["site_sha"] = pins["site_sha256"]
            (fx.variant() / "import-evidence.json").write_text(
                json.dumps(import_evidence), encoding="utf-8")
            report = verify_nine_packages._check_variant(
                fx.exam_dir, "current", pins, now=NOW)
            self.assertEqual(report["verdict"], "FAIL")
            self.assertTrue(any(
                "content_hash mismatch" in f for f in report["failures"]),
                report["failures"])

    def test_interaction_only_edit_fails(self):
        # Change only the matrix interaction, not the stem: the
        # v2 digest changes and the sidecar no longer matches.
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            question = _matrix(fx.exported[0])
            fx.questions[0] = question
            fx.site_bytes = json.dumps(
                {"questions": fx.questions},
                indent=2, sort_keys=True).encode("utf-8")
            fx.pins["site_sha256"] = _sha256(fx.site_bytes)
            fx.pins["site_blob"] = _blob_sha(fx.site_bytes)
            fx.pins["site_bytes"] = len(fx.site_bytes)
            fx._build_variant("current")
            # Rebuild the sidecar for the ORIGINAL matrix, then
            # change only the interaction rows in the site file.
            original = _matrix(fx.exported[0])
            _, digest = content_digest(original)
            (fx.variant() / "sidecars" / (fx.exported[0] + ".json")).write_text(
                json.dumps({"question_key": fx.exported[0],
                            "content_hash": digest,
                            "receipt_ids": ["receipt-001"]}),
                encoding="utf-8")
            changed = _matrix(fx.exported[0])
            changed["learner"]["interaction"]["rows"] = [
                "Row one", "Row three"]
            questions = [changed] + fx.questions[1:]
            site_bytes = json.dumps(
                {"questions": questions},
                indent=2, sort_keys=True).encode("utf-8")
            (fx.variant() / "site.json").write_bytes(site_bytes)
            pins = dict(fx.pins)
            pins["site_sha256"] = _sha256(site_bytes)
            pins["site_blob"] = _blob_sha(site_bytes)
            pins["site_bytes"] = len(site_bytes)
            manifest = json.loads(
                (fx.variant() / "manifest.json").read_text())
            manifest["site_file"] = {"sha256": pins["site_sha256"],
                                     "git_blob": pins["site_blob"]}
            (fx.variant() / "manifest.json").write_text(
                json.dumps(manifest), encoding="utf-8")
            import_evidence = json.loads(
                (fx.variant() / "import-evidence.json").read_text())
            import_evidence["site_sha"] = pins["site_sha256"]
            (fx.variant() / "import-evidence.json").write_text(
                json.dumps(import_evidence), encoding="utf-8")
            report = verify_nine_packages._check_variant(
                fx.exam_dir, "current", pins, now=NOW)
            self.assertEqual(report["verdict"], "FAIL")
            self.assertTrue(any(
                "content_hash mismatch" in f for f in report["failures"]),
                report["failures"])

    def test_sc900_sidecar_shapes_match_exactly(self):
        # The accepted SC-900 shapes: single_choice (v1),
        # yes_no_matrix (v2) and inline_dropdown (v2). Each
        # sidecar digest is recomputed from the pinned site
        # content and matches exactly.
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            fx.questions = [_single(fx.exported[0]),
                            _matrix(fx.exported[1]),
                            _dropdown(fx.exported[2])]
            fx.site_bytes = json.dumps(
                {"questions": fx.questions},
                indent=2, sort_keys=True).encode("utf-8")
            fx.pins["site_sha256"] = _sha256(fx.site_bytes)
            fx.pins["site_blob"] = _blob_sha(fx.site_bytes)
            fx.pins["site_bytes"] = len(fx.site_bytes)
            fx._build_variant("current")
            checks = verify_nine_packages._driver_checks(
                fx.variant(), {}, fx.exam,
                json.loads((fx.variant() / "index.json").read_text()),
                fx.site_questions(), list(fx.exported),
                fx.pins["site_sha256"], now=NOW)
            self.assertTrue(checks["content_hash"]["pass"],
                            checks["content_hash"]["failures"])
            self.assertEqual(checks["content_hash"]["with_hash"], 3)
            # A matrix question with no sidecar is missing, not
            # skipped: the 75 SC-900 matrix and dropdown items
            # with no hash are a failure until bound.
            (fx.variant() / "sidecars" / (fx.exported[1] + ".json")).unlink()
            checks = verify_nine_packages._driver_checks(
                fx.variant(), {}, fx.exam,
                json.loads((fx.variant() / "index.json").read_text()),
                fx.site_questions(), list(fx.exported),
                fx.pins["site_sha256"], now=NOW)
            self.assertFalse(checks["content_hash"]["pass"])
            self.assertIn(fx.exported[1], checks["content_hash"]["missing"])

    def test_cism_repaired_items_match_exactly(self):
        # The six repaired CISM items keep their stored hash
        # while the sidecar binds it to the current v1 digest.
        # A changed site content breaks the binding and fails.
        cism_ids = ("CISM-q149", "CISM-q153", "CISM-q159",
                    "CISM-q161", "CISM-q163", "CISM-q181")
        questions = {qid: _single(qid) for qid in cism_ids}
        sidecars = {}
        for qid, question in questions.items():
            _, digest = content_digest(question)
            sidecars[qid] = {
                "question_key": qid,
                "content_hash": "f" * 64,
                "content_hash_recipe": RECIPE_LEGACY_CISM,
                "bound_source_digest": digest,
            }
        result = verify_sidecar_set(
            sorted(cism_ids), questions, sidecars)
        self.assertTrue(result["pass"], result["failures"])
        self.assertEqual(result["verified"], sorted(cism_ids))
        # Change one stem: the binding breaks and the item must
        # be rebound.
        changed = dict(questions["CISM-q153"])
        changed["learner"] = {
            "stem": _choice("Stem for CISM-q153, repaired again."),
            "choices": [_choice("Alpha"), _choice("Beta")]}
        questions["CISM-q153"] = changed
        result = verify_sidecar_set(
            sorted(cism_ids), questions, sidecars)
        self.assertFalse(result["pass"])
        self.assertTrue(any(
            "must be rebound" in f for f in result["failures"]),
            result["failures"])

    def test_receipt_absent_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            (fx.variant() / "receipt-ledger.json").unlink()
            report = _check(fx)
            self.assertEqual(report["verdict"], "FAIL")
            self.assertTrue(any(
                "receipt ledger missing" in f for f in report["failures"]),
                report["failures"])

    def test_receipt_stale_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            ledger = json.loads(
                (fx.variant() / "receipt-ledger.json").read_text())
            ledger["receipts"][0]["retrieval_time"] = "2026-08-01T00:00:00Z"
            (fx.variant() / "receipt-ledger.json").write_text(
                json.dumps(ledger), encoding="utf-8")
            report = _check(fx)
            self.assertEqual(report["verdict"], "FAIL")
            self.assertTrue(any(
                "is stale" in f for f in report["failures"]),
                report["failures"])

    def test_receipt_changed_claim_fails(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            ledger = json.loads(
                (fx.variant() / "receipt-ledger.json").read_text())
            # The row no longer supports its claim.
            ledger["receipts"][0]["supports_claim"] = False
            (fx.variant() / "receipt-ledger.json").write_text(
                json.dumps(ledger), encoding="utf-8")
            report = _check(fx)
            self.assertEqual(report["verdict"], "FAIL")
            self.assertTrue(any(
                "does not support its claim" in f
                for f in report["failures"]), report["failures"])
            # A changed passage no longer matches its hash.
            ledger["receipts"][0]["supports_claim"] = True
            ledger["receipts"][0]["quoted_passage"] = (
                "A different synthetic passage.")
            (fx.variant() / "receipt-ledger.json").write_text(
                json.dumps(ledger), encoding="utf-8")
            report = _check(fx)
            self.assertEqual(report["verdict"], "FAIL")
            self.assertTrue(any(
                "passage hash mismatch" in f for f in report["failures"]),
                report["failures"])
            # A row that binds only some claiming questions fails.
            ledger["receipts"][0]["quoted_passage"] = PASSAGE
            ledger["receipts"][0]["question_ids"] = [fx.exported[0]]
            (fx.variant() / "receipt-ledger.json").write_text(
                json.dumps(ledger), encoding="utf-8")
            report = _check(fx)
            self.assertEqual(report["verdict"], "FAIL")
            self.assertTrue(any(
                "does not bind its claiming questions" in f
                for f in report["failures"]), report["failures"])

    def test_valid_current_receipt_passes(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            checks = verify_nine_packages._driver_checks(
                fx.variant(), {}, fx.exam,
                json.loads((fx.variant() / "index.json").read_text()),
                fx.site_questions(), list(fx.exported),
                fx.pins["site_sha256"], now=NOW)
            self.assertTrue(checks["receipt_evidence"]["pass"])
            self.assertEqual(checks["receipt_evidence"]["verified_rows"], 1)

    def test_changed_bound_source_invalidates_prior_pass(self):
        # Changing one bound source while preserving all counts
        # invalidates a prior PASS: the input digests change and
        # the content hash no longer matches.
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            before = _check(fx)
            self.assertEqual(before["verdict"], "PASS")
            before_digests = before["driver_checks"]["input_digests"]
            question = dict(fx.questions[0])
            question["learner"] = {
                "stem": _choice("Stem for %s, reworded." % fx.exported[0]),
                "choices": [_choice("Alpha"), _choice("Beta")]}
            questions = [question] + fx.questions[1:]
            site_bytes = json.dumps(
                {"questions": questions},
                indent=2, sort_keys=True).encode("utf-8")
            (fx.variant() / "site.json").write_bytes(site_bytes)
            pins = dict(fx.pins)
            pins["site_sha256"] = _sha256(site_bytes)
            pins["site_blob"] = _blob_sha(site_bytes)
            pins["site_bytes"] = len(site_bytes)
            manifest = json.loads(
                (fx.variant() / "manifest.json").read_text())
            manifest["site_file"] = {"sha256": pins["site_sha256"],
                                     "git_blob": pins["site_blob"]}
            (fx.variant() / "manifest.json").write_text(
                json.dumps(manifest), encoding="utf-8")
            import_evidence = json.loads(
                (fx.variant() / "import-evidence.json").read_text())
            import_evidence["site_sha"] = pins["site_sha256"]
            (fx.variant() / "import-evidence.json").write_text(
                json.dumps(import_evidence), encoding="utf-8")
            after = verify_nine_packages._check_variant(
                fx.exam_dir, "current", pins, now=NOW)
            self.assertEqual(after["verdict"], "FAIL")
            self.assertNotEqual(
                after["driver_checks"]["input_digests"]["site.json"],
                before_digests["site.json"])
            # Changing one sidecar while preserving all counts
            # also invalidates the PASS.
            fx._build_variant("current")
            sidecar = fx.variant() / "sidecars" / (fx.exported[0] + ".json")
            record = json.loads(sidecar.read_text())
            record["content_hash"] = "1" * 64
            sidecar.write_text(json.dumps(record), encoding="utf-8")
            after = _check(fx)
            self.assertEqual(after["verdict"], "FAIL")

    def test_missing_import_evidence_stays_not_passed(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            (fx.variant() / "import-evidence.json").unlink()
            report = _check(fx)
            # The technical variant still passes: the import
            # gate is checklist-only, not a variant failure.
            self.assertEqual(report["verdict"], "PASS", report["failures"])
            checks = report["driver_checks"]
            self.assertFalse(checks["import_evidence"]["pass"])
            self.assertFalse(
                checks["checklist_gates"]["import_evidence_present"]["pass"])
            self.assertFalse(checks["checklist_pass"])

    def test_empty_variant_fails_not_pass_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            variant = fx.variant()
            _write(variant / "index.json", {
                "exported": [], "held": [], "incoming": 0})
            _write(variant / "site.json", {"questions": []})
            manifest = json.loads((variant / "manifest.json").read_text())
            manifest["held_items"] = []
            manifest["in_count"] = 0
            (variant / "manifest.json").write_text(
                json.dumps(manifest), encoding="utf-8")
            _write(variant / "explanations.json", [])
            for old in (variant / "sidecars").glob("*.json"):
                old.unlink()
            _write(variant / "content_hash.json", {
                "total": 0, "with_hash": 0, "without_hash": 0})
            report = _check(fx)
            self.assertEqual(report["verdict"], "FAIL")
            self.assertTrue(any(
                "empty pins" in f for f in report["failures"]),
                report["failures"])

    def test_main_rejects_empty_and_wrong_pins(self):
        with tempfile.TemporaryDirectory() as tmp:
            fx = _Fixture(tmp)
            out = Path(tmp) / "out"
            nine = list(verify_nine_packages.APPROVED_EXAMS)
            # Zero exams.
            with self.assertRaises(SystemExit) as caught:
                verify_nine_packages.main([
                    "--inputs-dir", str(fx.inputs),
                    "--pins", str(_pins_file(tmp, [])),
                    "--out-dir", str(out)])
            self.assertIn("zero exams", str(caught.exception))
            # One exam only.
            with self.assertRaises(SystemExit) as caught:
                verify_nine_packages.main([
                    "--inputs-dir", str(fx.inputs),
                    "--pins", str(_pins_file(tmp, [fx.pins])),
                    "--out-dir", str(out)])
            self.assertIn("exactly the nine approved exams",
                          str(caught.exception))
            # A duplicate exam.
            dup = [{"exam": code} for code in nine]
            dup.append({"exam": nine[0]})
            with self.assertRaises(SystemExit) as caught:
                verify_nine_packages.main([
                    "--inputs-dir", str(fx.inputs),
                    "--pins", str(_pins_file(tmp, dup)),
                    "--out-dir", str(out)])
            self.assertIn("duplicate exam", str(caught.exception))
            # An unexpected exam code.
            wrong = [{"exam": code} for code in nine[:-1]]
            wrong.append({"exam": "NO-SUCH-EXAM"})
            with self.assertRaises(SystemExit) as caught:
                verify_nine_packages.main([
                    "--inputs-dir", str(fx.inputs),
                    "--pins", str(_pins_file(tmp, wrong)),
                    "--out-dir", str(out)])
            self.assertIn("unexpected", str(caught.exception))


if __name__ == "__main__":
    unittest.main()
