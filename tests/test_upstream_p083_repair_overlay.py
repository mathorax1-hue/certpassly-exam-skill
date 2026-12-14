"""Regression test for t114 MM-15 p083: the vendor pipeline applies
the reviewed repair overlay at stage_export.

The builder passes a reviewed repair decisions file (version 1:
id, source_digest, option_bindings, approved/pending/rejected
per id). The patch matches the digest against the extracted
source item out/<exam>/extracted/items/<id>.json, so a stale
repair can never rewrite a question whose source changed. An
approved decision with a matching digest and consistent bindings
rewrites the site question's choices and keeps the recorded
answer_key; any other outcome removes the question from the site
file and holds it in export/cannot-convert.json with a specific
reason, updates the site header count, and records the per-id
outcome in export/repair-overlay-report.json. Ids the overlay
does not list are untouched.

All fixtures are synthetic; no real exam text, no real repair
decisions. Set CERTPASSLY_UPSTREAM to a vendor checkout to run
against it (for example a pristine checkout for the fail-before
check). The tree needs p083 (it applies after p081 in patch
order); without it the import of _apply_repair_overlay fails.
"""
from __future__ import annotations

import hashlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def _vendor_dir():
    env = os.environ.get("CERTPASSLY_UPSTREAM")
    if env and Path(env, "scripts", "run_pipeline.py").is_file():
        return Path(env)
    vend = ROOT / "vendor" / "certpassly-exam-pipeline"
    if (vend / "scripts" / "run_pipeline.py").is_file():
        return vend
    return None


VENDOR = _vendor_dir()
if VENDOR is not None:
    sys.path.insert(0, str(VENDOR / "scripts"))
    import run_pipeline as rp


def _choice(text):
    return [{"type": "paragraph", "content": [{"text": text}]}]


def _question(qid, key, choices):
    return {"question_key": qid, "answer_key": [key],
            "choices": [_choice(c) for c in choices]}


class _Log:
    def __init__(self):
        self.lines = []

    def write(self, text):
        self.lines.append(text)

    def flush(self):
        pass


@unittest.skipUnless(VENDOR is not None, "no upstream checkout")
@unittest.skipUnless(hasattr(rp, "_apply_repair_overlay") if VENDOR is not None else False,
                     "vendor tree has no p083 _apply_repair_overlay")
