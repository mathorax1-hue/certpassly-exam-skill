"""Synthetic tests for scripts/build_catalog_workbook.py.

All facts, receipts and page names are invented for these tests. No real
exam content, no real question text, no answer keys.
"""
from __future__ import annotations

import csv
import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "build_catalog_workbook.py"
spec = importlib.util.spec_from_file_location("build_catalog_workbook", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

SHA = "b" * 64


def _receipt(url="https://learn.vendor-official.example/syn-100",
             host="learn.vendor-official.example"):
    return {
        "url": url,
        "sha256": SHA,
        "date_karachi": "2026-12-01T10:00:00+05:00",
        "quote": "The exam lasts 90 minutes.",
        "official_host": host,
    }


def _fact(sheet, row, field, value, receipt=_receipt()):
    return {"sheet": sheet, "row": row, "field": field, "value": value,
            "receipt": receipt}


def _receipts_doc(facts, pages=None):
    return {"facts": facts,
            "pages": pages if pages is not None
            else [{"page_type": "exam", "exam_code": "SYN-100"}]}


def _contract_fixture():
    """Synthetic contract fixture (G75): the old minimal columns as
    contract fields, WITHOUT receipt columns: the site does not know
    them, so a contract-driven workbook never writes them. This
    proves the contract mechanism only; the real
    STAGING_IMPORT_CONTRACT.json headers are not in this repo and
    are not claimed here."""
    sheets = {}
    for name, (keys, values) in tool.SHEETS.items():
        sheets[name] = {"key_field": keys,
                        "fields": list(keys) + list(values)}
    return sheets


def _read_csv(path: Path) -> list[dict]:
    with path.open(encoding="utf-8", newline="") as handle:
        return list(csv.DictReader(handle))


class WorkbookTests(unittest.TestCase):
    def _build(self, tmp: Path, doc, contract=None):
        receipts = tmp / "receipts.json"
        receipts.write_text(json.dumps(doc), encoding="utf-8")
        out = tmp / "workbook"
        manifest = tool.build(receipts, out,
                              contract if contract is not None
                              else _contract_fixture())
        return out, manifest

    def test_no_contract_writes_no_csvs_and_holds(self):
        with tempfile.TemporaryDirectory() as tmp:
            receipts = Path(tmp) / "receipts.json"
            receipts.write_text(json.dumps(_receipts_doc([])),
                                encoding="utf-8")
            out = Path(tmp) / "workbook"
            manifest = tool.build(receipts, out)
            self.assertEqual(manifest["status"], "held")
            self.assertEqual(manifest["reason"],
                             "workbook_contract_unavailable")
            self.assertEqual(list(out.glob("*.csv")), [])
            self.assertTrue((out / "manifest.json").is_file())

    def test_contract_with_new_sheets_builds_sixteen(self):
        contract = _contract_fixture()
        for name in ("Questions", "Answer Options", "Explanations",
                     "Question Sources", "Reviews", "Products",
                     "Launch Checklist"):
            contract[name] = {"key_field": "key",
                              "fields": ["key", "value"]}
        with tempfile.TemporaryDirectory() as tmp:
            out, manifest = self._build(Path(tmp), _receipts_doc([]),
                                        contract)
            self.assertEqual(manifest["status"], "built")
            self.assertEqual(len(manifest["sheets"]), 16)
            for name in contract:
                self.assertTrue((out / f"{name}.csv").is_file(), name)

    def test_two_facts_fill_exactly_those_cells(self):
        facts = [
            _fact("Exams", {"exam_code": "SYN-100"},
                  "official_duration_minutes", "90"),
            _fact("Exams", {"exam_code": "SYN-100"},
                  "official_passing_score", "700"),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            out, manifest = self._build(Path(tmp), _receipts_doc(facts))
            exams = _read_csv(out / "Exams.csv")
            self.assertEqual(len(exams), 1)
            row = exams[0]
            self.assertEqual(row["exam_code"], "SYN-100")
            self.assertEqual(row["official_duration_minutes"], "90")
            self.assertEqual(row["official_passing_score"], "700")
            # G75: receipt columns are not written; the site does not
            # know them. The receipt lives in Sources and the manifest.
            self.assertNotIn("receipt_url", row)
            self.assertNotIn("receipt_sha256", row)
            self.assertNotIn("receipt_date_karachi", row)
            # Every other value cell on the row stays empty.
            self.assertEqual(row["official_name"], "")
            self.assertEqual(row["question_count"], "")
            self.assertEqual(manifest["filled_cells"], 2)
            self.assertEqual(manifest["missing_count"], 0)
            self.assertEqual(manifest["rejected_count"], 0)
            # All nine sheets exist, plus the manifest.
            for sheet in tool.SHEETS:
                self.assertTrue((out / f"{sheet}.csv").is_file(), sheet)
            self.assertTrue((out / "manifest.json").is_file())
            # Page Copy prose is always empty.
            copy_rows = _read_csv(out / "Page Copy.csv")
            exam_rows = [r for r in copy_rows
                         if r["page_type"] == "exam"]
            self.assertEqual(len(exam_rows), 1)
            self.assertEqual(exam_rows[0]["prose"], "")
            # Practice test and simulator rows exist with empty prose.
            for page_type in ("practice test", "simulator"):
                rows = [r for r in copy_rows
                        if r["page_type"] == page_type]
                self.assertEqual(len(rows), 1, page_type)
                self.assertEqual(rows[0]["prose"], "")
                self.assertEqual(rows[0]["source_note"], tool.NO_PROSE_NOTE)
            # The receipt is registered once in Sources.
            sources = _read_csv(out / "Sources.csv")
            self.assertEqual(len(sources), 1)
            self.assertEqual(sources[0]["source_url"],
                             "https://learn.vendor-official.example/syn-100")

    def test_fact_with_no_receipt_is_left_blank_and_listed_missing(self):
        facts = [
            _fact("Exams", {"exam_code": "SYN-100"},
                  "official_duration_minutes", "90"),
            {"sheet": "Exams", "row": {"exam_code": "SYN-100"},
             "field": "official_passing_score", "value": "700",
             "receipt": None},
        ]
        with tempfile.TemporaryDirectory() as tmp:
            out, manifest = self._build(Path(tmp), _receipts_doc(facts))
            exams = _read_csv(out / "Exams.csv")
            self.assertEqual(len(exams), 1)
            self.assertEqual(exams[0]["official_duration_minutes"], "90")
            self.assertEqual(exams[0]["official_passing_score"], "")
            self.assertEqual(manifest["filled_cells"], 1)
            self.assertEqual(manifest["missing_count"], 1)
            self.assertIn("no receipt", manifest["missing"][0]["reason"])

    def test_non_official_host_is_rejected_and_cell_stays_empty(self):
        facts = [
            _fact("Exams", {"exam_code": "SYN-100"},
                  "official_duration_minutes", "90"),
            _fact("Exams", {"exam_code": "SYN-100"},
                  "official_passing_score", "700",
                  receipt=_receipt(
                      url="https://blog.example.com/syn-100-post",
                      host="learn.vendor-official.example")),
        ]
        with tempfile.TemporaryDirectory() as tmp:
            out, manifest = self._build(Path(tmp), _receipts_doc(facts))
            exams = _read_csv(out / "Exams.csv")
            self.assertEqual(exams[0]["official_duration_minutes"], "90")
            self.assertEqual(exams[0]["official_passing_score"], "")
            self.assertEqual(manifest["filled_cells"], 1)
            self.assertEqual(manifest["rejected_count"], 1)
            self.assertIn("non_official_host",
                          manifest["rejected"][0]["reason"])

    def test_spoof_suffix_host_is_rejected(self):
        receipt = _receipt(
            url="https://notlearn.vendor-official.example/syn-100",
            host="learn.vendor-official.example")
        facts = [_fact("Exams", {"exam_code": "SYN-100"},
                       "official_duration_minutes", "90", receipt=receipt)]
        with tempfile.TemporaryDirectory() as tmp:
            out, manifest = self._build(Path(tmp), _receipts_doc(facts))
            self.assertEqual(_read_csv(out / "Exams.csv"), [])
            self.assertEqual(manifest["rejected_count"], 1)

    def test_cli_exit_code(self):
        facts = [_fact("Exams", {"exam_code": "SYN-100"},
                       "official_duration_minutes", "90")]
        with tempfile.TemporaryDirectory() as tmp:
            tmp = Path(tmp)
            receipts = tmp / "receipts.json"
            receipts.write_text(json.dumps(_receipts_doc(facts)),
                                encoding="utf-8")
            rc = tool.main(["--receipts", str(receipts),
                            "--output-dir", str(tmp / "workbook")])
            self.assertEqual(rc, 0)


if __name__ == "__main__":
    unittest.main()
