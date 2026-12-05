"""Domain mapping comes from reviewed rows only. No keyword guessing."""
from __future__ import annotations

import importlib.util
import json
import tempfile
import unittest
from pathlib import Path

SCRIPT = Path(__file__).resolve().parents[1] / "scripts" / "map_exam_domains.py"
spec = importlib.util.spec_from_file_location("map_exam_domains", SCRIPT)
tool = importlib.util.module_from_spec(spec)
spec.loader.exec_module(tool)

DOMAINS = {
    "exam": "2V0-21.23",
    "domains": [
        {"domain_key": "D1", "domain_name": "Architecture and Technologies"},
        {"domain_key": "D4", "domain_name": "Troubleshooting and Repair"},
        {"domain_key": "D7", "domain_name": "Monitoring and Alarms"},
    ],
}


def questions_doc():
    # Synthetic questions only. q008 is the 2V0-21.23 case from the order:
    # a keyword trial tied it across D1, D4 and D7, so without a reviewed
    # row it must stay domain_unmapped.
    return {
        "exam": {"exam_code": "2V0-21.23"},
        "questions": [
            {"question_key": "q008"},
            {"question_key": "q009"},
            {"question_key": "q010"},
        ],
    }


class DomainMapTests(unittest.TestCase):
    def _setup(self, tmp: Path):
        questions = tmp / "questions.json"
        questions.write_text(json.dumps(questions_doc()), encoding="utf-8")
        domains = tmp / "domains.json"
        domains.write_text(json.dumps(DOMAINS), encoding="utf-8")
        return questions, domains

    def test_q008_stays_unmapped_without_reviewed_row(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            questions, domains = self._setup(tmp_path)
            mapping = tmp_path / "mapping.json"
            mapping.write_text(json.dumps([
                {"question_key": "q009", "domain": "Troubleshooting and Repair"},
            ]), encoding="utf-8")
            out = tmp_path / "report.json"
            out_q = tmp_path / "mapped-questions.json"
            rc = tool.main(["--questions", str(questions), "--mapping", str(mapping),
                            "--domains", str(domains), "--out", str(out),
                            "--out-questions", str(out_q)])
            self.assertEqual(rc, 2)
            report = json.loads(out.read_text())
            self.assertEqual(report["mapped_count"], 1)
            self.assertEqual(report["unmapped_count"], 2)
            self.assertTrue(report["promotion_blocker"])
            unmapped = {row["question_key"] for row in report["unmapped"]}
            self.assertIn("q008", unmapped)
            self.assertTrue(all(row["reason"] == "domain_unmapped" for row in report["unmapped"]))
            saved = json.loads(out_q.read_text())
            by_key = {q["question_key"]: q for q in saved["questions"]}
            self.assertEqual(by_key["q009"]["domain"], "Troubleshooting and Repair")
            self.assertNotIn("domain", by_key["q008"])
            self.assertNotIn("domain", by_key["q010"])
            self.assertNotIn("Unassigned", json.dumps(saved))

    def test_no_mapping_file_leaves_every_question_unmapped(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            questions, domains = self._setup(tmp_path)
            out = tmp_path / "report.json"
            out_q = tmp_path / "mapped-questions.json"
            rc = tool.main(["--questions", str(questions),
                            "--domains", str(domains), "--out", str(out),
                            "--out-questions", str(out_q)])
            self.assertEqual(rc, 2)
            report = json.loads(out.read_text())
            self.assertEqual(report["mapped_count"], 0)
            self.assertEqual(report["unmapped_count"], 3)
            self.assertEqual(report["status"], "domain_unmapped")
            saved = json.loads(out_q.read_text())
            for q in saved["questions"]:
                self.assertNotIn("domain", q)

    def test_row_naming_unknown_domain_fails_with_no_assignment(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            questions, domains = self._setup(tmp_path)
            mapping = tmp_path / "mapping.json"
            mapping.write_text(json.dumps([
                {"question_key": "q008", "domain": "Not A Real Domain"},
            ]), encoding="utf-8")
            out = tmp_path / "report.json"
            out_q = tmp_path / "mapped-questions.json"
            rc = tool.main(["--questions", str(questions), "--mapping", str(mapping),
                            "--domains", str(domains), "--out", str(out),
                            "--out-questions", str(out_q)])
            self.assertEqual(rc, 2)
            report = json.loads(out.read_text())
            self.assertEqual(report["status"], "error")
            self.assertEqual(report["mapped_count"], 0)
            self.assertTrue(any("Not A Real Domain" in e for e in report["errors"]))
            self.assertFalse(out_q.is_file())

    def test_all_rows_mapped_exits_zero(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            questions, domains = self._setup(tmp_path)
            mapping = tmp_path / "mapping.json"
            mapping.write_text(json.dumps([
                {"question_key": "q008", "domain": "Monitoring and Alarms"},
                {"question_key": "q009", "domain": "Troubleshooting and Repair"},
                {"question_key": "q010", "domain": "Architecture and Technologies"},
            ]), encoding="utf-8")
            out = tmp_path / "report.json"
            out_q = tmp_path / "mapped-questions.json"
            rc = tool.main(["--questions", str(questions), "--mapping", str(mapping),
                            "--domains", str(domains), "--out", str(out),
                            "--out-questions", str(out_q)])
            self.assertEqual(rc, 0)
            report = json.loads(out.read_text())
            self.assertEqual(report["status"], "mapped")
            self.assertEqual(report["mapped_count"], 3)
            self.assertFalse(report["promotion_blocker"])
            saved = json.loads(out_q.read_text())
            by_key = {q["question_key"]: q for q in saved["questions"]}
            self.assertEqual(by_key["q008"]["domain"], "Monitoring and Alarms")

    def test_conflicting_rows_for_one_question_fail(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            questions, domains = self._setup(tmp_path)
            mapping = tmp_path / "mapping.json"
            mapping.write_text(json.dumps([
                {"question_key": "q008", "domain": "Monitoring and Alarms"},
                {"question_key": "q008", "domain": "Architecture and Technologies"},
            ]), encoding="utf-8")
    def test_out_of_scope_rows_keep_status_mapped(self):
        # ORDER-020 W3: q022 and q077 are held out of scope, so the
        # mapper reports them apart and the status stays "mapped"
        # when every exported question is mapped. Synthetic rows
        # only; the citation is the guide rule from the order.
        citation = ("task statement 2.2 is excluded by the current "
                    "guide (guide PDF sha256 c42e7a55)")
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            questions, domains = self._setup(tmp_path)
            mapping = tmp_path / "mapping.json"
            mapping.write_text(json.dumps([
                {"question_key": "q008", "domain": "Monitoring and Alarms"},
                {"question_key": "q009", "domain": "Troubleshooting and Repair"},
                {"question_key": "q010", "domain": "Architecture and Technologies"},
                {"question_key": "q022", "status": "held_out_of_scope",
                 "citation": citation},
                {"question_key": "q077", "domain": "held_out_of_scope",
                 "citation": citation},
            ]), encoding="utf-8")
            out = tmp_path / "report.json"
            rc = tool.main(["--questions", str(questions), "--mapping", str(mapping),
                            "--domains", str(domains), "--out", str(out)])
            self.assertEqual(rc, 0)
            report = json.loads(out.read_text())
            self.assertEqual(report["status"], "mapped")
            self.assertEqual(report["mapped_count"], 3)
            self.assertEqual(report["unmapped_count"], 0)
            self.assertFalse(report["promotion_blocker"])
            self.assertEqual(report["held_out_of_scope"], [
                {"question_key": "q022", "citation": citation},
                {"question_key": "q077", "citation": citation},
            ])

    def test_out_of_scope_row_naming_exported_question_is_an_error(self):
        with tempfile.TemporaryDirectory() as tmp:
            tmp_path = Path(tmp)
            questions, domains = self._setup(tmp_path)
            mapping = tmp_path / "mapping.json"
            mapping.write_text(json.dumps([
                {"question_key": "q008", "domain": "Monitoring and Alarms"},
                {"question_key": "q009", "domain": "Troubleshooting and Repair"},
                {"question_key": "q010", "domain": "Architecture and Technologies"},
                {"question_key": "q008", "status": "held_out_of_scope",
                 "citation": "task statement 2.2 is excluded"},
            ]), encoding="utf-8")
            out = tmp_path / "report.json"
            rc = tool.main(["--questions", str(questions), "--mapping", str(mapping),
                            "--domains", str(domains), "--out", str(out)])
            self.assertEqual(rc, 2)
            report = json.loads(out.read_text())
            self.assertEqual(report["status"], "error")
            self.assertTrue(any("q008" in e for e in report["errors"]))


if __name__ == "__main__":
    unittest.main()
