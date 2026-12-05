"""Tests for ORDER-020 W3, patch p058: held_out_of_scope status.

Exam ruling (ORDER-020): q022 and q077 are out of scope (task
statement 2.2 is excluded by the current guide). They stay held,
never deleted, never public, and never go to the owner queue. The
export holds them with held_out_of_scope and the guide citation
instead of domain_unmapped, so the public summary and the domain
mapper read "mapped" when every exported question is mapped.

- _load_reviewed_out_of_scope reads rows from
  <root>/review/domain-mapping.json with status held_out_of_scope
  (or domain held_out_of_scope). A row with no citation still
  holds, with a generic tail. Other rows are ignored.
- The export bank loop holds an out-of-scope item before any type
  work, with a fidelity row (the review pack reads held items from
  fidelity rows) and a bank record, and continues with the rest.
- The dedupe check stays first: a duplicate that is also out of
  scope keeps the duplicate reason.

All fixtures are synthetic; no real exam text is used. Skipped
unless a patched upstream checkout is available (CERTPASSLY_UPSTREAM
or skill/vendor/certpassly-exam-pipeline).
"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]

CITATION = ("task statement 2.2 is excluded by the current guide "
            "(guide PDF sha256 c42e7a55096ef6035de87e51dd915c0ae4b2f31f2d5c"
            "4d6ab2f4e8b78becd329)")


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


def _mapping(rows):
    return rows


@unittest.skipUnless(UP is not None, "patched upstream checkout not found")
class LoadOutOfScopeTests(unittest.TestCase):
    def _root(self, tmp, rows):
        root = Path(tmp)
        (root / "review").mkdir(parents=True, exist_ok=True)
        (root / "review" / "domain-mapping.json").write_text(
            json.dumps(_mapping(rows)), encoding="utf-8")
        return root

    def test_status_form_with_citation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp, [
                {"question_key": "SYN-100-q022",
                 "status": "held_out_of_scope", "citation": CITATION}])
            self.assertEqual(BTE._load_reviewed_out_of_scope(root),
                             {"SYN-100-q022": CITATION})

    def test_domain_form_counts_too(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp, [
                {"question_key": "SYN-100-q077",
                 "domain": "held_out_of_scope", "citation": CITATION}])
            self.assertEqual(BTE._load_reviewed_out_of_scope(root),
                             {"SYN-100-q077": CITATION})

    def test_bare_key_form_is_kept_as_written(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp, [
                {"question_key": "q022",
                 "status": "held_out_of_scope", "citation": CITATION}])
            self.assertEqual(BTE._load_reviewed_out_of_scope(root),
                             {"q022": CITATION})

    def test_row_without_citation_still_holds(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp, [
                {"question_key": "SYN-100-q022",
                 "status": "held_out_of_scope"}])
            self.assertEqual(BTE._load_reviewed_out_of_scope(root),
                             {"SYN-100-q022": ""})

    def test_other_rows_are_ignored(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = self._root(tmp, [
                {"question_key": "SYN-100-q001", "domain": "One Domain"},
                {"question_key": "SYN-100-q002", "status": "mapped",
                 "domain": "One Domain"},
                {"question_key": "", "status": "held_out_of_scope",
                 "citation": CITATION}])
            self.assertEqual(BTE._load_reviewed_out_of_scope(root), {})

    def test_missing_file_means_no_rows(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(BTE._load_reviewed_out_of_scope(Path(tmp)), {})

    def test_citation_lookup_tries_bare_then_prefixed(self):
        mapping = {"q022": "bare citation"}
        self.assertEqual(
            BTE._out_of_scope_citation_for(mapping, "SYN-100", "q022"),
            "bare citation")
        mapping = {"SYN-100-q022": "prefixed citation"}
        self.assertEqual(
            BTE._out_of_scope_citation_for(mapping, "SYN-100", "q022"),
            "prefixed citation")
        self.assertIsNone(
            BTE._out_of_scope_citation_for(mapping, "SYN-100", "q023"))
        mapping = {"SYN-100-q022": ""}
        self.assertEqual(
            BTE._out_of_scope_citation_for(mapping, "SYN-100", "q022"), "")


@unittest.skipUnless(UP is not None, "patched upstream checkout not found")
class ExportOutOfScopeTests(unittest.TestCase):
    """A real build_technical_export.main() on a minimal fixture."""

    def _split_item(self, key, stem):
        return {"question_key": key, "stem": stem,
                "options": {"a": "First option", "b": "Second option"},
                "answer_raw": "A", "pages": [1],
                "question_images": [], "answer_images": [],
                "source_number": int(key[1:])}

    def test_out_of_scope_items_are_held_with_the_citation(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ws"
            out = root / "out" / "SYN-100"
            (out / "extracted").mkdir(parents=True)
            (root / "review").mkdir(parents=True)
            (root / "review" / "domain-mapping.json").write_text(
                json.dumps([
                    {"question_key": "SYN-100-q022",
                     "status": "held_out_of_scope", "citation": CITATION},
                    {"question_key": "q077",
                     "domain": "held_out_of_scope", "citation": CITATION},
                ]), encoding="utf-8")
            (root / "domains.json").write_text(
                json.dumps({"domains": [{"name": "One Domain"}]}),
                encoding="utf-8")
            split = {
                "q022": self._split_item("q022", "First synthetic stem"),
                "q077": self._split_item("q077", "Second synthetic stem"),
            }
            (out / "extracted" / "split.json").write_text(
                json.dumps(split), encoding="utf-8")
            (out / "extracted" / "visual_draft.json").write_text(
                "{}", encoding="utf-8")
            (out / "extracted" / "ocr.json").write_text(
                json.dumps({"items": {}}), encoding="utf-8")
            rc = BTE.main(["--exam", "SYN-100", "--out-dir", str(out),
                           "--root", str(root)])
            self.assertEqual(rc, 0)
            cannot = json.loads(
                (out / "export" / "cannot-convert.json").read_text(
                    encoding="utf-8"))
            self.assertEqual(cannot, [
                {"question_key": "q022",
                 "reason": "held_out_of_scope; " + CITATION},
                {"question_key": "q077",
                 "reason": "held_out_of_scope; " + CITATION},
            ])
            report = json.loads(
                (out / "export" / "technical_report.json").read_text(
                    encoding="utf-8"))
            self.assertEqual(report["detected"], 0)
            self.assertEqual(report["held"], 2)
            fid = {row["question_key"]: row
                   for row in report["fidelity_items"]}
            for key in ("q022", "q077"):
                self.assertEqual(fid[key]["status"], "held")
                self.assertEqual(fid[key]["reason"],
                                 "held_out_of_scope; " + CITATION)
                self.assertIsNone(fid[key]["type"])
                self.assertIsNone(fid[key]["coverage_percent"])
            site = json.loads(
                (out / "SYN-100.site-format.v2.json").read_text(
                    encoding="utf-8"))
            self.assertEqual(site["questions"], [])
            bank = json.loads(
                (out / "questions.json").read_text(encoding="utf-8"))
            self.assertEqual(
                [(r["question_key"], r["held"]) for r in bank["questions"]],
                [("q022", True), ("q077", True)])

    def test_out_of_scope_without_citation_uses_generic_tail(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp) / "ws"
            out = root / "out" / "SYN-100"
            (out / "extracted").mkdir(parents=True)
            (root / "review").mkdir(parents=True)
            (root / "review" / "domain-mapping.json").write_text(
                json.dumps([{"question_key": "SYN-100-q022",
                             "status": "held_out_of_scope"}]),
                encoding="utf-8")
            split = {"q022": self._split_item("q022", "Synthetic stem")}
            (out / "extracted" / "split.json").write_text(
                json.dumps(split), encoding="utf-8")
            (out / "extracted" / "visual_draft.json").write_text(
                "{}", encoding="utf-8")
            (out / "extracted" / "ocr.json").write_text(
                json.dumps({"items": {}}), encoding="utf-8")
            rc = BTE.main(["--exam", "SYN-100", "--out-dir", str(out),
                           "--root", str(root)])
            self.assertEqual(rc, 0)
            cannot = json.loads(
                (out / "export" / "cannot-convert.json").read_text(
                    encoding="utf-8"))
            self.assertEqual(cannot, [
                {"question_key": "q022",
                 "reason": "held_out_of_scope; "
                           "out of scope per the current guide"},
            ])


if __name__ == "__main__":
    unittest.main()