class RepairOverlayTests(unittest.TestCase):
    """p083: _apply_repair_overlay at stage_export."""

    def _write_out(self, items, questions, cannot=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        out = Path(tmp.name) / "out" / "TEST-P083"
        (out / "extracted" / "items").mkdir(parents=True)
        (out / "export").mkdir(parents=True)
        digests = {}
        for qid, doc in items.items():
            data = json.dumps(doc, indent=2, ensure_ascii=False).encode()
            (out / "extracted" / "items" / (qid + ".json")).write_bytes(data)
            digests[qid] = hashlib.sha256(data).hexdigest()
        site = {"exam": {"code": "TEST-P083",
                         "question_count": len(questions)},
                "questions": questions}
        (out / "TEST-P083.site-format.v2.json").write_text(
            json.dumps(site, indent=2, ensure_ascii=False),
            encoding="utf-8")
        if cannot is not None:
            (out / "export" / "cannot-convert.json").write_text(
                json.dumps(cannot, indent=2, ensure_ascii=False),
                encoding="utf-8")
        return out, digests

    def _write_overlay(self, out, decisions):
        path = Path(out).parent / "repair-overlay.json"
        path.write_text(json.dumps(
            {"version": 1, "decisions": decisions}, indent=2),
            encoding="utf-8")
        return str(path)

    def _read_site(self, out):
        return json.loads(
            (out / "TEST-P083.site-format.v2.json").read_text(
                encoding="utf-8"))

    def _read_cannot(self, out):
        path = out / "export" / "cannot-convert.json"
        if not path.is_file():
            return []
        return json.loads(path.read_text(encoding="utf-8"))

    def _read_report(self, out):
        return json.loads(
            (out / "export" / "repair-overlay-report.json").read_text(
                encoding="utf-8"))

    def test_approved_matching_digest_rewrites_choices_keeps_key(self):
        items = {"TEST-P083-q001": {
            "question_key": "TEST-P083-q001",
            "options": {"A": "Old one", "B": "Old two", "C": "Old three",
                        "D": "Old four"}}}
        questions = [_question("TEST-P083-q001", 1,
                               ["Old one", "Old two", "Old three",
                                "Old four"])]
        out, digests = self._write_out(items, questions)
        overlay = self._write_overlay(out, [{
            "id": "TEST-P083-q001",
            "source_digest": digests["TEST-P083-q001"],
            "option_bindings": {"A": "New one", "B": "New two",
                                "C": "New three", "D": "New four"},
            "decision": "approved"}])
        rp._apply_repair_overlay(str(out), "TEST-P083", overlay, _Log())
        site = self._read_site(out)
        self.assertEqual(len(site["questions"]), 1)
        q = site["questions"][0]
        self.assertEqual(q["answer_key"], [1])
        self.assertEqual(
            [c[0]["content"][0]["text"] for c in q["choices"]],
            ["New one", "New two", "New three", "New four"])
        self.assertEqual(site["exam"]["question_count"], 1)
        report = self._read_report(out)
        self.assertEqual((report["applied"], report["held"]), (1, 0))
        self.assertEqual(report["outcomes"], [
            {"id": "TEST-P083-q001", "outcome": "applied", "reason": ""}])

    def test_rich_choice_shape_matches_exporter(self):
        import export_question_v2 as E
        for text in ("plain text", "with <angle> brackets",
                     "first line\nsecond line", " "):
            self.assertEqual(rp._rich_choice(text), E.plain_to_rich(text))

    def test_pending_decision_holds_the_question(self):
        items = {"TEST-P083-q001": {
            "question_key": "TEST-P083-q001",
            "options": {"A": "One", "B": "Two"}}}
        questions = [_question("TEST-P083-q001", 0, ["One", "Two"]),
                     _question("TEST-P083-q002", 0, ["Untouched"])]
        out, digests = self._write_out(items, questions)
        overlay = self._write_overlay(out, [{
            "id": "TEST-P083-q001",
            "source_digest": digests["TEST-P083-q001"],
            "option_bindings": {"A": "One", "B": "Two"},
            "decision": "pending"}])
        rp._apply_repair_overlay(str(out), "TEST-P083", overlay, _Log())
        site = self._read_site(out)
        self.assertEqual(
            [q["question_key"] for q in site["questions"]],
            ["TEST-P083-q002"])
        self.assertEqual(site["exam"]["question_count"], 1)
        cannot = self._read_cannot(out)
        self.assertEqual(cannot, [{"question_key": "TEST-P083-q001",
                                   "reason": "repair_decision_pending"}])
        report = self._read_report(out)
        self.assertEqual((report["applied"], report["held"]), (0, 1))
        self.assertEqual(report["outcomes"], [
            {"id": "TEST-P083-q001", "outcome": "held",
             "reason": "repair_decision_pending"}])

    def test_rejected_decision_holds_the_question(self):
        items = {"TEST-P083-q001": {
            "question_key": "TEST-P083-q001",
            "options": {"A": "One", "B": "Two"}}}
        questions = [_question("TEST-P083-q001", 0, ["One", "Two"])]
        out, digests = self._write_out(items, questions)
        overlay = self._write_overlay(out, [{
            "id": "TEST-P083-q001",
            "source_digest": digests["TEST-P083-q001"],
            "option_bindings": {"A": "One", "B": "Two"},
            "decision": "rejected"}])
        rp._apply_repair_overlay(str(out), "TEST-P083", overlay, _Log())
        self.assertEqual(self._read_site(out)["questions"], [])
        self.assertEqual(self._read_cannot(out), [
            {"question_key": "TEST-P083-q001",
             "reason": "repair_decision_rejected"}])

    def test_digest_mismatch_holds_the_question(self):
        items = {"TEST-P083-q001": {
            "question_key": "TEST-P083-q001",
            "options": {"A": "One", "B": "Two"}}}
        questions = [_question("TEST-P083-q001", 0, ["One", "Two"])]
        out, digests = self._write_out(items, questions)
        overlay = self._write_overlay(out, [{
            "id": "TEST-P083-q001",
            "source_digest": "0" * 64,
            "option_bindings": {"A": "One", "B": "Two"},
            "decision": "approved"}])
        rp._apply_repair_overlay(str(out), "TEST-P083", overlay, _Log())
        self.assertEqual(self._read_site(out)["questions"], [])
        self.assertEqual(self._read_cannot(out), [
            {"question_key": "TEST-P083-q001",
             "reason": "repair_digest_mismatch"}])

    def test_missing_source_holds_the_question(self):
        questions = [_question("TEST-P083-q001", 0, ["One", "Two"])]
        out, _ = self._write_out({}, questions)
        overlay = self._write_overlay(out, [{
            "id": "TEST-P083-q001",
            "source_digest": "a" * 64,
            "option_bindings": {"A": "One", "B": "Two"},
            "decision": "approved"}])
        rp._apply_repair_overlay(str(out), "TEST-P083", overlay, _Log())
        self.assertEqual(self._read_site(out)["questions"], [])
        self.assertEqual(self._read_cannot(out), [
            {"question_key": "TEST-P083-q001",
             "reason": "repair_source_missing"}])

    def test_binding_letters_must_match_source(self):
        items = {"TEST-P083-q001": {
            "question_key": "TEST-P083-q001",
            "options": {"A": "One", "B": "Two", "C": "Three"}}}
        questions = [_question("TEST-P083-q001", 0,
                               ["One", "Two", "Three"])]
        out, digests = self._write_out(items, questions)
        overlay = self._write_overlay(out, [{
            "id": "TEST-P083-q001",
            "source_digest": digests["TEST-P083-q001"],
            "option_bindings": {"A": "One", "B": "Two"},
            "decision": "approved"}])
        rp._apply_repair_overlay(str(out), "TEST-P083", overlay, _Log())
        self.assertEqual(self._read_site(out)["questions"], [])
        self.assertEqual(self._read_cannot(out), [
            {"question_key": "TEST-P083-q001",
             "reason": "repair_digest_mismatch"}])

    def test_unlisted_ids_untouched_and_existing_holds_kept(self):
        items = {"TEST-P083-q001": {
            "question_key": "TEST-P083-q001",
            "options": {"A": "One", "B": "Two"}}}
        questions = [_question("TEST-P083-q001", 0, ["One", "Two"]),
                     _question("TEST-P083-q002", 1, ["Keep", "Me"])]
        out, digests = self._write_out(
            items, questions,
            cannot=[{"question_key": "TEST-P083-q009",
                     "reason": "answer_count_mismatch"}])
        overlay = self._write_overlay(out, [{
            "id": "TEST-P083-q001",
            "source_digest": digests["TEST-P083-q001"],
            "option_bindings": {"A": "One", "B": "Two"},
            "decision": "approved"}])
        rp._apply_repair_overlay(str(out), "TEST-P083", overlay, _Log())
        site = self._read_site(out)
        self.assertEqual(
            [q["question_key"] for q in site["questions"]],
            ["TEST-P083-q001", "TEST-P083-q002"])
        self.assertEqual(self._read_cannot(out), [
            {"question_key": "TEST-P083-q009",
             "reason": "answer_count_mismatch"}])

    def test_approved_not_shipped_is_recorded_not_held(self):
        items = {"TEST-P083-q001": {
            "question_key": "TEST-P083-q001",
            "options": {"A": "One", "B": "Two"}}}
        out, digests = self._write_out(items, [])
        overlay = self._write_overlay(out, [{
            "id": "TEST-P083-q001",
            "source_digest": digests["TEST-P083-q001"],
            "option_bindings": {"A": "One", "B": "Two"},
            "decision": "approved"}])
        rp._apply_repair_overlay(str(out), "TEST-P083", overlay, _Log())
        self.assertEqual(self._read_site(out)["questions"], [])
        self.assertEqual(self._read_cannot(out), [])
        report = self._read_report(out)
        self.assertEqual(report["outcomes"], [
            {"id": "TEST-P083-q001", "outcome": "not_shipped",
             "reason": "repair_source_missing"}])

    def test_malformed_overlay_fails_loudly(self):
        out, _ = self._write_out({}, [])
        bad = Path(out).parent / "bad-overlay.json"
        bad.write_text("{not json", encoding="utf-8")
        with self.assertRaises(SystemExit) as ctx:
            rp._apply_repair_overlay(str(out), "TEST-P083", str(bad),
                                     _Log())
        self.assertEqual(ctx.exception.code, 2)
        bad.write_text(json.dumps({"version": 2, "decisions": []}),
                       encoding="utf-8")
        with self.assertRaises(SystemExit) as ctx:
            rp._apply_repair_overlay(str(out), "TEST-P083", str(bad),
                                     _Log())
        self.assertEqual(ctx.exception.code, 2)


if __name__ == "__main__":
    unittest.main()
