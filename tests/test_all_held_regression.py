"""Regression test for the batch 1 rerun all-held bug (ORDER-028 item D).

SAA-C03 rerun 47653633449 on skill 0.2.78.1 exported 0 questions:
technical_report.json held 1019 of 1019, 1005 of them only for
domain_unmapped, while status.json counted 13 real holds and the site
file was empty, so validate_site failed. The export stage held every
domain-only item; the runner status writer did not.

This test reproduces that shape with a synthetic ACM-100 fixture only
(no real exam text): 12 clean items with no domain mapping (10
single_choice, 2 multiple_select), 1 duplicate, 1 OCR-low item and 1
out-of-scope item. It asserts the clean items export with the
domain_unmapped flag, technical_report.json held equals the real-hold
count, the site file holds the flagged items with domain Unassigned,
validate_site passes, and the runner status writer agrees with the
export stage. It must fail on the unpatched tree (0 exported).

Skipped unless a patched upstream checkout is available (CERTPASSLY_UPSTREAM
or skill/vendor/certpassly-exam-pipeline).
"""
import importlib.util
import json
import os
import sys
import tempfile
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


def _load(name, path=None):
    if UP is None:
        return None
    os.environ["CERTPASSLY_SKILL_ROOT"] = str(UP)
    sys.path.insert(0, str(UP / "scripts"))
    if path is None:
        path = UP / "scripts" / (name + ".py")
    spec = importlib.util.spec_from_file_location(name, path)
    mod = importlib.util.module_from_spec(spec)
    sys.modules[name] = mod
    spec.loader.exec_module(mod)
    return mod


BTE = None
OCR_RETRY = None
V2 = None
R3P = None
if UP is not None:
    # Load ocr_retry first: build_technical_export imports it, and
    # the test monkeypatches OCR_RETRY.retry_item, so both must
    # reference the same module object.
    OCR_RETRY = _load("ocr_retry")
    BTE = _load("build_technical_export")
    V2 = _load("validate_question_v2")
    R3P = _load("run_three_phase", ROOT / "scripts" / "run_three_phase.py")

EXAM = "ACM-100"
OPTIONS = {"a": "Blue", "b": "Green", "c": "Red", "d": "Yellow"}
N_SINGLE = 10
N_MULTI = 2
N_CLEAN = N_SINGLE + N_MULTI


def _stem(n, multi=False):
    if multi:
        return ("Which two synthetic colors appear in the test flag %d? "
                "Select two." % n)
    return ("Which synthetic color is the sky in test town %d?" % n)


def _item(key, n, multi=False):
    return {"question_key": key, "source_number": n,
            "stem": _stem(n, multi), "options": dict(OPTIONS),
            "question_images": [], "answer_images": [],
            "answer_raw": "A, C" if multi else "A",
            "pages": [1]}


def _split():
    items = {}
    for n in range(1, N_SINGLE + 1):
        key = "q%03d" % n
        items[key] = _item(key, n)
    for n in range(N_SINGLE + 1, N_SINGLE + N_MULTI + 1):
        key = "q%03d" % n
        items[key] = _item(key, n, multi=True)
    items["q013"] = _item("q013", 13)
    items["q014"] = _item("q014", 14)
    items["q015"] = _item("q015", 15)
    return items


def _ocr(conf=97.0):
    out = {"tesseract": "5.5", "items": {}}
    for key, item in _split().items():
        words = (_stem(item["source_number"],
                       item["source_number"] > N_SINGLE
                       and item["source_number"] <= N_SINGLE + N_MULTI)
                 + " Blue Green Red Yellow").split()
        c = 92.0 if key == "q014" else conf
        out["items"][key] = {
            "images": [{"file": "p-%s.png" % key,
                        "words": [{"text": w, "conf": c} for w in words],
                        "lines": [{"t": " ".join(words)}],
                        "text": " ".join(words)}],
            "confidence": c, "min_confidence": c, "agree": True}
    return out


def _write_workspace(root):
    out = root / "out" / EXAM
    (out / "extracted").mkdir(parents=True)
    (root / "review").mkdir(parents=True)
    (root / "catalog.csv").write_text(
        "exam_code,vendor,certification,exam_name,sheet_label\n"
        "ACM-100,Synthetic Vendor,Synthetic Cert,Synthetic Exam,ACM-100\n",
        encoding="utf-8")
    (out / "extracted" / "split.json").write_text(
        json.dumps(_split()), encoding="utf-8")
    (out / "extracted" / "visual_draft.json").write_text(
        json.dumps({key: {} for key in _split()}), encoding="utf-8")
    (out / "extracted" / "ocr.json").write_text(
        json.dumps(_ocr()), encoding="utf-8")
    (out / "extracted" / "dedupe-held.json").write_text(
        json.dumps({"held": [{"question_key": "q013",
                              "duplicate_of": "q001"}]}),
        encoding="utf-8")
    (root / "review" / "domain-mapping.json").write_text(
        json.dumps({"rows": [
            {"question_key": "q015", "status": "held_out_of_scope",
             "citation": "Guide section 2: synthetic items out of scope."}]}),
        encoding="utf-8")
    return out


@unittest.skipUnless(UP is not None and BTE is not None,
                     "needs a patched upstream checkout")
class AllHeldRegressionTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.base = Path(self.tmp.name)
        self.root = self.base / "root"
        # The OCR retry would re-read with no PDF on disk; keep the
        # original evaluation, as the retry-no-degrade tests do.
        self._orig_retry = BTE.ocr_retry.retry_item
        self._orig_region = BTE.ocr_retry.retry_page_region

        def _no_retry(item, ocr_item, out_dir, pdf, cfg=None):
            return ocr_item, {"item": item.get("question_key"),
                              "outcome": "still_held"}

        BTE.ocr_retry.retry_item = _no_retry
        BTE.ocr_retry.retry_page_region = _no_retry

    def tearDown(self):
        BTE.ocr_retry.retry_item = self._orig_retry
        BTE.ocr_retry.retry_page_region = self._orig_region
        self.tmp.cleanup()

    def test_domain_unmapped_items_export_and_reports_agree(self):
        out = _write_workspace(self.root)
        rc = BTE.main(["--exam", EXAM, "--out-dir", str(out),
                       "--root", str(self.root)])
        self.assertEqual(rc, 0)

        report = json.loads(
            (out / "export" / "technical_report.json").read_text(
                encoding="utf-8"))
        # The export stage exports the clean items: detected is the
        # clean count, held is only the real holds (duplicate, OCR
        # low, out of scope), never the domain-only items.
        self.assertEqual(report["detected"], N_CLEAN, report)
        self.assertEqual(report["held"], 3, report)
        self.assertEqual(report["total"], 15, report)
        fid_rows = report["fidelity_items"]
        self.assertEqual(len(fid_rows), 14, fid_rows)
        exported_rows = [r for r in fid_rows
                         if r.get("status") == "exported"]
        held_rows = [r for r in fid_rows if r.get("status") == "held"]
        self.assertEqual(len(exported_rows), N_CLEAN, fid_rows)
        self.assertEqual(len(held_rows), 2, fid_rows)
        # Every exported row carries the flag; no held row is held
        # only for the missing domain.
        for row in exported_rows:
            self.assertEqual(row.get("flags"), ["domain_unmapped"], row)
        for row in held_rows:
            self.assertNotIn("domain_unmapped", row.get("reason") or "",
                             row)
        self.assertEqual({r["question_key"] for r in held_rows},
                         {"q014", "q015"})

        cannot = json.loads(
            (out / "export" / "cannot-convert.json").read_text(
                encoding="utf-8"))
        self.assertEqual(len(cannot), 3, cannot)
        self.assertEqual({c["question_key"] for c in cannot},
                         {"q013", "q014", "q015"})
        for entry in cannot:
            self.assertNotIn("domain_unmapped",
                             entry.get("reason") or "", entry)

        site = json.loads(
            (out / ("%s.site-format.v2.json" % EXAM)).read_text(
                encoding="utf-8"))
        questions = site.get("questions") or []
        self.assertEqual(len(questions), N_CLEAN, site)
        self.assertEqual(site["exam"]["question_count"], N_CLEAN)
        for q in questions:
            self.assertEqual(q.get("domain"), "Unassigned", q)
        types = sorted(q.get("type") for q in questions)
        self.assertEqual(types.count("single_choice"), N_SINGLE)
        self.assertEqual(types.count("multiple_select"), N_MULTI)

        # validate_site passes on a site file carrying Unassigned
        # domains: domain is a free string in the schema.
        self.assertEqual(
            V2.main([str(out / ("%s.site-format.v2.json" % EXAM))]), 0)

        # The runner status writer reads the same held decision as
        # the export stage: cannot-convert.json holds only the real
        # holds, and the t436u flag move leaves them held, so the
        # status held_count equals technical_report.json held.
        held_items, _unmapped, _out_of_scope = R3P._collect_held_items(
            cannot, {}, [])
        self.assertEqual(len(held_items), 3, held_items)
        self.assertEqual({e["id"] for e in held_items},
                         {"q013", "q014", "q015"})
        reports = out / "phase-reports"
        reports.mkdir(parents=True)
        (reports / "research-worklist.json").write_text(
            json.dumps({"exported_question_count": N_CLEAN}),
            encoding="utf-8")
        sidecar = {"exam": EXAM, "items": [
            {"question_key": "q%03d" % n, "flags": ["domain_unmapped"],
             "flag_reason": "No domain mapping row for this question.",
             "confidence_pct": 50, "confidence_source": "fallback"}
            for n in range(1, N_CLEAN + 1)]}
        # t128 canonical bare-id rule: the sidecar rows carry
        # bare ids, so the legitimate rows are fixed at source
        # with one explicit alias per bare id naming the
        # shipped full id. No suffix inference.
        aliases = {"q%03d" % n: "%s-q%03d" % (EXAM, n)
                   for n in range(1, N_CLEAN + 1)}
        R3P._write_public_summary(reports, EXAM, {}, "ok", 0, None,
                                  ready_flags=sidecar,
                                  aliases=aliases)
        summary = json.loads(
            (reports / "public-summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["held_count"], report["held"], summary)
        self.assertEqual(summary["held_count"], 3, summary)
        # ORDER-029 item 8: the summary counts flags from the
        # fidelity rows, the same source the export uses. All 12
        # clean items shipped flagged domain_unmapped, so the
        # flagged count and the unmapped count are 12, not 0.
        self.assertEqual(summary["flagged_count"], N_CLEAN, summary)
        self.assertEqual(summary["domain_unmapped_count"], N_CLEAN,
                         summary)
        self.assertEqual({e["id"] for e in summary["flagged_items"]},
                         {"q%03d" % n for n in range(1, N_CLEAN + 1)})
        self.assertEqual({e["id"] for e in summary["held_items"]},
                         {"q013", "q014", "q015"})
        self.assertEqual(summary["exported_question_count"], N_CLEAN)
        self.assertFalse(summary["nothing_exportable_yet"])


if __name__ == "__main__":
    unittest.main()
